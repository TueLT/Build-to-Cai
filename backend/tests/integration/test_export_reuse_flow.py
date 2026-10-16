"""R-03 (review 03/10/2026): vòng xác nhận dùng lại file đã export thay vì export lại, end-to-end trên PostgreSQL + HTTP +
runner thật + MCP server fleet-db thật + DB mock đội xe (slice của bộ sinh, đồng hồ đóng băng), Template green_sm_fleet.

Model port OpenAI thật (protocol native) + backend Code Interpreter thật, client OpenAI giả trong bộ nhớ
(`tests.sandbox_support`): không gọi OpenAI. Kịch bản lượt model chỉ để đi đúng đường của platform:

1. A01 giao A02 vòng đầu; A02 export trạng thái xe tại mốc của 4 điểm (mọi cột) rồi trả kết quả.
2. A01 thấy `files` của A02 và giao vòng xác nhận, truyền `file_id` của file đó trong `input_refs`.
3. A02 (run mới) thấy file đó trong sandbox ngay lượt đầu; vẫn gọi export hẹp hơn (một điểm, ít cột, limit khác) → gate
   tái dùng file phủ lời gọi: không gọi server, không thêm file đếm vào trần.
"""

import json
import uuid

import pytest
from sqlalchemy import select

from harness.coordination import runner
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import assignments, audit_events, run_files, runs, template_current
from tests.template_fixtures import load_template_dir
from template.people import bind_people, load_people_file
from template.store import TemplateStore
from tests.fleet_support import FLEET_PEOPLE, FLEET_TEMPLATE, fleet_db_session, set_clock
from tests.sandbox_support import (
    FakeOpenAI, code_call, container_of, function_call, native_response, request_context, request_text,
)
from test_effect_routing import api, worker_for  # noqa: F401  (fixture `api`)

ORG = "org-green-sm"
MANAGER = "user-fleet-manager"
A01, A02 = "gsm-quan-ly-doi-xe", "gsm-tinh-trang-xe"
FROZEN = "2026-09-29T06:10:00+07:00"
POINTS = ["D05", "D06", "D07", "D08"]  # dữ liệu tổng hợp: 4 điểm của khu vực thử
FIRST_ARGS = {"view": "vehicle_status_asof", "time_to": "2026-09-29 06:00", "filters": json.dumps({"diem_id": POINTS})}
# Vòng xác nhận hỏi hẹp hơn (một điểm, ít cột, limit khác): trước R-03 là một file mới (khác args).
NARROW_ARGS = {**FIRST_ARGS, "filters": json.dumps({"diem_id": ["D06"]}), "columns": "vehicle_id,trang_thai",
               "limit": 1000}
CONFIRM = "Xác nhận lại tỷ lệ sẵn sàng của D06 trên file đã export (test)"


def report(statement: str, refs: list[str]) -> dict:
    return {"observations": [{"statement": statement, "claim_type": "metric", "source_refs": refs,
                              "metric_id": None, "formula_ref": None}],
            "hypotheses": [], "limitations": ["Phân tích thăm dò trong sandbox trên dữ liệu mock."],
            "recommended_action": None, "source_refs": refs}


class Script:
    """Lượt model native theo agent; ghi lại request của từng lượt."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict]] = []
        tag = uuid.uuid4().hex[:8]
        self.code = {agent: f"ci_{agent}_{tag}" for agent in (A01, A02)}
        self.seq = 0

    def call(self, name: str, args: dict):
        self.seq += 1
        return function_call(name, args, f"call_r03_{self.seq}")

    def __call__(self, request):
        context = request_context(request)
        agent = context["agent_id"]
        self.requests.append((agent, request))
        container = container_of(request)
        if agent == A01:
            children = context.get("child_results") or {}
            keys = {child.get("delegation_key"): child for child in children.values()}
            if not children:
                return native_response(self.call("delegate", {"assignments": [
                    {"delegation_key": "xe", "target_agent_id": A02, "input_refs": [], "plan_step_id": None,
                     "objective": f"Tỷ lệ sẵn sàng 4 điểm khu vực thử tại {FROZEN} (test)"}]}))
            if "xe-xac-nhan" not in keys:
                (child_file,) = keys["xe"]["files"]
                return native_response(self.call("delegate", {"assignments": [
                    {"delegation_key": "xe-xac-nhan", "target_agent_id": A02, "input_refs": [child_file["file_id"]],
                     "plan_step_id": None, "objective": f"{CONFIRM}: dùng file {child_file['name']}, không export lại"}]}))
            refs = sorted({item["source"] for child in children.values() for result in child["tool_results"]
                           if result["tool_id"] == "sandbox_run" for item in result["evidence"]})
            return native_response(self.call("final_answer", {"summary": "Đã xác nhận (test)", "report": report(
                "Tỷ lệ sẵn sàng theo A02, đã xác nhận trên cùng file (test)", refs)}))
        if agent == A02:
            own = {result["tool_id"] for result in context.get("tool_results", [])}
            if "fleet_export_vehicles" not in own:
                args = NARROW_ARGS if CONFIRM in context["objective"] else FIRST_ARGS
                return native_response(self.call("fleet_export_vehicles", args))
            return native_response(
                self.call("final_answer", {"summary": "Đã tính (test).", "report": report(
                    "Tỷ lệ sẵn sàng = sẵn sàng / tổng (test)", ["sandbox:turn-1"])}),
                code=[code_call(f"{self.code[A02]}_{self.seq}", container,
                                "df = pd.read_csv(glob.glob('/mnt/data/*.csv')[0])", logs="ok")])
        raise AssertionError(f"agent không mong đợi: {agent}")


@pytest.fixture(scope="module")
def fleet(tmp_path_factory, fleet_test_db):
    directory = tmp_path_factory.mktemp("gsm-r03")
    with fleet_db_session(directory, urls=fleet_test_db["urls"], call_log=directory / "calls.jsonl") as server:
        yield server, fleet_test_db, directory / "calls.jsonl"


def seed_fleet(engine) -> None:
    """Template green_sm_fleet thật, A01 không bind tool `plan_update` + skill lập kế hoạch (test về dùng lại file export, không
    về kế hoạch — Spec 062 sửa đổi 10/10/2026)."""
    template = load_template_dir(FLEET_TEMPLATE)
    agents = tuple(agent.model_copy(update={"tools": tuple(t for t in agent.tools if t != "plan_update"),
                                            "skills": tuple(s for s in agent.skills if s != "planning-work")})
                   if agent.member_id == A01 else agent for agent in template.agents)
    template = template.model_copy(update={"agents": agents})
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(
            template_current.c.org_id == ORG)).scalar_one_or_none()
    TemplateStore(engine).seed(template, bind_people(load_people_file(FLEET_PEOPLE), template), created_by="test",
                               force_new_version=seeded is not None)


def test_confirmation_round_reuses_exported_file_passed_by_parent(api, engine, database_url, monkeypatch,  # noqa: F811
                                                                  fleet):
    client, headers = api
    _, built, call_log = fleet
    set_clock(built["admin_url"], mode="frozen", at=FROZEN)
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "openai_code_interpreter")
    monkeypatch.setenv("CAI_SANDBOX_FILE_RETENTION_HOURS", "0")
    seed_fleet(engine)
    fake = FakeOpenAI()
    script = Script()
    fake.responses.handler = script
    monkeypatch.setattr(runner, "OpenAI", lambda **kwargs: fake)
    before = len(call_log.read_text(encoding="utf-8").splitlines()) if call_log.exists() else 0
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": A01}, headers=headers(MANAGER))
    cid = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{cid}/messages", headers=headers(MANAGER), json={
        "target_agent_id": A01, "text": "Tỷ lệ sẵn sàng khu vực thử sáng nay, xác nhận lại giúp tôi (test R-03)"})
    assert posted.status_code == 202, posted.text
    with postgres_checkpointer(database_url) as cp:
        worker = worker_for(engine, cp, ORG, protocol="native")
        processed = worker.poll_once()
        for _ in range(4):
            if processed.status != "waiting_children":
                break
            processed = worker.resume_completed_assignments()[0]
    assert processed.status == "succeeded", processed
    root = processed.run_id

    with engine.connect() as conn:
        children = dict(conn.execute(select(assignments.c.delegation_key, assignments.c.child_run_id).where(
            assignments.c.parent_run_id == root)).all())
        assert set(children) == {"xe", "xe-xac-nhan"}
        assert set(conn.execute(select(runs.c.status).where(runs.c.parent_run_id == root)).scalars()) == {"succeeded"}
        files = conn.execute(select(run_files.c.run_id, run_files.c.origin, run_files.c.name, run_files.c.reused_from,
                                    run_files.c.file_id).where(run_files.c.root_run_id == root)).all()
        audit = conn.execute(select(audit_events.c.run_id, audit_events.c.reason_code, audit_events.c.call_id).where(
            audit_events.c.event == "tool_call", audit_events.c.org_id == ORG,
            audit_events.c.run_id.in_(list(children.values())))).all()
    # Một file đếm vào trần (của vòng đầu); vòng xác nhận chỉ có dòng tái dùng (+ `.meta.json`) trỏ về file đó.
    (exported,) = [row for row in files if row.origin == "tool_call"]
    assert exported.run_id == children["xe"]
    confirm_rows = sorted((row.origin, row.name) for row in files if row.run_id == children["xe-xac-nhan"])
    assert confirm_rows == [("meta", f"{exported.name}.meta.json"), ("reused", exported.name)]
    assert {row.reused_from for row in files if row.origin == "reused"} == {exported.file_id}
    # Export hẹp hơn ở vòng xác nhận: gate tái dùng (audit `ok_reused` trỏ lời gọi gốc), server chỉ được gọi một lần.
    by_run = {row.run_id: row for row in audit}
    assert by_run[children["xe"]].reason_code == "ok"
    assert by_run[children["xe-xac-nhan"]].reason_code == "ok_reused"
    assert by_run[children["xe-xac-nhan"]].call_id == by_run[children["xe"]].call_id
    calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()[before:]]
    assert [(item["tool"], item["status"]) for item in calls] == [("fleet_export_vehicles", "ok")]

    # A02 vòng xác nhận thấy file được giao ngay lượt đầu (input_refs + sandbox), trước khi gọi tool nào.
    a02 = [request for agent, request in script.requests if agent == A02]
    confirm_first = next(request for request in a02 if CONFIRM in request_context(request)["objective"])
    assert request_context(confirm_first)["input_refs"] == [exported.file_id]
    assert exported.name in fake.container_file_names(container_of(confirm_first))
    assert "kể cả file được giao qua input_refs" in request_text(confirm_first)
    # Kết quả export ở vòng xác nhận: file gốc kèm ghi chú lọc lại trong sandbox.
    confirm_last = [request for request in a02 if CONFIRM in request_context(request)["objective"]][-1]
    (result,) = [item for item in request_context(confirm_last)["tool_results"]
                 if item["tool_id"] == "fleet_export_vehicles"]
    assert any("phủ lời gọi này" in note for note in result["limitations"])
    assert json.loads(result["evidence"][0]["excerpt"])["name"] == exported.name
