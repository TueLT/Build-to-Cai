"""Ticket + trợ lý quản trị (Spec 065) trên PostgreSQL + HTTP + runner thật, model scripted, dữ liệu tổng hợp.

`_sample` + built-in ticket bind trong test (không sửa fixture): `sample-orchestrator` (vai A01) bind `ticket_create`,
`ticket_list`, `ticket_comment`; `policy-reader` (vai PA trong test) bind `ticket_list`, `ticket_read`, `ticket_comment`,
`ticket_update_status`, `template_read`, `trace_read`, `template_update`. `ops-manager`/`area-director` có `ticket.create`,
`org-admin` có `ticket.manage`. Kiểm (acceptance 1–9 phần backend):

- A01 dựng bản nháp (preview) rồi tạo ticket `T-n` với trích đoạn đúng câu hỏi/câu trả lời/tên tool của yêu cầu trước;
  admin nhận chuông `ticket.created`;
- chỉ người gửi và `ticket.manage` thấy ticket (API 404 với người khác có `ticket.create`, 403 khi không có quyền ticket);
- A01 trả lời trạng thái + bình luận mới nhất bằng `ticket_list`;
- PA: `ticket_read` + `template_read` (file agent) + `trace_read` → `template_update` (edit theo file, Spec 090) → thẻ duyệt
  có diff theo file, ở chế độ Tự động vẫn chờ
  admin (bộ duyệt tự động không được gọi) → duyệt → Template version mới với note "T-n: …", bình luận "Đã xử lý ở Template
  vN", `resolved_version`; từ chối → không có version mới;
- admin thiếu `agent.configure` trên agent bị sửa → áp bị từ chối như khi tự lưu; bảo vệ "tự gỡ role.manage" của Spec 061;
- bình luận/đổi trạng thái → phía bên kia nhận chuông, bình luận của agent ghi `via_agent_id`;
- `trace_read` cần `admin.view`;
- Spec 090: onboard cả team (role + người + agent + phòng) = một thẻ, một version; lỗi lúc áp không ghi gì; tạo/tắt/bật agent
  bằng file agent; proposal dạng cũ không áp được.
- Spec 095: role được `agent.execute` mà chưa đọc được corpus của agent → thẻ duyệt có cảnh báo (chỉ khoảng hở mới, không
  khi cấp luôn `readers`), không chặn duyệt; kết quả đã áp trả model một câu nêu khoảng hở.
"""

import json
import re
import uuid

import pytest
import yaml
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
                     ToolRequestOutcome(tool="template_read", platform_query={"path": f"agents/{agent_id}.yaml"})]
            if len(results) < len(steps):
                return steps[len(results)]
            excerpt = json.loads(results[0].limitations[0])["excerpt"]
            if len(results) == len(steps):
                record.extend(results)
                if excerpt:  # ticket từ hội thoại: xem cấu trúc run nguồn
                    return ToolRequestOutcome(tool="trace_read", platform_query={"run": excerpt["run_id"]})
            else:
                record.append(results[-1])
            # Thay khối instructions (khóa cuối của file agent) đúng như text template_read trả.
            text = results[1].limitations[0].split("\n", 1)[1]
            old = text[text.index("instructions:"):]
            return HumanRequestOutcome.model_validate({"wait_reason": "approval", "proposal": template_update_proposal({
                "edits": [{"path": f"agents/{agent_id}.yaml", "old_str": old,
                           "new_str": f"instructions: {NEW_INSTRUCTIONS}\n"}],
                "note": "Sửa giờ ca sáng trong chỉ dẫn", "ticket_ids": [ref]})})
        if "PA GRANT" in objective:  # Spec 095: cho area-director chạy policy-reader (chưa là reader của stock-policy)
            done = [item for item in results if item.tool_id == "template_update"]
            if done:
                record.append(done[-1])
                return FinalOutcome(summary="Đã áp.")
            if not results:
                return ToolRequestOutcome(tool="template_read", platform_query={"path": "roles.yaml"})
            text = results[0].limitations[0].split("\n", 1)[1]
            return HumanRequestOutcome.model_validate({"wait_reason": "approval", "proposal": template_update_proposal({
                "edits": [_grant(text, "area-director", READER)], "note": "Cho Giám đốc khu vực dùng policy-reader"})})
        return FinalOutcome(summary="Không có việc.")


def _yaml_edit(text: str, path: str, change) -> dict:
    """Edit thay cả file YAML (nguyên văn như template_read trả) bằng bản đã sửa."""
    data = yaml.safe_load(text)
    change(data)
    return {"path": path, "old_str": text, "new_str": yaml.safe_dump(data, allow_unicode=True, sort_keys=False)}


def _grant(text: str, role_id: str, agent_id: str) -> dict:
    """`roles.yaml`: thêm `agent.execute` trên agent cho role."""
    def change(data):
        role = next(item for item in data["roles"] if item["role_id"] == role_id)
        role.setdefault("permissions", []).append({"action": "agent.execute", "resource": f"agent:{agent_id}"})
    return _yaml_edit(text, "roles.yaml", change)


def _readers(text: str, corpus_id: str, readers: list[str]) -> dict:
    """`corpora.yaml`: đặt `readers` của corpus."""
    def change(data):
        next(item for item in data["corpora"] if item["corpus_id"] == corpus_id)["readers"] = readers
    return _yaml_edit(text, "corpora.yaml", change)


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
    assert template_read.status == "ok" and template_read.limitations[0].startswith(
        f"Template v{version} — agents/{ORCH}.yaml (dòng 1–")
    assert trace_read.status == "ok"  # tracing tắt trong test: trả trạng thái, không có nội dung
    # Chế độ Tự động (mặc định của request): bộ duyệt tự động không được gọi, phiếu chờ admin.
    assert classifier.inputs == []
    with engine.connect() as conn:
        proposal = conn.execute(select(proposals).where(proposals.c.run_id == processed.run_id)).one()
    assert proposal.action == "template_update" and proposal.auto_review is None
    view = client.get(f"/api/v1/approvals/{proposal_id}", headers=headers(ADMIN)).json()
    card = view["template_update"]
    assert card["status"] == "ok" and card["base_version"] == version and card["ticket_refs"] == [ref]
    (item,) = card["files"]
    assert (item["path"], item["change"]) == (f"agents/{ORCH}.yaml", "update") and card["items"] == []
    assert f"+instructions: {NEW_INSTRUCTIONS}" in item["diff"]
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


def _file(services, path: str) -> str:
    """Nguyên văn một file của Template hiện hành như `template_read` trả (bỏ dòng tiêu đề)."""
    from task_services.template_update import read_file

    return read_file(services, ADMIN, path).split("\n", 1)[1]


def _fields(*edits, note="Sửa Template", tickets=""):
    return {"edits": json.dumps(list(edits)), "note": note, "ticket_ids": tickets}


def _set_disabled(text: str, value: bool) -> dict:
    if "disabled:" in text:
        line = next(item for item in text.splitlines() if item.startswith("disabled:"))
        return {"old_str": line, "new_str": f"disabled: {str(value).lower()}"}
    first = text.splitlines(keepends=True)[0]
    return {"old_str": first, "new_str": f"{first}disabled: {str(value).lower()}\n"}


def test_template_update_keeps_spec_061_protections(flow, engine):
    client, *_ = flow
    services = client.app.state.services
    version = _template_version(engine)
    # Tự gỡ quyền quản trị của chính mình / người quản trị cuối cùng (Spec 061): bị chặn như khi tự lưu.
    strip = _fields({"path": "roles.yaml", "old_str": "  - action: role.manage\n    resource: org:self\n", "new_str": ""},
                    note="Gỡ role.manage")
    with pytest.raises((Conflict, ApiError, UpdateError)):
        apply_update(services, ADMIN, strip, idempotency_key=uuid.uuid4().hex, base_version=version)
    assert _template_version(engine) == version
    # Requester không giữ role.manage (MANAGER) → bị từ chối như khi tự lưu.
    description = _file(services, "template.yaml").split("description: ", 1)[1].split("\n", 1)[0]
    simple = _fields({"path": "template.yaml", "old_str": f"description: {description}", "new_str": "description: Mô tả mới"})
    with pytest.raises(Denied):
        apply_update(services, MANAGER, simple, idempotency_key=uuid.uuid4().hex, base_version=version)
    # Template đã có version mới từ lúc đề xuất → không áp (đề xuất lại).
    with pytest.raises(UpdateError, match="template_changed"):
        apply_update(services, ADMIN, simple, idempotency_key=uuid.uuid4().hex, base_version=version - 1)
    # Spec 090 §8: proposal dạng cũ (changes theo mục) không áp được.
    old_format = {"changes": json.dumps([{"section": "description", "content": "Mô tả mới"}]), "note": "x"}
    with pytest.raises(UpdateError, match="proposal_outdated"):
        apply_update(services, ADMIN, old_format, idempotency_key=uuid.uuid4().hex, base_version=version)
    assert _template_version(engine) == version


def test_template_update_checks_supervisors_when_proposed(flow, engine):
    """Đổi `supervisor_role` mà người giám sát không giữ role mới: báo model lúc đề xuất như khi tự lưu, không để thẻ
    duyệt hiện rồi áp lỗi sau khi admin duyệt."""
    from task_services.template_update import plan_update

    client, *_ = flow
    services = client.app.state.services
    version = _template_version(engine)
    agent_text, people_text = _file(services, f"agents/{ORCH}.yaml"), _file(services, "people.yaml")
    supervisor = re.search(rf"agent: {ORCH}\n(\s+)principal_id: (\S+)\n", people_text)
    to_reviewer = {"path": f"agents/{ORCH}.yaml", "old_str": "supervisor_role: ops-manager",
                   "new_str": "supervisor_role: reviewer"}
    reviewer_role = {"path": "roles.yaml", "old_str": "  title: Chuyên viên rà soát tồn kho",
                     "new_str": "  title: Rà soát"}
    reviewer_supervises = {"path": "people.yaml", "old_str": supervisor.group(0),
                           "new_str": f"agent: {ORCH}\n{supervisor.group(1)}principal_id: user-sample-reviewer-1\n"}
    assert "supervisor_role: ops-manager" in agent_text
    bad = [
        [to_reviewer],  # chỉ đổi agent (đường `_check_supervisor_roles` của save)
        [to_reviewer, reviewer_role],  # đổi cả role (đường `bind_people` của save)
        [reviewer_supervises],  # người giám sát mới không giữ role ops-manager
    ]
    for edits in bad:
        with pytest.raises(UpdateError, match="không giữ role"):
            plan_update(engine, ORG, _fields(*edits))
    # Đổi role giám sát cùng người giám sát giữ role mới: hợp lệ, có thẻ duyệt theo file.
    plan = plan_update(engine, ORG, _fields(to_reviewer, reviewer_supervises))
    assert [(item["path"], item["change"]) for item in plan.files] == [
        (f"agents/{ORCH}.yaml", "update"), ("people.yaml", "update")]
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


NEW_AGENT_TEXT = ("member_id: helper-new\ndisplay_name: Trợ lý mới\nposition: Hỗ trợ ca\nsupervisor_role: org-admin\n"
                  "instructions: Trả lời ngắn gọn, nêu rõ khi thiếu dữ liệu.\n")


def _agent_file(agent_id: str, **fields) -> dict:
    lines = dict(line.split(": ", 1) for line in NEW_AGENT_TEXT.replace("helper-new", agent_id).splitlines())
    return {"path": f"agents/{agent_id}.yaml",
            "create": "".join(f"{key}: {value}\n" for key, value in {**lines, **fields}.items())}


def _agents(client) -> dict:
    return {item["agent_id"]: item for item in client.get("/api/v1/agents", headers={"X-Dev-User": ADMIN}).json()["items"]}


def test_template_update_agent_lifecycle_create_disable_enable_with_diff_card(flow, engine):
    from task_services.template_update import plan_update

    client, *_ = flow
    services = client.app.state.services
    version = _template_version(engine)

    # Thẻ duyệt: file agent mới + phần platform tự thêm (quyền của role quản trị, người giám sát = người tạo).
    create = _fields(_agent_file("helper-new"))
    plan = plan_update(engine, ORG, create, ADMIN)
    changes = {item["path"]: item for item in plan.files}
    assert {path: item["change"] for path, item in changes.items()} == {
        "agents/helper-new.yaml": "create", "roles.yaml": "update", "people.yaml": "update"}
    assert "+display_name: Trợ lý mới" in changes["agents/helper-new.yaml"]["diff"]
    assert "+    resource: agent:helper-new" in changes["roles.yaml"]["diff"]
    assert "agent: helper-new" in changes["people.yaml"]["diff"] and f"principal_id: {ADMIN}" in changes["people.yaml"]["diff"]
    assert plan.preview()["agents_created"] == ["helper-new"] and _template_version(engine) == version

    receipt = apply_update(services, ADMIN, create, idempotency_key=uuid.uuid4().hex, base_version=version)
    assert receipt["agents_created"] == ["helper-new"] and receipt["template_version"] == version + 1
    assert {item["path"] for item in receipt["files"]} == set(changes) and _template_version(engine) == version + 1
    assert _agents(client)["helper-new"]["disabled"] is False

    disable = _fields({"path": "agents/helper-new.yaml", **_set_disabled(_file(services, "agents/helper-new.yaml"), True)})
    assert [(item["path"], item["change"]) for item in plan_update(engine, ORG, disable, ADMIN).files] == [
        ("agents/helper-new.yaml", "disable")]
    receipt = apply_update(services, ADMIN, disable, idempotency_key=uuid.uuid4().hex, base_version=version + 1)
    assert receipt["agents_toggled"] == [{"agent_id": "helper-new", "disabled": True}]
    assert _agents(client)["helper-new"]["disabled"] is True and _template_version(engine) == version + 2
    again = _fields({"path": "agents/helper-new.yaml", **_set_disabled(_file(services, "agents/helper-new.yaml"), True)})
    with pytest.raises(UpdateError, match="no_changes"):  # tắt lần nữa: không đổi gì, báo ngay lúc đề xuất
        plan_update(engine, ORG, again, ADMIN)

    enable = _fields({"path": "agents/helper-new.yaml", **_set_disabled(_file(services, "agents/helper-new.yaml"), False)})
    apply_update(services, ADMIN, enable, idempotency_key=uuid.uuid4().hex, base_version=version + 2)
    assert _agents(client)["helper-new"]["disabled"] is False and _template_version(engine) == version + 3


def test_template_update_agent_files_are_checked_when_proposed_and_by_the_same_rights_when_applied(flow, engine):
    from task_services.template_update import plan_update

    client, *_ = flow
    services = client.app.state.services
    version = _template_version(engine)
    bad = [
        (_fields({"path": f"agents/{ORCH}.yaml", "create": "member_id: x\n"}), "path_exists"),
        # Id trùng principal có sẵn (người, hoặc agent cũ đã gỡ khỏi Template): áp sẽ 409 sau khi duyệt → báo lúc đề xuất.
        (_fields(_agent_file(MANAGER)), "đã được dùng"),
        (_fields({"path": "agents/ghost.yaml", "delete": True}), "path_not_found"),
        (_fields({"path": f"agents/{ANALYST}.yaml", "delete": True}), "agent_delete_blocked"),
        (_fields({"path": "agents/helper-check.yaml", "create": "member_id: helper-check\ndisplay_name: Thiếu\n"}),
         "agents/helper-check.yaml"),
        (_fields({"path": "agents/helper-check.yaml", "create": NEW_AGENT_TEXT}), "trùng tên file"),
        # Khóa của màn Template (Spec 061) vẫn giữ: không thêm binding tool ở đây.
        (_fields({"path": "tools.yaml", "old_str": "tools:\n", "new_str": "tools:\n- tool_id: notify\n"}),
         "tool_binding_locked"),
    ]
    for fields, message in bad:
        with pytest.raises(UpdateError, match=message):
            plan_update(engine, ORG, fields, ADMIN)
    # Quyền là của requester: thiếu role.manage thì bị từ chối như khi tự tạo, tắt ở màn Template.
    with pytest.raises(Denied):
        apply_update(services, MANAGER, _fields(_agent_file("helper-denied", supervisor_role="ops-manager")),
                     idempotency_key=uuid.uuid4().hex, base_version=version)
    text = _file(services, f"agents/{ANALYST}.yaml")
    with pytest.raises(Denied):
        apply_update(services, MANAGER, _fields({"path": f"agents/{ANALYST}.yaml", **_set_disabled(text, True)}),
                     idempotency_key=uuid.uuid4().hex, base_version=version)
    assert _template_version(engine) == version


def _onboarding(services, *, agent: str = "kho-bot", person: str = "user-sample-kho-1", agent_tools: str = "[]") -> dict:
    """Onboard tổ kho (dữ liệu tổng hợp): role mới + người mới + agent dẫn và agent con + phòng, role/phòng trỏ tới agent
    mới. Principal
    không bị xóa giữa các test nên mỗi test dùng id riêng."""
    tail = "".join(_file(services, "roles.yaml").splitlines(keepends=True)[-4:])
    return _fields(
        {"path": "roles.yaml", "old_str": tail, "new_str": tail + (
            "- role_id: kho-team\n  title: Tổ kho\n  responsibilities: Kiểm kho hằng ngày\n  reports_to: ops-manager\n"
            f"  permissions:\n  - action: agent.execute\n    resource: agent:{agent}\n  - action: agent.execute\n"
            f"    resource: agent:{agent}-con\n")},
        {"path": "people.yaml", "old_str": "supervisors:", "new_str": (
            f"- principal_id: {person}\n  display_name: Nhân viên kho (mẫu)\n  org_id: org-sample\n"
            "  role_ids:\n  - kho-team\n  reports_to: user-sample-manager\n  availability: available\nsupervisors:")},
        _agent_file(agent, tools=agent_tools),
        _agent_file(f"{agent}-con", reports_to=agent),  # agent con: platform tự thêm vào `delegates` của agent dẫn
        {"path": "rooms.yaml", "create": (
            f"rooms:\n- id: phong-kho\n  name: Phòng tổ kho\n  roles:\n  - kho-team\n  agents:\n  - {agent}\n"
            f"  - {agent}-con\n  lead: {agent}\n")},
        note="Onboard tổ kho")


def test_onboarding_a_team_is_one_card_and_one_version(flow, engine):
    """Spec 090 AC: role, người, agent, phòng trỏ tới agent mới trong một đề xuất → một thẻ, một version."""
    from task_services.template_update import plan_update

    client, *_ = flow
    services = client.app.state.services
    version = _template_version(engine)
    fields = _onboarding(services)
    plan = plan_update(engine, ORG, fields, ADMIN)
    assert {item["path"]: item["change"] for item in plan.files} == {
        "roles.yaml": "update", "people.yaml": "update", "agents/kho-bot.yaml": "create",
        "agents/kho-bot-con.yaml": "create", "rooms.yaml": "add"}
    assert "+- kho-bot-con" in "".join(item["diff"] for item in plan.files if item["path"] == "agents/kho-bot.yaml")
    receipt = apply_update(services, ADMIN, fields, idempotency_key=uuid.uuid4().hex, base_version=version)
    assert receipt["agents_created"] == ["kho-bot", "kho-bot-con"]
    assert receipt["template_version"] == version + 1 and _template_version(engine) == version + 1
    content = client.get("/api/v1/admin/template-config", headers={"X-Dev-User": ADMIN}).json()["content"]
    assert [room["id"] for room in content["rooms"]] == ["phong-kho"]
    assert "kho-team" in {role["role_id"] for role in content["roles"]}
    assert "user-sample-kho-1" in {person["principal_id"] for person in content["people"]["people"]}
    supervisors = {item["agent"]: item["principal_id"] for item in content["people"]["supervisors"]}
    assert supervisors["kho-bot"] == supervisors["kho-bot-con"] == ADMIN
    lead = next(agent for agent in content["agents"] if agent["member_id"] == "kho-bot")
    assert lead["delegates"] == ["kho-bot-con"]
    agents = _agents(client)
    assert agents["kho-bot"]["disabled"] is False and agents["kho-bot-con"]["disabled"] is False
    with engine.connect() as conn:
        note = conn.execute(select(template_versions.c.change_note).where(
            template_versions.c.org_id == ORG, template_versions.c.version == version + 1)).scalar_one()
    assert note == "Onboard tổ kho"


@pytest.mark.usefixtures("legacy_knowledge")  # Spec 176: cảnh báo corpus chỉ còn ở kho tri thức legacy
def test_card_warns_when_a_role_can_run_an_agent_but_not_read_its_corpus(flow, engine):
    """Spec 095 AC1, AC5: PA cho area-director chạy policy-reader (corpus stock-policy, area-director không là reader) →
    thẻ duyệt có đúng một cảnh báo; duyệt vẫn áp như cũ và kết quả trả model một câu nêu khoảng hở."""
    client, headers, worker, _ = flow
    TicketModel.results = []
    version = _template_version(engine)
    chat(client, headers, ADMIN, PA, "PA GRANT")
    processed = worker.poll_once()
    assert processed.status == "waiting_human", processed
    proposal_id = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(ADMIN)).json()["proposal_id"]
    card = client.get(f"/api/v1/approvals/{proposal_id}", headers=headers(ADMIN)).json()["template_update"]
    assert card["status"] == "ok" and [item["path"] for item in card["files"]] == ["roles.yaml"]
    (warning,) = card["access_warnings"]
    assert (warning["role_id"], warning["role_title"], warning["agent_id"], warning["corpus_id"]) == (
        "area-director", "Giám đốc khu vực", READER, "stock-policy")
    assert warning["agent_name"] and warning["corpus_description"].startswith("Quy định kho")
    approve(client, headers, ADMIN, proposal_id)
    (done,) = worker.resume_decided_runs()
    assert done.status == "succeeded", done
    applied = TicketModel.results[-1]
    assert applied.status == "ok", applied
    assert _template_version(engine) == version + 1
    assert json.loads(applied.limitations[0].split(": ", 1)[1])["status"] == "applied"
    assert applied.limitations[1].startswith("Cảnh báo quyền") and "role area-director" in applied.limitations[1]
    assert "corpus stock-policy" in applied.limitations[1] and "readers" in applied.limitations[1]


@pytest.mark.usefixtures("legacy_knowledge")
def test_access_warnings_report_only_new_gaps_and_none_when_readers_are_granted_too(flow, engine):
    """Spec 095 AC2, AC3: cấp luôn `readers` trong cùng đề xuất → không cảnh báo; khoảng hở đã có ở version hiện hành
    không báo lại (sửa khác không cảnh báo, khoảng hở mới chỉ báo cái mới); đề xuất không cảnh báo thì preview không có
    khóa `access_warnings`."""
    from task_services.template_update import plan_update

    client, *_ = flow
    services = client.app.state.services
    version = _template_version(engine)
    roles, corpora = _file(services, "roles.yaml"), _file(services, "corpora.yaml")
    grant = _grant(roles, "area-director", READER)
    with_readers = _readers(corpora, "stock-policy", ["ops-manager", "reviewer", "org-admin", "area-director"])
    assert "access_warnings" not in plan_update(engine, ORG, _fields(grant, with_readers), ADMIN).preview()
    receipt = apply_update(services, ADMIN, _fields(grant), idempotency_key=uuid.uuid4().hex, base_version=version)
    assert [(item["role_id"], item["corpus_id"]) for item in receipt["access_warnings"]] == [
        ("area-director", "stock-policy")]
    agent = _file(services, f"agents/{ORCH}.yaml")
    old = agent[agent.index("instructions:"):]
    unrelated = {"path": f"agents/{ORCH}.yaml", "old_str": old, "new_str": f"instructions: {NEW_INSTRUCTIONS}\n"}
    assert plan_update(engine, ORG, _fields(unrelated), ADMIN).access_warnings == []
    # Bớt ops-manager khỏi readers: chỉ khoảng hở mới của ops-manager, không lặp lại area-director.
    fewer = _readers(_file(services, "corpora.yaml"), "stock-policy", ["reviewer", "org-admin"])
    plan = plan_update(engine, ORG, _fields(fewer), ADMIN)
    assert [(item["role_id"], item["agent_id"], item["corpus_id"]) for item in plan.preview()["access_warnings"]] == [
        ("ops-manager", READER, "stock-policy")]


def test_no_corpus_access_warning_once_knowledge_is_unwired(flow, engine):
    """Spec 176: kho tri thức đã tháo; cho role chạy agent có `corpora` (version cũ) không còn cảnh báo `readers`."""
    from task_services.template_update import plan_update

    client, *_ = flow
    grant = _grant(_file(client.app.state.services, "roles.yaml"), "area-director", READER)
    assert "access_warnings" not in plan_update(engine, ORG, _fields(grant), ADMIN).preview()


def test_failed_apply_writes_nothing(flow, engine):
    """Spec 090 §5: kiểm không tăng quyền chạy lúc áp; một agent bị từ chối thì cả đề xuất (role, người, agent khác) không
    ghi gì — không version, không principal."""
    from persistence.schema import principals

    client, *_ = flow
    services = client.app.state.services
    version = _template_version(engine)
    # plan_update không agent nào admin chạy được có → `tool_not_held` khi áp.
    fields = _onboarding(services, agent="kho-bot-2", person="user-sample-kho-2", agent_tools="[plan_update]")
    with pytest.raises(Denied, match="tool_not_held"):
        apply_update(services, ADMIN, fields, idempotency_key=uuid.uuid4().hex, base_version=version)
    assert _template_version(engine) == version
    with engine.connect() as conn:
        assert conn.execute(select(principals.c.principal_id).where(
            principals.c.org_id == ORG,
            principals.c.principal_id.in_(["kho-bot-2", "kho-bot-2-con", "user-sample-kho-2"]))).all() == []
