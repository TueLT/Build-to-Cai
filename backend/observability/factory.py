"""Dựng tracer của worker từ environment (Spec 038). Tracing tắt → `NOOP_TRACER` (không import SDK, không gửi gì)."""

from typing import Any

from observability.masking import Masker, secret_values_from_env
from observability.tracing import NOOP_TRACER, AnyTracer, Tracer
from runtime_config import tracing_settings


def tracer_from_env(engine: Any) -> AnyTracer:
    settings = tracing_settings()
    if settings is None:
        return NOOP_TRACER
    from observability.langsmith_export import LangSmithExporter
    from persistence.trace_lineage import PgTraceLineage

    return Tracer(exporter=LangSmithExporter(settings), lineage=PgTraceLineage(engine),
                  environment=settings.environment, masker=Masker(secret_values_from_env()))
