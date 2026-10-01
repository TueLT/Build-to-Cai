"""Id và vị trí tất định của span (Spec 038 §2), không phụ thuộc SDK tracing.

- `trace_id_for(run_id)`: id của run trong hệ tracing. Run cAI có dạng `run_<32 hex>` → chính UUID đó; dạng khác →
  UUIDv5 trong namespace của cAI. Run gốc: id này là trace id của cả cây (LangSmith: id của run gốc = trace id), nên
  `CAI_TRACE_URL_TEMPLATE` với `{trace_id}` mở thẳng trace. Run con: id span của chính run con trong trace của run gốc.
- `delegation_span_id(assignment_id)`: span giao việc, tất định để process khác (lượt resume, worker khác) đóng được.
- `dotted_segment(start, span_id)`: một đoạn của `dotted_order` (thời điểm bắt đầu UTC + id), định dạng của LangSmith
  (`%Y%m%dT%H%M%S%fZ` + UUID). Thứ tự cha → con nối bằng dấu chấm.
"""

import re
import uuid
from datetime import datetime, timezone

# Namespace cố định của cAI cho UUIDv5 (không đổi: đổi sẽ làm link trace cũ trỏ sai).
CAI_TRACE_NAMESPACE = uuid.UUID("5d1f3c2e-7b8a-4c6d-9e0f-038038038038")
_RUN_ID = re.compile(r"^run_([0-9a-f]{32})$")
DOTTED_TIME_FORMAT = "%Y%m%dT%H%M%S%fZ"


def trace_id_for(run_id: str) -> str:
    """UUID (chuỗi chuẩn) của run trong hệ tracing; tất định theo `run_id`."""
    return str(run_span_id(run_id))


def run_span_id(run_id: str) -> uuid.UUID:
    match = _RUN_ID.match(run_id)
    if match:
        return uuid.UUID(hex=match.group(1))
    return uuid.uuid5(CAI_TRACE_NAMESPACE, f"run:{run_id}")


def delegation_span_id(assignment_id: str) -> uuid.UUID:
    return uuid.uuid5(CAI_TRACE_NAMESPACE, f"assignment:{assignment_id}")


def utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


def dotted_segment(start: datetime, span_id: uuid.UUID) -> str:
    return utc(start).strftime(DOTTED_TIME_FORMAT) + str(span_id)
