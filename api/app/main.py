from collections.abc import Awaitable, Callable
from pathlib import Path
from traceback import extract_tb

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from opentelemetry.trace import get_current_span

from app import providers, telemetry
from app.providers.embeddings import EmbeddingChoiceError
from app.rag.documents import InvalidInputError
from app.rag.retrieval import StorageError
from app.routes import health, router
from app.sessions import lifespan

app = FastAPI(
    title="Folio · Document Q&A",
    lifespan=lifespan,
    telemetry={
        "tracer_provider": telemetry.tracer_provider,
        "auto_configure": False,
        "logs": False,
        "metrics": False,
        "exclude": lambda scope: scope["path"].startswith("/health/"),
    },
)
app.include_router(router)
app.include_router(health)
DOC_PATHS = {app.docs_url, app.openapi_url, app.redoc_url, app.swagger_ui_oauth2_redirect_url}


@app.middleware("http")
async def log_request(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    with telemetry.capture_request() as metrics:
        # FastAPI sets http.route after routing. Drop user-supplied URL details up front.
        span = get_current_span()
        span.set_attribute("request_id", metrics.request_id)
        span.set_attribute("url.path", "[redacted]")
        if request.scope.get("query_string"):
            span.set_attribute("url.query", "[redacted]")

        try:
            response = await call_next(request)
        except Exception as exc:
            # A provider exception may contain the original prompt or credentials.
            frame = extract_tb(exc.__traceback__)[-1]
            telemetry.record(
                error_type=type(exc).__name__,
                error_at=f"{Path(frame.filename).name}:{frame.lineno}",
            )
            response = JSONResponse({"detail": "Internal server error."}, status_code=500)

        response.headers["X-Request-ID"] = metrics.request_id
        # Use route templates, never arbitrary URL paths or query strings.
        path = request.url.path
        route = (
            path if path in DOC_PATHS else getattr(request.scope.get("route"), "path", "unmatched")
        )
        if response.status_code >= 400 or not route.startswith("/health/"):
            metrics.emit(request.method, route, response.status_code)
        return response


@app.exception_handler(InvalidInputError)
@app.exception_handler(EmbeddingChoiceError)
async def invalid_input(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=422)


@app.exception_handler(providers.ModelConfigError)
@app.exception_handler(StorageError)
async def service_unavailable(_: Request, exc: Exception) -> JSONResponse:
    telemetry.record(error_type=type(exc).__name__)
    return JSONResponse({"detail": str(exc)}, status_code=503)


async def provider_error(_: Request, exc: Exception) -> JSONResponse:
    telemetry.record(error_type=type(exc).__name__)
    if isinstance(exc, providers.AUTH_ERRORS):
        status = 503
        detail = "A model provider rejected the server's API key."
    elif isinstance(exc, providers.RATE_LIMIT_ERRORS):
        status = 503
        detail = "Model rate or quota limit reached. Check billing or retry later."
    elif isinstance(exc, providers.TIMEOUT_ERRORS):
        status = 504
        detail = "A model request timed out. Try again shortly."
    else:
        status = 502
        detail = "A model request failed. Check the endpoint, model access and structured output support."
    return JSONResponse({"detail": detail}, status_code=status)


for error_type in providers.API_ERRORS:
    app.add_exception_handler(error_type, provider_error)
