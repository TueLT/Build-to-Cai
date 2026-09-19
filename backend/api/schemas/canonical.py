"""Canonical JSON và content digest cho approval binding (Spec 004 §1, Spec 005).

Lựa chọn đã pin (đổi bất kỳ điểm nào là đổi digest, cần schema version mới):

- Input: giá trị JSON-compatible (dict key str, list/tuple, str, int, float,
  bool, None) hoặc Pydantic model. Kiểu khác (Decimal, datetime, bytes, set...)
  bị reject bằng TypeError; caller phải chuyển sang JSON trước.
- Pydantic model: `model_dump(mode="json", by_alias=True)` giữ cả field default
  và None. Default được vật chất hóa nên payload bỏ trống field default và payload
  ghi rõ default cho cùng digest khi đi qua model.
- None: giữ là `null`; `{"a": null}` khác `{}` (không tự bỏ key).
- Số: bool giữ true/false, không coi là số. int giữ chính xác mọi độ lớn. float
  phải hữu hạn (NaN/Infinity → ValueError); float có giá trị nguyên và
  |x| < 2**53 được đổi thành int (1.0 ≡ 1, -0.0 ≡ 0) giống JSON/JavaScript không
  phân biệt; float khác dùng `repr` shortest round-trip của Python.
- Chuỗi: mọi string value và key được chuẩn hóa Unicode NFC, nên NFC và NFD
  của cùng văn bản cho cùng digest. Hai key trùng nhau sau NFC → ValueError.
  Lone surrogate → ValueError.
- Key sort đệ quy theo code point Unicode của key đã NFC (thứ tự `str` Python,
  khác thứ tự UTF-16 của RFC 8785 chỉ với ký tự ngoài BMP).
- Output: không whitespace (separators `,` và `:`), không escape non-ASCII,
  encode UTF-8, không BOM, không newline cuối.
- Digest: SHA-256 của bytes canonical, trả lowercase hex 64 ký tự.
"""

import hashlib
import json
import math
import unicodedata
from typing import Any

from pydantic import BaseModel

_MAX_EXACT_FLOAT_INT = 2**53


def _normalize(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _normalize(value.model_dump(mode="json", by_alias=True))
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("canonical JSON không nhận NaN/Infinity")
        if value.is_integer() and abs(value) < _MAX_EXACT_FLOAT_INT:
            return int(value)
        return value
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"key phải là str, nhận {type(key).__name__}")
            normalized_key = unicodedata.normalize("NFC", key)
            if normalized_key in result:
                raise ValueError(f"key trùng sau chuẩn hóa NFC: {normalized_key!r}")
            result[normalized_key] = _normalize(item)
        return result
    if isinstance(value, (list, tuple)):
        return [_normalize(item) for item in value]
    raise TypeError(f"kiểu không hỗ trợ trong canonical JSON: {type(value).__name__}")


def canonical_json(value: Any) -> str:
    """Chuỗi canonical JSON deterministic theo các lựa chọn ở docstring module."""
    return json.dumps(
        _normalize(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def canonical_bytes(value: Any) -> bytes:
    try:
        return canonical_json(value).encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("chuỗi chứa lone surrogate, không encode UTF-8 được") from exc


def content_digest(value: Any) -> str:
    """SHA-256 lowercase hex của canonical bytes."""
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def proposal_content_digest(*, action: str, recipient_ref: str, canonical_payload: Any) -> str:
    """Digest approval binding gồm action, recipient và nội dung effect."""
    return content_digest(
        {
            "action": action,
            "recipient_ref": recipient_ref,
            "canonical_payload": canonical_payload,
        }
    )
