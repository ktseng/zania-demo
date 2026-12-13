import json
import unicodedata
from collections.abc import Iterator
from typing import BinaryIO

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pydantic import JsonValue
from pypdf import PdfReader
from pypdf.errors import FileNotDecryptedError, PyPdfError

MAX_CHARACTERS = 300_000
MAX_QUESTIONS = 25
SPLITTER = RecursiveCharacterTextSplitter(chunk_size=1_400, chunk_overlap=150)


class InvalidInputError(ValueError):
    """A validation message safe to show to the uploader."""


def reject_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON number: {value}")


def read_json(file: BinaryIO, *, preserve_decimals: bool = False) -> JsonValue:
    try:
        # Keep decimal text exact for citations. Question validation still needs JSON types.
        return json.load(
            file, parse_float=str if preserve_decimals else float, parse_constant=reject_constant
        )
    except (ValueError, RecursionError) as exc:
        raise InvalidInputError("Upload a valid JSON file.") from exc


def clean_text(text: str) -> str:
    # JSON escapes can produce lone surrogates that cannot be sent as UTF-8.
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise InvalidInputError("The file contains invalid Unicode text.") from exc
    return text.strip()


def load_questions(file: BinaryIO) -> list[str]:
    return validate_questions(read_json(file))


def validate_questions(items: JsonValue | list[str]) -> list[str]:
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_QUESTIONS:
        raise InvalidInputError(f"Provide a JSON array of 1 to {MAX_QUESTIONS} questions.")

    questions: list[str] = []
    for index, item in enumerate(items, 1):
        question = item.get("question") if isinstance(item, dict) else item
        if not isinstance(question, str) or not question.strip() or len(question) > 2_000:
            raise InvalidInputError(
                f"Question {index} must be text between 1 and 2,000 characters."
            )
        questions.append(clean_text(question))
    return questions


def pdf_pages(file: BinaryIO) -> Iterator[tuple[str, str]]:
    try:
        reader = PdfReader(file)
        for number, page in enumerate(reader.pages, 1):
            # Expand PDF ligatures (such as ﬁ) before indexing and checking quotes.
            yield f"Page {number}", unicodedata.normalize("NFKC", page.extract_text())
    except FileNotDecryptedError as exc:
        raise InvalidInputError("Upload a PDF that opens without a password.") from exc
    except (PyPdfError, ValueError, KeyError, TypeError, RecursionError) as exc:
        raise InvalidInputError("Could not read the PDF. Check that it opens correctly.") from exc


def json_records(file: BinaryIO) -> Iterator[tuple[str, str]]:
    data = read_json(file, preserve_decimals=True)
    if not isinstance(data, (list, dict)):
        raise InvalidInputError("The JSON document must be an object or an array.")
    records = data if isinstance(data, list) else [data]
    for number, record in enumerate(records, 1):
        if record is None or record in ({}, []):
            continue
        text = record if isinstance(record, str) else json.dumps(record, ensure_ascii=False)
        yield f"Record {number}", text


def load_chunks(file: BinaryIO, extension: str) -> list[Document]:
    sections = pdf_pages(file) if extension == ".pdf" else json_records(file)
    chunks: list[Document] = []
    size = 0
    for location, raw_text in sections:
        text = clean_text(raw_text)
        if not text:
            continue
        size += len(text)
        if size > MAX_CHARACTERS:
            raise InvalidInputError(f"Document exceeds {MAX_CHARACTERS:,} extracted characters.")
        for content in SPLITTER.split_text(text):
            chunks.append(Document(page_content=content, metadata={"location": location}))
            if len(chunks) > 1_000:
                raise InvalidInputError(
                    "Document exceeds 1,000 passages. Upload a smaller selection."
                )
    if not chunks:
        if extension == ".pdf":
            raise InvalidInputError("No text found. Scanned PDFs require OCR before upload.")
        raise InvalidInputError("The JSON document has no usable records.")
    return chunks
