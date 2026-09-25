"""SSE fetch-based cho GET /api/v1/stream (Spec 004 §5, ADR 004 D02).

Một kết nối cho một viewer: `ready` (kèm cursor) → replay event còn retained → live, dùng chung
một cursor nên không hở ở ranh giới. Cursor lạ/quá hạn → `reset_required` rồi `ready` ở head mới
để FE bootstrap lại. Không WebSocket, không broker, không polling từ FE: vòng lặp poll DB nằm ở
server trong chính kết nối này.

Thông số vận hành đọc từ environment theo .env.example; thiếu/sai config trả 503.
"""

import asyncio
import json
import os
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, timedelta
from time import monotonic
from typing import Any

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from runtime_config import ConfigurationError, positive_number
from api.errors import unavailable
from api.schemas.events import EVENT_MODELS
from task_services.platform import Denied, PlatformServices
from task_services.stream import StreamService, StreamStart

SSE_MEDIA_TYPE = "text/event-stream"
# Comment frame: giữ kết nối sống mà không mang dữ liệu resource nào.
HEARTBEAT_FRAME = ": heartbeat\n\n"
RESET_FRAME_DATA = {"frame_type": "reset_required"}

HEARTBEAT_ENV = "CAI_STREAM_HEARTBEAT_SECONDS"
POLL_ENV = "CAI_STREAM_POLL_SECONDS"
MAX_DURATION_ENV = "CAI_STREAM_MAX_DURATION_SECONDS"
RETENTION_ENV = "CAI_STREAM_RETENTION_SECONDS"
BATCH_LIMIT_ENV = "CAI_STREAM_BATCH_LIMIT"


MissingStreamSetting = ConfigurationError


@dataclass(frozen=True)
class StreamSettings:
    heartbeat_seconds: float
    poll_seconds: float
    max_duration_seconds: float
    retention: timedelta
    batch_limit: int

    @classmethod
    def from_env(cls) -> "StreamSettings":
        return cls(
            heartbeat_seconds=positive_number(HEARTBEAT_ENV),
            poll_seconds=positive_number(POLL_ENV),
            max_duration_seconds=positive_number(MAX_DURATION_ENV),
            retention=timedelta(seconds=positive_number(RETENTION_ENV)),
            batch_limit=positive_number(BATCH_LIMIT_ENV, integer=True),
        )


def sse_frame(event: str, data: Mapping[str, Any], *, event_id: str | None = None) -> str:
    """Một frame SSE; `id` là cursor để client reconnect gửi lại qua Last-Event-ID."""
    lines = [f"event: {event}"]
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append("data: " + json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    return "\n".join(lines) + "\n\n"


# Lý do event bị bỏ ở tầng wire (log + audit `stream.event_dropped`, B7).
DROP_NO_WIRE_MODEL = "no_wire_model"
DROP_WIRE_INVALID = "wire_validation_failed"


def wire_event(row: Mapping[str, Any]) -> dict[str, Any] | None:
    """Envelope nội bộ → wire event (bỏ org_id, chỉ giữ field có trong contract).

    None khi event_type không có model wire hoặc dữ liệu không hợp contract: không đẩy ra
    những thứ FE không thể validate. Envelope dùng `sequence` khi aggregate không có version.
    """
    return build_wire_event(row)[0]


def build_wire_event(row: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """Như `wire_event` nhưng trả kèm lý do khi bỏ event, để stream log + audit thay vì im lặng."""
    model = EVENT_MODELS.get(row["event_type"])
    if model is None:
        return None, DROP_NO_WIRE_MODEL
    payload_model = model.model_fields["payload"].annotation
    stored = row["payload"] if isinstance(row["payload"], Mapping) else {}
    payload = {key: value for key, value in stored.items() if key in payload_model.model_fields}
    aggregate_version = row["aggregate_version"]
    if "version" in payload_model.model_fields and "version" not in payload:
        payload["version"] = aggregate_version
    envelope: dict[str, Any] = {
        "event_id": row["event_id"],
        "schema_version": row["schema_version"],
        "aggregate_type": row["aggregate_type"],
        "aggregate_id": row["aggregate_id"],
        "event_type": row["event_type"],
        "occurred_at": row["created_at"].astimezone(UTC),
        "correlation_id": row["correlation_id"],
        "causation_id": row["causation_id"],
        "payload": payload,
    }
    if aggregate_version is None:
        envelope["sequence"] = payload.get("sequence")
    else:
        envelope["aggregate_version"] = aggregate_version
    try:
        return model.model_validate(envelope).model_dump(mode="json"), None
    except ValidationError:
        return None, DROP_WIRE_INVALID


async def _frames(
    request: Request,
    service: StreamService,
    viewer_id: str,
    start: StreamStart,
    settings: StreamSettings,
) -> AsyncIterator[str]:
    if start.reset_required:
        yield sse_frame("reset_required", RESET_FRAME_DATA)
    yield sse_frame("ready", {"frame_type": "ready", "cursor": start.cursor})

    delivery_seq = start.delivery_seq
    deadline = monotonic() + settings.max_duration_seconds
    last_frame_at = monotonic()
    while monotonic() < deadline:
        if await request.is_disconnected():
            return
        try:
            # DB/policy là code đồng bộ: chạy ở threadpool để không chặn event loop.
            batch = await run_in_threadpool(
                service.next_batch, viewer_id, after_seq=delivery_seq, limit=settings.batch_limit
            )
        except Denied:
            # Danh tính/quyền không còn reconcile được: reset stream thay vì im lặng.
            yield sse_frame("reset_required", RESET_FRAME_DATA)
            return
        delivery_seq = batch.delivery_seq
        emitted = False
        for item in batch.events:
            event, reason = build_wire_event(item.row)
            if event is None:
                # Không đẩy event FE không validate được, nhưng không bỏ im lặng: log + audit.
                await run_in_threadpool(service.record_dropped, viewer_id, item.row, reason)
                continue
            yield sse_frame(event["event_type"], event, event_id=item.cursor)
            emitted = True
        if emitted:
            last_frame_at = monotonic()
            continue
        if monotonic() - last_frame_at >= settings.heartbeat_seconds:
            yield HEARTBEAT_FRAME
            last_frame_at = monotonic()
        await asyncio.sleep(settings.poll_seconds)


def open_stream(
    request: Request, services: PlatformServices, viewer_id: str, last_event_id: str | None
) -> StreamingResponse:
    """Dựng response SSE; lỗi identity/quyền/cấu hình phải xảy ra TRƯỚC khi body bắt đầu."""
    try:
        settings = StreamSettings.from_env()
    except MissingStreamSetting as exc:
        raise unavailable("Chưa cấu hình thông số stream (T08).") from exc
    service = StreamService(services, retention=settings.retention)
    start = service.start(viewer_id, last_event_id)  # Denied → 403 ở tầng API
    return StreamingResponse(
        _frames(request, service, viewer_id, start, settings),
        media_type=SSE_MEDIA_TYPE,
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
