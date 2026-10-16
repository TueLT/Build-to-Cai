"""Spec 068 §7.1: `artifact_render data` — số liệu của thẻ lấy thẳng từ kết quả tool trong cây run của lượt.

Port file thật (`ConversationFilesTool`) trên store giả theo protocol: nguồn hợp lệ ghi `sources` + `data` + `data_as_of` vào
dòng đầu file thẻ; nguồn ngoài cây run, không phải kết quả tool, tool ghi / binding `result: file` (gate của gateway), kết
quả bị cắt, lỗi, không có args, không phải JSON hoặc quá trần → `artifact_data_invalid` và không lưu file. Thẻ không có `data`
giữ nguyên định dạng cũ. Dữ liệu tổng hợp.
"""

import json
from datetime import UTC, datetime

import pytest
from test_conversation_files import FakeConversationFiles, make_tool

from harness.runtime.native_protocol import BUILTIN_FUNCTIONS, _ArtifactRenderArgs
from harness.runtime.types import (
    ConversationFilesQuery, Evidence, SourceRef, ToolCallResult, ToolRequestOutcome, ArtifactDataRef, ArtifactRenderQuery,
    parse_artifact_header, artifact_document,
)
from harness.runtime.artifact_data import ArtifactDataContext

READINESS = {"moc": {"tong_xe": 400, "so_xe_san_sang": 291}, "data_as_of": "2026-10-14T08:00:00+07:00"}
CALL_1, CALL_2, CALL_9 = (f"{number:032x}" for number in (1, 2, 9))  # call_id của gateway là uuid hex 32 ký tự
REF = f"mcp:fleet_get_readiness:{CALL_1}"


def mcp_result(text: str | None = json.dumps(READINESS), *, tool_id: str = "fleet_get_readiness", call_id: str = CALL_1,
               status: str = "ok", truncated: bool = False, args: dict | None = None,
               reused_from: str | None = None) -> dict:
    source_id = f"mcp:{tool_id}:{call_id}"
    evidence = [Evidence(
        evidence_id=f"{call_id}:0", passage_locator="tool_result", excerpt=text, retrieved_at=datetime.now(UTC),
        source_ref=SourceRef(source_id=source_id, connection_ref=f"mcp:{tool_id}", provider="mcp", locator=source_id,
                             source_version="v", content_hash="h", citation_ref=source_id, synthetic=False,
                             access_ref=f"tool:{tool_id}"))] if text is not None else []
    result = ToolCallResult(tool_id=tool_id, call_id=call_id, status=status, evidence=evidence, truncated=truncated,
                            args={} if args is None else args, reused_from_call=reused_from)
    return result.model_dump(mode="json")


def only_readiness(agent_id: str, tool_id: str) -> str | None:
    """Gate giả của gateway: chỉ A02 gọi trực tiếp `fleet_get_readiness` (tool đọc, binding vào context)."""
    if (agent_id, tool_id) == ("gsm-tinh-trang-xe", "fleet_get_readiness"):
        return None
    return f"tool '{tool_id}' không phải tool đọc gọi trực tiếp của agent '{agent_id}'"


def render(tool, data, *, own=(), problem=only_readiness, agent="gsm-quan-ly-doi-xe"):
    query = ConversationFilesQuery(op="artifact", name="san-sang.artifact.html",
                                   content=artifact_document("Sẵn sàng", '<div id="n"></div>'), data=data)
    return tool.run(query, run_id="run_root", agent_id=agent, scope_ref="scope", call_id="w1",
                    artifact_data=ArtifactDataContext(own_results=own, source_problem=problem))


def saved_header(conv: FakeConversationFiles) -> dict:
    header, html = parse_artifact_header(conv.saved[-1]["content"].decode())
    assert html == '<div id="n"></div>'
    return header


def refs(*ids: str) -> list[ArtifactDataRef]:
    return [ArtifactDataRef(key=f"k{i}", source_id=source_id) for i, source_id in enumerate(ids)]


def test_function_carries_data_refs_through_the_artifact_op_and_back():
    function = BUILTIN_FUNCTIONS["artifact_render"]()
    args = _ArtifactRenderArgs(title="Sẵn sàng", html="<p/>", data=[{"key": "readiness", "source_id": REF}])
    outcome = function.to_outcome(args)
    parsed = ToolRequestOutcome.model_validate(outcome)
    assert parsed.conversation_files_query.data == [ArtifactDataRef(key="readiness", source_id=REF)]
    assert function.from_outcome(outcome) == {"title": "Sẵn sàng", "html": "<p/>",
                                              "data": [{"key": "readiness", "source_id": REF}]}
    # Không khai data: outcome và query giữ nguyên dạng cũ (không có `data`).
    plain = function.to_outcome(_ArtifactRenderArgs(title="A", html="<p/>"))
    assert "data" not in plain["conversation_files_query"]
    assert "data" not in ToolRequestOutcome.model_validate(plain).conversation_files_query.model_dump()


def test_args_schema_offers_data_as_a_nullable_strict_field():
    schema = BUILTIN_FUNCTIONS["artifact_render"]().parameters
    assert schema["required"] == ["title", "html", "artifact_key", "data"]
    assert "null" in json.dumps(schema["properties"]["data"])
    declared = ArtifactRenderQuery.model_json_schema()
    assert "data" in declared["properties"] and "data" not in declared.get("required", [])
    assert "artifact_key" in declared["properties"] and "artifact_key" not in declared.get("required", [])


@pytest.mark.parametrize("payload", [
    {"op": "artifact", "name": "a.artifact.html", "content": "x", "data": [{"key": "Bad-Key", "source_id": "mcp:t:c"}]},
    {"op": "artifact", "name": "a.artifact.html", "content": "x",
     "data": [{"key": "a", "source_id": "mcp:t:c"}, {"key": "a", "source_id": "mcp:t:d"}]},
    {"op": "artifact", "name": "a.artifact.html", "content": "x",
     "data": [{"key": f"k{i}", "source_id": "mcp:t:c"} for i in range(9)]},
    {"op": "write", "name": "a.txt", "content": "x", "data": [{"key": "a", "source_id": "mcp:t:c"}]},
], ids=["bad-key", "duplicate-key", "too-many", "not-artifact-op"])
def test_query_rejects_invalid_data(payload):
    with pytest.raises(ValueError):
        ConversationFilesQuery.model_validate(payload)


def test_artifact_without_sources_keeps_the_old_header():
    assert artifact_document("A", "<p/>") == '<!--cai-artifact {"title": "A"}-->\n<p/>'
    assert artifact_document("A", "<p/>", sources=[], data={}) == '<!--cai-artifact {"title": "A"}-->\n<p/>'


def test_artifact_document_with_sources_round_trips_and_survives_comment_terminators():
    sources = [{"key": "a", "agent_id": "x", "tool_id": "t", "args": {"q": "-->"}}]
    document = artifact_document("A", "<p/>", sources=sources, data={"a": {"note": "x --> y <!-- z"}},
                               data_as_of="2026-10-14T01:00:00+00:00")
    header, html = parse_artifact_header(document)
    assert html == "<p/>"
    assert header == {"title": "A", "sources": sources, "data": {"a": {"note": "x --> y <!-- z"}},
                      "data_as_of": "2026-10-14T01:00:00+00:00"}
    assert document.splitlines()[0].count("-->") == 1  # chỉ dấu đóng thật của dòng đầu


def test_render_with_data_from_own_results_writes_sources_data_and_time_into_the_header():
    tool, conv = make_tool(conv=FakeConversationFiles())
    result = render(tool, [ArtifactDataRef(key="readiness", source_id=REF)],
                    own=[mcp_result(args={"moc": ""})], agent="gsm-tinh-trang-xe")
    assert result.status == "ok" and "làm mới" in result.limitations[0]
    header = saved_header(conv)
    assert header["title"] == "Sẵn sàng"
    assert header["sources"] == [{"key": "readiness", "agent_id": "gsm-tinh-trang-xe",
                                  "tool_id": "fleet_get_readiness", "args": {"moc": ""}}]
    assert header["data"] == {"readiness": READINESS}
    assert datetime.fromisoformat(header["data_as_of"]).tzinfo is not None


def test_render_attributes_a_child_call_to_the_agent_that_made_it():
    """Orchestrator dựng thẻ từ kết quả của run con A02: nguồn ghi agent đã gọi tool (A02), không phải agent dựng thẻ."""
    tool, conv = make_tool(conv=FakeConversationFiles(tree_calls=[("gsm-tinh-trang-xe", mcp_result(call_id=CALL_9))]))
    result = render(tool, [ArtifactDataRef(key="readiness", source_id=f"mcp:fleet_get_readiness:{CALL_9}")])
    assert result.status == "ok", result
    assert saved_header(conv)["sources"][0]["agent_id"] == "gsm-tinh-trang-xe"


@pytest.mark.parametrize(("own", "ref", "needle"), [
    ([], REF, "không phải kết quả tool nào"),                                                  # ngoài cây run
    ([mcp_result()], f"sandbox:{CALL_1}", "không phải kết quả tool nào"),                              # không phải nguồn mcp
    ([mcp_result()], "file:cf_1", "không phải kết quả tool nào"),
    ([mcp_result(status="error")], REF, "không thành công"),
    ([mcp_result(truncated=True)], REF, "bị cắt"),
    ([mcp_result("không phải json")], REF, "không phải JSON"),
    ([mcp_result("42")], REF, "không phải JSON"),                                               # scalar JSON
    ([mcp_result(None)], REF, "không phải kết quả tool nào"),                                   # không evidence = không cite được
    ([mcp_result(json.dumps({"x": "a" * 20_001}))], REF, "quá 20000"),
    ([mcp_result(tool_id="fleet_write_note")], f"mcp:fleet_write_note:{CALL_1}", "không phải tool đọc"),  # tool ghi / result: file
], ids=["outside-tree", "sandbox-source", "file-source", "error-status", "truncated", "not-json", "scalar-json",
        "no-content", "too-large", "write-or-file-tool"])
def test_render_rejects_unusable_sources_without_saving_a_file(own, ref, needle):
    tool, conv = make_tool(conv=FakeConversationFiles())
    result = render(tool, [ArtifactDataRef(key="readiness", source_id=ref)], own=own, agent="gsm-tinh-trang-xe")
    assert result.status == "error" and result.error.code == "artifact_data_invalid"
    assert needle in result.error.message and "data[readiness]" in result.error.message
    assert conv.saved == []


def test_render_rejects_a_child_call_when_the_calling_agent_is_not_allowed_the_tool():
    tool, conv = make_tool(conv=FakeConversationFiles(tree_calls=[("gsm-quan-ly-doi-xe", mcp_result(call_id=CALL_2))]))
    result = render(tool, [ArtifactDataRef(key="a", source_id=f"mcp:fleet_get_readiness:{CALL_2}")])
    assert result.error.code == "artifact_data_invalid" and "không phải tool đọc" in result.error.message
    assert conv.saved == []


def test_render_rejects_a_call_without_stored_args_and_a_total_over_the_limit():
    tool, conv = make_tool(conv=FakeConversationFiles())
    no_args = [{**mcp_result(), "args": None}]
    result = render(tool, [ArtifactDataRef(key="a", source_id=REF)], own=no_args, agent="gsm-tinh-trang-xe")
    assert result.error.code == "artifact_data_invalid" and "không có args" in result.error.message
    big = [mcp_result(json.dumps({"x": "a" * 19_000}), call_id=f"{i + 1:032x}") for i in range(3)]
    result = render(tool, refs(*(f"mcp:fleet_get_readiness:{i + 1:032x}" for i in range(3))), own=big, agent="gsm-tinh-trang-xe")
    assert result.error.code == "artifact_data_invalid" and "50000" in result.error.message and conv.saved == []


def test_render_without_a_gateway_gate_refuses_every_source():
    """Agent không bind tool connector nào (`tools` của graph là None) → không nguồn nào hợp lệ."""
    tool, conv = make_tool(conv=FakeConversationFiles())
    result = render(tool, [ArtifactDataRef(key="a", source_id=REF)], own=[mcp_result()], problem=None,
                    agent="gsm-tinh-trang-xe")
    assert result.error.code == "artifact_data_invalid" and "không bind tool connector" in result.error.message


def test_a_reused_result_is_only_used_when_the_original_is_missing():
    tool, conv = make_tool(conv=FakeConversationFiles(tree_calls=[
        ("gsm-quan-ly-doi-xe", mcp_result(reused_from=CALL_1)), ("gsm-tinh-trang-xe", mcp_result())]))
    result = render(tool, [ArtifactDataRef(key="a", source_id=REF)])
    assert result.status == "ok" and saved_header(conv)["sources"][0]["agent_id"] == "gsm-tinh-trang-xe"


def test_render_without_data_does_not_touch_the_tree_or_the_header():
    tool, conv = make_tool(conv=FakeConversationFiles())
    query = ConversationFilesQuery(op="artifact", name="a.artifact.html", content=artifact_document("A", "<p>x</p>"))
    result = tool.run(query, run_id="run_root", agent_id="gsm-quan-ly-doi-xe", scope_ref="scope", call_id="w1")
    assert result.status == "ok" and "làm mới" not in result.limitations[0]
    assert conv.saved[-1]["content"].decode() == '<!--cai-artifact {"title": "A"}-->\n<p>x</p>'
