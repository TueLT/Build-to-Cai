"""Nguồn của câu trả lời dạng cây hai cấp (sửa đổi Spec 050, Project Lead duyệt 04/10/2026) trên PostgreSQL + HTTP +
runner thật, Template test `_sample_sandbox` thêm tiêu đề/loại nguồn cho tool và một corpus tài liệu tổng hợp.

Model port OpenAI thật + Code Interpreter thật, client OpenAI giả trong bộ nhớ (`tests.sandbox_support`); tool gọi fixture
MCP server thật. Kịch bản chỉ để đi đúng đường của platform, không chứng minh chất lượng câu trả lời.

Luồng: data-lead giao ticket-analyst → analyst tra một ticket (`ticket_lookup`, khai `kind: lookup`), xuất sổ ticket
(`ticket_export`, dữ liệu), chạy code trên file đó, trả report cite lần chạy code + corpus quy định → data-lead chạy code
tổng hợp và trả lời cite lần chạy của con. Kiểm: tin trả lời của data-lead có một nút "báo cáo của agent con" với
`derived_from` phủ nguồn dữ liệu/tài liệu của con, phép tính mang đầu vào, tra cứu được gắn loại, tiêu đề không có ID;
tin kết quả của con mang nguồn của nó (có loại/tiêu đề); history của lượt sau nhận SourceRef thuần.
"""

import uuid

import pytest
from sqlalchemy import select

from domain.sources import SOURCE_REF_FIELDS, evidence_refs
from harness.coordination import runner
from harness.runtime.openai_model import _Decision
from harness.runtime.types import DelegationRequest
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import template_current, turn_requests
from tests.template_fixtures import load_template_dir
from template.model import Corpus, Source, ToolSourceDisplay
from template.people import bind_people, load_people_file
from template.store import TemplateStore
from tests.sandbox_support import FakeOpenAI, FakeResponse, code_call, container_of, request_context
from test_effect_routing import REPO, api, worker_for  # noqa: F401  (fixture `api`)
from test_template_platform import PEOPLE
from tests.template_fixtures import FIXTURE_TEMPLATES

# Spec 176: dùng corpus làm nguồn; chạy trên đường kho tri thức legacy.
pytestmark = pytest.mark.usefixtures("legacy_knowledge")

ORG = "org-sample-sandbox"
OWNER = "user-sandbox-owner"
LEAD, ANALYST = "data-lead", "ticket-analyst"
POLICY = "ticket-policy"
POLICY_TEXT = ("# Quy định xử lý ticket (tổng hợp)\n\n> Tài liệu tổng hợp cho test; không phải quy định thật.\n\n"
               "## 1. Thời hạn xử lý\n\n- Ticket nhóm mạng phải xử lý trong 24 giờ.\n")


def decision(**overrides) -> _Decision:
    body = dict.fromkeys(_Decision.model_fields)
    body.update(outcome_kind="final", summary="xong")
    return _Decision.model_validate({**body, **overrides})


def report(statement: str, refs: list[str]) -> dict:
    return {"observations": [{"statement": statement, "claim_type": "observation", "source_refs": refs,
                              "metric_id": None, "formula_ref": None}],
            "hypotheses": [], "limitations": ["Phân tích thăm dò trong sandbox."], "recommended_action": None,
            "source_refs": refs}


def seed_variant(engine) -> None:
    """`_sample_sandbox` + `source` của hai tool (Template khai tiêu đề/loại) + corpus quy định cho agent phân tích."""
    template = load_template_dir(FIXTURE_TEMPLATES / "_sample_sandbox")
    displays = {"ticket_export": ToolSourceDisplay(title="Sổ ticket"),
                "ticket_lookup": ToolSourceDisplay(kind="lookup", title="Tra ticket", scope_args=("ticket_id",))}
    tools = tuple(tool.model_copy(update={"source": displays[tool.tool_id]}) if tool.tool_id in displays else tool
                  for tool in template.tools)
    corpus = Corpus(corpus_id=POLICY, description="Quy định xử lý ticket — thời hạn theo nhóm (tổng hợp)",
                    source=Source(connector="fixture_file", params={"path": "fixtures/ticket-policy.md"}),
                    strategy="full_context", max_tokens=2000, readers=("analysis-owner",))
    agents = tuple(agent.model_copy(update={"corpora": (POLICY,)}) if agent.member_id == ANALYST else agent
                   for agent in template.agents)
    template = template.model_copy(update={"tools": tools, "corpora": (*template.corpora, corpus), "agents": agents,
                                           "files": {**template.files, "fixtures/ticket-policy.md": POLICY_TEXT}})
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(
            template_current.c.org_id == ORG)).scalar_one_or_none()
    TemplateStore(engine).seed(template, bind_people(load_people_file(PEOPLE), template), created_by="test",
                               force_new_version=seeded is not None)


class Script:
    def __init__(self, client: FakeOpenAI) -> None:
        self.client = client
        tag = uuid.uuid4().hex[:8]
        self.mean, self.check = f"ci_tree_mean_{tag}", f"ci_tree_check_{tag}"
        self.contexts: list[tuple[str, dict]] = []

    def __call__(self, request):
        context = request_context(request)
        agent = context["agent_id"]
        self.contexts.append((agent, context))
        container = container_of(request)
        own = {result["tool_id"] for result in context.get("tool_results", [])}
        if agent == ANALYST:
            if "ticket_lookup" not in own:
                return FakeResponse(output_parsed=decision(outcome_kind="tool_call", tool_id="ticket_lookup",
                                                           tool_args_json='{"ticket_id": "TCK-1001"}', summary=None))
            if "ticket_export" not in own:
                return FakeResponse(output_parsed=decision(outcome_kind="tool_call", tool_id="ticket_export",
                                                           tool_args_json="{}", summary=None))
            return FakeResponse(
                output_parsed=decision(summary="Đã tính (tổng hợp).", report=report(
                    "Nhóm mạng xử lý trung bình 12,5 giờ, trong hạn 24 giờ (thăm dò)", ["sandbox:turn-1", POLICY])),
                output=[code_call(self.mean, container, "df.groupby('category').mean()", logs="mang 12.5")])
        if not context.get("child_results"):
            return FakeResponse(output_parsed=decision(outcome_kind="delegate", summary=None, delegations=[
                DelegationRequest(delegation_key="avg", target_agent_id=ANALYST, allowed_scope_ref="ignored",
                                  objective="Thời gian xử lý trung bình nhóm mạng so với quy định (tổng hợp)")]))
        return FakeResponse(
            output_parsed=decision(summary="Nhóm mạng trong hạn (thăm dò).", report=report(
                "Nhóm mạng trong hạn xử lý (thăm dò)", ["sandbox:turn-1", f"sandbox:{self.mean}"])),
            output=[code_call(self.check, container, "len(files)", logs="2")])


@pytest.fixture
def flow(api, engine, database_url, monkeypatch):  # noqa: F811
    client_api, headers = api
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "openai_code_interpreter")
    monkeypatch.setenv("CAI_SANDBOX_FILE_RETENTION_HOURS", "0")
    seed_variant(engine)
    fake = FakeOpenAI()
    script = Script(fake)
    fake.responses.handler = script
    monkeypatch.setattr(runner, "OpenAI", lambda **kwargs: fake)
    with postgres_checkpointer(database_url) as cp:
        yield client_api, headers, worker_for(engine, cp, ORG), script


def tops(refs: list[dict]) -> list[dict]:
    """Cấp đầu của cây như web dựng: ref không nằm trong `derived_from` của ref nào."""
    nested = {item for ref in refs for item in ref["derived_from"]}
    return [ref for ref in refs if ref["source_id"] not in nested]


def test_answer_sources_form_a_two_level_tree_with_agent_reports(flow, engine):
    client, headers, worker, script = flow
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": LEAD}, headers=headers(OWNER))
    conversation_id = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(OWNER),
                         json={"target_agent_id": LEAD, "text": "Nhóm mạng có xử lý trong hạn không?"})
    assert posted.status_code == 202, posted.text
    processed = worker.poll_once()
    if processed.status == "waiting_children":
        processed = worker.resume_completed_assignments()[0]
    assert processed.status == "succeeded", processed
    root_id = processed.run_id
    (child_id,) = client.get(f"/api/v1/runs/{root_id}", headers=headers(OWNER)).json()["child_refs"]

    items = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(OWNER)).json()["items"]
    final = next(m for m in items if m["run_id"] == root_id and m["kind"] == "result")
    refs = {ref["source_id"]: ref for ref in final["source_refs"]}
    by_kind: dict[str, list[dict]] = {}
    for ref in final["source_refs"]:
        by_kind.setdefault(ref["source_kind"], []).append(ref)

    # Một báo cáo cho agent con, mở được luồng việc của con.
    (report_ref,) = by_kind["agent_report"]
    assert report_ref["provider"] == "agent" and report_ref["source_id"].startswith("report:")
    assert (report_ref["agent_id"], report_ref["message_id"]) == (ANALYST, f"msg:{child_id}:final")
    assert report_ref["assignment_id"] and report_ref["title"] == "Báo cáo của Phân tích sổ ticket"
    child_message = next(m for m in items if m["message_id"] == report_ref["message_id"])
    assert child_message["thread_id"] == report_ref["assignment_id"]

    # Nguồn của con nằm dưới báo cáo: lần chạy code + tài liệu con cite trước, tra cứu sau; dữ liệu export nằm dưới phép
    # tính (đầu vào), không lặp ở cấp báo cáo.
    (export,) = [ref for ref in by_kind["data"] if ref["source_id"].startswith("mcp:ticket_export:")]
    (lookup,) = by_kind["lookup"]
    (document,) = by_kind["document"]
    mean = refs[f"sandbox:{script.mean}"]
    assert report_ref["derived_from"] == [mean["source_id"], POLICY, lookup["source_id"]]
    assert mean["derived_from"] == [export["source_id"]] and mean["source_kind"] == "calculation"
    assert document["source_id"] == POLICY and document["title"] == "Quy định xử lý ticket"
    assert lookup["title"] == "Tra ticket · TCK-1001"
    assert export["title"] == "Sổ ticket" and mean["title"] == "Phép tính trên Sổ ticket"

    # Phép tính tổng hợp của data-lead ở cấp đầu cùng báo cáo; nó dựa trên file con trả về.
    check = refs[f"sandbox:{script.check}"]
    assert check["derived_from"] == [export["source_id"]]
    assert [ref["source_id"] for ref in tops(final["source_refs"])] == [check["source_id"], report_ref["source_id"]]
    # Danh sách phẳng giữ đủ lineage của con (kiểm quyền không hẹp đi); mọi derived_from trỏ ref trong danh sách.
    assert {item for ref in final["source_refs"] for item in ref["derived_from"]} <= set(refs)
    # Tiêu đề không có ID của platform.
    ids = [ref["source_id"] for ref in final["source_refs"]] + [script.mean, script.check, child_id, root_id]
    for ref in final["source_refs"]:
        assert ref["title"], ref
        assert not any(item in ref["title"] for item in ids) and "mcp:" not in ref["title"], ref["title"]

    # Tin kết quả của con mang nguồn của chính nó (có loại/tiêu đề), SourceRef đủ cho kiểm quyền.
    child_refs = {ref["source_id"]: ref for ref in child_message["source_refs"]}
    assert {mean["source_id"], POLICY, export["source_id"]} <= set(child_refs)
    assert child_refs[mean["source_id"]]["derived_from"] == [export["source_id"]]
    assert all(set(SOURCE_REF_FIELDS) <= ref.keys() for ref in final["source_refs"])

    # Lượt sau: history của data-lead nhận SourceRef thuần (không nút báo cáo, không field hiển thị).
    with engine.connect() as conn:
        finished = conn.execute(select(turn_requests.c.status).where(
            turn_requests.c.request_id == posted.json()["request_id"])).scalar_one()
    assert finished == "finished"
    again = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(OWNER),
                        json={"target_agent_id": LEAD, "text": "Nhắc lại giúp (tổng hợp)"})
    services = client.app.state.services
    history = services.history_for_request(OWNER, request_id=again.json()["request_id"])
    answer = next(item for item in history if item["author_ref"] == LEAD)
    assert answer["source_refs"] == evidence_refs(final["source_refs"])
    assert all(len(ref) == 9 for ref in answer["source_refs"])
    assert not any(ref["source_id"].startswith("report:") for ref in answer["source_refs"])
    with engine.connect() as conn:
        queued = conn.execute(select(turn_requests.c.request_id, turn_requests.c.version).where(
            turn_requests.c.request_id == again.json()["request_id"])).one()
    assert services.queue.cancel(org_id=ORG, request_id=queued.request_id, expected_version=queued.version)
