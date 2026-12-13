"""Request-scoped measurements shared with FastAPI's synchronous worker threads."""

import logging
import os
import sys
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter, time_ns
from uuid import uuid4

import structlog
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.logs import Logger, SeverityNumber
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from structlog.typing import EventDict


def _configure_otel() -> tuple[Logger | None, trace.TracerProvider]:
    if not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip():
        return None, trace.NoOpTracerProvider()

    service = os.getenv("OTEL_SERVICE_NAME") or "folio-api"
    resource = Resource.create({"service.name": service})
    logs = LoggerProvider(resource=resource)
    logs.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter()))
    traces = TracerProvider(resource=resource)
    traces.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    return logs.get_logger("folio"), traces


_otel_logger, tracer_provider = _configure_otel()
_tracer = tracer_provider.get_tracer("folio")
_SEVERITIES = {
    "debug": SeverityNumber.DEBUG,
    "info": SeverityNumber.INFO,
    "warning": SeverityNumber.WARN,
    "error": SeverityNumber.ERROR,
    "critical": SeverityNumber.FATAL,
}


def _add_log_context(_: object, method: str, event: EventDict) -> EventDict:
    event["level"] = method.upper()
    if metrics := _current.get():
        event["request_id"] = metrics.request_id
    return event


def _export_log(_: object, method: str, event: EventDict) -> EventDict:
    if _otel_logger is not None:
        _otel_logger.emit(
            timestamp=time_ns(),
            severity_text=event["level"],
            severity_number=_SEVERITIES.get(method, SeverityNumber.UNSPECIFIED),
            body=event["event"],
            attributes=event,
        )
    return event


_output = logging.getLogger("folio")
_output.setLevel(os.getenv("LOG_LEVEL", "").strip().upper() or "INFO")
_output.propagate = False
if not _output.handlers:
    _output.addHandler(logging.StreamHandler(sys.stdout))

logger: structlog.stdlib.BoundLogger = structlog.wrap_logger(
    _output,
    wrapper_class=structlog.stdlib.BoundLogger,
    processors=[
        structlog.stdlib.filter_by_level,
        _add_log_context,
        _export_log,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.JSONRenderer(),
    ],
)


class RequestMetrics:
    def __init__(self) -> None:
        self.request_id = str(uuid4())
        self.started = perf_counter()
        self.fields: dict[str, object] = {}
        self.timings: dict[str, float] = {}

    def emit(self, method: str, route: str, status: int) -> None:
        level = logging.INFO
        if status >= 500:
            level = logging.ERROR
        elif status >= 400:
            level = logging.WARNING

        logger.log(
            level,
            "http_request",
            method=method,
            route=route,
            status=status,
            duration_ms=round((perf_counter() - self.started) * 1000, 2),
            timings_ms={name: round(ms, 2) for name, ms in self.timings.items()},
            **self.fields,
        )


# Sync handlers get a copy of the context, but share the request's metrics object.
_current = ContextVar[RequestMetrics | None]("request_metrics", default=None)


@contextmanager
def capture_request() -> Generator[RequestMetrics, None, None]:
    metrics = RequestMetrics()
    token = _current.set(metrics)
    try:
        yield metrics
    finally:
        _current.reset(token)


def record(**fields: object) -> None:
    if metrics := _current.get():
        metrics.fields.update(fields)


@contextmanager
def timed(stage: str) -> Generator[None, None, None]:
    metrics = _current.get()
    if metrics is None:
        yield
        return

    # Provider exceptions can contain prompts or credentials. Export only the type.
    with _tracer.start_as_current_span(
        f"rag.{stage}", record_exception=False, set_status_on_exception=False
    ) as span:
        start = perf_counter()
        try:
            yield
        except Exception as exc:
            error_type = type(exc).__name__
            span.set_status(trace.StatusCode.ERROR)
            span.set_attribute("error.type", error_type)
            metrics.fields.setdefault("failed_stage", stage)
            metrics.fields.setdefault("error_type", error_type)
            raise
        finally:
            elapsed = (perf_counter() - start) * 1000
            metrics.timings[stage] = metrics.timings.get(stage, 0) + elapsed
