import json

import pytest
from pydantic import TypeAdapter, ValidationError

from api.schemas.events import CONTROL_FRAME_MODELS, EVENT_MODELS, WireEvent

SPEC_EVENT_TYPES = {
    "request.status_changed",
    "run.status_changed",
    "assignment.completed",
    "approval.requested",
    "approval.decided",
    "effect.status_changed",
    "message.created",
    "task.created",
    "task.status_changed",
    "notification.created",
    "routine.changed",
    # Spec 025: dòng hoạt động của run.
    "run.step_started",
    "run.step_finished",
    "tool.call_started",
    "tool.call_finished",
    "sandbox.exec",
    "assignment.dispatched",
    # Spec 054 §3: kế hoạch của run được ghi/tự áp dụng/đổi trạng thái.
    "run.plan_updated",
}


def _event(**overrides):
    event = {
        "event_id": "evt1",
        "schema_version": "v-unpinned",
        "aggregate_type": "run",
        "aggregate_id": "run1",
        "aggregate_version": 2,
        "event_type": "run.status_changed",
        "occurred_at": "2026-09-19T00:00:00Z",
        "correlation_id": "corr1",
        "payload": {"run_id": "run1", "version": 2, "status": "running"},
    }
    event.update(overrides)
    return event


def _schema_has_key(schema, key):
    if isinstance(schema, dict):
        return key in schema.get("properties", {}) or any(
            _schema_has_key(value, key) for value in schema.values()
        )
    if isinstance(schema, list):
        return any(_schema_has_key(item, key) for item in schema)
    return False


def test_event_registry_matches_spec():
    assert set(EVENT_MODELS) == SPEC_EVENT_TYPES
    assert set(CONTROL_FRAME_MODELS) == {"ready", "reset_required"}


@pytest.mark.parametrize("event_type", sorted(SPEC_EVENT_TYPES))
def test_wire_schema_has_no_org_id(event_type):
    schema = EVENT_MODELS[event_type].model_json_schema()
    assert not _schema_has_key(schema, "org_id")
    assert "org_id" not in json.dumps(schema)
    assert schema["additionalProperties"] is False


def test_wire_event_rejects_org_id_in_envelope_and_payload():
    adapter = TypeAdapter(WireEvent)
    adapter.validate_python(_event())
    with pytest.raises(ValidationError):
        adapter.validate_python(_event(org_id="org1"))
    with pytest.raises(ValidationError):
        adapter.validate_python(
            _event(payload={"run_id": "run1", "version": 2, "status": "running", "org_id": "o"})
        )


def test_wire_event_serialization_has_no_org_id():
    dumped = TypeAdapter(WireEvent).validate_python(_event()).model_dump(mode="json")
    assert "org_id" not in json.dumps(dumped)


def test_envelope_needs_exactly_one_of_version_or_sequence():
    adapter = TypeAdapter(WireEvent)
    with pytest.raises(ValidationError):
        adapter.validate_python(_event(sequence=5))
    with pytest.raises(ValidationError):
        adapter.validate_python(_event(aggregate_version=None))
    adapter.validate_python(
        _event(
            aggregate_type="message",
            aggregate_version=None,
            sequence=5,
            event_type="message.created",
            payload={"conversation_id": "c1", "message_id": "m1", "sequence": 5},
        )
    )


def test_discriminator_rejects_unknown_event_type():
    with pytest.raises(ValidationError):
        TypeAdapter(WireEvent).validate_python(_event(event_type="run.unknown"))
