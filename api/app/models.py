from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class EmbeddingOptions(BaseModel):
    use_openai: bool
    can_toggle: bool


class Citation(BaseModel):
    passage_id: int
    quote: str


class Draft(BaseModel):
    """The model cites numbered passages. Only the server knows their locations."""

    status: Literal["answered", "partial", "not_found"]
    answer: str
    citations: list[Citation]


class Source(BaseModel):
    location: str
    quote: str


class Answer(BaseModel):
    question: str
    answer: str
    status: Literal["answered", "partial", "not_found", "unverified", "failed"]
    sources: list[Source]


class UploadedDocument(BaseModel):
    document_id: UUID
    filename: str
    passage_count: int


class Questions(BaseModel, extra="forbid"):
    questions: list[str]
    use_history: bool = Field(
        default=False,
        description="Resolve one question using up to five recent exchanges.",
    )


class SavedAnswer(Answer):
    answer_id: UUID = Field(default_factory=uuid4)
