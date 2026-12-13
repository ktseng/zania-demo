import os
from contextlib import suppress
from json import JSONDecodeError
from typing import Literal, NamedTuple, cast

import anthropic
import openai
from langchain_anthropic import ChatAnthropic
from langchain_core.exceptions import (
    ModelAPIError,
    ModelConnectionError,
    ModelError,
    ModelRateLimitError,
    ModelRefusalError,
    OutputParserException,
)
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI
from openai.types.responses import ResponseError
from pydantic import AnyHttpUrl, JsonValue, SecretStr, ValidationError

from app import telemetry
from app.providers import TIMEOUT_ERRORS, ModelConfigError

DEFAULT_OPENAI_MODEL = "gpt-6-luna"
MAX_OUTPUT_TOKENS = 500
type Provider = Literal["openai", "anthropic", "compatible"]

_INVALID_DRAFT_ERRORS = (
    ModelRefusalError,
    openai.ContentFilterFinishReasonError,
    openai.LengthFinishReasonError,
    ValidationError,
    OutputParserException,
    JSONDecodeError,
)
_TEMPORARY_ERRORS = (
    *TIMEOUT_ERRORS,
    openai.APIConnectionError,
    anthropic.APIConnectionError,
    openai.InternalServerError,
    anthropic.InternalServerError,
    ModelConnectionError,
    ModelAPIError,
)


def _error_detail(error: ValueError | TypeError) -> object:
    # LangChain wraps errors in HTTP 200 responses as ValueError(response.error).
    if isinstance(error, ValueError) and error.args:
        return error.args[0]
    # Without "choices", the chat SDK can fail before LangChain reads the error.
    response = getattr(error, "response", None)
    if isinstance(error, TypeError) and response is not None:
        with suppress(ValueError):
            body: JsonValue = response.json()
            if isinstance(body, dict):
                return body.get("error")
    return None


def response_error(error: ValueError | TypeError) -> ModelError:
    """Translate errors embedded in successful HTTP responses from chat providers."""
    detail = _error_detail(error)
    if isinstance(detail, ResponseError):
        code = detail.code
    elif isinstance(detail, dict):
        code = cast(dict[str, object], detail).get("code")
    else:
        raise error
    if code == "server_error":
        return ModelAPIError("The model failed to generate a response.")
    if code in ("rate_limit_exceeded", "insufficient_quota"):
        return ModelRateLimitError("Model rate or quota limit reached.")
    return ModelError("The model failed to generate a response.")


def recoverable_chat_error(error: Exception) -> Exception | None:
    """Keep temporary failures, withhold invalid drafts and propagate shared errors."""
    if isinstance(error, _INVALID_DRAFT_ERRORS):
        return None
    if isinstance(error, (TypeError, ValueError)):
        error = response_error(error)
    if isinstance(error, _TEMPORARY_ERRORS):
        return error
    raise error


def required(name: str, *, fallback: str = "") -> str:
    value = os.getenv(name, "").strip() or fallback.strip()
    if not value:
        raise ModelConfigError(f"Set {name} in the server's .env file and restart the API.")
    return value


def chat_target() -> tuple[Provider, str]:
    if os.getenv("LLM_BASE_URL", "").strip():
        return "compatible", required("LLM_MODEL")

    default = os.getenv("OPENAI_MODEL", DEFAULT_OPENAI_MODEL)
    model = os.getenv("LLM_MODEL", default).strip()
    if model.startswith("claude-"):
        return "anthropic", model
    if model.startswith("gpt-") or model.partition("-")[0] in {"o1", "o3", "o4"}:
        return "openai", model
    raise ModelConfigError(
        "Check LLM_MODEL. Use an OpenAI or Claude model ID, or set LLM_BASE_URL and "
        "LLM_API_KEY for a compatible provider."
    )


class ChatConfig(NamedTuple):
    provider: Provider
    model: str
    key: SecretStr
    url: str | None


def chat_config() -> ChatConfig:
    provider, model = chat_target()
    url = None
    if provider == "compatible":
        try:
            url = str(AnyHttpUrl(required("LLM_BASE_URL")))
        except ValidationError as exc:
            raise ModelConfigError("Set LLM_BASE_URL to a valid HTTP or HTTPS URL.") from exc
    fallback = os.getenv("OPENAI_API_KEY", "") if provider == "openai" else ""
    key = SecretStr(required("LLM_API_KEY", fallback=fallback))
    return ChatConfig(provider, model, key, url)


def chat_model() -> BaseChatModel:
    provider, model, key, url = chat_config()
    telemetry.record(llm_provider=provider)
    if provider == "anthropic":
        return ChatAnthropic(
            model_name=model,
            api_key=key,
            max_tokens_to_sample=MAX_OUTPUT_TOKENS,
            stop=None,
            timeout=30,
            max_retries=1,
        )
    direct = provider == "openai"
    return ChatOpenAI(
        model=model,
        base_url=url,
        api_key=key,
        use_responses_api=direct,
        reasoning_effort="none" if direct and model == DEFAULT_OPENAI_MODEL else None,
        store=False if direct else None,
        max_completion_tokens=MAX_OUTPUT_TOKENS,
        timeout=30,
        max_retries=1,
    )
