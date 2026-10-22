"""SSE fetch-based cho GET /api/v1/stream (Spec 004 §5, ADR 004 D02).

Một kết nối cho một viewer: `ready` (kèm cursor) → replay event còn retained → live, dùng chung
một cursor nên không hở ở ranh giới. Cursor lạ/quá hạn → `reset_required` rồi `ready` ở head mới
để FE bootstrap lại. Không WebSocket, không broker, không polling từ FE: vòng lặp poll DB nằm ở
server trong chính kết nối này.

Thông số vận hành đọc từ environment theo .env.example; thiếu/sai config trả 503.

Spec 021: khi `CAI_ANSWER_STREAMING` bật, trong lúc chờ nhịp poll kế tiếp stream còn đẩy frame tạm
`message.delta` (chữ câu trả lời đang sinh, nhận qua Postgres LISTEN) cho viewer là member của conversation.
Frame này không có `id`, nên không vào cursor và không replay khi reconnect.

Spec 025: cùng kênh đó mang delta tóm tắt suy nghĩ của từng bước model (`run.reasoning_delta`, cùng luật quyền
conversation, không id/replay); kênh mở khi `CAI_ANSWER_STREAMING` bật hoặc `CAI_REASONING_SUMMARY` khác `off`.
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

from runtime_config import ConfigurationError, answer_streaming_enabled, positive_number, reasoning_summary_mode
from api.errors import unavailable
from api.schemas.events import EPHEMERAL_FRAME_MODELS, EVENT_MODELS
from persistence.answer_stream import (
    MESSAGE_DELTA_FRAME, PLAN_DRAFTING_FRAME, REASONING_DELTA_FRAME, TYPING_FRAME, AnswerDeltaHub, DeltaSubscription,
    answer_delta_hub,
)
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
    hub: AnswerDeltaHub | None = None,
    delta_kinds: frozenset[str] = frozenset(),
) -> AsyncIterator[str]:
    subscription = None
    if hub is not None and start.org_id:
        subscription = hub.subscribe(start.org_id, asyncio.get_running_loop())
    try:
        async for frame in _frame_loop(request, service, viewer_id, start, settings, subscription, delta_kinds):
            yield frame
    finally:
        if subscription is not None:
            subscription.close()


async def _frame_loop(
    request: Request,
    service: StreamService,
    viewer_id: str,
    start: StreamStart,
    settings: StreamSettings,
    subscription: DeltaSubscription | None,
    delta_kinds: frozenset[str] = frozenset({MESSAGE_DELTA_FRAME}),
) -> AsyncIterator[str]:
    if start.reset_required:
        yield sse_frame("reset_required", RESET_FRAME_DATA)
    yield sse_frame("ready", {"frame_type": "ready", "cursor": start.cursor})

    delivery_seq = start.delivery_seq
    deadline = monotonic() + settings.max_duration_seconds
    last_frame_at = identity_checked_at = monotonic()
    # Quyết định quyền của delta theo conversation, sống một nhịp poll (như kiểm quyền mỗi lô event).
    delta_access: dict[str, tuple[bool, float]] = {}

    async def visible_delta(delta: Mapping[str, Any]) -> str | None:
        """Frame của delta nếu viewer còn đọc được conversation; `Denied` lan ra để reset stream. Loại frame đang tắt
        (`CAI_ANSWER_STREAMING=false` hoặc `CAI_REASONING_SUMMARY=off`) bị bỏ dù kênh NOTIFY dùng chung."""
        if delta.get("frame", MESSAGE_DELTA_FRAME) not in delta_kinds:
            return None
        conversation_id = delta["conversation_id"]
        cached = delta_access.get(conversation_id)
        if cached is None or cached[1] <= monotonic():
            allowed = await run_in_threadpool(service.delta_visible, viewer_id, delta)
            cached = (allowed, monotonic() + settings.poll_seconds)
            delta_access[conversation_id] = cached
        return delta_frame(delta) if cached[0] else None  # không lộ gì của conversation khác

    while monotonic() < deadline:
        if await request.is_disconnected():
            return
        # Delta đã nhận trước lô event này đi trước, để tin nhắn hoàn chỉnh không vượt phần tạm của nó.
        while subscription is not None and not subscription.queue.empty():
            try:
                frame = await visible_delta(subscription.queue.get_nowait())
            except Denied:
                yield sse_frame("reset_required", RESET_FRAME_DATA)
                return
            if frame is not None:
                yield frame
                last_frame_at = monotonic()
        # Nhịp im lặng không cần resolve danh tính (không có event để lộ, `StreamService.next_batch`); vẫn kiểm lại
        # ít nhất mỗi heartbeat để người bị thu hồi quyền nhận `reset_required` cả khi org không có event.
        recheck = monotonic() - identity_checked_at >= settings.heartbeat_seconds
        try:
            # DB/policy là code đồng bộ: chạy ở threadpool để không chặn event loop.
            batch = await run_in_threadpool(
                service.next_batch, viewer_id, after_seq=delivery_seq, limit=settings.batch_limit,
                org_id=start.org_id, check_identity=recheck,
            )
        except Denied:
            # Danh tính/quyền không còn reconcile được: reset stream thay vì im lặng.
            yield sse_frame("reset_required", RESET_FRAME_DATA)
            return
        if batch.identity_checked:
            identity_checked_at = monotonic()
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
        if subscription is None:
            await asyncio.sleep(settings.poll_seconds)
            continue
        # Chờ tới nhịp poll kế tiếp; delta tới trong lúc chờ được đẩy ngay (Spec 021).
        wake_at = min(monotonic() + settings.poll_seconds, deadline)
        while (remaining := wake_at - monotonic()) > 0:
            try:
                delta = await asyncio.wait_for(subscription.queue.get(), remaining)
            except TimeoutError:
                break
            try:
                frame = await visible_delta(delta)
            except Denied:
                yield sse_frame("reset_required", RESET_FRAME_DATA)
                return
            if frame is not None:
                yield frame
                last_frame_at = monotonic()


def delta_frame(delta: Mapping[str, Any]) -> str | None:
    """Delta nội bộ → frame tạm (`message.delta` hoặc `run.reasoning_delta`) không có `id` (không vào
    cursor/`Last-Event-ID`); bỏ `org_id` và field ngoài contract."""
    name = delta.get("frame", MESSAGE_DELTA_FRAME)
    model = EPHEMERAL_FRAME_MODELS.get(name)
    if model is None:
        return None
    data = {key: delta[key] for key in model.model_fields if key in delta}
    try:
        wire = model.model_validate(data).model_dump(mode="json")
    except ValidationError:
        return None
    return sse_frame(name, wire)


def open_stream(
    request: Request, services: PlatformServices, viewer_id: str, last_event_id: str | None
) -> StreamingResponse:
    """Dựng response SSE; lỗi identity/quyền/cấu hình phải xảy ra TRƯỚC khi body bắt đầu."""
    try:
        settings = StreamSettings.from_env()
    except MissingStreamSetting as exc:
        raise unavailable("Chưa cấu hình thông số stream (T08).") from exc
    try:
        streaming = answer_streaming_enabled()
    except ConfigurationError as exc:
        raise unavailable("Cấu hình CAI_ANSWER_STREAMING không hợp lệ.") from exc
    try:
        reasoning = reasoning_summary_mode() != "off"
    except ConfigurationError as exc:
        raise unavailable("Cấu hình CAI_REASONING_SUMMARY không hợp lệ.") from exc
    service = StreamService(services, retention=settings.retention)
    start = service.start(viewer_id, last_event_id)  # Denied → 403 ở tầng API
    # Spec 021/025/060: một kết nối LISTEN mỗi process; chưa sẵn sàng thì stream vẫn chạy, chỉ thiếu frame tạm.
    # Luôn mở vì frame "đang nhập" (Spec 060) không phụ thuộc cờ streaming/reasoning.
    hub = answer_delta_hub(services.engine)
    hub.ensure_started()
    return StreamingResponse(
        _frames(request, service, viewer_id, start, settings, hub,
                # Spec 062 §3: "Đang lập kế hoạch…" đi theo cờ stream câu trả lời (cùng sink của lượt model).
                frozenset({TYPING_FRAME})
                | frozenset({MESSAGE_DELTA_FRAME, PLAN_DRAFTING_FRAME} if streaming else set())
                | frozenset({REASONING_DELTA_FRAME} if reasoning else set())),
        media_type=SSE_MEDIA_TYPE,
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
