"""Phần thuần của SSE: cursor, quyết định reset, lọc audience, projection wire, frame.

Không chạm DB; phần cần PostgreSQL nằm ở tests/integration/test_stream.py.
"""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from api.stream import (
    HEARTBEAT_FRAME,
    MissingStreamSetting,
    StreamSettings,
    sse_frame,
    wire_event,
)
from api.schemas.events import EVENT_MODELS
from task_services.stream import (
    EVENT_ACCESS,
    audience_subject,
    decode_cursor,
    encode_cursor,
    start_decision,
)

ORG = "org-1"
VIEWER = "user-1"
OTHER = "user-2"

SETTING_ENVS = {
    "CAI_STREAM_HEARTBEAT_SECONDS": "5",
    "CAI_STREAM_POLL_SECONDS": "0.5",
    "CAI_STREAM_MAX_DURATION_SECONDS": "60",
    "CAI_STREAM_RETENTION_SECONDS": "900",
    "CAI_STREAM_BATCH_LIMIT": "100",
}


def cursor(seq, *, org=ORG, viewer=VIEWER):
    return encode_cursor(org_id=org, viewer_id=viewer, delivery_seq=seq)


# --- Cursor ---


def test_cursor_round_trip():
    assert decode_cursor(cursor(42), org_id=ORG, viewer_id=VIEWER) == 42


def test_cursor_is_bound_to_viewer_and_org():
    """Cursor của người khác không đọc được: cursor không phải grant (Spec 004 §5)."""
    assert decode_cursor(cursor(42, viewer=OTHER), org_id=ORG, viewer_id=VIEWER) is None
    assert decode_cursor(cursor(42, org="org-khac"), org_id=ORG, viewer_id=VIEWER) is None


@pytest.mark.parametrize("bad", ["", "khong-phai-base64!!", "YWJj", "@@@@"])
def test_broken_cursor_is_rejected(bad):
    assert decode_cursor(bad, org_id=ORG, viewer_id=VIEWER) is None


def test_cursor_does_not_leak_identity_in_clear_text():
    assert VIEWER not in cursor(7)


# --- Quyết định bootstrap/reset ---


def test_no_cursor_starts_at_head_without_reset():
    decision = start_decision(None, org_id=ORG, viewer_id=VIEWER, head_seq=9, expired_below_seq=0)
    assert (decision.delivery_seq, decision.reset_required) == (9, False)


def test_valid_cursor_resumes_at_cursor():
    decision = start_decision(cursor(5), org_id=ORG, viewer_id=VIEWER, head_seq=9, expired_below_seq=3)
    assert (decision.delivery_seq, decision.reset_required) == (5, False)


@pytest.mark.parametrize(
    ("raw", "head", "expired"),
    [
        ("khong-hop-le", 9, 0),  # cursor hỏng
        (cursor(5, viewer=OTHER), 9, 0),  # cursor của viewer khác
        (cursor(50), 9, 0),  # cursor vượt head (môi trường/DB khác)
        (cursor(2), 9, 5),  # cursor đã ra khỏi retention
    ],
)
def test_unknown_or_expired_cursor_requires_reset(raw, head, expired):
    decision = start_decision(raw, org_id=ORG, viewer_id=VIEWER, head_seq=head, expired_below_seq=expired)
    assert decision.reset_required and decision.delivery_seq == head


# --- Audience ---


def test_conversation_audience_returns_conversation_ref():
    assert audience_subject({"conversation_id": "conv1"}, viewer_id=VIEWER) == ("conversation", "conv1")


def test_user_audience_only_matches_listed_viewer():
    audience = {"user_ids": [OTHER]}
    assert audience_subject(audience, viewer_id=OTHER) == ("user", OTHER)
    assert audience_subject(audience, viewer_id=VIEWER) is None


@pytest.mark.parametrize(
    "audience",
    [None, {}, {"user_ids": []}, {"role": "hr"}, {"conversation_id": ""}, {"user_ids": "user-1"}],
)
def test_unknown_audience_shape_is_denied(audience):
    assert audience_subject(audience, viewer_id=VIEWER) is None


def test_mixed_audience_is_denied():
    """Không đoán quyền khi audience có cả hai dạng: fail closed."""
    assert audience_subject({"conversation_id": "c1", "user_ids": [VIEWER]}, viewer_id=VIEWER) is None


def test_every_wire_event_type_has_access_rule():
    assert set(EVENT_ACCESS) == set(EVENT_MODELS)


# --- Projection sang wire ---


def row(**overrides):
    base = {
        "event_id": "evt1",
        "org_id": ORG,
        "aggregate_type": "request",
        "aggregate_id": "req1",
        "aggregate_version": 3,
        "event_type": "request.status_changed",
        "schema_version": "1",
        "payload": {"request_id": "req1", "conversation_id": "conv1", "status": "active"},
        "audience": {"conversation_id": "conv1"},
        "correlation_id": "corr1",
        "causation_id": None,
        "delivery_seq": 1,
        "dispatched_at": datetime(2026, 9, 20, tzinfo=UTC),
        "created_at": datetime(2026, 9, 20, tzinfo=UTC),
    }
    return {**base, **overrides}


def test_wire_event_drops_org_id_and_fields_ngoai_contract():
    event = wire_event(row())
    assert "org_id" not in event and "status" not in event["payload"]
    assert event["payload"] == {
        "request_id": "req1",
        "version": 3,
        "conversation_id": "conv1",
        "run_id": None,
    }
    assert event["aggregate_version"] == 3 and event["sequence"] is None


def test_wire_event_uses_sequence_when_aggregate_has_no_version():
    event = wire_event(
        row(
            aggregate_type="message",
            aggregate_id="msg1",
            aggregate_version=None,
            event_type="message.created",
            payload={"conversation_id": "conv1", "message_id": "msg1", "sequence": 4},
        )
    )
    assert event["sequence"] == 4 and event["aggregate_version"] is None


def test_wire_event_normalises_occurred_at_to_utc():
    """Contract yêu cầu offset +00:00; session DB có thể trả timestamp ở timezone khác."""
    local = datetime(2026, 9, 20, 19, 0, tzinfo=timezone(timedelta(hours=7)))
    event = wire_event(row(created_at=local))
    assert event["occurred_at"] == "2026-09-20T12:00:00Z"


@pytest.mark.parametrize(
    "bad",
    [
        {"event_type": "khong.biet"},  # không có model wire
        {"payload": {}},  # thiếu field bắt buộc
        {"aggregate_version": None},  # không có version lẫn sequence
    ],
)
def test_wire_event_skips_rows_khong_hop_contract(bad):
    assert wire_event(row(**bad)) is None


# --- Frame ---


def test_sse_frame_shape():
    frame = sse_frame("ready", {"frame_type": "ready", "cursor": "abc"}, event_id="abc")
    assert frame.endswith("\n\n")
    assert frame == 'event: ready\nid: abc\ndata: {"frame_type":"ready","cursor":"abc"}\n\n'


def test_heartbeat_is_a_comment_without_data():
    assert HEARTBEAT_FRAME.startswith(":") and "data" not in HEARTBEAT_FRAME


# --- Thông số T08 ---


def test_settings_require_every_env(monkeypatch):
    for name, value in SETTING_ENVS.items():
        monkeypatch.setenv(name, value)
    settings = StreamSettings.from_env()
    assert settings.heartbeat_seconds == 5 and settings.batch_limit == 100
    assert settings.retention.total_seconds() == 900


def test_khong_dat_env_thi_dung_mac_dinh_trong_code(monkeypatch):
    """Spec 177 §2: thông số stream là tinh chỉnh, mặc định ở `env_registry.py`."""
    for name in SETTING_ENVS:
        monkeypatch.delenv(name, raising=False)
    settings = StreamSettings.from_env()
    assert (settings.heartbeat_seconds, settings.poll_seconds, settings.max_duration_seconds) == (15, 1, 900)
    assert settings.retention.total_seconds() == 86400 and settings.batch_limit == 200


def test_gia_tri_sai_van_tu_choi(monkeypatch):
    for name, value in SETTING_ENVS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("CAI_STREAM_BATCH_LIMIT", "0")
    with pytest.raises(MissingStreamSetting, match="CAI_STREAM_BATCH_LIMIT"):
        StreamSettings.from_env()
