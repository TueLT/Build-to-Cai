"""Phần harness của máy tính agent không cần trình duyệt (Spec 170 §4–§7, Spec 172 §7).

Đối số member, function native, quyền của binding, transcript ảnh (lược theo đợt), placeholder kịch bản, nguồn cite
được và dòng tiến độ (không lộ chữ model gõ).
"""

import json

import pytest
from pydantic import ValidationError

from computer.members import (
    BROWSER_ARGS,
    BROWSER_DESCRIPTIONS,
    DESKTOP_ARGS,
    DESKTOP_DESCRIPTIONS,
    HUMAN_MEMBERS,
    canonical_args,
    validate_args,
)
from domain.sources import computer_source_id, parse_computer_source_id, source_resource_id
from governance.auth.actions import Action
from harness.runtime import native_protocol as native
from harness.runtime import transcript as tr
from harness.runtime.activity import tool_args_preview
from harness.runtime.computer_tool import _ERROR_CODES
from harness.runtime.progress import tool_activity_label
from harness.runtime.scripted_model import ModelScript, ScriptedModelPort
from harness.runtime.source_handles import source_label
from harness.runtime.types import (
    Evidence,
    FinalOutcome,
    ModelContext,
    SourceRef,
    ToolCallError,
    ToolCallResult,
    ToolRequestOutcome,
)
from template.model import AgentMember
from template.policy import agent_tool_resources

CONTEXT = dict(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s")


# --- Đối số member ---


def test_every_member_has_a_description_and_validates_minimal_args():
    assert set(BROWSER_ARGS) == set(BROWSER_DESCRIPTIONS) and set(DESKTOP_ARGS) == set(DESKTOP_DESCRIPTIONS)
    assert HUMAN_MEMBERS <= set(BROWSER_ARGS) and "handoff" in DESKTOP_ARGS
    assert validate_args("browser", "navigate", {"url": "https://example.com"}) == {"url": "https://example.com"}
    click = validate_args("browser", "left_click", {"target": {"type": "ref", "ref": "ref_12"}})
    assert click == {"target": {"type": "ref", "ref": "ref_12"}}
    drag = validate_args("browser", "left_click_drag", {"from": {"type": "coordinate", "x": 1, "y": 2},
                                                        "target": {"type": "coordinate", "x": 3, "y": 4}})
    assert drag["from"] == {"type": "coordinate", "x": 1, "y": 2}  # alias giữ tên của provider


@pytest.mark.parametrize(("tool", "member", "args"), [
    ("browser", "left_click", {"target": {"type": "ref", "ref": "#submit"}}),  # ref không theo mẫu
    ("browser", "navigate", {"url": "https://example.com", "extra": 1}),  # field lạ
    ("browser", "export_file", {"path": "/tmp/x"}),  # member của desktop
    ("computer", "read_page", {}),  # member của browser
    ("browser", "no_such_member", {}),
])
def test_bad_member_args_are_rejected(tool, member, args):
    with pytest.raises((ValidationError, ValueError)):
        validate_args(tool, member, args)


def test_canonical_args_drop_unset_fields():
    model = BROWSER_ARGS["scroll"].model_validate({"scroll_direction": "down"})
    assert "target" not in canonical_args(model)


# --- Function native ---


def test_catalog_offers_computer_functions_only_when_bound():
    context = ModelContext(**CONTEXT)
    plain = native.build_catalog(context, set())
    assert not [name for name in plain.by_name if name.startswith(("browser_", "computer_"))]
    assert native.computer_rules(set()) == ""
    catalog = native.build_catalog(context, {"browser"})
    names = [name for name in catalog.by_name if name.startswith(("browser_", "computer_"))]
    assert names == [f"browser_{member}" for member in BROWSER_ARGS]
    assert all(len(name) <= 64 for name in native.COMPUTER_FUNCTION_NAMES)
    assert "browser_request_sign_in" in native.computer_rules({"browser"})
    assert "computer_export_file" in native.computer_rules({"computer"})
    for tool in catalog.tools():
        if tool["name"].startswith("browser_"):
            assert tool["parameters"]["type"] == "object"


def test_native_call_round_trips_to_tool_request():
    context = ModelContext(**CONTEXT)
    catalog = native.build_catalog(context, {"browser", "computer"})
    outcome = {"outcome_kind": "tool_request", "tool": "computer",
               "computer_query": {"member": "left_click", "args": {"coordinate": [10, 20]}}}
    ((name, args),) = catalog.calls_for(outcome)
    assert name == "computer_left_click"
    call = native.FunctionCall(name=name, arguments=json.dumps(args), call_id="call_1")
    batch = catalog.parse([call], context)
    assert batch["outcome_kind"] == "tool_batch" and len(batch["calls"]) == 1
    parsed = batch["calls"][0]
    assert parsed["outcome_kind"] == "tool_request" and parsed["tool"] == "computer"
    assert parsed["computer_query"]["member"] == "left_click"
    request = ToolRequestOutcome.model_validate(parsed)
    assert request.computer_query.args["coordinate"] == [10, 20]


def test_binding_grants_source_read_on_the_tool_itself():
    member = AgentMember(member_id="web", display_name="Web", position="Trợ lý", supervisor_role="quan-ly",
                         model_ref="model-x", instructions="Làm việc.", tools=["browser", "computer"])
    uses = agent_tool_resources(member)
    assert {(Action.SOURCE_READ, "browser"), (Action.SOURCE_READ, "computer")} <= uses


def test_executor_error_codes_map_to_tool_error_codes():
    for code in _ERROR_CODES.values():
        ToolCallError(code=code, message="x")


# --- Transcript: ảnh theo tham chiếu, lược theo đợt ---


def test_result_with_image_becomes_parts_and_pruned_result_becomes_text():
    value = {"tool_id": "browser", "status": "ok", "images": ["cimg:a1"]}
    parts = tr._function_output(value, [])
    assert isinstance(parts, list) and parts[0]["type"] == "input_text"
    assert parts[1] == {"type": "input_image", "detail": "auto", "file_id": "cimg:a1", "mime_type": "image/jpeg"}
    assert "images" not in json.loads(parts[0]["text"])
    pruned = tr._function_output(value, [], pruned=True)
    assert isinstance(pruned, str) and json.loads(pruned)["images"] == [tr.PRUNED_IMAGE]
    assert tr._function_output({"tool_id": "browser", "status": "ok"}, []) == json.dumps(
        {"tool_id": "browser", "status": "ok"}, ensure_ascii=False)


def test_images_are_pruned_in_batches_oldest_first():
    results, entries = {}, []
    for index in range(tr.IMAGE_MAX):
        ref = f"tool_results:{index}"
        value = {"tool_id": "browser", "status": "ok", "images": [f"cimg:{index}"]}
        results[ref] = ("tool_results", value, [])
        entries.append({"i": {"type": "function_call_output", "call_id": f"c{index}",
                              "output": tr._function_output(value, [])}, "r": ref, "img": 1})
    tr._prune_images(entries, results)
    assert not any(entry.get("pruned") for entry in entries)  # chưa quá IMAGE_MAX: không đổi (prefix cache giữ nguyên)
    ref = f"tool_results:{tr.IMAGE_MAX}"
    value = {"tool_id": "browser", "status": "ok", "images": [f"cimg:{tr.IMAGE_MAX}"]}
    results[ref] = ("tool_results", value, [])
    entries.append({"i": {"type": "function_call_output", "call_id": "cx", "output": tr._function_output(value, [])},
                    "r": ref, "img": 1})
    tr._prune_images(entries, results)
    pruned = [bool(entry.get("pruned")) for entry in entries]
    assert pruned == [True] * (tr.IMAGE_MAX + 1 - tr.IMAGE_KEEP) + [False] * tr.IMAGE_KEEP
    assert isinstance(entries[0]["i"]["output"], str) and isinstance(entries[-1]["i"]["output"], list)


def test_input_items_resolve_images_and_mark_missing_ones():
    transcript = {"entries": [
        {"i": {"type": "function_call_output", "call_id": "c1",
               "output": [{"type": "input_text", "text": "{}"},
                          {"type": "input_image", "detail": "auto", "file_id": "cimg:gone", "mime_type": "image/jpeg"},
                          {"type": "input_image", "detail": "auto", "file_id": "cimg:ok", "mime_type": "image/jpeg"}]}},
    ]}
    (item,) = tr.input_items(transcript, lambda ref, mime: None if ref == "cimg:gone" else f"data:{mime};base64,AA")
    assert item["output"][1] == {"type": "input_text", "text": tr.MISSING_IMAGE}
    assert item["output"][2]["image_url"] == "data:image/jpeg;base64,AA"
    (bare,) = tr.input_items(transcript)
    assert [part["type"] for part in bare["output"]] == ["input_text"]


# --- Kịch bản nhiều bước ---


def _page_result(text, *, tool="browser", status="ok"):
    source = SourceRef(source_id=f"{tool}:a1", connection_ref=f"computer:{tool}", provider="computer",
                       locator="https://shop.example/contact", source_version="action:a1",
                       content_hash="sha256:" + "0" * 64, citation_ref="Liên hệ", synthetic=False,
                       access_ref=f"tool:{tool}")
    evidence = Evidence(evidence_id="c:0", source_ref=source, passage_locator="read_page", excerpt=text,
                        retrieved_at="2026-10-21T00:00:00Z")
    return ToolCallResult(tool_id=tool, call_id="c", status=status, evidence=[evidence])


def test_script_ref_placeholder_and_tool_count():
    page = 'textbox "Họ tên" [ref_3]\nbutton "Gửi" [ref_7]'
    rules = [
        {"agent": "a", "tool_results_count": 0, "outcome": {"outcome_kind": "final", "summary": "chưa có"}},
        {"agent": "a", "tool_results_count": 2, "calls": [
            {"name": "browser_left_click", "arguments": {"target": {"type": "ref", "ref": '$ref:button "Gửi"'}}}]},
    ]
    port = ScriptedModelPort(ModelScript.model_validate({"rules": rules}), registry=None, protocol="decision")
    assert port.decide(ModelContext(**CONTEXT)) == FinalOutcome(summary="chưa có")
    later = ModelContext(**CONTEXT, tool_results=[_page_result(page), ToolCallResult(tool_id="browser", call_id="d",
                                                                                     status="ok")])
    outcome = port.decide(later)
    assert isinstance(outcome, ToolRequestOutcome) and outcome.computer_query.args["target"]["ref"] == "ref_7"
    missing = ModelContext(**CONTEXT, tool_results=[_page_result("heading \"Khác\" [ref_1]"),
                                                    ToolCallResult(tool_id="browser", call_id="d", status="ok")])
    assert port.decide(missing).code == "script_invalid"


# --- Nguồn và dòng tiến độ ---


def test_computer_source_ids_and_labels():
    action_id = "ca_" + "ab12" * 8
    source_id = computer_source_id("browser", action_id)
    assert parse_computer_source_id(source_id) == ("browser", action_id)
    assert source_resource_id(source_id) == "browser"
    assert parse_computer_source_id("browser:") is None and parse_computer_source_id("files:" + action_id) is None
    assert parse_computer_source_id("browser:ca_../x") is None
    ref = _page_result("x").evidence[0].source_ref.model_dump(mode="json")
    assert source_label(ref) == "Liên hệ — https://shop.example/contact"


def test_progress_never_shows_typed_text_or_full_url():
    navigate = {"outcome_kind": "tool_request", "tool": "browser",
                "computer_query": {"member": "navigate", "args": {"url": "https://shop.example/a?token=secret"}}}
    label = tool_activity_label(navigate)
    assert "shop.example" in label and "secret" not in label
    typing = {"outcome_kind": "tool_request", "tool": "browser",
              "computer_query": {"member": "type", "args": {"text": "mật-khẩu-bí-mật"}}}
    assert "mật-khẩu" not in tool_activity_label(typing)
    preview = json.dumps(tool_args_preview(typing), ensure_ascii=False)
    assert "mật-khẩu" not in preview and "text_chars" in preview
