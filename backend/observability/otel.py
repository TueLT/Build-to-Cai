"""OpenTelemetry cho api và worker (Spec 103 §2): span gửi qua OTLP/HTTP tới collector cạnh process (ADOT sidecar trên
ECS → X-Ray). Bật bằng `CAI_OTEL_ENABLED=true`; không đặt thì không dựng provider, API OpenTelemetry là no-op và log
không có trace_id (local như cũ). LangSmith (Spec 038) độc lập, vẫn tùy chọn.

- Resource: `service.name` (`OTEL_SERVICE_NAME` hoặc tên truyền vào), `deployment.environment.name`
  (`CAI_DEPLOYMENT_NAME`). Endpoint/headers theo biến chuẩn `OTEL_EXPORTER_OTLP_*`.
- API: FastAPIInstrumentor, bỏ qua health check.
- Worker: `stage_span(name)` quanh từng bước của vòng; bước không làm gì (`mark_idle`) bị bỏ khi xuất để vòng poll rảnh
  không sinh trace.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry.sdk.trace import SpanProcessor

ENABLED_ENV = "CAI_OTEL_ENABLED"
IDLE_ATTRIBUTE = "cai.idle"
_HEALTH_URLS = "/api/health,/api/health/ready,/healthz"
_provider = None


def otel_enabled(environ=None) -> bool:
    return (environ or os.environ).get(ENABLED_ENV, "").strip().lower() in ("1", "true", "yes")


class DropIdleSpans(SpanProcessor):
    """SpanProcessor bọc processor xuất: span gắn `cai.idle` không được xuất."""

    def __init__(self, inner: SpanProcessor) -> None:
        self._inner = inner

    def on_start(self, span, parent_context=None) -> None:
        self._inner.on_start(span, parent_context=parent_context)

    def _on_ending(self, span) -> None:
        hook = getattr(self._inner, "_on_ending", None)
        if hook is not None:
            hook(span)

    def on_end(self, span) -> None:
        if span.attributes and span.attributes.get(IDLE_ATTRIBUTE):
            return
        self._inner.on_end(span)

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._inner.force_flush(timeout_millis)


def setup_tracing(service: str, *, exporter=None) -> bool:
    """Dựng TracerProvider toàn cục một lần; trả False khi tắt."""
    global _provider
    if not otel_enabled():
        return False
    if _provider is not None:
        return True
    from opentelemetry import trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    if exporter is None:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter()
    attributes = {"service.name": os.environ.get("OTEL_SERVICE_NAME") or service}
    if os.environ.get("CAI_DEPLOYMENT_NAME"):
        attributes["deployment.environment.name"] = os.environ["CAI_DEPLOYMENT_NAME"]
    provider = TracerProvider(resource=Resource.create(attributes))
    provider.add_span_processor(DropIdleSpans(BatchSpanProcessor(exporter)))
    trace.set_tracer_provider(provider)
    _provider = provider
    return True


def instrument_app(app) -> None:
    if not otel_enabled():
        return
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(app, excluded_urls=_HEALTH_URLS)


def shutdown_tracing() -> None:
    global _provider
    if _provider is not None:
        _provider.shutdown()
        _provider = None


@contextmanager
def stage_span(name: str) -> Iterator[object]:
    """Span của một bước worker (no-op khi tắt). Gọi `mark_idle(span)` khi bước không có việc."""
    from opentelemetry import trace

    with trace.get_tracer("cai.worker").start_as_current_span(f"worker.{name}") as span:
        yield span


def mark_idle(span) -> None:
    span.set_attribute(IDLE_ATTRIBUTE, True)
