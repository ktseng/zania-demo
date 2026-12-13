from collections.abc import Iterator
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, Form, HTTPException, Request, Response, UploadFile

from app import sessions, telemetry
from app.models import Answer, EmbeddingOptions, Questions, SavedAnswer, UploadedDocument
from app.providers import chat, embeddings
from app.rag.documents import validate_questions
from app.rag.pipeline import Conversation, answer_batch, prepare_document
from app.rag.retrieval import check_storage

MAX_BYTES = 10 * 1024 * 1024
_capacity = BoundedSemaphore(4)


def limit_work(request: Request) -> Iterator[None]:
    if request.method != "POST":
        yield
        return
    if not _capacity.acquire(blocking=False):
        raise HTTPException(
            429, "All workers are busy. Try again shortly.", headers={"Retry-After": "2"}
        )
    try:
        yield
    finally:
        _capacity.release()


# Bound the request during parsing, before the per-file checks. Allow multipart overhead.
router = APIRouter(
    prefix="/api", dependencies=[Depends(limit_work)], max_body_size=2 * MAX_BYTES + 1024 * 1024
)
health = APIRouter(prefix="/health", tags=["health"])


@health.get("/live")
async def live() -> dict[str, str]:
    """Check the API process independently of model providers and storage."""
    return {"status": "ok"}


@health.get("/ready")
def ready() -> dict[str, str]:
    """Check model configuration and storage access without invoking a model."""
    chat.chat_config()
    check_storage()
    return {"status": "ready"}


@router.get("/embedding-options")
def embedding_options() -> EmbeddingOptions:
    """Return the default embedding selection and whether it can be changed."""
    return embeddings.embedding_options()


def check_upload(upload: UploadFile, extensions: tuple[str, ...]) -> str:
    if upload.size is not None and upload.size > MAX_BYTES:
        raise HTTPException(413, "Each file must be 10 MB or smaller.")
    extension = Path(upload.filename or "").suffix.lower()
    if extension not in extensions:
        raise HTTPException(415, "Upload a PDF or JSON document and a JSON questions file.")
    return extension


@router.post("/answers")
def answers(
    questions: UploadFile,
    document: UploadFile,
    use_openai_embeddings: Annotated[bool | None, Form()] = None,
) -> list[Answer]:
    """Answer a JSON list of questions using one PDF or JSON document, in input order."""
    check_upload(questions, (".json",))
    extension = check_upload(document, (".pdf", ".json"))
    telemetry.record(document_type=extension[1:], document_bytes=document.size)
    return answer_batch(
        questions=questions.file,
        document=document.file,
        extension=extension,
        use_openai_embeddings=use_openai_embeddings,
    )


@router.post("/documents", status_code=201)
def upload_document(
    request: Request,
    response: Response,
    document: UploadFile,
    use_openai_embeddings: Annotated[bool | None, Form()] = None,
) -> UploadedDocument:
    """Index a document once. Keep the returned session cookie for all subsequent requests."""
    extension = check_upload(document, (".pdf", ".json"))
    telemetry.record(document_type=extension[1:], document_bytes=document.size)
    index = prepare_document(document.file, extension, use_openai_embeddings)
    session = sessions.create(Conversation(index))
    response.set_cookie(
        "folio_session",
        session.secret,
        path=f"/api/documents/{session.document_id}",
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    return UploadedDocument(
        document_id=session.document_id,
        filename=Path(document.filename or "").name,
        passage_count=len(index.passages),
    )


@router.post("/documents/{document_id}/answers")
def ask(
    document_id: UUID, body: Questions, folio_session: Annotated[str | None, Cookie()] = None
) -> list[SavedAnswer]:
    """Submit independent questions or one question with conversation history."""
    with sessions.access(document_id, folio_session) as session:
        return session.conversation.ask(
            validate_questions(body.questions), use_history=body.use_history
        )


@router.post("/documents/{document_id}/answers/{answer_id}/retry")
def retry(
    document_id: UUID, answer_id: UUID, folio_session: Annotated[str | None, Cookie()] = None
) -> SavedAnswer:
    """Retry a failed or unverified answer with its original evidence."""
    with sessions.access(document_id, folio_session) as session:
        return session.conversation.retry(answer_id)


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(
    document_id: UUID, response: Response, folio_session: Annotated[str | None, Cookie()] = None
) -> None:
    """Discard the conversation and its private vectors."""
    with sessions.access(document_id, folio_session) as session:
        sessions.remove(session)
    response.delete_cookie("folio_session", path=f"/api/documents/{document_id}")
