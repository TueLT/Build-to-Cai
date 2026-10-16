"""Spec 068 §7.1 trong graph thật: agent gọi tool đọc rồi `artifact_render data` trỏ `source_id` của kết quả đó.

Graph (`build_agent_graph`) + cổng connector thật (`McpToolGateway` trên Template `_sample_b`, `call_tool` thay bằng server
giả trả JSON) + port file hội thoại thật (`ConversationFilesTool`, store giả): kiểm chỗ nối của graph — kết quả tool của
chính run (state) và gate "tool đọc gọi trực tiếp" của gateway đi vào `artifact_render`. Dữ liệu tổng hợp.
"""

import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from mcp.types import CallToolResult, TextContent
from test_conversation_files import FakeConversationFiles, FakeStore
from test_run_budgets import Scripted

from harness.coordination.graphs import build_agent_graph, recursion_limit_for, thread_config
from harness.runtime.conversation_files import ConversationFilesTool
from harness.runtime.types import (
    ConversationFilesQuery, FinalOutcome, ToolCallOutcome, ToolRequestOutcome, ArtifactDataRef, parse_artifact_header,
    artifact_document,
)
from harness.runtime.artifact_data import CardSource, TemplateCard
from integrations import mcp_gateway as gateway_module
from integrations.mcp_gateway import McpToolGateway
from tests.template_fixtures import FIXTURE_TEMPLATES
from tests.template_fixtures import load_template_dir

AGENT = "kb-researcher"
ARGS = {"ticket_id": "TCK-1001"}
TICKET = {"ticket_id": "TCK-1001", "status": "open", "priority": "high"}


@pytest.fixture(scope="module")
def template():
    return load_template_dir(FIXTURE_TEMPLATES / "_sample_b")


@pytest.fixture
def ports(template, monkeypatch):
    monkeypatch.setattr(gateway_module, "call_tool", lambda *args, **kwargs: CallToolResult(
        content=[TextContent(type="text", text=json.dumps(TICKET))]))
    gateway = McpToolGateway(template, permits=lambda *args: True, audit=lambda record: None)
    conv = FakeConversationFiles()
    files = ConversationFilesTool(FakeStore([]), conv, permits=lambda scope, source: True,
                                  readable=lambda scope, file_id, conversation: True, max_chars=1000)
    return gateway, conv, files


def run_graph(model, gateway, files):
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), tools=gateway, conversation_files=files)
    config = thread_config("run-1", recursion_limit_for(20))
    graph.invoke({"run_id": "run-1", "agent_id": AGENT, "objective": "FIXTURE", "scope_ref": "s", "is_root": True},
                 config)
    return graph.get_state(config).values


def artifact_call(source_id: str) -> ToolRequestOutcome:
    return ToolRequestOutcome(tool="artifact_render", conversation_files_query=ConversationFilesQuery(
        op="artifact", name="ticket.artifact.html", content=artifact_document("Ticket", '<div id="n"></div>'),
        data=[ArtifactDataRef(key="ticket", source_id=source_id)]))


def script(source_of):
    """Lượt 1 gọi tool đọc; lượt 2 dựng thẻ trỏ nguồn `source_of(kết quả tool)`; lượt 3 kết thúc."""
    def decide(ctx, step):
        if step == 1:
            return ToolCallOutcome(tool_id="ticket_lookup", args=ARGS)
        if step == 2:
            return artifact_call(source_of(ctx.tool_results[-1]))
        return FinalOutcome(summary="FIXTURE xong")
    return Scripted(decide)


def test_card_data_comes_from_the_tool_result_of_the_run(ports):
    gateway, conv, files = ports
    values = run_graph(script(lambda result: result.evidence[0].source_ref.source_id), gateway, files)
    assert values["status"] == "succeeded"
    lookup, render = values["tool_results"]
    assert (lookup["tool_id"], lookup["status"], lookup["args"]) == ("ticket_lookup", "ok", ARGS)
    assert (render["tool_id"], render["status"]) == ("artifact_render", "ok")
    header, html = parse_artifact_header(conv.saved[-1]["content"].decode())
    assert html == '<div id="n"></div>'
    assert header["sources"] == [{"key": "ticket", "agent_id": AGENT, "tool_id": "ticket_lookup", "args": ARGS}]
    assert header["data"] == {"ticket": TICKET} and header["data_as_of"]


def test_unknown_source_returns_artifact_data_invalid_and_saves_nothing(ports):
    gateway, conv, files = ports
    values = run_graph(script(lambda result: f"mcp:ticket_lookup:{'f' * 32}"), gateway, files)
    assert values["status"] == "succeeded"  # model thấy lỗi và kết thúc, run không chết
    render = values["tool_results"][-1]
    assert (render["tool_id"], render["status"], render["error"]["code"]) == (
        "artifact_render", "error", "artifact_data_invalid")
    assert "không phải kết quả tool nào" in render["error"]["message"] and conv.saved == []


def test_agent_without_connector_tools_cannot_back_a_card_with_data(ports):
    """`tools` của graph là None (agent không bind tool connector): không nguồn nào hợp lệ, kể cả `source_id` thật."""
    gateway, conv, files = ports
    ticket_source = f"mcp:ticket_lookup:{'a' * 32}"
    model = Scripted(lambda ctx, step: artifact_call(ticket_source) if step == 1 else FinalOutcome(summary="FIXTURE xong"))
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), conversation_files=files)
    config = thread_config("run-2", recursion_limit_for(20))
    graph.invoke({"run_id": "run-2", "agent_id": AGENT, "objective": "FIXTURE", "scope_ref": "s", "is_root": True,
                  "tool_results": [{"tool_id": "ticket_lookup", "call_id": "a" * 32, "status": "ok", "args": ARGS,
                                    "evidence": [{"evidence_id": "e", "passage_locator": "tool_result",
                                                  "excerpt": json.dumps(TICKET), "retrieved_at": "2026-10-14T00:00:00Z",
                                                  "source_ref": {"source_id": ticket_source, "connection_ref": "mcp:ticket_lookup",
                                                                 "provider": "mcp", "locator": "x", "source_version": "v",
                                                                 "content_hash": "h", "citation_ref": ticket_source,
                                                                 "synthetic": False, "access_ref": "tool:ticket_lookup"}}]}]},
                 config)
    render = graph.get_state(config).values["tool_results"][-1]
    assert render["error"]["code"] == "artifact_data_invalid" and "không bind tool connector" in render["error"]["message"]
    assert conv.saved == []


# --- Spec 068 §8.1: `artifact_render artifact_key` trong graph thật ---

CARD_HTML = '<k-stats><k-stat label="Mức" bind="ticket.priority"></k-stat></k-stats>'
CARD = TemplateCard("ticket-card", "Ticket", CARD_HTML, (CardSource("ticket", AGENT, "ticket_lookup"),))


def key_call(source_id: str, artifact_key: str = "ticket-card", key: str = "ticket") -> ToolRequestOutcome:
    return ToolRequestOutcome(tool="artifact_render", conversation_files_query=ConversationFilesQuery(
        op="artifact", name=f"{artifact_key}.artifact.html", content=artifact_document("", ""), artifact_key=artifact_key,
        data=[ArtifactDataRef(key=key, source_id=source_id)]))


def key_script(artifact_key: str = "ticket-card", key: str = "ticket"):
    def decide(ctx, step):
        if step == 1:
            return ToolCallOutcome(tool_id="ticket_lookup", args=ARGS)
        if step == 2:
            return key_call(ctx.tool_results[-1].evidence[0].source_ref.source_id, artifact_key, key)
        return FinalOutcome(summary="FIXTURE xong")
    return Scripted(decide)


def test_artifact_key_renders_the_template_card_with_data_from_the_tool_result_of_the_run(ports):
    gateway, conv, files = ports
    seen = []
    files = files.with_template_cards(lambda run_id, artifact_key: seen.append((run_id, artifact_key)) or (
        CARD if artifact_key == "ticket-card" else None))
    values = run_graph(key_script(), gateway, files)
    render = values["tool_results"][-1]
    assert (render["tool_id"], render["status"]) == ("artifact_render", "ok"), render
    header, html = parse_artifact_header(conv.saved[-1]["content"].decode())
    assert html == CARD_HTML  # HTML của thẻ Template, model không viết
    assert (header["title"], header["artifact_key"]) == ("Ticket", "ticket-card")
    assert header["sources"] == [{"key": "ticket", "agent_id": AGENT, "tool_id": "ticket_lookup", "args": ARGS}]
    assert header["data"] == {"ticket": TICKET} and header["data_as_of"]
    assert seen == [("run-1", "ticket-card")]


@pytest.mark.parametrize(("artifact_key", "key", "code", "needle"), [
    ("khong-co", "ticket", "artifact_not_found", "không có artifact Template 'khong-co'"),
    ("ticket-card", "khac", "artifact_data_invalid", "thiếu key ticket; thừa key khac"),
], ids=["unknown-card", "wrong-key"])
def test_artifact_key_errors_come_back_to_the_model_and_save_nothing(ports, artifact_key, key, code, needle):
    gateway, conv, files = ports
    files = files.with_template_cards(lambda run_id, name: CARD if name == "ticket-card" else None)
    values = run_graph(key_script(artifact_key, key), gateway, files)
    assert values["status"] == "succeeded"  # model thấy lỗi và kết thúc, run không chết
    render = values["tool_results"][-1]
    assert (render["tool_id"], render["status"], render["error"]["code"]) == ("artifact_render", "error", code)
    assert needle in render["error"]["message"] and conv.saved == []


def test_artifact_key_is_refused_when_the_card_declares_another_agent(ports):
    """Thẻ khai nguồn là kết quả tool của agent khác (vd chỉ A02 gọi): agent này gọi tool thì không dùng được."""
    gateway, conv, files = ports
    other = TemplateCard("ticket-card", "Ticket", CARD_HTML, (CardSource("ticket", "agent-khac", "ticket_lookup"),))
    values = run_graph(key_script(), gateway, files.with_template_cards(lambda run_id, name: other))
    render = values["tool_results"][-1]
    assert render["error"]["code"] == "artifact_data_invalid" and "do agent 'agent-khac' gọi" in render["error"]["message"]
    assert conv.saved == []
