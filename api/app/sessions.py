"""Short-lived, single-worker document sessions. Only one writer per conversation."""

import asyncio
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from secrets import compare_digest, token_urlsafe
from threading import Lock
from time import monotonic
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException

from app import telemetry
from app.rag.pipeline import Conversation
from app.rag.retrieval import StorageError

IDLE_SECONDS = 30 * 60
MAX_DOCUMENTS = 32


@dataclass
class Session:
    conversation: Conversation
    secret: str = field(default_factory=lambda: token_urlsafe(32), repr=False)
    document_id: UUID = field(default_factory=uuid4)
    expires: float = 0
    busy: bool = False


_sessions: dict[UUID, Session] = {}
_lock = Lock()


def create(conversation: Conversation) -> Session:
    session = Session(conversation, busy=True)
    with _lock:
        if len(_sessions) >= MAX_DOCUMENTS:
            raise HTTPException(
                503, "Too many open documents. Close a document or try again later."
            )
        _sessions[session.document_id] = session
    try:
        conversation.index.build()
    except Exception:
        _discard(session)
        raise
    with _lock:
        session.busy = False
        session.expires = monotonic() + IDLE_SECONDS
    return session


@contextmanager
def access(document_id: UUID, secret: str | None) -> Generator[Session, None, None]:
    with _lock:
        session = _sessions.get(document_id)
        if (
            not session
            or not secret
            or not compare_digest(session.secret.encode(), secret.encode())
        ):
            raise HTTPException(404, "Document unavailable. Start a new session.")
        if session.busy:
            raise HTTPException(409, "This document is busy. Try again shortly.")
        if session.expires <= monotonic():
            raise HTTPException(404, "Document unavailable. Start a new session.")
        session.busy = True
    try:
        yield session
    finally:
        with _lock:
            session.expires = monotonic() + IDLE_SECONDS
            session.busy = False


def remove(session: Session) -> None:
    session.conversation.index.close()
    with _lock:
        del _sessions[session.document_id]


def _discard(session: Session) -> None:
    try:
        remove(session)
    except StorageError:
        # Keep failed deletions expired so the next sweep can retry.
        telemetry.logger.warning("session_cleanup_failed")
        with _lock:
            session.busy = False


def cleanup(*, shutdown: bool = False) -> None:
    with _lock:
        expired = [
            s for s in _sessions.values() if not s.busy and (shutdown or s.expires <= monotonic())
        ]
        for session in expired:
            session.busy = True
    for session in expired:
        _discard(session)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    stop = asyncio.Event()

    async def sweep() -> None:
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), 60)
            except TimeoutError:
                await asyncio.to_thread(cleanup)

    task = asyncio.create_task(sweep())
    try:
        yield
    finally:
        stop.set()
        await task
        await asyncio.to_thread(cleanup, shutdown=True)
