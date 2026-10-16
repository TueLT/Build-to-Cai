"""Ticket + trợ lý quản trị (Spec 065) trên PostgreSQL + HTTP + runner thật, model scripted, dữ liệu tổng hợp.

`_sample` + built-in ticket bind trong test (không sửa fixture): `sample-orchestrator` (vai A01) bind `ticket_create`,
`ticket_list`, `ticket_comment`; `policy-reader` (vai PA trong test) bind `ticket_list`, `ticket_read`, `ticket_comment`,
`ticket_update_status`, `template_read`, `trace_read`, `template_update`. `ops-manager`/`area-director` có `ticket.create`,
`org-admin` có `ticket.manage`. Kiểm (acceptance 1–9 phần backend):

- A01 dựng bản nháp (preview) rồi tạo ticket `T-n` với trích đoạn đúng câu hỏi/câu trả lời/tên tool của yêu cầu trước;
  admin nhận chuông `ticket.created`;
- chỉ người gửi và `ticket.manage` thấy ticket (API 404 với người khác có `ticket.create`, 403 khi không có quyền ticket);
- A01 trả lời trạng thái + bình luận mới nhất bằng `ticket_list`;
- PA: `ticket_read` + `template_read` + `trace_read` → `template_update` → thẻ duyệt có diff, ở chế độ Tự động vẫn chờ
  admin (bộ duyệt tự động không được gọi) → duyệt → Template version mới với note "T-n: …", bình luận "Đã xử lý ở Template
  vN", `resolved_version`; từ chối → không có version mới;
- admin thiếu `agent.configure` trên agent bị sửa → áp bị từ chối như khi tự lưu; bảo vệ "tự gỡ role.manage" của Spec 061;
- bình luận/đổi trạng thái → phía bên kia nhận chuông, bình luận của agent ghi `via_agent_id`;
- `trace_read` cần `admin.view`.
"""

import json
import re
import uuid

import pytest
from sqlalchemy import select, update

from harness.coordination import runner
from harness.coordination.approval_classifier import ClassifierResult
from harness.runtime.template_update_effect import template_update_proposal
from harness.runtime.types import FinalOutcome, HumanRequestOutcome, ToolRequestOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import notifications, proposals, template_current, template_versions, turn_requests
from api.errors import ApiError
from task_services.platform import Conflict, Denied
from task_services.template_update import UpdateError, apply_update
from task_services.ticket_tools import _trace_text
from task_services.tickets import TicketServices
from tests.template_fixtures import load_template_dir
from template.model import Template
from template.people import bind_people, load_people_file
from template.store import TemplateStore
from tests.template_fixtures import FIXTURE_TEMPLATES
from test_effect_routing import PEOPLE, api, approve, seed_template, worker_for  # noqa: F401  (fixture `api`)
from test_template_platform import ADMIN, ANALYST, DIRECTOR, MANAGER, ORCH, ORG, READER, REVIEWER

USER_TOOLS = ["ticket_create", "ticket_list", "ticket_comment"]
PA_TOOLS = ["ticket_list", "ticket_read", "ticket_comment", "ticket_update_status", "template_read", "trace_read",
            "template_update"]
PA = READER
NEW_INSTRUCTIONS = "Trả lời ca làm việc theo quy định kho mới nhất (đã sửa theo ticket)."


def seed_with_tickets(engine, *, admin_configures_analyst: bool = True) -> int:
    content = load_template_dir(FIXTURE_TEMPLATES / "_sample").model_dump(mode="json")
    content["tools"] = [*content["tools"], *({"tool_id": tool} for tool in sorted({*USER_TOOLS, *PA_TOOLS}))]
    for agent in content["agents"]:
        if agent["member_id"] == ORCH:
            agent["tools"] = [*agent["tools"], *USER_TOOLS]
        if agent["member_id"] == PA:
            agent["tools"] = [*agent["tools"], *PA_TOOLS]
    for role in content["roles"]:
        if role["role_id"] in {"ops-manager", "area-director"}:
            role["permissions"].append({"action": "ticket.create", "resource": f"org:{ORG}"})
        if role["role_id"] == "org-admin":
            role["permissions"].append({"action": "ticket.manage", "resource": f"org:{ORG}"})
            if not admin_configures_analyst:
                role["permissions"] = [item for item in role["permissions"]
                                       if item != {"action": "agent.configure", "resource": f"agent:{ANALYST}"}]
    template = Template.model_validate(content)
    return TemplateStore(engine).seed(template, bind_people(load_people_file(PEOPLE), template), created_by="test",
                                      force_new_version=True).version


class TicketModel:
    """Theo từ khóa trong objective; ghi lại kết quả tool để test đọc. Dữ liệu tổng hợp."""

    results: list = []
    target = ORCH

    def __init__(self, client=None, registry=None, **settings):
        pass

    def decide(self, c):
        objective, results = c.objective, c.tool_results
        record = type(self).results
        if "CÂU HỎI CA" in objective:
            if not results:
                return ToolRequestOutcome(tool="ticket_list", platform_query={})
            return FinalOutcome(summary="Ca sáng bắt đầu lúc 9h.")
        if "BÁO ADMIN" in objective:
            draft = {"title": "A01 trả lời sai giờ ca sáng", "type": "wrong_answer",
                     "description": "Ca sáng bắt đầu 7h nhưng agent trả lời 9h.", "area": f"agent:{ORCH}",
                     "excerpt_from": "previous"}
            if not results:
                return ToolRequestOutcome(tool="ticket_create", platform_query={**draft, "preview": True})
            if len(results) == 1:
                record.append(results[-1])
                return ToolRequestOutcome(tool="ticket_create", platform_query={**draft, "preview": False})
            record.append(results[-1])
            return FinalOutcome(summary="Đã gửi ticket.")
        if (match := re.search(r"TRẠNG THÁI (T-\d+)", objective)) is not None:
            if not results:
                return ToolRequestOutcome(tool="ticket_list", platform_query={"query": match.group(1)})
            record.append(results[-1])
            return FinalOutcome(summary="Đã xem trạng thái.")
        if (match := re.search(r"PA (T-\d+)( ANALYST)?", objective)) is not None:
            ref, agent_id = match.group(1), ANALYST if match.group(2) else ORCH
            done = [item for item in results if item.tool_id == "template_update"]
            if done:
                record.append(done[-1])
                return FinalOutcome(summary="Đã áp.")
            if c.phase == "revise" or c.feedback:
                return FinalOutcome(summary="Admin không duyệt; không sửa.")
            steps = [ToolRequestOutcome(tool="ticket_read", platform_query={"ticket": ref}),
                     ToolRequestOutcome(tool="template_read", platform_query={"section": "agents", "id": agent_id})]
            if len(results) < len(steps):
                return steps[len(results)]
            excerpt = json.loads(results[0].limitations[0])["excerpt"]
            if len(results) == len(steps):
                record.extend(results)
                if excerpt:  # ticket từ hội thoại: xem cấu trúc run nguồn
                    return ToolRequestOutcome(tool="trace_read", platform_query={"run": excerpt["run_id"]})
            else:
                record.append(results[-1])
            return HumanRequestOutcome.model_validate({"wait_reason": "approval", "proposal": template_update_proposal({
                "changes": [{"section": "agents", "id": agent_id, "content": json.dumps({"instructions": NEW_INSTRUCTIONS})}],
                "note": "Sửa giờ ca sáng trong chỉ dẫn", "ticket_ids": [ref]})})
        return FinalOutcome(summary="Không có việc.")


class NeverClassifier:
    """Bộ duyệt tự động giả: nếu bị gọi thì ghi lại (template_update không bao giờ được qua bộ duyệt)."""

    def __init__(self):
        self.inputs = []

    def classify(self, request):
        self.inputs.append(request)
        return ClassifierResult(verdict="approve", reason="FIXTURE", model="FIXTURE", input_tokens=1, output_tokens=1)


@pytest.fixture
def flow(api, engine, database_url, monkeypatch):  # noqa: F811
    client, headers = api
    monkeypatch.setenv("CAI_APPROVAL_TTL_HOURS", "24")
    seed_with_tickets(engine)
    TicketModel.results = []
    classifier = NeverClassifier()
    monkeypatch.setattr(runner, "OpenAIModelPort", TicketModel)
    monkeypatch.setattr(runner, "approval_classifier", lambda *args, **kwargs: classifier)
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.org_id == ORG, turn_requests.c.status == "queued")
                     .values(status="cancelled"))
    with postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG), classifier
    seed_template(engine, "_sample", ORG)


def chat(client, headers, user, agent_id, text, conversation_id=None) -> str:
    if conversation_id is None:
        created = client.post("/api/v1/conversations", json={"target_agent_id": agent_id}, headers=headers(user))
        assert created.status_code == 201, created.text
        conversation_id = created.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(user),
                         json={"target_agent_id": agent_id, "text": text})
    assert posted.status_code == 202, posted.text
    return conversation_id


def notified(engine, user, kind) -> list:
    with engine.connect() as conn:
        return conn.execute(select(notifications).where(
            notifications.c.org_id == ORG, notifications.c.recipient_id == user, notifications.c.kind == kind)
            .order_by(notifications.c.sequence)).mappings().all()


def file_ticket(client, headers, worker, engine) -> tuple[dict, str]:
    """MANAGER hỏi A01 (agent chạy một tool rồi trả lời sai), rồi nhờ báo admin trong cùng hội thoại."""
    conversation = chat(client, headers, MANAGER, ORCH, "CÂU HỎI CA: ca sáng mấy giờ?")
    first = worker.poll_once()
    assert first.status == "succeeded", first
    chat(client, headers, MANAGER, ORCH, "BÁO ADMIN giúp: câu trước trả lời sai giờ ca", conversation)
    second = worker.poll_once()
    assert second.status == "succeeded", second
    preview, created = TicketModel.results[-2:]
    assert preview.status == "ok" and created.status == "ok", (preview, created)
    return json.loads(created.limitations[0]), first.run_id


def test_a01_files_ticket_after_draft_with_excerpt_and_admin_is_notified(flow, engine):
    client, headers, worker, _ = flow
    bell_before = len(notified(engine, ADMIN, "ticket.created"))
    payload, source_run = file_ticket(client, headers, worker, engine)
    preview = json.loads(TicketModel.results[-2].limitations[0])
    # Bản nháp có trích đoạn đúng như sẽ lưu và không tạo ticket.
    assert "CHƯA tạo" in preview["note"] and preview["draft"]["excerpt"]["question"].startswith("CÂU HỎI CA")
    ref = payload["created"]
    assert re.fullmatch(r"T-\d+", ref)
    number = int(ref[2:])
    view = client.get(f"/api/v1/tickets/{number}", headers=headers(MANAGER))
    assert view.status_code == 200, view.text
    ticket = view.json()
    assert (ticket["ref"], ticket["status"], ticket["type"], ticket["area"]) == (ref, "open", "wrong_answer", f"agent:{ORCH}")
    assert ticket["excerpt"]["question"] == "CÂU HỎI CA: ca sáng mấy giờ?"
    assert ticket["excerpt"]["answer"] == "Ca sáng bắt đầu lúc 9h."
    assert ticket["excerpt"]["tools"] == [{"agent_id": ORCH, "tool_id": "ticket_list"}]
    assert ticket["excerpt"]["run_id"] == source_run and ticket["source"]["run_id"] == source_run
    bell = notified(engine, ADMIN, "ticket.created")
    assert len(bell) == bell_before + 1 and bell[-1]["target_ref"] == ref
    assert not notified(engine, MANAGER, "ticket.created")[bell_before:]  # người gửi không tự nhận chuông của mình


def test_ticket_visibility_numbering_and_page_flow(flow, engine):
    client, headers, *_ = flow
    created = client.post("/api/v1/tickets", headers=headers(MANAGER), json={
        "title": "Thiếu quyền xem agent phân tích", "type": "access", "description": "Cần xem stock-analyst.",
        "area": f"agent:{ANALYST}"})
    assert created.status_code == 201, created.text
    first = created.json()
    second = client.post("/api/v1/tickets", headers=headers(DIRECTOR), json={
        "title": "Xin thêm báo cáo tuần", "type": "new_capability", "description": "Báo cáo tồn kho tuần."}).json()
    assert second["number"] == first["number"] + 1 and first["excerpt"] is None
    # Idempotency-Key: gửi lại cùng key + nội dung → cùng ticket; khác nội dung → 409.
    key = {"X-Dev-User": MANAGER, "Idempotency-Key": uuid.uuid4().hex}
    body = {"title": "Lặp", "type": "other", "description": "Gửi hai lần."}
    once = client.post("/api/v1/tickets", headers=key, json=body).json()
    assert client.post("/api/v1/tickets", headers=key, json=body).json()["number"] == once["number"]
    assert client.post("/api/v1/tickets", headers=key, json={**body, "title": "Khác"}).status_code == 409
    # area phải có trong Template hiện hành.
    assert client.post("/api/v1/tickets", headers=headers(MANAGER), json={
        **body, "area": "agent:khong-co"}).status_code == 422
    # Người gửi chỉ thấy ticket của mình; người khác cùng org (có ticket.create) nhận 404; không quyền ticket → 403.
    mine = {item["number"] for item in client.get("/api/v1/tickets", headers=headers(MANAGER)).json()["items"]}
    assert first["number"] in mine and second["number"] not in mine
    assert client.get(f"/api/v1/tickets/{first['number']}", headers=headers(DIRECTOR)).status_code == 404
    assert client.post(f"/api/v1/tickets/{first['number']}/comments", headers=headers(DIRECTOR),
                       json={"text": "xen vào"}).status_code == 404
    for outsider in (REVIEWER,):
        assert client.get("/api/v1/tickets", headers=headers(outsider)).status_code == 403
        assert client.get(f"/api/v1/tickets/{first['number']}", headers=headers(outsider)).status_code == 403
    listing = client.get("/api/v1/tickets", headers=headers(ADMIN)).json()
    assert listing["can_manage"] is True and {first["number"], second["number"]} <= {
        item["number"] for item in listing["items"]}
    # Người gửi không đổi được trạng thái (cần ticket.manage).
    assert client.put(f"/api/v1/tickets/{first['number']}/status", headers=headers(MANAGER),
                      json={"status": "resolved"}).status_code == 403
    # Admin bình luận → người gửi nhận chuông; người gửi trả lời → admin (người xử lý đã bình luận) nhận chuông.
    before_manager = len(notified(engine, MANAGER, "ticket.updated"))
    before_admin = len(notified(engine, ADMIN, "ticket.updated"))
    commented = client.post(f"/api/v1/tickets/{first['number']}/comments", headers=headers(ADMIN),
                            json={"text": "Đang xem."})
    assert commented.status_code == 201, commented.text
    moved = client.put(f"/api/v1/tickets/{first['number']}/status", headers=headers(ADMIN), json={"status": "in_progress"})
    assert moved.status_code == 200 and moved.json()["status"] == "in_progress"
    assert moved.json()["comments"][-1]["kind"] == "status" and "open → in_progress" in moved.json()["comments"][-1]["text"]
    # PUT idempotent: cùng trạng thái không thêm dòng, không chuông.
    again = client.put(f"/api/v1/tickets/{first['number']}/status", headers=headers(ADMIN), json={"status": "in_progress"})
    assert again.status_code == 200 and len(again.json()["comments"]) == len(moved.json()["comments"])
    assert len(notified(engine, MANAGER, "ticket.updated")) == before_manager + 2
    client.post(f"/api/v1/tickets/{first['number']}/comments", headers=headers(MANAGER), json={"text": "Cảm ơn."})
    assert len(notified(engine, ADMIN, "ticket.updated")) == before_admin + 1
    # Người không xử lý (DIRECTOR) không nhận gì của ticket này.
    assert all(item["target_ref"] != first["ref"] for item in notified(engine, DIRECTOR, "ticket.updated"))


def test_a01_answers_status_with_latest_comment(flow, engine):
    client, headers, worker, _ = flow
    created = client.post("/api/v1/tickets", headers=headers(MANAGER), json={
        "title": "Số tồn kho lệch", "type": "data", "description": "Kho A lệch 3 đơn vị."}).json()
    number = created["number"]
    client.put(f"/api/v1/tickets/{number}/status", headers=headers(ADMIN), json={"status": "in_progress"})
    client.post(f"/api/v1/tickets/{number}/comments", headers=headers(ADMIN), json={"text": "Đã nhờ đội dữ liệu kiểm."})
    chat(client, headers, MANAGER, ORCH, f"TRẠNG THÁI {created['ref']} sao rồi?")
    assert worker.poll_once().status == "succeeded"
    result = TicketModel.results[-1]
    assert result.status == "ok", result
    (line,) = json.loads(result.limitations[0])["tickets"]
    assert (line["ticket"], line["status"]) == (created["ref"], "in_progress")
    assert line["latest_comment"]["text"] == "Đã nhờ đội dữ liệu kiểm."


def _template_version(engine) -> int:
    with engine.connect() as conn:
        return conn.execute(select(template_current.c.version).where(template_current.c.org_id == ORG)).scalar_one()


def _pa_until_approval(client, headers, worker, engine, ref, extra=""):
    chat(client, headers, ADMIN, PA, f"PA {ref}{extra}")
    processed = worker.poll_once()
    assert processed.status == "waiting_human", processed
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(ADMIN)).json()
    assert run["wait_reason"] == "approval"
    return processed, run["proposal_id"]


def test_pa_template_update_always_waits_for_admin_then_applies_and_notes_ticket(flow, engine):
    client, headers, worker, classifier = flow
    payload, _ = file_ticket(client, headers, worker, engine)
    ref = payload["created"]
    number = int(ref[2:])
    TicketModel.results = []
    version = _template_version(engine)
    processed, proposal_id = _pa_until_approval(client, headers, worker, engine, ref)
    ticket_read, template_read, trace_read = TicketModel.results[:3]
    assert ticket_read.status == "ok" and json.loads(ticket_read.limitations[0])["excerpt"]["answer"]
    assert template_read.status == "ok" and f"agents/{ORCH}" in template_read.limitations[0]
    assert trace_read.status == "ok"  # tracing tắt trong test: trả trạng thái, không có nội dung
    # Chế độ Tự động (mặc định của request): bộ duyệt tự động không được gọi, phiếu chờ admin.
    assert classifier.inputs == []
    with engine.connect() as conn:
        proposal = conn.execute(select(proposals).where(proposals.c.run_id == processed.run_id)).one()
    assert proposal.action == "template_update" and proposal.auto_review is None
    view = client.get(f"/api/v1/approvals/{proposal_id}", headers=headers(ADMIN)).json()
    card = view["template_update"]
    assert card["status"] == "ok" and card["base_version"] == version and card["ticket_refs"] == [ref]
    (item,) = card["items"]
    assert (item["section"], item["id"], item["change"]) == ("agents", ORCH, "update")
    assert f"+  {NEW_INSTRUCTIONS}" in item["diff"] or f"+instructions: {NEW_INSTRUCTIONS}" in item["diff"]
    assert _template_version(engine) == version  # chưa duyệt: chưa áp
    # Người gửi ticket không duyệt được phiếu của admin.
    assert client.get(f"/api/v1/approvals/{proposal_id}", headers=headers(MANAGER)).status_code in {403, 404}
    before_bell = len(notified(engine, MANAGER, "ticket.updated"))
    approve(client, headers, ADMIN, proposal_id)
    (done,) = worker.resume_decided_runs()
    assert done.status == "succeeded", done
    applied = TicketModel.results[-1]
    assert applied.status == "ok", applied
    assert _template_version(engine) == version + 1
    with engine.connect() as conn:
        note = conn.execute(select(template_versions.c.change_note).where(
            template_versions.c.org_id == ORG, template_versions.c.version == version + 1)).scalar_one()
    assert note == f"{ref}: Sửa giờ ca sáng trong chỉ dẫn"
    agents = client.get("/api/v1/admin/template-config", headers=headers(ADMIN)).json()["content"]["agents"]
    assert next(agent for agent in agents if agent["member_id"] == ORCH)["instructions"] == NEW_INSTRUCTIONS
    ticket = client.get(f"/api/v1/tickets/{number}", headers=headers(MANAGER)).json()
    assert ticket["resolved_version"] == version + 1 and ticket["status"] == "open"  # trạng thái vẫn do admin/PA đổi
    resolution = ticket["comments"][-1]
    assert (resolution["kind"], resolution["text"], resolution["via_agent_id"]) == (
        "resolution", f"Đã xử lý ở Template v{version + 1}", PA)
    assert len(notified(engine, MANAGER, "ticket.updated")) == before_bell + 1


def test_pa_template_update_rejected_creates_no_version(flow, engine):
    client, headers, worker, _ = flow
    ref = client.post("/api/v1/tickets", headers=headers(MANAGER), json={
        "title": "Sai giờ ca", "type": "other", "description": "Giờ ca sai."}).json()["ref"]
    version = _template_version(engine)
    processed, proposal_id = _pa_until_approval(client, headers, worker, engine, ref)
    view = client.get(f"/api/v1/approvals/{proposal_id}", headers=headers(ADMIN)).json()
    decided = client.post(f"/api/v1/approvals/{proposal_id}/decisions", headers=headers(ADMIN), json={
        "proposal_revision": view["revision"], "expected_version": view["version"], "choice": "reject"})
    assert decided.status_code == 202, decided.text
    for item in worker.resume_decided_runs():
        assert item.status in {"succeeded", "waiting_human"}, item
    assert _template_version(engine) == version
    ticket = client.get(f"/api/v1/tickets/{int(ref[2:])}", headers=headers(ADMIN)).json()
    assert ticket["resolved_version"] is None and all(item["kind"] != "resolution" for item in ticket["comments"])


def test_template_update_needs_agent_configure_like_saving_by_hand(flow, engine):
    client, headers, worker, _ = flow
    seed_with_tickets(engine, admin_configures_analyst=False)
    ref = client.post("/api/v1/tickets", headers=headers(MANAGER), json={
        "title": "Analyst sai", "type": "wrong_answer", "description": "Sai số."}).json()["ref"]
    version = _template_version(engine)
    _, proposal_id = _pa_until_approval(client, headers, worker, engine, ref, " ANALYST")
    approve(client, headers, ADMIN, proposal_id)
    (done,) = worker.resume_decided_runs()
    assert done.status == "succeeded", done
    result = TicketModel.results[-1]
    assert (result.status, result.error.code) == ("error", "not_allowed"), result
    assert _template_version(engine) == version
    ticket = client.get(f"/api/v1/tickets/{int(ref[2:])}", headers=headers(ADMIN)).json()
    assert ticket["resolved_version"] is None


def test_template_update_keeps_spec_061_protections(flow, engine):
    client, *_ = flow
    services = client.app.state.services
    version = _template_version(engine)
    roles = client.get("/api/v1/admin/template-config", headers={"X-Dev-User": ADMIN}).json()["content"]["roles"]
    admin_role = next(role for role in roles if role["role_id"] == "org-admin")
    stripped = [item for item in admin_role["permissions"] if item["action"] != "role.manage"]
    fields = {"changes": json.dumps([{"section": "roles", "id": "org-admin",
                                      "content": json.dumps({"permissions": stripped})}]),
              "note": "Gỡ role.manage", "ticket_ids": ""}
    # Tự gỡ quyền quản trị của chính mình / người quản trị cuối cùng (Spec 061): bị chặn như khi tự lưu.
    with pytest.raises((Conflict, ApiError)):
        apply_update(services, ADMIN, fields, idempotency_key=uuid.uuid4().hex, base_version=version)
    assert _template_version(engine) == version
    # Requester không giữ role.manage (MANAGER) → bị từ chối như khi tự lưu.
    simple = {"changes": json.dumps([{"section": "description", "content": "Mô tả mới"}]), "note": "x", "ticket_ids": ""}
    with pytest.raises(Denied):
        apply_update(services, MANAGER, simple, idempotency_key=uuid.uuid4().hex, base_version=version)
    # Template đã có version mới từ lúc đề xuất → không áp (đề xuất lại).
    with pytest.raises(UpdateError, match="template_changed"):
        apply_update(services, ADMIN, simple, idempotency_key=uuid.uuid4().hex, base_version=version - 1)
    assert _template_version(engine) == version


def test_template_update_checks_supervisors_when_proposed(flow, engine):
    """Đổi `supervisor_role` mà người giám sát không giữ role mới: báo model lúc đề xuất như khi tự lưu, không để thẻ
    duyệt hiện rồi áp lỗi sau khi admin duyệt."""
    from task_services.template_update import plan_update

    client, *_ = flow
    version = _template_version(engine)
    people = client.get("/api/v1/admin/template-config", headers={"X-Dev-User": ADMIN}).json()["content"]["people"]
    to_reviewer = {"section": "agents", "id": ORCH, "content": json.dumps({"supervisor_role": "reviewer"})}
    reviewer_role = {"section": "roles", "id": "reviewer", "content": json.dumps({"title": "Rà soát"})}
    reviewer_supervises = {"section": "people", "content": json.dumps({**people, "supervisors": [
        *[item for item in people["supervisors"] if item["agent"] != ORCH],
        {"agent": ORCH, "principal_id": "user-sample-reviewer-1"}]})}
    bad = [
        [to_reviewer],  # chỉ đổi agent (đường `_check_supervisor_roles` của save)
        [to_reviewer, reviewer_role],  # đổi cả role (đường `bind_people` của save)
        [reviewer_supervises],  # người giám sát mới không giữ role ops-manager
    ]
    for changes in bad:
        with pytest.raises(UpdateError, match="không giữ role"):
            plan_update(engine, ORG, _lifecycle_fields(*changes))
    # Đổi role giám sát cùng người giám sát giữ role mới: hợp lệ, có thẻ duyệt.
    plan = plan_update(engine, ORG, _lifecycle_fields(to_reviewer, reviewer_supervises))
    assert {item["section"] for item in plan.items} == {"agents", "people"}
    assert _template_version(engine) == version


def test_trace_read_needs_admin_view_and_ticket_tools_need_ticket_rights(flow):
    client, *_ = flow
    services = client.app.state.services
    with pytest.raises(Denied):
        _trace_text(services, MANAGER, "run-khong-co")
    tickets = TicketServices(services)
    with pytest.raises(Denied):
        tickets.listing(REVIEWER)
    assert tickets.capabilities(MANAGER) == {"can_create": True, "can_manage": False}
    assert tickets.capabilities(ADMIN)["can_manage"] is True


def _lifecycle_fields(*changes, note="Vòng đời agent"):
    return {"changes": json.dumps(list(changes)), "note": note, "ticket_ids": ""}


NEW_AGENT = {"section": "agents", "id": "helper-new", "op": "create", "content": json.dumps({
    "display_name": "Trợ lý mới", "position": "Hỗ trợ ca", "instructions": "Trả lời ngắn gọn, nêu rõ khi thiếu dữ liệu.",
    "supervisor_role": "org-admin"})}


def test_template_update_agent_lifecycle_create_disable_enable_with_diff_card(flow, engine):
    from task_services.template_update import plan_update

    client, *_ = flow
    services = client.app.state.services
    version = _template_version(engine)

    # Thẻ duyệt có diff của agent mới (dựng lúc đề xuất, chưa đổi gì).
    plan = plan_update(engine, ORG, _lifecycle_fields(NEW_AGENT))
    assert [(item["section"], item["id"], item["change"]) for item in plan.items] == [("agents", "helper-new", "create")]
    assert "+display_name: Trợ lý mới" in plan.items[0]["diff"] and plan.preview()["agent_ops"] == ["create helper-new"]
    assert _template_version(engine) == version

    receipt = apply_update(services, ADMIN, _lifecycle_fields(NEW_AGENT), idempotency_key=uuid.uuid4().hex, base_version=version)
    assert receipt["agent_ops"] == [{"op": "create", "id": "helper-new", "template_version": version + 1}]
    assert receipt["template_version"] == version + 1 and _template_version(engine) == version + 1
    agents = {item["agent_id"]: item for item in client.get("/api/v1/agents", headers={"X-Dev-User": ADMIN}).json()["items"]}
    assert agents["helper-new"]["disabled"] is False

    disable = _lifecycle_fields({"section": "agents", "id": "helper-new", "op": "disable"})
    receipt = apply_update(services, ADMIN, disable, idempotency_key=uuid.uuid4().hex, base_version=version + 1)
    assert receipt["agent_ops"][0]["op"] == "disable" and _template_version(engine) == version + 2
    agents = {item["agent_id"]: item for item in client.get("/api/v1/agents", headers={"X-Dev-User": ADMIN}).json()["items"]}
    assert agents["helper-new"]["disabled"] is True
    with pytest.raises(UpdateError, match="đã tắt"):  # tắt lần nữa: báo ngay lúc đề xuất
        plan_update(engine, ORG, disable)

    enable = _lifecycle_fields({"section": "agents", "id": "helper-new", "op": "enable"})
    apply_update(services, ADMIN, enable, idempotency_key=uuid.uuid4().hex, base_version=version + 2)
    agents = {item["agent_id"]: item for item in client.get("/api/v1/agents", headers={"X-Dev-User": ADMIN}).json()["items"]}
    assert agents["helper-new"]["disabled"] is False and _template_version(engine) == version + 3


def test_template_update_agent_lifecycle_is_checked_when_proposed_and_by_the_same_rights_when_applied(flow, engine):
    from task_services.template_update import plan_update

    client, *_ = flow
    services = client.app.state.services
    version = _template_version(engine)
    # Id riêng: test tạo/tắt/bật ở trên đã dùng helper-new (principal còn lại → "đã được dùng").
    new_agent = {**NEW_AGENT, "id": "helper-check"}
    bad = [
        (_lifecycle_fields({**new_agent, "id": ORCH}), "đã tồn tại"),
        # Id trùng principal có sẵn (người, hoặc agent cũ đã gỡ khỏi Template): áp sẽ 409 sau khi duyệt → báo lúc đề xuất.
        (_lifecycle_fields({**new_agent, "id": MANAGER}), "đã được dùng"),
        (_lifecycle_fields({"section": "agents", "id": "ghost", "op": "disable"}), "không tồn tại"),
        (_lifecycle_fields({**new_agent, "content": json.dumps({"display_name": "Thiếu nhiều trường"})}), "helper-check"),
        (_lifecycle_fields({"section": "skills", "id": "x", "op": "create", "content": "{}"}), "section agents"),
        (_lifecycle_fields(new_agent, {"section": "agents", "id": "helper-check", "op": "disable"}), "một thao tác"),
        (_lifecycle_fields(new_agent, {"section": "agents", "id": "helper-check", "content": json.dumps({"position": "x"})}),
         "lần lượt"),
    ]
    for fields, message in bad:
        with pytest.raises(UpdateError, match=message):
            plan_update(engine, ORG, fields)
    # Quyền là của requester: thiếu agent.create / agent.configure thì bị từ chối như khi tạo, tắt tay ở màn Agents.
    with pytest.raises(Denied):
        apply_update(services, MANAGER, _lifecycle_fields({**new_agent, "id": "helper-denied"}),
                     idempotency_key=uuid.uuid4().hex, base_version=version)
    with pytest.raises(Denied):
        apply_update(services, MANAGER, _lifecycle_fields({"section": "agents", "id": ANALYST, "op": "disable"}),
                     idempotency_key=uuid.uuid4().hex, base_version=version)
    assert _template_version(engine) == version
