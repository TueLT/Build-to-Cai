from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from api.schemas.commands import (
    CancelRequestCommand,
    CreateConversationCommand,
    DecisionCommand,
    PostMessageCommand,
    RunReplyCommand,
)
from api.schemas.configuration import (
    ApplyConfigurationCommand,
    CreateConfigurationRevisionCommand,
    CreateRoutineCommand,
    UpdateRoutineCommand,
)
from api.schemas.enums import (
    DecisionChoice,
    EffectStatus,
    OutcomeKind,
    ProposalStatus,
    RunStatus,
    TaskStatus,
    WaitReason,
)
from api.schemas.views import AcceptedRequest, EffectView, Message, RunView

VALID_COMMANDS = [
    (CreateConversationCommand, {"target_agent_id": "agt_1"}),
    (PostMessageCommand, {"text": "xin chào", "target_agent_id": "agt_1"}),
    (CancelRequestCommand, {"expected_version": 1}),
    (RunReplyCommand, {"wait_id": "w1", "wait_revision": 1, "text": "ok"}),
    (DecisionCommand, {"proposal_revision": 1, "expected_version": 2, "choice": "approve"}),
    (ApplyConfigurationCommand, {"expected_version": 3}),
    (
        CreateConfigurationRevisionCommand,
        {
            "expected_version": 3,
            "name": "Agent 1",
            "description": "",
            "role": "analyst",
            "instructions": "Valid instructions",
            "model_ref": "model-test-1",
            "skill_ids": [],
            "tool_ids": [],
            "delegate_agent_ids": [],
        },
    ),
    (
        CreateRoutineCommand,
        {
            "agent_id": "agt_1",
            "task_content": "đọc tin",
            "schedule": "09:00",
            "timezone": "Asia/Ho_Chi_Minh",
            "enabled": True,
        },
    ),
    (UpdateRoutineCommand, {"expected_version": 1, "enabled": False}),
]


@pytest.mark.parametrize(("model", "body"), VALID_COMMANDS)
def test_command_accepts_valid_body(model, body):
    model.model_validate(body)


@pytest.mark.parametrize(("model", "body"), VALID_COMMANDS)
@pytest.mark.parametrize("unknown", ["org_id", "client_message_id", "intent"])
def test_command_rejects_unknown_fields(model, body, unknown):
    with pytest.raises(ValidationError, match="extra"):
        model.model_validate({**body, unknown: "x"})


def test_post_message_has_no_client_message_id_or_intent():
    fields = set(PostMessageCommand.model_fields)
    assert fields == {"text", "target_agent_id", "attachment_refs", "mentions", "follow_up_assignment_id"}


@pytest.mark.parametrize(
    ("enum", "values"),
    [
        (
            RunStatus,
            [
                "queued",
                "running",
                "waiting_children",
                "waiting_human",
                "waiting_parent",
                "succeeded",
                "failed",
                "cancelled",
            ],
        ),
        (WaitReason, ["approval", "access", "input", "paused", "provider_backoff"]),
        (TaskStatus, ["open", "in_progress", "waiting", "completed", "failed", "cancelled"]),
        (EffectStatus, ["pending", "waiting_access", "succeeded", "failed", "executing", "unconfirmed"]),
        (DecisionChoice, ["approve", "reject", "revise"]),
        (ProposalStatus, ["pending", "approved", "rejected", "superseded"]),
        (OutcomeKind, ["tool_request", "delegate", "human_request", "final", "failure"]),
    ],
)
def test_enum_values_match_spec(enum, values):
    assert [member.value for member in enum] == values


def test_accepted_request_status_is_queued_or_posted():
    body = {
        "request_id": "r1",
        "message_id": "m1",
        "conversation_id": "c1",
        "status": "queued",
        "correlation_id": "corr",
    }
    assert AcceptedRequest.model_validate(body).run_id is None
    assert AcceptedRequest.model_validate(body).request_ids == []
    with pytest.raises(ValidationError):
        AcceptedRequest.model_validate({**body, "status": "running"})
    # Sửa đổi Spec 055 §4 (04/10/2026): một request mỗi agent được @; tin phòng không @ agent → chỉ lưu, không request.
    many = AcceptedRequest.model_validate({**body, "request_ids": ["r1", "r2"]})
    assert many.request_ids == ["r1", "r2"]
    posted = AcceptedRequest.model_validate({**body, "request_id": None, "status": "posted"})
    assert (posted.request_id, posted.request_ids, posted.status) == (None, [], "posted")


def test_post_message_target_agent_is_optional_for_rooms():
    command = PostMessageCommand.model_validate({"text": "@A02 xem giúp", "mentions": ["agent:a02", "agent:a03"]})
    assert command.target_agent_id is None and command.mentions == ["agent:a02", "agent:a03"]


def test_source_ref_view_has_optional_presentation_fields():
    from api.schemas.views import SourceRef as SourceRefView

    plain = {"source_id": "s1", "connection_ref": "c", "provider": "mcp", "locator": "mcp://x/1", "source_version": "v",
             "content_hash": "h", "citation_ref": "s1", "synthetic": False, "access_ref": "tool:x"}
    old = SourceRefView.model_validate(plain)  # tin cũ không có phần hiển thị
    assert (old.title, old.source_kind, old.derived_from, old.message_id) == (None, None, [], None)
    report = SourceRefView.model_validate({**plain, "source_id": "report:asg_1", "provider": "agent",
                                           "source_kind": "agent_report", "title": "Báo cáo của A02",
                                           "derived_from": ["s1"], "agent_id": "a02", "assignment_id": "asg_1",
                                           "message_id": "msg:run_1:final"})
    assert report.derived_from == ["s1"]
    with pytest.raises(ValidationError):
        SourceRefView.model_validate({**plain, "source_kind": "chart"})


def test_revise_requires_feedback():
    base = {"proposal_revision": 1, "expected_version": 1, "choice": "revise"}
    with pytest.raises(ValidationError, match="revise"):
        DecisionCommand.model_validate(base)
    with pytest.raises(ValidationError, match="revise"):
        DecisionCommand.model_validate({**base, "comment": "   "})
    assert DecisionCommand.model_validate({**base, "comment": "sửa số liệu"}).comment


def test_effect_status_rejects_unknown_value():
    body = {
        "effect_id": "h1",
        "proposal_id": "p1",
        "proposal_revision": 1,
        "status": "waiting_access",
        "version": 1,
    }
    EffectView.model_validate(body)
    with pytest.raises(ValidationError):
        EffectView.model_validate({**body, "status": "delivered"})


def test_run_wait_reason_only_with_waiting_human():
    base = {"run_id": "run1", "agent_ref": "a", "child_refs": [], "output_refs": [], "version": 1}
    RunView.model_validate({**base, "status": "waiting_human", "wait_reason": "approval"})
    RunView.model_validate({**base, "status": "running"})
    with pytest.raises(ValidationError):
        RunView.model_validate({**base, "status": "waiting_human"})
    with pytest.raises(ValidationError):
        RunView.model_validate({**base, "status": "running", "wait_reason": "input"})


def _message(created_at):
    return {
        "message_id": "m1",
        "conversation_id": "c1",
        "sequence": 1,
        "author_ref": "u1",
        "text": "hi",
        "source_refs": [],
        "created_at": created_at,
    }


def test_timestamps_must_be_utc_aware():
    assert Message.model_validate(_message("2026-09-19T01:02:03Z")).created_at.tzinfo is not None
    with pytest.raises(ValidationError):
        Message.model_validate(_message("2026-09-19T01:02:03"))
    with pytest.raises(ValidationError, match="UTC"):
        Message.model_validate(_message(datetime(2026, 9, 19, tzinfo=timezone(timedelta(hours=7)))))


def test_timestamp_serializes_as_utc():
    dumped = Message.model_validate(_message("2026-09-19T01:02:03+00:00")).model_dump(mode="json")
    assert dumped["created_at"] == "2026-09-19T01:02:03Z"


def test_message_requires_text_or_content_ref():
    body = _message("2026-09-19T01:02:03Z")
    del body["text"]
    with pytest.raises(ValidationError):
        Message.model_validate(body)
    Message.model_validate({**body, "content_ref": "blob1"})


def test_ids_are_opaque_non_empty_strings():
    with pytest.raises(ValidationError):
        CreateConversationCommand.model_validate({"target_agent_id": ""})
    with pytest.raises(ValidationError):
        CreateConversationCommand.model_validate({"target_agent_id": 42})


def test_routine_patch_needs_change_and_rejects_null():
    with pytest.raises(ValidationError, match="ít nhất"):
        UpdateRoutineCommand.model_validate({"expected_version": 1})
    with pytest.raises(ValidationError, match="null"):
        UpdateRoutineCommand.model_validate({"expected_version": 1, "enabled": None})
    with pytest.raises(ValidationError):
        UpdateRoutineCommand.model_validate({"enabled": True})


def test_configuration_revision_requires_model_ref():
    body = dict(VALID_COMMANDS[6][1])
    assert VALID_COMMANDS[6][0] is CreateConfigurationRevisionCommand
    del body["model_ref"]
    with pytest.raises(ValidationError):
        CreateConfigurationRevisionCommand.model_validate(body)
