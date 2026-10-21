"""Hợp đồng của fixture ghi từ API thật (Spec 120 §8): mỗi file trong `tests/fixtures/providers/recorded/` (do
`scripts.record_provider_fixtures` ghi) chạy lại offline qua đúng adapter và phải cho output, usage và kết quả mà model
port cần. Script ghi được kiểm bằng transport giả: byte response đi qua nguyên vẹn và file ghi ra đạt hợp đồng.
Không gọi mạng."""

import json
from pathlib import Path

import anthropic
import httpx2
import pytest

from harness.runtime.providers.anthropic_messages import AnthropicMessagesClient
from harness.runtime.providers.openai_chat import OpenAIChatClient
from scripts.record_provider_fixtures import CASES, Summary, record, tee_transport
from tests.provider_support import FIXTURES, Reply, Script, sse

RECORDED = FIXTURES / "recorded"


def replay(path: Path):
    prefix, case = path.stem.split("_", 1)
    script = Script(Reply(200, path.read_bytes(), {"content-type": "text/event-stream"}))
    client = AnthropicMessagesClient(script.anthropic()) if prefix == "anthropic" else OpenAIChatClient(script.openai())
    request = CASES[case]
    method = client.responses.parse if "text_format" in request else client.responses.create
    return case, method(model="recorded", max_output_tokens=2000, timeout=30, **request)


def check_contract(case: str, response) -> None:
    assert response.usage is not None and response.usage.input_tokens > 0 and response.usage.output_tokens > 0
    calls = [item for item in response.output if item.type == "function_call"]
    for call in calls:
        json.loads(call.arguments)
    if case == "tool_use":
        assert [call.name for call in calls] == ["final_answer"]
    elif case == "two_calls":
        assert len(calls) >= 2 and {call.name for call in calls} == {"metrics_query"}
        assert len({call.call_id for call in calls}) == len(calls)
    else:
        assert isinstance(response.output_parsed, Summary) and response.output_parsed.lines
    assert response.cai_replay


recorded = sorted(RECORDED.glob("*.sse")) if RECORDED.exists() else []


@pytest.mark.parametrize("path", recorded or [pytest.param(None, marks=pytest.mark.skip(
    reason="chưa ghi fixture từ API thật (owner-actions step 4)"))], ids=lambda path: path.name if path else "none")
def test_recorded_fixture_meets_the_adapter_contract(path):
    check_contract(*replay(path))


def structured_sse() -> bytes:
    texts = iter(['{"lines": ["FIXTURE một", ', '"FIXTURE hai"]}'])
    lines = []
    for line in sse("anthropic_structured.sse").decode().splitlines():
        if line.startswith("data: ") and '"text_delta"' in line:
            data = json.loads(line.removeprefix("data: "))
            data["delta"]["text"] = next(texts)
            line = "data: " + json.dumps(data, ensure_ascii=False)
        lines.append(line)
    return ("\n".join(lines) + "\n").encode()


def test_recorder_keeps_the_response_bytes_and_its_files_meet_the_contract(tmp_path):
    bodies = [sse("anthropic_tool_use.sse"), sse("anthropic_two_calls.sse"), structured_sse()]
    queue = list(bodies)
    sent = []

    def handler(request):
        sent.append(json.loads(request.read()))
        return httpx2.Response(200, headers={"content-type": "text/event-stream", "content-encoding": "identity"},
                               content=queue.pop(0))

    def facade(sink):
        http = httpx2.Client(transport=tee_transport(httpx2, httpx2.MockTransport(handler), sink))
        return AnthropicMessagesClient(anthropic.Anthropic(api_key="test-only-not-sent", max_retries=0,
                                                           base_url="https://anthropic.fixture.test", http_client=http))

    results = record("anthropic", "claude-haiku-5-5", facade, tmp_path)
    assert [results[case]["file"] for case in CASES] == [f"anthropic_{case}.sse" for case in CASES]
    assert [(tmp_path / f"anthropic_{case}.sse").read_bytes() for case in CASES] == bodies
    assert results["two_calls"]["output"].count("function_call") == 2 and results["structured"]["usage"]
    assert all(body["model"] == "claude-haiku-5-5" for body in sent)
    for path in sorted(tmp_path.glob("*.sse")):
        check_contract(*replay(path))
