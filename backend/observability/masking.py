"""Che secret trong payload trace trước khi rời process (Spec 038 §4). Không phụ thuộc SDK tracing.

Luôn áp dụng (kể cả khi không ẩn input/output), trước lớp anonymizer của SDK:

- giá trị chuỗi dưới key nhạy cảm (`authorization`, `api_key`, `*_token`, `secret`, `password`, `cookie`, `credential`…;
  so theo thành phần tên nên `input_tokens`, `input_token_details` không bị che) → `[REDACTED]`; object/list dưới key đó bị thay cả cụm;
- giá trị thật của biến môi trường secret của process (tên có KEY/TOKEN/SECRET/PASSWORD/CREDENTIAL, ≥ 8 ký tự) xuất
  hiện ở bất kỳ đâu trong chuỗi (ví dụ trong kết quả tool) → `[REDACTED]`;
- data URL base64 (ảnh đính kèm gửi model) → bỏ nội dung;
- chuỗi quá `MAX_STRING_CHARS` bị cắt (payload trace có trần; kết quả tool đã cắt theo `CAI_MCP_MAX_OUTPUT_CHARS`).

Lớp thứ hai (regex của SDK: Bearer, header Authorization, key OpenAI/LangSmith/GitHub…, JWT, credential trong URL) nằm
ở exporter LangSmith (`langsmith.anonymizer.create_secret_anonymizer`).
"""

import os
import re
from collections.abc import Iterable, Mapping
from typing import Any

REDACTED = "[REDACTED]"
# Trần mỗi chuỗi trong payload trace. Không cấu hình: đây là giới hạn an toàn của exporter, không phải thông số vận hành.
MAX_STRING_CHARS = 100_000
MAX_DEPTH = 40
_SENSITIVE_PARTS = frozenset({"authorization", "secret", "password", "passwd", "cookie", "credential",
                              "credentials", "apikey", "bearer", "pwd"})
# `token` chỉ nhạy cảm khi là thành phần cuối (`token`, `api_token`, `x_auth_token`); `input_token_details`,
# `token_count` là số đếm token của model.
_TOKEN_SUFFIX = "token"
_SENSITIVE_COMPOUNDS = ("api_key", "access_key", "private_key", "auth_token", "client_secret", "x_api_key",
                        "refresh_token", "session_key", "set_cookie")
_SECRET_ENV_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL)", re.IGNORECASE)
_DATA_URL = re.compile(r"data:[\w.+/-]+;base64,[A-Za-z0-9+/=\s]+")
MIN_SECRET_CHARS = 8


def sensitive_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", "_", key.lower()).strip("_")
    if not normalized:
        return False
    parts = normalized.split("_")
    if _SENSITIVE_PARTS.intersection(parts) or parts[-1] == _TOKEN_SUFFIX:
        return True
    return any(compound in normalized for compound in _SENSITIVE_COMPOUNDS)


def secret_values_from_env(environ: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """Giá trị của biến môi trường có tên kiểu secret (dài trước để thay chuỗi dài nhất trước)."""
    source = os.environ if environ is None else environ
    # Bỏ giá trị chỉ gồm chữ số (ví dụ trần token `CAI_MODEL_MAX_OUTPUT_TOKENS`): không phải secret.
    values = {value.strip() for name, value in source.items()
              if _SECRET_ENV_NAME.search(name) and len(value.strip()) >= MIN_SECRET_CHARS
              and not value.strip().isdigit()}
    return tuple(sorted(values, key=len, reverse=True))


class Masker:
    def __init__(self, secrets: Iterable[str] = ()) -> None:
        self._secrets = tuple(secret for secret in secrets if len(secret) >= MIN_SECRET_CHARS)

    def __call__(self, value: Any) -> Any:
        return self._mask(value, 0)

    def text(self, value: str) -> str:
        for secret in self._secrets:
            if secret in value:
                value = value.replace(secret, REDACTED)
        value = _DATA_URL.sub("[data URL đã bỏ]", value)
        if len(value) > MAX_STRING_CHARS:
            value = value[:MAX_STRING_CHARS] + f"…[đã cắt, dài {len(value)} ký tự]"
        return value

    def _mask(self, value: Any, depth: int) -> Any:
        if depth > MAX_DEPTH:
            return "[quá sâu]"
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, Mapping):
            masked: dict[str, Any] = {}
            for key, item in value.items():
                name = str(key)
                if sensitive_key(name) and (isinstance(item, (str, Mapping, list, tuple)) and item):
                    masked[name] = REDACTED
                else:
                    masked[name] = self._mask(item, depth + 1)
            return masked
        if isinstance(value, (list, tuple)):
            return [self._mask(item, depth + 1) for item in value]
        return value
