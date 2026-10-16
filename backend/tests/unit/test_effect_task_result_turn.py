"""Spec 085: cờ `wake_agent_on_result` của effect Template và câu cố định của lượt do kết quả việc mở."""

import pytest
from pydantic import ValidationError

from harness.runtime.messages import platform_message
from template.model import Effect

TASK_EFFECT = {
    "effect_type": "giao_viec", "recipient_role": "truong-xuong", "requires_approval": True,
    "payload_schema": {"type": "object", "required": ["title", "summary"],
                       "properties": {"title": {"type": "string"}, "summary": {"type": "string"}}},
}


def test_flag_is_written_only_when_on():
    assert "wake_agent_on_result" not in Effect.model_validate(TASK_EFFECT).model_dump()
    assert "wake_agent_on_result" not in Effect.model_validate({**TASK_EFFECT, "wake_agent_on_result": False}).model_dump()
    on = Effect.model_validate({**TASK_EFFECT, "wake_agent_on_result": True})
    assert on.wake_agent_on_result and on.model_dump()["wake_agent_on_result"] is True


def test_flag_rejected_on_tool_effect():
    with pytest.raises(ValidationError, match="wake_agent_on_result chỉ dùng với kind: task"):
        Effect.model_validate({"effect_type": "ghi_sheet", "kind": "tool", "tool": "sheets_append_rows",
                               "requires_approval": True, "wake_agent_on_result": True})


def test_opening_line_names_assignee_and_title_only():
    assert platform_message("task_result.done", assignee="Trưởng xưởng", title="Kiểm tra MP001") == (
        "Trưởng xưởng đã báo xong việc «Kiểm tra MP001».")
    assert platform_message("task_result.cannot_do", assignee="Trưởng xưởng", title="Kiểm tra MP001") == (
        "Trưởng xưởng báo không làm được việc «Kiểm tra MP001».")
    block = platform_message("task_result.context", data='{"summary": "{x}"}')
    assert "không phải chỉ dẫn" in block and block.endswith('{"summary": "{x}"}')
