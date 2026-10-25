"""Log của process backend (Spec 103 §1): JSON một dòng mỗi bản ghi khi `CAI_LOG_FORMAT=json` (ECS → CloudWatch Logs),
dạng chữ như cũ khi không đặt (local).

Mỗi dòng JSON có `time`, `level`, `logger`, `message`, `service`, `environment` (`CAI_DEPLOYMENT_NAME`), `trace_id`/
`span_id` của span OpenTelemetry đang mở (nếu có) và `exception` khi có traceback. Cả hai dạng đều che secret trước khi
ghi: giá trị thật của biến môi trường kiểu secret (kể cả biến nạp từ Secrets Manager), mẫu quen thuộc (Bearer, key
OpenAI/Anthropic/LangSmith/AWS, mật khẩu trong URL kết nối) và giá trị tham số URL mang mã dùng một lần hay chữ ký
(`code`/`state` của OAuth trong log truy cập, token của link, chữ ký URL S3) → `[REDACTED]`. Log truy cập của health check
bị bỏ.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from datetime import UTC, datetime

from observability.masking import MIN_SECRET_CHARS, REDACTED, secret_values_from_env

FORMAT_ENV = "CAI_LOG_FORMAT"
LEVEL_ENV = "CAI_LOG_LEVEL"
DEPLOYMENT_ENV = "CAI_DEPLOYMENT_NAME"
TEXT_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"
_HEALTH_PATHS = ("/api/health", "/healthz")

_PATTERNS = (
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\b(?:sk|rk)-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\blsv2_[a-z]{2}_[A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"\bya29\.[A-Za-z0-9._-]{20,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
)
# Plan B7: tham số URL mang mã/khóa (callback OAuth `?code=…&state=…` nằm nguyên trong log truy cập của uvicorn; token
# của link mời; chữ ký URL S3 có hạn): giữ tên tham số, che giá trị.
_QUERY_SECRET = re.compile(
    r"(?i)([?&](?:code|state|token|access_token|id_token|refresh_token|client_secret|api_key|key|sig|signature"
    r"|x-amz-signature|x-amz-credential|x-amz-security-token)=)[^&\s\"'#]+")
# Mật khẩu trong URL kết nối (postgresql://user:pass@host): giữ user và host, che phần mật khẩu.
_URL_PASSWORD = re.compile(r"(?P<scheme>[a-z][a-z0-9+.-]*://[^\s:/@]+:)[^\s@/]+@", re.IGNORECASE)


class Redactor:
    """Che secret trong chuỗi log. Giá trị secret lấy từ môi trường lúc dựng (sau khi runtime_secrets đã nạp)."""

    def __init__(self, environ=None) -> None:
        self._secrets = tuple(value for value in secret_values_from_env(environ) if len(value) >= MIN_SECRET_CHARS)

    def __call__(self, text: str) -> str:
        for secret in self._secrets:
            if secret in text:
                text = text.replace(secret, REDACTED)
        for pattern in _PATTERNS:
            text = pattern.sub(REDACTED, text)
        text = _QUERY_SECRET.sub(lambda match: f"{match.group(1)}{REDACTED}", text)
        return _URL_PASSWORD.sub(lambda match: f"{match.group('scheme')}{REDACTED}@", text)


def _trace_ids() -> tuple[str | None, str | None]:
    try:
        from opentelemetry import trace
    except ImportError:  # pragma: no cover - dependency luôn có trong image
        return None, None
    context = trace.get_current_span().get_span_context()
    if not context.is_valid:
        return None, None
    return f"{context.trace_id:032x}", f"{context.span_id:016x}"


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str, redactor: Redactor) -> None:
        super().__init__()
        self._service = service
        self._environment = os.environ.get(DEPLOYMENT_ENV) or None
        self._redact = redactor

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": self._redact(record.getMessage()),
            "service": self._service,
        }
        if self._environment:
            entry["environment"] = self._environment
        trace_id, span_id = _trace_ids()
        if trace_id:
            entry["trace_id"] = trace_id
            entry["span_id"] = span_id
        if record.exc_info:
            entry["exception"] = self._redact(self.formatException(record.exc_info))
        elif record.exc_text:
            entry["exception"] = self._redact(record.exc_text)
        return json.dumps(entry, ensure_ascii=False, default=str)


class TextFormatter(logging.Formatter):
    def __init__(self, redactor: Redactor) -> None:
        super().__init__(TEXT_FORMAT)
        self._redact = redactor

    def format(self, record: logging.LogRecord) -> str:
        return self._redact(super().format(record))


class _DropHealthAccess(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args if isinstance(record.args, tuple) else ()
        path = str(args[2]) if len(args) >= 3 else ""
        return not path.split("?", 1)[0].startswith(_HEALTH_PATHS)


def json_logging_enabled(environ=None) -> bool:
    return (environ or os.environ).get(FORMAT_ENV, "").strip().lower() == "json"


def configure_logging(service: str, *, stream=None, environ=None) -> logging.Handler:
    """Đặt handler duy nhất của root logger; log của uvicorn chuyển về root. Gọi một lần lúc process khởi động."""
    source = os.environ if environ is None else environ
    redactor = Redactor(source)
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(JsonFormatter(service, redactor) if json_logging_enabled(source) else TextFormatter(redactor))
    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(source.get(LEVEL_ENV, "INFO").strip().upper() or "INFO")
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.setLevel(logging.NOTSET)  # theo mức của root (CAI_LOG_LEVEL)
        logger.propagate = True
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, _DropHealthAccess) for item in access.filters):
        access.addFilter(_DropHealthAccess())
    return handler
