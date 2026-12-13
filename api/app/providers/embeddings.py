import os
from functools import cache
from itertools import chain, islice
from statistics import fmean
from threading import Lock

from fastembed import SparseTextEmbedding, TextEmbedding
from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings
from pydantic import SecretStr

from app import telemetry
from app.models import EmbeddingOptions
from app.providers import ModelConfigError
from app.providers.chat import chat_target

_LOCAL_MODEL_LOCK = Lock()


class EmbeddingChoiceError(ValueError):
    """The requested embedding provider conflicts with the server configuration."""


class LocalEmbeddings(Embeddings):
    """Run BGE on the CPU using FastEmbed's quantized model."""

    MODEL_NAME = "BAAI/bge-small-en-v1.5"

    def __init__(self) -> None:
        self.model = TextEmbedding(model_name=self.MODEL_NAME, threads=4)
        self._lock = Lock()

    def _segments(self, text: str) -> list[str]:
        # The tokenizer caps its count at 512, even when the input is longer.
        if self.model.token_count(text) < 512:
            return [text]
        middle = len(text) // 2
        return self._segments(text[:middle]) + self._segments(text[middle:])

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        # Bound CPU and memory use when several uploads arrive together.
        with self._lock:
            groups = [self._segments(text) for text in texts]
            vectors = iter(self.model.embed(chain.from_iterable(groups), batch_size=8))
            results: list[list[float]] = []
            for group in groups:
                parts = [vector.tolist() for vector in islice(vectors, len(group))]
                if len(parts) == 1:
                    results.append(parts[0])
                else:
                    # Preserve one vector per original passage and its citation location.
                    results.append([fmean(values) for values in zip(*parts, strict=True)])
            return results

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


@cache
def local_embeddings() -> LocalEmbeddings:
    telemetry.logger.info("loading_local_embedding_model", model=LocalEmbeddings.MODEL_NAME)
    try:
        return LocalEmbeddings()
    except (OSError, RuntimeError, ValueError) as exc:
        raise ModelConfigError(
            "Could not load the local embedding model. Check the initial download "
            "and cache permissions, or set OPENAI_API_KEY."
        ) from exc


@cache
def keyword_model() -> SparseTextEmbedding:
    try:
        return SparseTextEmbedding(model_name="Qdrant/bm25")
    except (OSError, RuntimeError, ValueError) as exc:
        raise ModelConfigError(
            "Could not load BM25. Check the FastEmbed download and cache permissions."
        ) from exc


def _embedding_config() -> tuple[EmbeddingOptions, str]:
    provider, _ = chat_target()
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key and provider == "openai":
        key = os.getenv("LLM_API_KEY", "").strip()
    options = EmbeddingOptions(use_openai=bool(key), can_toggle=provider == "openai" and bool(key))
    return options, key


def embedding_options() -> EmbeddingOptions:
    options, _ = _embedding_config()
    return options


def embedding_model(use_openai: bool | None = None) -> tuple[str, Embeddings]:
    options, key = _embedding_config()
    if use_openai is None:
        use_openai = options.use_openai
    elif not options.can_toggle and use_openai != options.use_openai:
        raise EmbeddingChoiceError("The embedding provider is locked. Refresh and try again.")
    if not use_openai:
        # Concurrent cache misses could otherwise load multiple copies of the model.
        with _LOCAL_MODEL_LOCK:
            return LocalEmbeddings.MODEL_NAME, local_embeddings()
    model = "text-embedding-3-small"
    return model, OpenAIEmbeddings(
        model=model,
        api_key=SecretStr(key),
        timeout=20,
        max_retries=1,
        check_embedding_ctx_length=False,  # Inputs are already bounded before embedding.
    )
