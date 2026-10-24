"""Quan sát process trên AWS (Spec 103): log JSON có trace_id và che secret, span OpenTelemetry bỏ bước rảnh, metric EMF,
heartbeat của worker, readiness của API khi chưa có DB."""

import io
import json
import logging
import threading

import pytest
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from api.deps import reset_services_cache
from api.health import readiness
from api.main import build_app
from observability import heartbeat, metrics, otel
from observability.logs import JsonFormatter, Redactor, configure_logging
from observability.worker_vitals import WorkerVitals


@pytest.fixture
def restore_logging():
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    saved = {name: (logging.getLogger(name).level, list(logging.getLogger(name).handlers),
                    logging.getLogger(name).propagate, list(logging.getLogger(name).filters))
             for name in ("uvicorn", "uvicorn.error", "uvicorn.access")}
    yield
    for handler in list(root.handlers):
        root.removeHandler(handler)
    for handler in handlers:
        root.addHandler(handler)
    root.setLevel(level)
    for name, (saved_level, saved_handlers, propagate, filters) in saved.items():
        logger = logging.getLogger(name)
        logger.setLevel(saved_level)
        logger.handlers = saved_handlers
        logger.propagate = propagate
        logger.filters = filters


def _record(message, *args, name="cai.test", exc_info=None):
    return logging.LogRecord(name, logging.INFO, __file__, 1, message, args, exc_info)


def test_redactor_masks_env_secrets_and_known_patterns():
    redact = Redactor({"OPENAI_API_KEY": "sk-proj-abcdefghijklmnopqrstuv", "CAI_SESSION_SECRET": "very-secret-value",
                       "CAI_MODEL_MAX_OUTPUT_TOKENS": "16000"})
    text = ("key sk-proj-abcdefghijklmnopqrstuv session very-secret-value tokens 16000 "
            "Authorization: Bearer abc.def.ghijklmnop aws AKIAIOSFODNN7EXAMPLE "
            "db postgresql://cai_app:p4ssw0rd-long@db.internal:5432/cai lsv2_pt_0123456789abcdef0123")
    out = redact(text)
    for leaked in ("sk-proj-abcdefghijklmnopqrstuv", "very-secret-value", "abc.def.ghijklmnop", "AKIAIOSFODNN7EXAMPLE",
                   "p4ssw0rd-long", "lsv2_pt_0123456789abcdef0123"):
        assert leaked not in out
    assert "tokens 16000" in out and "postgresql://cai_app:[REDACTED]@db.internal:5432/cai" in out


def test_redactor_masks_one_time_codes_and_signatures_in_urls():
    redact = Redactor({})
    line = ('10.0.0.1:5 - "GET /api/v1/auth/google/callback?state=s7x9q2&code=4%2F0AeanS0b-xyz&scope=email HTTP/1.1" 302 '
            "https://b.s3.amazonaws.com/x.zip?X-Amz-Credential=AKIA%2F20261022&X-Amz-Signature=deadbeef01 "
            "/invite?token=abcd1234efgh&next=/home /search?q=coffee&page=2")
    out = redact(line)
    for leaked in ("s7x9q2", "4%2F0AeanS0b-xyz", "deadbeef01", "abcd1234efgh", "AKIA%2F20261022"):
        assert leaked not in out
    assert "scope=email" in out and "next=/home" in out and "q=coffee&page=2" in out


def test_json_formatter_fields_trace_ids_and_exceptions(monkeypatch):
    monkeypatch.setenv("CAI_DEPLOYMENT_NAME", "staging")
    formatter = JsonFormatter("worker", Redactor({"CAI_SESSION_SECRET": "very-secret-value"}))
    plain = json.loads(formatter.format(_record("xin chào %s", "very-secret-value")))
    assert plain["level"] == "INFO" and plain["logger"] == "cai.test" and plain["service"] == "worker"
    assert plain["environment"] == "staging" and plain["message"] == "xin chào [REDACTED]"
    assert plain["time"].endswith("Z") and "trace_id" not in plain

    provider = TracerProvider()
    with provider.get_tracer("test").start_as_current_span("unit") as span:
        traced = json.loads(formatter.format(_record("trong span")))
        context = span.get_span_context()
    assert traced["trace_id"] == f"{context.trace_id:032x}" and traced["span_id"] == f"{context.span_id:016x}"

    try:
        raise RuntimeError("lỗi chứa very-secret-value")
    except RuntimeError:
        import sys

        failed = json.loads(formatter.format(_record("hỏng", exc_info=sys.exc_info())))
    assert "RuntimeError" in failed["exception"] and "very-secret-value" not in failed["exception"]


def test_configure_logging_json_routes_uvicorn_and_drops_health_access(restore_logging):
    stream = io.StringIO()
    configure_logging("api", stream=stream, environ={"CAI_LOG_FORMAT": "json", "CAI_LOG_LEVEL": "INFO"})
    logging.getLogger("uvicorn.error").info("started")
    access = logging.getLogger("uvicorn.access")
    access.info('%s - "%s %s HTTP/%s" %d', "10.0.0.1", "GET", "/api/health/ready", "1.1", 200)
    access.info('%s - "%s %s HTTP/%s" %d', "10.0.0.1", "GET", "/api/v1/me", "1.1", 200)
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert [line["logger"] for line in lines] == ["uvicorn.error", "uvicorn.access"]
    assert "/api/v1/me" in lines[1]["message"]


def test_configure_logging_text_keeps_local_format(restore_logging):
    stream = io.StringIO()
    configure_logging("worker", stream=stream, environ={"CAI_SESSION_SECRET": "very-secret-value"})
    logging.getLogger("cai.worker").info("token very-secret-value")
    line = stream.getvalue().strip()
    assert " INFO cai.worker token [REDACTED]" in line and not line.startswith("{")


def test_drop_idle_spans_and_stage_span():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(otel.DropIdleSpans(SimpleSpanProcessor(exporter)))
    tracer = provider.get_tracer("cai.worker")
    with tracer.start_as_current_span("worker.claim request") as busy:
        busy.set_attribute("cai.items", 1)
    with tracer.start_as_current_span("worker.routine tick") as idle:
        otel.mark_idle(idle)
    assert [span.name for span in exporter.get_finished_spans()] == ["worker.claim request"]
    # stage_span dùng provider toàn cục: tắt (no-op) vẫn chạy được.
    with otel.stage_span("claim request") as span:
        otel.mark_idle(span)


def test_setup_tracing_is_off_by_default(monkeypatch):
    monkeypatch.delenv("CAI_OTEL_ENABLED", raising=False)
    assert otel.setup_tracing("cai-test") is False
    assert not otel.otel_enabled({"CAI_OTEL_ENABLED": "false"}) and otel.otel_enabled({"CAI_OTEL_ENABLED": "true"})


def test_emf_line_shape():
    document = json.loads(metrics.emf_line({"QueuedRequests": 3, "OldestQueuedRequestAgeSeconds": 12.5},
                                           units={"OldestQueuedRequestAgeSeconds": "Seconds"},
                                           environment="production", timestamp_ms=1700000000000))
    directive = document["_aws"]["CloudWatchMetrics"][0]
    assert document["_aws"]["Timestamp"] == 1700000000000
    assert directive["Namespace"] == "cAI" and directive["Dimensions"] == [["Environment"]]
    assert {m["Name"]: m["Unit"] for m in directive["Metrics"]} == {"QueuedRequests": "Count",
                                                                    "OldestQueuedRequestAgeSeconds": "Seconds"}
    assert document["Environment"] == "production" and document["QueuedRequests"] == 3.0


def test_heartbeat_beat_check_and_cli(tmp_path, monkeypatch):
    path = tmp_path / "beat"
    environ = {"CAI_WORKER_HEARTBEAT_FILE": str(path), "CAI_WORKER_HEARTBEAT_MAX_AGE_SECONDS": "60"}
    assert heartbeat.is_fresh(environ) is False
    heartbeat.beat(environ)
    stamp = float(path.read_text())
    assert heartbeat.is_fresh(environ, now=stamp + 59) and not heartbeat.is_fresh(environ, now=stamp + 61)
    heartbeat.beat({})  # không cấu hình: không ghi gì
    monkeypatch.setenv("CAI_WORKER_HEARTBEAT_FILE", str(path))
    assert heartbeat.main(["check"]) == 0
    assert heartbeat.main([]) == 2
    monkeypatch.setenv("CAI_WORKER_HEARTBEAT_FILE", str(tmp_path / "missing"))
    assert heartbeat.main(["check"]) == 1


class _FakeResult:
    def __init__(self, row):
        self._row = row

    def one(self):
        return self._row


class _FakeConn:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, *_):
        return _FakeResult(type("Row", (), {"queued": 4, "oldest_seconds": 42.0, "active": 6, "claimable": 3})())


class _FakeEngine:
    def connect(self):
        return _FakeConn()


def test_worker_vitals_stall_detection_and_metrics(tmp_path):
    now = [1000.0]
    environ = {"CAI_WORKER_HEARTBEAT_FILE": str(tmp_path / "beat"), "CAI_WORKER_METRICS_ENABLED": "true",
               "CAI_DEPLOYMENT_NAME": "staging"}
    vitals = WorkerVitals(_FakeEngine(), threading.Event(), stall_seconds=600, environ=environ, clock=lambda: now[0])
    vitals.add_source(lambda conn: {"EmailOutboxPending": 2})
    assert vitals.beat_once() and (tmp_path / "beat").exists()
    now[0] += 601
    assert not vitals.healthy() and vitals.beat_once() is False
    vitals.progress()
    assert vitals.healthy()

    out = io.StringIO()
    assert vitals.emit_metrics_if_due(stream=out) is True
    assert vitals.emit_metrics_if_due(stream=out) is False  # chưa tới phút kế
    document = json.loads(out.getvalue().splitlines()[0])
    assert document["QueuedRequests"] == 4.0 and document["OldestQueuedRequestAgeSeconds"] == 42.0
    assert document["ActiveRequests"] == 6.0 and document["ClaimableRequests"] == 3.0
    assert document["EmailOutboxPending"] == 2.0
    off = WorkerVitals(_FakeEngine(), threading.Event(), environ={}, clock=lambda: now[0])
    assert off.emit_metrics_if_due() is False


def test_readiness_without_database(monkeypatch):
    monkeypatch.delenv("CAI_DATABASE_URL", raising=False)
    reset_services_cache()
    assert readiness(None).reason == "database_not_configured"
    client = TestClient(build_app())
    response = client.get("/api/health/ready")
    assert response.status_code == 503 and response.json() == {"status": "not_ready",
                                                                "reason": "database_not_configured"}
    reset_services_cache()


def test_readiness_reports_unreachable_database():
    class Broken:
        def connect(self):
            raise OSError("connection refused to 10.0.0.5")

    assert readiness(Broken()).model_dump(exclude_none=True) == {"status": "not_ready",
                                                                 "reason": "database_unavailable"}
