from collections import Counter
from dataclasses import dataclass, field
from typing import BinaryIO
from uuid import UUID

from langchain_core.documents import Document
from langchain_core.runnables import Runnable

from app import telemetry
from app.models import Answer, Draft, SavedAnswer
from app.providers import embeddings
from app.rag import generation
from app.rag.documents import InvalidInputError, load_chunks, load_questions
from app.rag.retrieval import DocumentIndex

HISTORY_LIMIT = 5


def _generate(
    chain: Runnable[dict[str, str], Draft], questions: list[str], contexts: list[list[Document]]
) -> list[Answer]:
    telemetry.logger.debug("generation_started", question_count=len(questions))
    answers = generation.generate_answers(chain, questions, contexts)
    for status in ("unverified", "failed"):
        numbers = [i for i, answer in enumerate(answers, 1) if answer.status == status]
        if numbers:
            telemetry.logger.warning(f"answers_{status}", question_numbers=numbers)
    telemetry.record(outcomes=Counter(answer.status for answer in answers))
    return answers


def prepare_document(
    document: BinaryIO, extension: str, use_openai_embeddings: bool | None, *, shared: bool = False
) -> DocumentIndex:
    telemetry.logger.debug("ingestion_started", document_type=extension[1:])
    with telemetry.timed("ingestion"):
        chunks = load_chunks(document, extension)
    telemetry.record(chunk_count=len(chunks))

    with telemetry.timed("model_setup"):
        model_name, encoder = embeddings.embedding_model(use_openai_embeddings)
    telemetry.record(embedding_model=model_name)
    telemetry.logger.debug("retrieval_started", embedding_model=model_name, chunk_count=len(chunks))
    return DocumentIndex(chunks, model_name, encoder, shared=shared)


def answer_batch(
    *,
    questions: BinaryIO,
    document: BinaryIO,
    extension: str,
    use_openai_embeddings: bool | None = None,
) -> list[Answer]:
    with telemetry.timed("ingestion"):
        prompts = load_questions(questions)
    telemetry.record(question_count=len(prompts))
    index = prepare_document(document, extension, use_openai_embeddings, shared=True)
    try:
        chain = generation.answer_chain()
        contexts = index.search(prompts)
    finally:
        index.close()
    return _generate(chain, prompts, contexts)


@dataclass
class Turn:
    result: SavedAnswer
    query: str
    passages: list[Document]


@dataclass
class Conversation:
    index: DocumentIndex
    turns: dict[UUID, Turn] = field(default_factory=dict[UUID, Turn])

    def _resolve(self, question: str) -> str:
        history = [
            {"question": turn.query, "answer": turn.result.answer}
            for turn in self.turns.values()
            if turn.result.status not in ("failed", "unverified")
        ][-HISTORY_LIMIT:]
        if not history:
            return question

        with telemetry.timed("rewrite"):
            query = generation.standalone_question(history, question)
        if query is None:
            raise InvalidInputError("Which subject do you mean? Please name it in your question.")
        return query

    def ask(self, questions: list[str], *, use_history: bool = False) -> list[SavedAnswer]:
        if len(self.turns) + len(questions) > 100:
            raise InvalidInputError("This document has a 100-question limit. Start a new session.")
        telemetry.record(question_count=len(questions), embedding_model=self.index.model)
        queries = questions
        if use_history:
            if len(questions) != 1:
                raise InvalidInputError("Send one follow-up question at a time.")
            queries = [self._resolve(questions[0])]

        chain = generation.answer_chain()
        contexts = self.index.search(queries)
        answers = _generate(chain, queries, contexts)
        results: list[SavedAnswer] = []
        for question, query, passages, answer in zip(
            questions, queries, contexts, answers, strict=True
        ):
            result = SavedAnswer(
                question=question,
                status=answer.status,
                answer=answer.answer,
                sources=answer.sources,
            )
            self.turns[result.answer_id] = Turn(result, query, passages)
            results.append(result)
        return results

    def retry(self, answer_id: UUID) -> SavedAnswer:
        turn = self.turns.get(answer_id)
        if not turn or turn.result.status not in ("failed", "unverified"):
            raise InvalidInputError("Choose a failed or unverified answer from this document.")
        telemetry.record(question_count=1, retry=True)
        # Retry the original generation against exactly the same evidence.
        (answer,) = _generate(generation.answer_chain(), [turn.query], [turn.passages])
        turn.result = turn.result.model_copy(
            update={"status": answer.status, "answer": answer.answer, "sources": answer.sources}
        )
        return turn.result
