"""Chặn giá trị giống secret trong Template (Spec 009 §1). Heuristic, không thay review.

Ba lớp kiểm trên dữ liệu YAML thô:

1. Tiền tố credential phổ biến (`sk-…`, `GOCSPX-`, `AKIA…`, `AIza…`, `ghp_`, `xox?-`, `ya29.`,
   khối PRIVATE KEY) ở bất kỳ chuỗi nào. Lớp này cũng áp cho nội dung `fixtures/` và `eval/`.
2. Token entropy cao: chuỗi liền (không khoảng trắng) từ 24 ký tự, chỉ gồm ký tự base64/url-safe,
   có đủ chữ hoa, chữ thường, chữ số và entropy Shannon ≥ 4.0 bit/ký tự. Slug chữ thường và hex
   digest không bị bắt; ngưỡng là đề xuất, chưa đo trên dữ liệu thật.
3. Key có tên kiểu secret (`api_key`, `token`, `password`, `client_secret`…) phải mang giá trị
   `env:NAME`.

Mọi chuỗi bắt đầu bằng `env:` phải đúng dạng `env:NAME` (chữ hoa, số, gạch dưới).
"""

import math
import re
from collections import Counter
from collections.abc import Iterator
from typing import Any

from template.connectors import ENV_REF_PATTERN

_PREFIX = re.compile(
    r"(?<![A-Za-z0-9])("
    r"sk-[A-Za-z0-9_-]{16,}|sk_(live|test)_[A-Za-z0-9]{8,}|GOCSPX-|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}"
    r"|ghp_[A-Za-z0-9]{20,}|github_pat_|xox[abpors]-|ya29\.|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)
_TOKEN = re.compile(r"[A-Za-z0-9+/=_-]{24,}")
_SECRET_KEY = re.compile(
    r"(^|_)(api_?key|apikey|secret|password|passwd|token|access_token|refresh_token|private_key|credentials?)$"
)
_ENV_REF = re.compile(ENV_REF_PATTERN)


def _entropy(value: str) -> float:
    counts = Counter(value)
    return -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())


def _high_entropy(token: str) -> bool:
    return (
        any(c.isupper() for c in token)
        and any(c.islower() for c in token)
        and any(c.isdigit() for c in token)
        and _entropy(token) >= 4.0
    )


def scan_text(value: str) -> str | None:
    """Lý do nếu chuỗi giống secret, None nếu ổn. Dùng cho giá trị trường có cấu trúc."""
    if value.startswith("env:"):
        return None if _ENV_REF.match(value) else "tham chiếu môi trường phải có dạng env:NAME"
    if _PREFIX.search(value):
        return "giá trị giống secret/credential; dùng env:NAME"
    if any(_high_entropy(token) for token in _TOKEN.findall(value)):
        return "giá trị giống token entropy cao; dùng env:NAME"
    return None


def scan_file_text(value: str) -> str | None:
    """Nội dung fixture/eval chỉ kiểm tiền tố credential (dữ liệu tổng hợp có thể chứa ID dài)."""
    return "nội dung giống secret/credential" if _PREFIX.search(value) else None


def scan_data(data: Any, loc: tuple[object, ...] = ()) -> Iterator[tuple[tuple[object, ...], str]]:
    """Duyệt dữ liệu YAML thô; trả (loc, lý do) cho từng giá trị vi phạm."""
    if isinstance(data, dict):
        for key, item in data.items():
            child = (*loc, key)
            if isinstance(key, str) and _SECRET_KEY.search(key.lower()) and isinstance(item, str) and item:
                if not _ENV_REF.match(item):
                    yield child, "trường dạng secret phải dùng env:NAME"
                    continue
            yield from scan_data(item, child)
    elif isinstance(data, list):
        for index, item in enumerate(data):
            yield from scan_data(item, (*loc, index))
    elif isinstance(data, str):
        reason = scan_text(data)
        if reason:
            yield loc, reason
