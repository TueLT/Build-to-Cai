"""Spec 046 §7: bố cục request để prompt cache dùng lại được giữa các run (không gọi provider thật).

- Instructions chỉ theo agent + Template: memory, danh sách agent được phép/thiếu quyền của requester nằm trong input.
- Phần ổn định tách message context / từng tin history / message của yêu cầu; message context và tin history cuối mang
  breakpoint tường minh, để lượt đầu của run sau trong cùng hội thoại có cùng prefix tới hết history cũ.
"""
import json

import httpx
from openai import BadRequestError

from harness.runtime.openai_model import OpenAIModelPort
from harness.runtime.transcript import BREAKPOINT, begin_turn, input_items, strip_breakpoints
from harness.runtime.types import DelegateOption, HistoryMessage
from tests.unit.test_model_port import ANALYST, CONTEXT, ORCH, READER, FakeClient, FakeResponses, decision, registry  # noqa: F401


def _text(item) -> dict:
    return json.loads(item["content"][0]["text"])


def _run(history, objective, memory="", **fields):
    return CONTEXT.model_copy(update={"history": history, "objective": objective, "memory_block": memory, **fields})


def test_instructions_do_not_depend_on_requester(registry):
    """Hai requester khác memory và khác quyền dùng agent con: instructions giống hệt (prefix cache dùng chung). Requester
    không dùng được agent con nào thì danh mục function cũng khác (không có `delegate`) — ngoài phạm vi này."""
    port = OpenAIModelPort(None, registry, max_output_tokens=10, request_timeout_seconds=1, protocol="native")
    instructions = registry.get(ORCH).instructions
    analyst = DelegateOption(agent_id=ANALYST, display_name="Analyst", description="d")
    reader = DelegateOption(agent_id=READER, display_name="Reader", description="d")
    alice = _run([], "o", memory="Memory: FIXTURE_ALICE_INDEX\n", delegates=[analyst, reader])
    bob = _run([], "o", memory="Memory: FIXTURE_BOB_INDEX\n", delegates=[reader], unavailable_delegates=["Analyst"])
    assert port._instructions(instructions, alice) == port._instructions(instructions, bob)
    assert "FIXTURE_ALICE_INDEX" not in port._instructions(instructions, alice)


def test_stable_part_is_split_into_context_history_and_request_messages():
    history = [HistoryMessage(author_ref="user-a", text="FIXTURE câu 1"),
               HistoryMessage(author_ref=ORCH, text="FIXTURE trả lời 1")]
    transcript = begin_turn(_run(history, "FIXTURE câu 2", memory="Memory: FIXTURE_INDEX\n",
                                 unavailable_delegates=["Analyst"]), protocol="native", model="m", step="s")
    entries = transcript["entries"]
    assert [entry["r"] for entry in entries[:4]] == ["stable", "history", "history", "request"]
    assert [bool(entry.get("bp")) for entry in entries[:4]] == [True, False, True, False]
    context, first, second, request = (_text(entry["i"]) for entry in entries[:4])
    assert context == {"agent_id": ORCH}
    assert first["history"][0]["text"] == "FIXTURE câu 1" and second["history"][0]["text"] == "FIXTURE trả lời 1"
    assert request == {"objective": "FIXTURE câu 2", "unavailable_delegates": ["Analyst"],
                       "memory": "Memory: FIXTURE_INDEX\n"}
    # Breakpoint chỉ gắn lúc gửi, ở phần text cuối của entry có `bp`.
    sent = input_items(transcript)
    assert sent[0]["content"][-1]["prompt_cache_breakpoint"] == BREAKPOINT
    assert "prompt_cache_breakpoint" not in sent[1]["content"][-1]
    assert sent[2]["content"][-1]["prompt_cache_breakpoint"] == BREAKPOINT
    assert "prompt_cache_breakpoint" not in json.dumps(entries)
    assert not any("prompt_cache_breakpoint" in json.dumps(item) for item in input_items(transcript, breakpoints=False))
    assert strip_breakpoints(sent) == input_items(transcript, breakpoints=False)


def test_next_turn_of_the_conversation_reuses_the_previous_history_prefix():
    """Run sau (thêm câu hỏi + trả lời trước vào history, câu hỏi mới, memory đổi): input lượt đầu trùng nguyên văn input
    của run trước tới hết tin history cuối — đúng chỗ run trước đặt breakpoint, và chỗ đó là ranh giới message."""
    history = [HistoryMessage(author_ref="user-a", text="FIXTURE câu 1"),
               HistoryMessage(author_ref=ORCH, text="FIXTURE trả lời 1")]
    before = input_items(begin_turn(_run(history, "FIXTURE câu 2", memory="Memory: A\n"),
                                    protocol="native", model="m", step="s"))
    grown = [*history, HistoryMessage(author_ref="user-a", text="FIXTURE câu 2"),
             HistoryMessage(author_ref=ORCH, text="FIXTURE trả lời 2")]
    after = input_items(begin_turn(_run(grown, "FIXTURE câu 3", memory="Memory: B\n"),
                                   protocol="native", model="m", step="s"))
    marked = [index for index, item in enumerate(before) if "prompt_cache_breakpoint" in item["content"][-1]]
    assert marked == [0, 2]
    plain = strip_breakpoints(before)[:3]
    assert strip_breakpoints(after)[:3] == plain
    assert "FIXTURE câu 3" not in json.dumps(after[:5]) and "Memory: B" not in json.dumps(after[:5])


def test_breakpoint_rejected_by_model_is_dropped_and_remembered(registry):
    class Responses(FakeResponses):
        def parse(self, **kwargs):
            if any("prompt_cache_breakpoint" in part for item in kwargs["input"] for part in item.get("content") or []
                   if isinstance(part, dict)):
                self.calls.append(kwargs)
                raise BadRequestError("Unknown parameter: 'input[0].content[0].prompt_cache_breakpoint'.",
                                      response=httpx.Response(400, request=httpx.Request(
                                          "POST", "https://example.invalid")), body=None)
            return super().parse(**kwargs)

    responses = Responses(decision(summary="ok"))
    port = OpenAIModelPort(FakeClient(responses), registry, max_output_tokens=10, request_timeout_seconds=1)
    assert port.decide(CONTEXT).summary == "ok"
    assert len(responses.calls) == 2  # bị từ chối một lần → gửi lại không có breakpoint
    port.decide(CONTEXT)
    assert len(responses.calls) == 3  # model đã nhớ: không gửi breakpoint nữa
    assert "prompt_cache_breakpoint" not in json.dumps(responses.calls[-1]["input"])
