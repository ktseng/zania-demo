"""Errors shared by the chat and embedding providers."""

import anthropic
import openai
from langchain_core.exceptions import (
    ModelAuthenticationError,
    ModelError,
    ModelRateLimitError,
    ModelTimeoutError,
)

AUTH_ERRORS = (openai.AuthenticationError, anthropic.AuthenticationError, ModelAuthenticationError)
RATE_LIMIT_ERRORS = (openai.RateLimitError, anthropic.RateLimitError, ModelRateLimitError)
TIMEOUT_ERRORS = (
    openai.APITimeoutError,
    anthropic.APITimeoutError,
    anthropic.RequestTimeoutError,
    ModelTimeoutError,
)
API_ERRORS = (openai.APIError, anthropic.APIError, ModelError)


class ModelConfigError(Exception):
    """A configuration message safe to return to the caller."""
