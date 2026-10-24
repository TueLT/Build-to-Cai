"""Tool máy tính gốc của provider (Spec 170 §8, Spec 172 §2; G6) trên fixture theo tài liệu của provider
(`tests/fixtures/computer/`, dữ liệu tổng hợp): toolset của Anthropic và tool `computer` của OpenAI đổi qua lại với
function `browser_*`/`computer_*`, kết quả gửi lại đúng luật của provider, kiểm an toàn của OpenAI luôn thành bước duyệt.
Vòng agent đầy đủ chạy trên port model thật với client giả. Không gọi mạng."""

import base64
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from computer.members import BROWSER_ARGS, DESKTOP_ARGS, HALT_TEXT
from harness.coordination.graphs import build_agent_graph, thread_config
from harness.runtime import native_protocol as native
from harness.runtime.computer_tool import ComputerGate
from harness.runtime.providers import native_tools as nt
from harness.runtime.providers.anthropic_messages import (
    AnthropicOptions,
    build_request,
    rejected_feature,
    to_response,
)
from harness.runtime.providers.openai_computer import OpenAIComputerClient, from_response, to_request
from harness.runtime.types import DecisionInput, ModelContext, ToolCallResult
from tests.sandbox_support import FakeOpenAI

pytestmark = pytest.mark.goal("G6")

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "computer"
CONTEXT = dict(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s")


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def functions(*tools):
    catalog = native.build_catalog(ModelContext(**CONTEXT), set(tools))
    return catalog.tools()


def message(data):
    """Message cuối của stream Anthropic: thuộc tính như SDK, block dạng dict (adapter nhận cả hai)."""
    return SimpleNamespace(**{**data, "usage": ns(data["usage"])})


def ns(value):
    if isinstance(value, dict):
        return SimpleNamespace(**{key: ns(item) for key, item in value.items()})
    if isinstance(value, list):
        return [ns(item) for item in value]
    return value


# --- Anthropic toolset ---


def test_toolset_members_cover_the_provider_toolsets():
    assert len(nt.TOOLSET_MEMBERS["computer"]) == 17  # 17 member của computer_toolset_20260801
    assert len(nt.TOOLSET_MEMBERS["browser"]) + len(nt.BROWSER_CONFIGS) - 1 == 28  # 31 member, 3 bị tắt, + file_upload
    assert nt.CAI_MEMBERS["browser"] <= set(BROWSER_ARGS) and nt.CAI_MEMBERS["computer"] <= set(DESKTOP_ARGS)


def test_member_functions_collapse_into_toolset_entries():
    tools = [{"type": "function", "name": "metrics_query", "parameters": {}}, *functions("browser", "computer")]
    out = nt.anthropic_tools(tools)
    kinds = [tool.get("type") for tool in out]
    assert kinds.count(nt.BROWSER_TOOLSET) == 1 and kinds.count(nt.COMPUTER_TOOLSET) == 1
    browser = next(tool for tool in out if tool["type"] == nt.BROWSER_TOOLSET)
    assert browser["configs"]["file_upload"] == {"enabled": True}
    assert browser["configs"]["hold_key"] == {"enabled": False}
    names = {tool.get("name") for tool in out if tool["type"] == "function"}
    assert {"browser_request_sign_in", "browser_handoff", "browser_handle_dialog", "computer_handoff",
            "computer_export_file", "computer_import_file", "metrics_query"} <= names
    assert not any(nt.toolset_member(name) for name in names)
    request = {"model": "claude-fixture", "input": [{"role": "user", "content": "x"}], "tools": tools}
    kwargs = build_request(request, options=AnthropicOptions(toolsets=True))
    toolset = next(tool for tool in kwargs["tools"] if tool.get("type") == nt.COMPUTER_TOOLSET)
    assert toolset == {"type": nt.COMPUTER_TOOLSET}  # không name, không eager_input_streaming
    plain = build_request(request, options=AnthropicOptions())
    assert not any(str(tool.get("type")).endswith("_toolset_20260801") for tool in plain["tools"])


def test_toolset_response_becomes_standard_function_calls():
    response = to_response(message(fixture("anthropic_toolset_message.json")["message"]))
    calls = [(item.name, json.loads(item.arguments)) for item in response.output if item.type == "function_call"]
    assert [name for name, _ in calls] == ["browser_navigate", "browser_read_page", "browser_file_upload",
                                           "computer_left_click", "computer_wait", "browser_request_sign_in"]
    assert calls[2][1] == {"target": {"type": "ref", "ref": "ref_4"}, "files": ["bao-gia.pdf"]}
    assert calls[4][1] == {"duration": nt.MAX_SECONDS}  # toolset cho tới 300 giây; executor giới hạn 30
    context = ModelContext(**CONTEXT)
    catalog = native.build_catalog(context, {"browser", "computer"})
    parsed = catalog.parse([native.FunctionCall(name=name, arguments=json.dumps(args), call_id=f"c{index}")
                            for index, (name, args) in enumerate(calls)], context)
    assert [call["computer_query"]["member"] for call in parsed["calls"]] == [
        "navigate", "read_page", "file_upload", "left_click", "wait", "request_sign_in"]
    replayed = [item for item in response.cai_replay if item.get("type") == "function_call"]
    assert replayed[0]["native"]["block"]["toolset_name"] == "browser"


def _turn(results):
    response = to_response(message(fixture("anthropic_toolset_message.json")["message"]))
    items = [{"role": "user", "content": [{"type": "input_text", "text": "Gửi báo giá"}]}, *response.cai_replay]
    for call_id, output in results:
        items.append({"type": "function_call_output", "call_id": call_id, "output": output})
    return items


def _result(**value):
    return json.dumps({"tool_id": "browser", "call_id": "x", **value}, ensure_ascii=False)


def test_toolset_results_echo_toolset_name_and_follow_its_rules():
    shot = {"type": "input_image", "detail": "auto", "image_url": "data:image/jpeg;base64,QUJD"}
    state = {"tabs": [{"tab_id": "t1", "title": "Liên hệ", "url": "https://shop.example/contact", "active": True}],
             "state_changes": [{"type": "tab_opened", "tab_id": "t1", "url": "https://shop.example/contact"},
                               {"type": "download_started", "name": "x"}]}
    items = _turn([
        ("toolu_fixture_1", [{"type": "input_text", "text": _result(status="ok", browser_state=state)}, shot]),
        ("toolu_fixture_2", _result(status="error", error={"code": "invalid_args", "message": "ref cũ"})),
        ("toolu_fixture_3", _result(status="error", error={"code": "tool_error", "message": HALT_TEXT["browser"]})),
        ("toolu_fixture_4", _result(status="error", error={"code": "tool_error", "message": HALT_TEXT["browser"]})),
        ("toolu_fixture_5", _result(status="ok")),
        ("toolu_fixture_6", _result(status="ok")),
    ])
    kwargs = build_request({"model": "claude-fixture", "input": items, "tools": functions("browser", "computer")},
                           options=AnthropicOptions(toolsets=True))
    uses = [block for message in kwargs["messages"] if message["role"] == "assistant" for block in message["content"]
            if block["type"] == "tool_use"]
    assert [block.get("toolset_name") for block in uses] == ["browser", "browser", "browser", "computer", "computer",
                                                             None]
    results = {block["tool_use_id"]: block for message in kwargs["messages"] for block in message["content"]
               if block["type"] == "tool_result"}
    first = results["toolu_fixture_1"]
    assert first["toolset_name"] == "browser" and [block["type"] for block in first["content"]] == [
        "text", "image", "browser_state"]
    assert first["content"][2]["state_changes"] == [{"type": "tab_opened", "tab_id": "t1"}]  # field API không nhận bị bỏ
    assert results["toolu_fixture_2"]["is_error"] is True
    assert results["toolu_fixture_3"]["content"] == HALT_TEXT["browser"]
    assert results["toolu_fixture_4"]["content"] == HALT_TEXT["computer"]  # mỗi toolset một chuỗi
    assert results["toolu_fixture_5"]["toolset_name"] == "computer"
    assert "toolset_name" not in results["toolu_fixture_6"]  # function riêng của cAI


def test_tab_result_is_exactly_one_browser_state_block():
    block = {"type": "tool_result", "tool_use_id": "t", "content": "{}"}
    state = {"tabs": [{"tab_id": "t1", "title": "A", "url": "https://a.example", "active": True}]}
    result = nt.toolset_result("browser", "list_tabs", block, _result(status="ok", browser_state=state))
    assert result["content"] == [{"type": "browser_state", "tabs": [
        {"tab_id": "t1", "title": "A", "url": "https://a.example", "active": True}]}]


def test_rejected_toolset_falls_back_to_functions_and_rewrites_history():
    exc = type("BadRequest", (Exception,), {"status_code": 400})(
        "'claude-fixture' does not support tool types: computer_toolset_20260801")
    tools = functions("browser", "computer")
    request = {"model": "claude-fixture", "input": _turn([("toolu_fixture_1", _result(status="ok"))]), "tools": tools}
    kwargs = build_request(request, options=AnthropicOptions(toolsets=True))
    assert rejected_feature(exc, kwargs, frozenset()) == "toolsets"
    plain = build_request(request, options=AnthropicOptions(toolsets=True), disabled=frozenset({"toolsets"}))
    uses = [block for message in plain["messages"] for block in message["content"] if block["type"] == "tool_use"]
    assert uses[0] == {"type": "tool_use", "id": "toolu_fixture_1", "name": "browser_navigate",
                       "input": {"url": "https://shop.example/contact"}}
    assert not any("toolset_name" in block for message in plain["messages"] for block in message["content"])


def test_function_history_is_sent_as_toolset_calls_after_a_model_switch():
    items = [{"role": "user", "content": "x"},
             {"type": "function_call", "call_id": "call_1", "name": "browser_file_upload",
              "arguments": json.dumps({"target": {"type": "ref", "ref": "ref_2"}, "files": ["a.pdf"]})},
             {"type": "function_call_output", "call_id": "call_1", "output": _result(status="ok")}]
    kwargs = build_request({"model": "m", "input": items, "tools": functions("browser")},
                           options=AnthropicOptions(toolsets=True))
    use = kwargs["messages"][1]["content"][0]
    assert use == {"type": "tool_use", "id": "call_1", "name": "file_upload", "toolset_name": "browser",
                   "input": {"target": {"type": "ref", "ref": "ref_2"}, "paths": ["a.pdf"]}}
    assert kwargs["messages"][2]["content"][0]["toolset_name"] == "browser"


# --- OpenAI tool `computer` ---


@pytest.mark.parametrize(("action", "member", "args"), [
    ({"type": "click", "button": "right", "x": 1, "y": 2}, "right_click", {"coordinate": [1, 2]}),
    ({"type": "click", "button": "left", "x": 1, "y": 2, "keys": ["SHIFT"]}, "left_click",
     {"coordinate": [1, 2], "text": "shift"}),
    ({"type": "click", "button": "back", "x": 1, "y": 2}, "key", {"text": "alt+Left"}),
    ({"type": "double_click", "x": 3, "y": 4}, "double_click", {"coordinate": [3, 4]}),
    ({"type": "drag", "path": [{"x": 1, "y": 1}, {"x": 5, "y": 5}, {"x": 9, "y": 9}]}, "left_click_drag",
     {"start_coordinate": [1, 1], "coordinate": [9, 9]}),
    ({"type": "move", "x": 7, "y": 8}, "mouse_move", {"coordinate": [7, 8]}),
    ({"type": "scroll", "x": 10, "y": 20, "scroll_x": 0, "scroll_y": -300}, "scroll",
     {"coordinate": [10, 20], "scroll_direction": "up", "scroll_amount": 3}),
    ({"type": "keypress", "keys": ["CTRL", "S"]}, "key", {"text": "ctrl+s"}),
    ({"type": "keypress", "keys": ["ENTER"]}, "key", {"text": "Return"}),
    ({"type": "type", "text": "xin chào"}, "type", {"text": "xin chào"}),
    ({"type": "wait"}, "wait", {"duration": 2}),
    ({"type": "screenshot"}, "screenshot", {}),
])
def test_openai_actions_map_to_desktop_members(action, member, args):
    assert nt.openai_action(action) == (member, args)
    from computer.members import validate_args
    validate_args("computer", member, args)


def test_openai_request_swaps_member_functions_for_the_computer_tool():
    tools = functions("computer")
    request = to_request({"model": "m", "input": [], "tools": tools,
                          "tool_choice": {"type": "allowed_tools", "mode": "auto",
                                          "tools": [{"type": "function", "name": "computer_left_click"},
                                                    {"type": "function", "name": "computer_zoom"},
                                                    {"type": "function", "name": "computer_type"}]}})
    assert [tool for tool in request["tools"] if tool["type"] == "computer"] == [{"type": "computer"}]
    names = {tool.get("name") for tool in request["tools"] if tool["type"] == "function"}
    assert "computer_left_click" not in names and {"computer_zoom", "computer_handoff"} <= names
    assert request["tool_choice"]["tools"] == [{"type": "computer"}, {"type": "function", "name": "computer_zoom"}]


def test_computer_call_round_trip_with_safety_checks():
    data = fixture("openai_computer_call.json")
    response = from_response(data["response"])
    calls = [item for item in response.output if getattr(item, "type", None) == "function_call"]
    assert [call.name for call in calls] == ["computer_left_click", "computer_type", "computer_key"]
    assert [call.call_id for call in calls] == ["call_fixture_1~0", "call_fixture_1~1", "call_fixture_1~2"]
    assert list(response.safety_checks) == ["call_fixture_1~0"]  # một lần duyệt cho cả computer_call
    assert response.cai_replay[0] == {"type": "item_reference", "id": "rs_fixture_1"}
    shot = "data:image/jpeg;base64,QUJD"
    items = [{"role": "user", "content": [{"type": "input_text", "text": "Lưu báo cáo"}]}, *response.cai_replay]
    for index, call in enumerate(calls):
        output = (json.dumps({"status": "ok"}) if index < 2 else
                  [{"type": "input_text", "text": json.dumps({"status": "ok"})},
                   {"type": "input_image", "detail": "auto", "image_url": shot}])
        items.append({"type": "function_call_output", "call_id": call.call_id, "output": output})
    sent = to_request({"model": "m", "input": items})["input"]
    kinds = [item.get("type") or item.get("role") for item in sent]
    assert kinds == ["user", "item_reference", "computer_call", "computer_call_output", "user"]
    original = sent[2]
    assert original["call_id"] == "call_fixture_1" and len(original["actions"]) == 3
    output = sent[3]
    assert output["output"] == {"type": "computer_screenshot", "image_url": shot}
    assert output["acknowledged_safety_checks"] == data["response"]["output"][1]["pending_safety_checks"]
    assert sent[4]["content"][0]["text"].startswith("Action 1:")
    plain = from_response(data["final"])
    assert plain is data["final"]  # không có computer_call: đi qua nguyên vẹn


def test_attach_checks_marks_only_the_flagged_call():
    outcome = {"outcome_kind": "tool_batch", "call_refs": ["a~0", "a~1"], "calls": [
        {"outcome_kind": "tool_request", "tool": "computer", "computer_query": {"member": "left_click", "args": {}}},
        {"outcome_kind": "tool_request", "tool": "computer", "computer_query": {"member": "type", "args": {}}}]}
    checks = {"a~0": [{"id": "sc", "code": "malicious_instructions", "message": "m"}]}
    marked = nt.attach_checks(outcome, checks)
    assert marked["calls"][0]["computer_query"]["provider_checks"] == checks["a~0"]
    assert "provider_checks" not in marked["calls"][1]["computer_query"]


# --- Vòng agent đầy đủ: port OpenAI thật + tool computer gốc + kiểm an toàn → duyệt → computer_call_output ---


class FakeComputer:
    """ComputerPort giả: lời gọi có kiểm an toàn của provider phải chờ duyệt; ảnh chụp là tham chiếu `cimg:`."""

    def __init__(self):
        self.runs = []

    def run(self, request, *, run_id, agent_id, scope_ref, call_id, approval=None):
        query = request.computer_query
        self.runs.append((query.member, bool(query.provider_checks), approval is not None))
        if query.provider_checks and approval is None:
            return ComputerGate(kind="action", description="Bấm trên máy tính", reason="provider_safety_check",
                                approval={"kind": "action", "action_id": "ca_" + "0" * 32, "tool": request.tool,
                                          "member": query.member, "reason": "provider_safety_check"})
        return ToolCallResult(tool_id=request.tool, call_id=call_id, status="ok", limitations=["OK"],
                              images=["cimg:shot"])

    def decline(self, approval, *, run_id, scope_ref, reason):
        self.runs.append(("decline", reason, None))

    def image(self, ref):
        return b"\xff\xd8shot" if ref == "cimg:shot" else None


def _registry():
    from agents.snapshot import TemplatePin
    from template.loader import template_digest
    from template.runtime import TemplateAgentRegistry
    from tests.template_fixtures import FIXTURE_TEMPLATES, load_template_dir

    template = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    pin = TemplatePin(org_id=template.org_id, version=1, digest=template_digest(template))
    return TemplateAgentRegistry(template, pin, Path(__file__).resolve().parents[3] / "configs" / "models.json",
                                 revisions={}, active_agent_ids={agent.member_id for agent in template.agents})


def test_full_loop_on_openai_native_computer_tool(monkeypatch):
    from harness.runtime.openai_model import OpenAIModelPort

    agent = "stock-analyst"
    registry = _registry()
    original = type(registry).get

    def get(self, agent_id):
        config = original(self, agent_id)
        if agent_id != agent:
            return config
        return config.model_copy(update={"tool_ids": (*(config.tool_ids or ()), "computer")})

    monkeypatch.setattr(type(registry), "get", get)
    data = fixture("openai_computer_call.json")
    fake = FakeOpenAI()
    replies = iter([data["response"], data["final"]])
    fake.responses.handler = lambda request: ns_response(next(replies))
    computer = FakeComputer()
    port = OpenAIModelPort(OpenAIComputerClient(fake), registry, max_output_tokens=1000, request_timeout_seconds=30,
                           protocol="native", attachment_content=computer.image)
    graph = build_agent_graph(model=port, checkpointer=InMemorySaver(), computer=computer, computer_tools={"computer"},
                              max_model_steps=6)
    config = thread_config("run-native", 60)
    graph.invoke({"run_id": "run-native", "agent_id": agent, "objective": "Lưu báo cáo tuần", "scope_ref": "s",
                  "is_root": False}, config)
    (interrupt,) = graph.get_state(config).interrupts
    proposal = interrupt.value["proposal"]
    assert proposal["payload"]["reason"] == "provider_safety_check"
    assert {"type": "computer"} in fake.responses.calls[0]["tools"]
    graph.invoke(Command(resume=DecisionInput(choice="approve", proposal_revision=proposal["revision"])
                         .model_dump(mode="json")), config)
    values = graph.get_state(config).values
    assert values["status"] == "succeeded" and values["result"]["summary"] == "Đã lưu báo cáo tuần."
    assert computer.runs == [("left_click", True, False), ("left_click", True, True), ("type", False, False),
                             ("key", False, False)]
    second = fake.responses.calls[1]["input"]
    outputs = [item for item in second if item.get("type") == "computer_call_output"]
    assert len(outputs) == 1 and outputs[0]["acknowledged_safety_checks"][0]["id"] == "cu_sc_1"
    assert outputs[0]["output"]["image_url"] == "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8shot").decode()
    assert not any(item.get("type") == "function_call" and str(item.get("name", "")).startswith("computer_")
                   for item in second)


def ns_response(data):
    output = []
    for item in data["output"]:
        output.append(ns(item) if item["type"] != "computer_call" else item)
    return SimpleNamespace(id=data["id"], model=data["model"], status=data["status"], output=output, usage=None,
                           output_parsed=None, output_text="")
