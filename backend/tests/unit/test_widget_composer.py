from types import SimpleNamespace

import pytest

from api.errors import ApiError
from task_services.widgets import INSTRUCTIONS, WidgetComposer, WidgetOutput

FINAL = "msg:run_1:final"


class FakeServices:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def list_messages(self, caller, *, conversation_id, cursor=None, limit=None):
        self.calls.append((caller, conversation_id, cursor))
        return SimpleNamespace(items=self.rows, next_cursor=None)


class FakeClient:
    def __init__(self, output):
        self.requests = []
        self.responses = self
        self._output = output

    def parse(self, **call):
        self.requests.append(call)
        usage = SimpleNamespace(input_tokens=900, output_tokens=210,
                                input_tokens_details=SimpleNamespace(cached_tokens=0))
        return SimpleNamespace(output_parsed=self._output, usage=usage)


def _output():
    return WidgetOutput.model_validate({
        "title": "Trạm sạc nghẽn",
        "html": '<div class="k-stat"><div class="k-label">Xe chờ</div><div class="k-value bad">27</div></div>',
    })


def _row(**extra):
    return {"message_id": FINAL, "text": "ST03 có 27 xe chờ, 3/8 cổng lỗi.", "thread_id": None, "withheld": False, **extra}


def test_compose_reads_answer_through_caller_and_returns_card():
    services = FakeServices([_row()])
    client = FakeClient(_output())
    result = WidgetComposer(services, client).compose(
        "user-a", conversation_id="conv_1", message_id=FINAL, prompt="Trạm sạc nào nghẽn?")
    assert services.calls[0][:2] == ("user-a", "conv_1")
    assert result["title"] == "Trạm sạc nghẽn"
    assert 'k-value bad' in result["html"]
    assert result["usage"] == {"input_tokens": 900, "cached_input_tokens": 0, "output_tokens": 210}
    call = client.requests[0]
    assert call["instructions"] == INSTRUCTIONS
    assert call["text_format"] is WidgetOutput
    assert "27 xe chờ" in call["input"][0]["content"]


@pytest.mark.parametrize("row,status", [
    (_row(message_id="msg_abc"), 404),
    (_row(thread_id="asg_1"), 409),
    (_row(withheld=True), 409),
    (_row(text=None), 409),
])
def test_compose_rejects_messages_that_are_not_visible_final_answers(row, status):
    message_id = row["message_id"] if status != 404 else FINAL
    with pytest.raises(ApiError) as caught:
        WidgetComposer(FakeServices([row]), FakeClient(_output())).compose(
            "user-a", conversation_id="conv_1", message_id=message_id, prompt="x")
    assert caught.value.status_code == status


def test_compose_retries_without_reasoning_when_model_rejects_it():
    class NoReasoning(FakeClient):
        def parse(self, **call):
            if "reasoning" in call:
                raise ValueError("Unsupported parameter: reasoning.effort")
            return super().parse(**call)

    client = NoReasoning(_output())
    WidgetComposer(FakeServices([_row()]), client).compose("user-a", conversation_id="c", message_id=FINAL, prompt="x")
    assert "reasoning" not in client.requests[-1]


def test_widget_schema_is_accepted_by_openai_strict_mode():
    from openai.lib._pydantic import to_strict_json_schema

    schema = to_strict_json_schema(WidgetOutput)
    assert schema["additionalProperties"] is False
