"""B7: mọi event backend có thể ghi vào outbox đều có wire model và luật quyền stream khớp audience.

Quét mã nguồn backend (không gồm tests) tìm lời gọi `append_event(..., event_type="...", audience={...})`.
Event thiếu model/luật quyền sẽ bị stream bỏ (kèm log + audit); test này chặn việc đó từ lúc viết code.
"""

import ast
from pathlib import Path

import pytest

from api.schemas.events import EVENT_MODELS
from api.stream import DROP_NO_WIRE_MODEL, DROP_WIRE_INVALID, build_wire_event
from task_services.stream import EVENT_ACCESS

BACKEND = Path(__file__).resolve().parents[2]
SKIP_DIRS = {".venv", "tests", "migrations", "__pycache__"}
AUDIENCE_KIND = {"conversation_id": "conversation", "user_ids": "user"}


def _emitted() -> list[tuple[str, str, str | None]]:
    """(file:dòng, event_type, audience kind) của mọi lời gọi `append_event` có event_type literal."""
    found = []
    for path in BACKEND.rglob("*.py"):
        if SKIP_DIRS & set(path.relative_to(BACKEND).parts):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        # `audience = {...}` rồi truyền `audience=audience`: lấy dict literal gán cho tên đó trong file.
        named = {target.id: node.value for node in ast.walk(tree) if isinstance(node, ast.Assign)
                 for target in node.targets if isinstance(target, ast.Name) and isinstance(node.value, ast.Dict)}
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == "append_event"):
                continue
            keywords = {keyword.arg: keyword.value for keyword in node.keywords}
            event_type = keywords.get("event_type")
            if not isinstance(event_type, ast.Constant):
                continue
            audience = keywords.get("audience")
            if isinstance(audience, ast.Name):
                audience = named.get(audience.id)
            kind = None
            if isinstance(audience, ast.Dict) and len(audience.keys) == 1 and isinstance(audience.keys[0], ast.Constant):
                kind = AUDIENCE_KIND.get(audience.keys[0].value, audience.keys[0].value)
            payload = keywords.get("payload")
            if isinstance(payload, ast.Dict) and all(isinstance(key, ast.Constant) for key in payload.keys):
                PAYLOAD_KEYS.append((f"{path.relative_to(BACKEND).as_posix()}:{node.lineno}", event_type.value,
                                     {key.value for key in payload.keys}))
            found.append((f"{path.relative_to(BACKEND).as_posix()}:{node.lineno}", event_type.value, kind))
    return found


# (file:dòng, event_type, khóa) của lời gọi có payload là dict literal.
PAYLOAD_KEYS: list[tuple[str, str, set[str]]] = []
EMITTED = _emitted()


def test_scan_finds_emitters():
    types = {event_type for _, event_type, _ in EMITTED}
    assert {"request.status_changed", "notification.created", "routine.changed"} <= types


@pytest.mark.parametrize(("where", "event_type", "audience_kind"), EMITTED)
def test_every_emitted_event_has_wire_model_and_matching_access_rule(where, event_type, audience_kind):
    assert event_type in EVENT_MODELS, f"{where}: {event_type} chưa có wire model"
    assert event_type in EVENT_ACCESS, f"{where}: {event_type} chưa có luật quyền stream"
    # Audience phải là dạng stream hiểu và khớp luật quyền, nếu không event bị lọc bỏ với mọi viewer.
    assert audience_kind == EVENT_ACCESS[event_type].audience_kind, f"{where}: audience {audience_kind}"


@pytest.mark.parametrize(("where", "event_type", "keys"), PAYLOAD_KEYS)
def test_every_literal_payload_has_the_wire_fields(where, event_type, keys):
    """Payload thiếu field bắt buộc của wire model thì stream bỏ event với mọi viewer (`wire_validation_failed`).
    `version` không cần: stream lấy từ aggregate_version."""
    fields = EVENT_MODELS[event_type].model_fields["payload"].annotation.model_fields
    required = {name for name, info in fields.items() if info.is_required()} - {"version"}
    assert required <= keys, f"{where}: {event_type} thiếu {sorted(required - keys)}"


def test_build_wire_event_reports_drop_reason():
    from datetime import UTC, datetime

    row = {"event_id": "evt1", "schema_version": "1", "aggregate_type": "x", "aggregate_id": "x1",
           "aggregate_version": 1, "event_type": "legacy.unknown", "created_at": datetime(2026, 9, 25, tzinfo=UTC),
           "correlation_id": "corr", "causation_id": None, "payload": {}}
    assert build_wire_event(row) == (None, DROP_NO_WIRE_MODEL)
    assert build_wire_event({**row, "event_type": "routine.changed"}) == (None, DROP_WIRE_INVALID)
    event, reason = build_wire_event({**row, "event_type": "routine.changed",
                                      "payload": {"routine_id": "routine_1", "version": 1}})
    assert reason is None and event["payload"] == {"routine_id": "routine_1", "version": 1}
