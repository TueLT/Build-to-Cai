"""Đặt lịch họp qua Google Calendar cá nhân (Spec 057 §3–§5) trên PostgreSQL + HTTP + runner thật + MCP server Google
chế độ fake.

Template = `_sample_b` + binding `calendar_find_free_slots` (platform, mục danh mục `google-personal`) + tool lịch cá nhân
`personal_calendar_*` (`account: user`, Spec 032) + effect `meeting_create|meeting_update` (`kind: tool`,
`attendee_field: attendees`) cho kb-researcher (tên trung tính, không phải Template GSM). Luồng: requester nhờ agent →
`calendar_find_free_slots` chỉ hỏi khối bận của requester + người đã cho phép và đã kết nối (test kiểm danh sách subject gửi
đi, kết quả không có khối bận của ai) → agent đề xuất effect tạo sự kiện → thẻ duyệt có tên người được mời + Meet →
requester duyệt → sự kiện trên lịch fake của requester có link Meet, `sendUpdates=all`. Người ngoài org → trả model sửa
`attendee_not_in_org`; gỡ liên kết sau khi duyệt → effect `failed` `attendee_not_in_org`; dời sự kiện người khác tổ chức →
`not_organizer`. Model scripted, email `*.example.test`; không gọi Google.
"""

import json
import shutil
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, func, insert, select, update

from harness.coordination import runner
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, EffectPayload, FinalOutcome, HumanRequestOutcome, MeetingQuery, ProposalDraft,
    ToolRequestOutcome,
)
from integrations import meeting_time
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import (
    audit_events, effects, google_identities, runs, template_current, turn_requests, user_preferences,
)
from tests.template_fixtures import load_template_dir
from template.people import bind_people, load_people_file
from template.store import TemplateStore
from tests.template_fixtures import FIXTURE_TEMPLATES
from test_effect_routing import (  # noqa: F401  (fixture `api`)
    DESK_DEPUTY, DESK_HEAD, KB_RESEARCHER, OPS_LEAD, ORG_B, PEOPLE, REPO, TRIAGE, api, approve, seed_template,
    start_chat, worker_for,
)
from tests.db_support import personal_accounts_allowed, set_approval_mode
from tests.mcp_support import GOOGLE_TOKEN_ENV, link_fake_account, use_directory

VN = ZoneInfo("Asia/Ho_Chi_Minh")
NOW = datetime(2026, 10, 5, 8, 0, tzinfo=VN)  # thứ Hai
EMAILS = {DESK_HEAD: "desk-head.s057@example.test", DESK_DEPUTY: "desk-deputy.s057@example.test",
          OPS_LEAD: "ops-lead.s057@example.test"}
PERSONAL = {"auth_ref": f"env:{GOOGLE_TOKEN_ENV}", "user_oauth": True, "risk_tier": "RX", "allow_write": True}

MEETING_TOOLS = """
  - tool_id: calendar_find_free_slots
    description: Tìm khung giờ trống chung với đồng nghiệp trong org
    params: {calendar_connector: "directory:google-personal"}
  - tool_id: personal_calendar_create_event
    description: Tạo sự kiện họp trên lịch của người yêu cầu
    connector: mcp
    params: {server_ref: "directory:google-personal", remote_tool: personal_calendar_create_event, auth_ref: "env:CAI_GOOGLE_MCP_SHARED_TOKEN", risk_tier: W, account: user}
  - tool_id: personal_calendar_update_event
    description: Dời sự kiện họp do người yêu cầu tổ chức
    connector: mcp
    params: {server_ref: "directory:google-personal", remote_tool: personal_calendar_update_event, auth_ref: "env:CAI_GOOGLE_MCP_SHARED_TOKEN", risk_tier: X, account: user}
"""
MEETING_EFFECTS = """
  - effect_type: meeting_create
    kind: tool
    tool: personal_calendar_create_event
    requires_approval: true
    always_ask_human: true
    attendee_field: attendees
    description: Tạo sự kiện họp và mời đồng nghiệp trong org
  - effect_type: meeting_update
    kind: tool
    tool: personal_calendar_update_event
    requires_approval: true
    always_ask_human: true
    attendee_field: attendees
    description: Dời sự kiện họp do người yêu cầu tổ chức
"""


def meeting_template(tmp_path):
    directory = tmp_path / "_sample_b_meetings"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample_b", directory)
    with open(directory / "tools.yaml", "a", encoding="utf-8") as tools:
        tools.write(MEETING_TOOLS)
    with open(directory / "effects.yaml", "a", encoding="utf-8") as effects_file:
        effects_file.write(MEETING_EFFECTS)
    agent = directory / "agents" / "kb-researcher.yaml"
    text = agent.read_text(encoding="utf-8")
    text = text.replace("tools: [knowledge_search, ticket_lookup]",
                        "tools: [knowledge_search, ticket_lookup, calendar_find_free_slots]")
    text = text.replace("effects: [update_ticket_status]",
                        "effects: [update_ticket_status, meeting_create, meeting_update]")
    agent.write_text(text, encoding="utf-8")
    return load_template_dir(directory)


def event_fields(**changes):
    return {"summary": "Họp rà soát ticket", "start": "2026-10-05T11:00:00+07:00", "end": "2026-10-05T11:30:00+07:00",
            "calendar_id": "", "description": "Rà soát ticket tồn (tổng hợp)", "location": "",
            "attendees": json.dumps([EMAILS[DESK_DEPUTY], EMAILS[OPS_LEAD]]), "timezone": "Asia/Ho_Chi_Minh",
            "add_meet_link": True} | changes


class MeetingModel:
    """Tìm giờ → đề xuất effect (`script` lần lượt) → có kết quả effect thì trả lời."""

    contexts: list = []
    script: list = []

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        if c.agent_id == TRIAGE:
            # Agent điều phối giao "đặt họp…" cho agent đặt lịch (như A01 → Lịch họp của Template GSM).
            if c.child_results:
                return FinalOutcome(summary="Đã nhờ agent đặt lịch xử lý cuộc họp (tổng hợp).")
            return DelegateOutcome(assignments=[DelegationRequest(
                delegation_key="meeting", target_agent_id=KB_RESEARCHER, allowed_scope_ref="ignored",
                objective="Đặt họp 30 phút với phó bàn dịch vụ và trưởng vận hành (tổng hợp).")])
        if any(r.tool_id.startswith("personal_calendar") for r in c.tool_results):
            result = c.tool_results[-1]
            return FinalOutcome(summary=f"Kết quả: {result.status} ({result.error.message if result.error else 'ok'})")
        if not c.tool_results:
            return ToolRequestOutcome(tool="calendar_find_free_slots", meeting_query=MeetingQuery(
                attendee_ids=[DESK_DEPUTY, OPS_LEAD, "user-khong-co"], duration_minutes=30))
        action, fields = type(self).script.pop(0)
        return HumanRequestOutcome(wait_reason="approval", proposal=ProposalDraft(
            action=action, recipient_ref="tool:x", payload=EffectPayload(
                title="Họp rà soát ticket", summary="Mời phó bàn dịch vụ và trưởng vận hành (tổng hợp).",
                fields=fields)))


@pytest.fixture
def flow(api, engine, database_url, monkeypatch, tmp_path, google_fake_server, mcp_fixture_server):
    client, headers = api
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url,
                                          "google-workspace": google_fake_server.url,
                                          "google-personal": google_fake_server.url}, **{"google-personal": PERSONAL})
    fake = google_fake_server.workspace
    for subject in EMAILS:
        assert link_fake_account(google_fake_server, ORG_B, subject=subject, hint="google-personal").status_code == 303
        fake.backend_for(ORG_B, subject).reset()
    # Phó bàn dịch vụ bận 10:00–11:00; trưởng vận hành (đã tắt chia sẻ) bận 11:00–12:00 — không được xét.
    fake.backend_for(ORG_B, DESK_DEPUTY).calendars.add_event("primary", {
        "id": "evt-deputy", "summary": "Riêng tư", "start": {"dateTime": "2026-10-05T10:00:00+07:00"},
        "end": {"dateTime": "2026-10-05T11:00:00+07:00"}})
    fake.backend_for(ORG_B, OPS_LEAD).calendars.add_event("primary", {
        "id": "evt-ops", "summary": "Riêng tư", "start": {"dateTime": "2026-10-05T11:00:00+07:00"},
        "end": {"dateTime": "2026-10-05T12:00:00+07:00"}})
    template = meeting_template(tmp_path)
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(template_current.c.org_id == ORG_B)).first()
        before = conn.execute(select(func.coalesce(func.max(turn_requests.c.created_seq), 0))).scalar_one()
    TemplateStore(engine).seed(template, bind_people(load_people_file(PEOPLE), template), created_by="test",
                               force_new_version=seeded is not None)
    with engine.begin() as conn:
        conn.execute(delete(google_identities).where(google_identities.c.org_id == ORG_B))
        conn.execute(insert(google_identities), [{"org_id": ORG_B, "principal_id": principal, "email": email,
                                                  "updated_by": "test"} for principal, email in EMAILS.items()])
    set_approval_mode(engine, ORG_B, OPS_LEAD, None)
    with engine.begin() as conn:
        conn.execute(insert(user_preferences).values(
            org_id=ORG_B, principal_id=OPS_LEAD, approval_mode="auto", calendar_freebusy_shared=False))
    asked: list[list[str]] = []
    original = meeting_time.freebusy

    def recording(entry, org, subjects, **kwargs):
        asked.append(list(subjects))
        return original(entry, org, subjects, **kwargs)

    monkeypatch.setattr(meeting_time, "freebusy", recording)
    monkeypatch.setattr(meeting_time, "current_time", lambda: NOW)
    MeetingModel.contexts, MeetingModel.script = [], []
    monkeypatch.setattr(runner, "OpenAIModelPort", MeetingModel)
    # Luồng trước Spec 164: mọi người đã cho agent dùng lịch cá nhân của mình (thẻ "Cho phép" ở test của Spec 164).
    with personal_accounts_allowed(engine, ORG_B, list(EMAILS), "google-personal"), \
            postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG_B), fake, asked
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.created_seq > before,
                                                 turn_requests.c.status.in_(("failed", "queued", "active")))
                     .values(status="cancelled"))
        conn.execute(delete(google_identities).where(google_identities.c.org_id == ORG_B))
    set_approval_mode(engine, ORG_B, OPS_LEAD, None)
    for subject in EMAILS:
        if (data := fake.user_data(ORG_B, subject)) is not None:
            data.reset()
        fake.manager.disconnect(ORG_B, subject)
    seed_template(engine, "_sample_b", ORG_B)


def to_approval(client, headers, worker):
    start_chat(client, headers, DESK_HEAD, KB_RESEARCHER, "Đặt họp 30 phút với phó bàn dịch vụ và trưởng vận hành.")
    processed = worker.poll_once()
    assert processed.status == "waiting_human", processed
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(DESK_HEAD)).json()
    assert run["wait_reason"] == "approval", run
    return run


def effect_row(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(select(effects).where(effects.c.run_id == run_id)).mappings().one_or_none()


def meeting_result(context) -> dict:
    (result,) = [r for r in context.tool_results if r.tool_id == "calendar_find_free_slots"]
    assert result.status == "ok", result
    return json.loads(result.limitations[0])


def test_meeting_is_found_proposed_approved_and_created_with_meet(flow, engine):
    client, headers, worker, fake, asked = flow
    MeetingModel.script = [("meeting_create", event_fields())]
    run = to_approval(client, headers, worker)
    # Chỉ hỏi khối bận của requester + người đã cho phép và đã kết nối (trưởng vận hành tắt chia sẻ).
    assert asked == [[DESK_HEAD, DESK_DEPUTY]]
    found = meeting_result(MeetingModel.contexts[1])
    assert [slot["start"] for slot in found["slots"]] == [
        "2026-10-05T09:30:00+07:00", "2026-10-05T11:00:00+07:00", "2026-10-05T11:30:00+07:00",
        "2026-10-05T12:00:00+07:00", "2026-10-05T12:30:00+07:00"]
    assert found["requester_availability_known"] is True and found["now"] == "2026-10-05T08:00+07:00"
    assert {a["principal_id"]: (a["email"], a["availability_known"]) for a in found["attendees"]} == {
        DESK_DEPUTY: (EMAILS[DESK_DEPUTY], True), OPS_LEAD: (EMAILS[OPS_LEAD], False)}
    assert found["not_invitable"] == [{"principal_id": "user-khong-co", "reason": "not_in_org"}]
    assert "Trưởng nhóm vận hành" in " ".join(found["notes"])
    # Không lộ khối bận/nội dung lịch của ai qua model.
    text = json.dumps(found, ensure_ascii=False)
    assert "Riêng tư" not in text and "busy" not in text and "evt-" not in text
    first = MeetingModel.contexts[0]
    assert {m.principal_id for m in first.members if "invitee" in m.relations} == {DESK_DEPUTY, OPS_LEAD}
    with engine.connect() as conn:
        audit = conn.execute(select(audit_events).where(audit_events.c.event == "calendar.freebusy_checked")
                             .order_by(audit_events.c.created_seq.desc())).mappings().first()
    assert (audit["actor_id"], audit["reason_code"]) == (DESK_HEAD, "subjects_2")

    view = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(DESK_HEAD)).json()
    meeting = view["tool_effect"]["meeting"]
    assert (meeting["timezone"], meeting["add_meet_link"]) == ("Asia/Ho_Chi_Minh", True)
    assert [(i["email"], i["principal_id"], i["display_name"]) for i in meeting["invitees"]] == [
        (EMAILS[DESK_DEPUTY], DESK_DEPUTY, "Quản lý bàn dịch vụ phó"),
        (EMAILS[OPS_LEAD], OPS_LEAD, "Trưởng nhóm vận hành")]
    assert view["tool_effect"]["connector_id"] == "google-personal"

    # Spec 164 §5: việc ghi bằng tài khoản riêng chỉ chính chủ tài khoản (initiator = approver) duyệt; người khác 403.
    for other in (DESK_DEPUTY, OPS_LEAD):
        denied = client.post(f"/api/v1/approvals/{run['proposal_id']}/decisions", headers=headers(other), json={
            "proposal_revision": view["revision"], "expected_version": view["version"], "choice": "approve"})
        assert denied.status_code == 403 and "actor_not_approver" in denied.json()["message"], denied.text
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    (done,) = worker.resume_decided_runs()
    assert done.status == "succeeded", done
    assert effect_row(engine, run["run_id"])["status"] == "succeeded"
    calendar = fake.backend_for(ORG_B, DESK_HEAD).calendars
    (created,) = [e for e in calendar.events("primary", None, None, 50) if e["summary"] == "Họp rà soát ticket"]
    assert created["meet_link"].startswith("https://meet.example.invalid/")
    assert created["attendees"] == [EMAILS[DESK_DEPUTY], EMAILS[OPS_LEAD]]
    assert calendar.notifications[-1] == ("insert", "primary", "all")
    # Lịch của người được mời không bị ghi bằng token của họ (Google gửi lời mời theo email).
    assert not fake.backend_for(ORG_B, DESK_DEPUTY).calendars.notifications


def test_outsider_is_repaired_and_unlinked_invitee_blocks_effect(flow, engine):
    client, headers, worker, fake, _ = flow
    outsider = json.dumps([EMAILS[DESK_DEPUTY], "nguoi-ngoai@example.test"])
    MeetingModel.script = [("meeting_create", event_fields(attendees=outsider)), ("meeting_create", event_fields())]
    run = to_approval(client, headers, worker)
    assert any("attendee_not_in_org" in (c.feedback or "") for c in MeetingModel.contexts)
    # Người được mời bị gỡ liên kết sau khi duyệt đề xuất: platform chặn trước khi gọi tool.
    with engine.begin() as conn:
        conn.execute(delete(google_identities).where(google_identities.c.principal_id == OPS_LEAD))
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    worker.resume_decided_runs()
    row = effect_row(engine, run["run_id"])
    assert (row["status"], row["failure_code"]) == ("failed", "attendee_not_in_org")
    assert not fake.backend_for(ORG_B, DESK_HEAD).calendars.notifications


def test_moving_an_event_organized_by_someone_else_fails_not_organizer(flow, engine):
    client, headers, worker, fake, _ = flow
    fake.backend_for(ORG_B, DESK_HEAD).calendars.add_event("primary", {
        "id": "evt-invited", "summary": "Họp do người khác tổ chức", "organizer": {"email": "boss@example.test"},
        "start": {"dateTime": "2026-10-06T09:30:00+07:00"}, "end": {"dateTime": "2026-10-06T10:00:00+07:00"}})
    MeetingModel.script = [("meeting_update", {
        "event_id": "evt-invited", "calendar_id": "", "summary": "", "start": "2026-10-06T14:00:00+07:00",
        "end": "2026-10-06T14:30:00+07:00", "description": "", "location": "", "attendees": "", "timezone": ""})]
    run = to_approval(client, headers, worker)
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    (done,) = worker.resume_decided_runs()
    assert done.status == "succeeded", done  # run không chết: agent được báo lỗi
    row = effect_row(engine, run["run_id"])
    assert (row["status"], row["failure_code"]) == ("failed", "tool_error")
    error = MeetingModel.contexts[-1].tool_results[-1].error
    assert "not_organizer" in error.message
    assert not fake.backend_for(ORG_B, DESK_HEAD).calendars.notifications


def test_coordinator_delegates_meeting_and_child_uses_requester_calendar(flow, engine):
    """Acceptance 7 (dạng chung): agent điều phối giao việc đặt họp cho agent đặt lịch; run con chạy dưới quyền và
    tài khoản Google của requester (initiator), phiếu duyệt thuộc run con, duyệt → sự kiện trên lịch requester."""
    client, headers, worker, fake, asked = flow
    MeetingModel.script = [("meeting_create", event_fields())]
    start_chat(client, headers, DESK_HEAD, TRIAGE, "Đặt giúp tôi cuộc họp 30 phút với phó bàn dịch vụ.")
    root = worker.poll_once()
    assert root.status == "waiting_children", root  # run con chạy ngay trong lượt của run gốc
    with engine.connect() as conn:
        child_id, initiator, agent = conn.execute(select(runs.c.run_id, runs.c.initiator_id, runs.c.agent_id).where(
            runs.c.parent_run_id == root.run_id)).one()
    assert (initiator, agent) == (DESK_HEAD, KB_RESEARCHER)
    run = client.get(f"/api/v1/runs/{child_id}", headers=headers(DESK_HEAD)).json()
    assert (run["status"], run["wait_reason"]) == ("waiting_human", "approval")
    assert asked == [[DESK_HEAD, DESK_DEPUTY]]
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    worker.resume_decided_runs()
    with engine.connect() as conn:
        statuses = dict(conn.execute(select(runs.c.run_id, runs.c.status).where(
            runs.c.run_id.in_([root.run_id, child_id]))).all())
    assert statuses == {root.run_id: "succeeded", child_id: "succeeded"}
    child = type("Child", (), {"run_id": child_id})
    assert effect_row(engine, child.run_id)["status"] == "succeeded"
    calendar = fake.backend_for(ORG_B, DESK_HEAD).calendars
    assert calendar.notifications == [("insert", "primary", "all")]
    assert any(c.agent_id == TRIAGE and c.child_results for c in MeetingModel.contexts)
