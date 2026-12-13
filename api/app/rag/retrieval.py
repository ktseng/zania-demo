import os
import sqlite3
from collections.abc import Generator
from contextlib import AbstractContextManager, closing, contextmanager, nullcontext
from itertools import batched
from pathlib import Path
from threading import Lock
from uuid import NAMESPACE_URL, uuid4, uuid5

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from pydantic import AnyHttpUrl
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ApiException, UnexpectedResponse

from app import telemetry
from app.rag.ranking import KeywordIndex, rank

_DISK_LOCK = Lock()


class StorageError(Exception):
    """A Qdrant error safe to return without exposing server credentials."""


def _retrieval_mode() -> str:
    mode = os.getenv("RETRIEVAL_MODE", "").strip().lower() or "mmr"
    if mode not in {"mmr", "hybrid"}:
        raise StorageError("Set RETRIEVAL_MODE to mmr or hybrid.")
    return mode


def _storage_settings() -> tuple[str, str, str]:
    path = os.getenv("QDRANT_PATH", "").strip()
    url = os.getenv("QDRANT_URL", "").strip()
    key = os.getenv("QDRANT_API_KEY", "").strip()
    if path and url:
        raise StorageError("Set only one of QDRANT_PATH and QDRANT_URL.")
    if key and not url:
        raise StorageError("QDRANT_API_KEY requires QDRANT_URL.")
    return path, url, key


def check_storage() -> None:
    _retrieval_mode()
    path, url, _ = _storage_settings()
    if url:
        with _persistent_client(timeout=2) as client:
            client.get_collections()
    elif path:
        # Probes must not compete with indexing for the local Qdrant lock.
        directory = Path(path).absolute()
        while not directory.exists() and directory != directory.parent:
            directory = directory.parent
        if not directory.is_dir() or not os.access(directory, os.R_OK | os.W_OK | os.X_OK):
            raise StorageError("Check access to the local Qdrant directory.")


@contextmanager
def _persistent_client(*, timeout: int = 15) -> Generator[QdrantClient, None, None]:
    path, url, key = _storage_settings()
    telemetry.record(vector_storage="external" if url else "disk")

    # Local Qdrant exclusively locks the directory until its client closes.
    with _DISK_LOCK if path else nullcontext():
        try:
            if url:
                endpoint = AnyHttpUrl(url)
                if endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
                    raise StorageError("Use a QDRANT_URL without credentials, query or fragment.")
                client = QdrantClient(
                    url=url, api_key=key or None, timeout=timeout, check_compatibility=False
                )
            elif path:
                client = QdrantClient(path=path)
            else:
                raise StorageError("Persistent Qdrant storage is no longer configured.")
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            raise StorageError(
                "Could not open Qdrant. Check the storage settings and access."
            ) from exc

        try:
            with closing(client):
                yield client
        except (ApiException, sqlite3.Error, OSError, ValueError) as exc:
            raise StorageError(
                "Qdrant request failed. Check the connection and permissions."
            ) from exc


def _ensure_collection(client: QdrantClient, name: str, size: int) -> None:
    if client.collection_exists(name):
        return
    try:
        client.create_collection(
            name, vectors_config=models.VectorParams(size=size, distance=models.Distance.COSINE)
        )
    except UnexpectedResponse as exc:
        # Another worker can create the collection between the check and the write.
        if exc.status_code != 409:
            raise


class DocumentIndex:
    """Keep text in the API. Qdrant holds only passage IDs and vectors."""

    def __init__(
        self, chunks: list[Document], model: str, encoder: Embeddings, *, shared: bool = False
    ):
        self.shared = shared
        self.model = model
        self.encoder = encoder
        self.collection = ""
        self.mode = _retrieval_mode()
        self.keywords: KeywordIndex | None = None
        # Only the original one-shot API shares cached points across requests.
        self.passages: dict[str, Document] = {}
        for i, chunk in enumerate(chunks):
            point_id = (
                uuid5(NAMESPACE_URL, f"folio:{i}:{chunk.page_content}") if shared else uuid4()
            )
            self.passages[str(point_id)] = chunk
        path, url, _ = _storage_settings()
        self.memory = None if path or url else QdrantClient(":memory:")

    def _connect(self) -> AbstractContextManager[QdrantClient]:
        if self.memory is not None:
            telemetry.record(vector_storage="memory")
            return nullcontext(self.memory)
        return _persistent_client()

    def _prepare(self, client: QdrantClient, size: int) -> None:
        name = f"folio_{self.model.replace('/', '_')}_{size}"
        with telemetry.timed("index_lookup"):
            _ensure_collection(client, name, size)
        self.collection = name

    def _cached_ids(self, size: int | None) -> set[str]:
        if not self.shared or self.memory is not None or size is None:
            return set()
        with self._connect() as client:
            self._prepare(client, size)
            with telemetry.timed("index_lookup"):
                existing = client.retrieve(self.collection, list(self.passages), with_payload=False)
        return {str(point.id) for point in existing}

    def build(self, *, size: int | None = None) -> None:
        if self.mode == "hybrid":
            with telemetry.timed("keyword_index"):
                self.keywords = KeywordIndex(self.passages)
        stored = self._cached_ids(size)
        telemetry.record(cache_hits=len(stored))
        missing = [key for key in self.passages if key not in stored]
        telemetry.logger.debug("passage_index_checked", missing_count=len(missing))
        if not missing:
            return

        # Embedding can take seconds. Keep the exclusive disk lock free for other documents.
        vectors: list[list[float]] = []
        for batch in batched(missing, 64):
            with telemetry.timed("passage_embeddings"):
                vectors.extend(
                    self.encoder.embed_documents([self.passages[key].page_content for key in batch])
                )
        with self._connect() as client:
            if not self.collection:
                self._prepare(client, len(vectors[0]))
            for pairs in batched(zip(missing, vectors, strict=True), 64):
                points = [models.PointStruct(id=key, vector=vector) for key, vector in pairs]
                with telemetry.timed("index_write"):
                    client.upsert(self.collection, points, wait=True)

    def search(self, questions: list[str]) -> list[list[Document]]:
        with telemetry.timed("question_embeddings"):
            vectors = self.encoder.embed_documents(questions)
        if not self.collection:
            # A one-shot request already knows the vector size from its first question.
            self.build(size=len(vectors[0]))
        scope = models.Filter(must=[models.HasIdCondition(has_id=[*self.passages])])
        telemetry.record(retrieval_mode=self.mode)
        telemetry.logger.debug("search_started")
        contexts: list[list[Document]] = []
        with self._connect() as client:
            for question, vector in zip(questions, vectors, strict=True):
                with telemetry.timed("search"):
                    results = rank(client, self.collection, scope, vector, question, self.keywords)
                    if not results:
                        raise StorageError("Document index unavailable. Upload the document again.")
                contexts.append([self.passages[str(point.id)] for point in results])
        return contexts

    def close(self) -> None:
        if self.keywords is not None:
            self.keywords.close()
        if self.memory is not None:
            self.memory.close()
        elif self.collection and not self.shared:
            with _persistent_client() as client:
                if client.collection_exists(self.collection):
                    client.delete(self.collection, points_selector=list(self.passages), wait=True)
