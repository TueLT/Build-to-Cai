"""Sandbox chạy code (Spec 024) trên PostgreSQL + HTTP + runner thật, Template test `_sample_sandbox`.

Model port OpenAI thật + backend Code Interpreter thật, nhưng client OpenAI là bản giả trong bộ nhớ
(`tests.sandbox_support`): không gọi OpenAI. Tool `ticket_export` gọi fixture MCP server thật (`result: file`).

Luồng: data-lead xuất sổ ticket (file của run) → giao ticket-analyst → analyst xuất file riêng, chạy code hai lần (sinh
một file) và trả report cite `sandbox:turn-2` → container của data-lead hết hạn giữa chừng → data-lead tổng hợp trong
container mới có file của mình + file con trả về, cite lần chạy của con. Kiểm: model chỉ thấy tóm tắt file, container
của con không có file của cha (acceptance 4), audit `sandbox.exec` + bản ghi code/output/digest (3), citation + source
viewer (2), container tạo lại (5), dọn file/container theo retention (3), seed bị từ chối khi `off` (6).
"""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from harness.coordination import runner
from harness.runtime.openai_model import _Decision
from harness.runtime.sandbox.openai_backend import OpenAICodeInterpreterBackend
from harness.runtime.types import DelegationRequest
from domain.sources import evidence_refs
from persistence.blobs import default_blob_store
from persistence.checkpoint import postgres_checkpointer
from persistence.sandbox import SandboxCleaner
from persistence.schema import audit_events, run_files, runs, sandbox_containers, sandbox_executions
from template.errors import TemplateError
from tests.sandbox_support import FakeOpenAI, FakeResponse, code_call, container_of, request_context, request_text
from test_effect_routing import api, seed_template, worker_for  # noqa: F401  (fixture `api`)

ORG = "org-sample-sandbox"
OWNER, LEAD_ONLY = "user-sandbox-owner", "user-sandbox-lead-only"
LEAD, ANALYST = "data-lead", "ticket-analyst"


def decision(**overrides) -> _Decision:
    body = dict.fromkeys(_Decision.model_fields)
    body.update(outcome_kind="final", summary="xong")
    return _Decision.model_validate({**body, **overrides})


def report(statement: str, refs: list[str]) -> dict:
    return {"observations": [{"statement": statement, "claim_type": "observation", "source_refs": refs,
                              "metric_id": None, "formula_ref": None}],
            "hypotheses": [], "limitations": ["Phân tích thăm dò trong sandbox."], "recommended_action": None,
            "source_refs": refs}


class Script:
    """Kịch bản lượt model theo agent + trạng thái context; ghi lại request và container của từng lượt."""

    def __init__(self, client: FakeOpenAI) -> None:
        self.client = client
        self.requests: list[tuple[str, dict]] = []
        # call_id của provider là duy nhất toàn cục: mỗi kịch bản một hậu tố riêng.
        tag = uuid.uuid4().hex[:8]
        self.read, self.mean, self.check = (f"ci_analyst_read_{tag}", f"ci_analyst_mean_{tag}", f"ci_lead_check_{tag}")

    def __call__(self, request):
        context = request_context(request)
        agent = context["agent_id"]
        self.requests.append((agent, request))
        container = container_of(request)
        exports = [r for r in context.get("tool_results", []) if r["tool_id"] == "ticket_export"]
        if agent == ANALYST:
            if not exports:
                return FakeResponse(output_parsed=decision(outcome_kind="tool_call", tool_id="ticket_export",
                                                           tool_args_json="{}", summary=None))
            self.client.produce(container, "/mnt/data/trung-binh.csv", b"category,avg\nmang,12.5\n")
            # Container của data-lead hết hạn trong lúc chờ con (idle): lượt tổng hợp phải tạo lại.
            self.client.expire(next(container_of(r) for a, r in reversed(self.requests) if a == LEAD))
            return FakeResponse(
                output_parsed=decision(summary="Đã tính.", report=report(
                    "Thời gian xử lý trung bình nhóm mạng (thăm dò) là 12,5 giờ", ["sandbox:turn-2"])),
                output=[code_call(self.read, container, "df = pd.read_csv('/mnt/data/x.csv')", logs="48 dòng"),
                        code_call(self.mean, container, "df.groupby('category').mean()", logs="mang 12.5")])
        if not exports:
            return FakeResponse(output_parsed=decision(outcome_kind="tool_call", tool_id="ticket_export",
                                                       tool_args_json="{}", summary=None))
        if not context.get("child_results"):
            return FakeResponse(output_parsed=decision(outcome_kind="delegate", summary=None, delegations=[
                DelegationRequest(delegation_key="avg", target_agent_id=ANALYST, allowed_scope_ref="ignored",
                                  objective="Tính thời gian xử lý trung bình theo nhóm từ sổ ticket (tổng hợp)")]))
        # Spec 050: nguồn con là handle; chú giải của lần chạy code là `sandbox_run(code=…)`.
        child_sources = {item["source"] for child in context["child_results"].values()
                         for result in child["tool_results"] if result["tool_id"] == "sandbox_run"
                         for item in result["evidence"]}
        assert any(line.split(": ", 1)[0] in child_sources and "groupby" in line for line in context["sources"])
        return FakeResponse(
            output_parsed=decision(summary="Nhóm mạng xử lý lâu nhất (thăm dò).", report=report(
                "Nhóm mạng có thời gian xử lý trung bình cao nhất (thăm dò)",
                ["sandbox:turn-1", f"sandbox:{self.mean}"])),
            output=[code_call(self.check, container, "len(files)", logs="3")])


@pytest.fixture
def flow(api, engine, database_url, monkeypatch):  # noqa: F811
    client_api, headers = api
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "openai_code_interpreter")
    monkeypatch.setenv("CAI_SANDBOX_FILE_RETENTION_HOURS", "0")
    seed_template(engine, "_sample_sandbox", ORG)
    fake = FakeOpenAI()
    script = Script(fake)
    fake.responses.handler = script
    monkeypatch.setattr(runner, "OpenAI", lambda **kwargs: fake)
    with postgres_checkpointer(database_url) as cp:
        yield client_api, headers, worker_for(engine, cp, ORG), fake, script


def start(client, headers, user=OWNER, agent=LEAD, text="Nhóm ticket nào xử lý lâu nhất?"):
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": agent}, headers=headers(user))
    assert conversation.status_code == 201, conversation.text
    conversation_id = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(user),
                         json={"target_agent_id": agent, "text": text})
    assert posted.status_code == 202, posted.text
    return conversation_id


def run_to_end(worker, script, fake):
    processed = worker.poll_once()
    if processed.status == "waiting_children":
        processed = worker.resume_completed_assignments()[0]
    return processed


def test_export_file_sandbox_audit_citation_isolation_and_cleanup(flow, engine):
    client, headers, worker, fake, script = flow
    conversation_id = start(client, headers)
    processed = run_to_end(worker, script, fake)
    assert processed.status == "succeeded", processed
    root_id = processed.run_id
    (child_id,) = client.get(f"/api/v1/runs/{root_id}", headers=headers(OWNER)).json()["child_refs"]

    with engine.connect() as conn:
        files = {row.file_id: row for row in conn.execute(select(run_files)).all() if row.root_run_id == root_id}
        executions = conn.execute(select(sandbox_executions).where(sandbox_executions.c.root_run_id == root_id)
                                  .order_by(sandbox_executions.c.created_seq)).mappings().all()
        audits = conn.execute(select(audit_events).where(
            audit_events.c.event == "sandbox.exec", audit_events.c.org_id == ORG,
            audit_events.c.call_id.in_([script.read, script.mean, script.check]))).mappings().all()
        containers = conn.execute(select(sandbox_containers).where(
            sandbox_containers.c.root_run_id == root_id)).mappings().all()
    lead_file = next(f for f in files.values() if f.run_id == root_id and f.origin == "tool_call")
    child_export = next(f for f in files.values() if f.run_id == child_id and f.origin == "tool_call")
    produced = next(f for f in files.values() if f.origin == "sandbox")
    assert (lead_file.mime_type, lead_file.row_count, lead_file.columns[0]) == ("text/csv", 48, "ticket_id")
    assert default_blob_store().get(lead_file.org_id, lead_file.digest).decode().startswith("ticket_id,opened_on")
    assert produced.run_id == child_id and produced.origin_source_id == f"sandbox:{script.mean}"

    # Model thấy tóm tắt + file_id, không thấy nội dung (acceptance 2).
    lead_requests = [r for agent, r in script.requests if agent == LEAD]
    second = lead_requests[1]
    assert f"file_id {lead_file.file_id}, text/csv, 48 dòng" in request_text(second)
    assert "TCK-2001" not in request_text(second)
    assert second["include"] == ["code_interpreter_call.outputs"]

    # Cô lập (acceptance 4): container của con chỉ có file của con; cha thấy file của mình + file con trả về.
    # Spec 052 B1: mỗi file kết quả tool có `<tên>.meta.json` (tool, args, meta, source_id) cạnh nó.
    analyst_final = [r for agent, r in script.requests if agent == ANALYST][-1]
    assert fake.container_file_names(container_of(analyst_final)) == {child_export.name,
                                                                     f"{child_export.name}.meta.json"}
    lead_final = lead_requests[-1]
    assert fake.container_file_names(container_of(lead_final)) == {
        lead_file.name, f"{lead_file.name}.meta.json", child_export.name, f"{child_export.name}.meta.json",
        produced.name}
    sidecar = next(f for f in files.values() if f.name == f"{child_export.name}.meta.json")
    assert sidecar.origin == "meta" and json.loads(default_blob_store().get(sidecar.org_id, sidecar.digest))["tool"] == "ticket_export"
    # Container hết hạn giữa chừng → tạo lại, run vẫn chạy (acceptance 5).
    assert container_of(lead_final) != container_of(lead_requests[0])
    lead_rows = {row["container_id"]: row["status"] for row in containers if row["run_id"] == root_id}
    assert sorted(lead_rows.values()) == ["active", "retired"]

    # Audit + bản ghi mỗi lần chạy (acceptance 3).
    assert [row["call_id"] for row in executions] == [script.read, script.mean, script.check]
    mean = executions[1]
    assert mean["code"] == "df.groupby('category').mean()" and mean["outputs"] == [{"type": "logs", "logs": "mang 12.5"}]
    assert {"file_id": child_export.file_id, "name": child_export.name, "digest": child_export.digest,
            "origin_source_id": child_export.origin_source_id} in mean["files"]
    assert {item["name"] for item in mean["files"]} == {child_export.name, f"{child_export.name}.meta.json"}
    assert mean["produced_files"][0]["file_id"] == produced.file_id and mean["duration_ms"] >= 0
    assert sorted(row["call_id"] for row in audits) == [script.mean, script.read, script.check]
    audit = next(row for row in audits if row["call_id"] == script.mean)
    assert (audit["actor_id"], audit["agent_id"], audit["resource_id"], audit["connector"], audit["reason_code"]) == (
        OWNER, ANALYST, "sandbox_run", "openai_code_interpreter", "completed")
    assert audit["payload_digest"] and audit["run_id"] == child_id

    # Citation: report của data-lead cite `sandbox:<call_id>` của con; message mang nguồn, source viewer đọc được.
    run = client.get(f"/api/v1/runs/{root_id}", headers=headers(OWNER)).json()
    assert run["has_sandbox"] is True
    messages = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(OWNER)).json()["items"]
    final = next(m for m in messages if m["run_id"] == root_id and m["kind"] == "result")  # Spec 054: có câu tiến độ
    sandbox_refs = {s["source_id"]: s for s in final["source_refs"] if s["provider"] == "sandbox"}
    # Retest 04/10 (P-01): tin mang cả nguồn chính data-lead cite (lần chạy code `check` của nó), không chỉ nguồn của con.
    assert set(sandbox_refs) == {f"sandbox:{script.read}", f"sandbox:{script.mean}", f"sandbox:{script.check}"}
    source = sandbox_refs[f"sandbox:{script.mean}"]
    view = client.get(f"/api/v1/sources/{source['source_id']}", params={"expected_hash": source["content_hash"]},
                      headers=headers(OWNER))
    assert view.status_code == 200, view.text
    # Message mang thêm phần hiển thị (sửa đổi Spec 050); SourceRef của viewer khớp phần nguồn.
    assert evidence_refs([view.json()["source_ref"]]) == evidence_refs([source]) and "groupby" in view.json()["body"]
    assert (source["source_kind"], source["derived_from"]) == ("calculation", [child_export.origin_source_id])
    assert client.get(f"/api/v1/sources/{source['source_id']}", params={"expected_hash": "0" * 64},
                      headers=headers(OWNER)).status_code == 409
    with engine.connect() as conn:
        outcome = conn.execute(select(runs.c.output).where(runs.c.run_id == root_id)).scalar_one()
    assert outcome["report"]["observations"][0]["source_refs"] == [f"sandbox:{script.check}", f"sandbox:{script.mean}"]

    # Trace: code + output theo run; người không đọc được run → 403.
    listed = client.get(f"/api/v1/runs/{child_id}/sandbox-executions", headers=headers(OWNER))
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert [(i["call_id"], i["withheld"], i["outputs"]) for i in items] == [
        (script.read, False, [{"type": "logs", "logs": "48 dòng"}]),
        (script.mean, False, [{"type": "logs", "logs": "mang 12.5"}])]
    assert items[1]["produced_files"][0]["name"] == produced.name
    assert client.get(f"/api/v1/runs/{child_id}/sandbox-executions", headers=headers(LEAD_ONLY)).status_code == 403

    # Dọn (retention 0): xóa container + file đã upload trên provider sau khi cây run kết thúc.
    uploaded = {f.remote_file_id for f in files.values() if f.remote_file_id}
    assert uploaded and uploaded <= fake.active_file_ids()
    cleaner = SandboxCleaner(engine, OpenAICodeInterpreterBackend(fake), retention_hours=0)
    assert cleaner.run_once() >= len(uploaded)
    assert not (uploaded & fake.active_file_ids())
    assert all(fake.containers_store[row["container_id"]]["status"] == "deleted" for row in containers)
    with engine.connect() as conn:
        assert conn.execute(select(run_files.c.remote_deleted_at).where(
            run_files.c.root_run_id == root_id, run_files.c.remote_file_id.is_not(None))).scalars().all()
        assert set(conn.execute(select(sandbox_containers.c.status).where(
            sandbox_containers.c.root_run_id == root_id)).scalars()) == {"deleted"}
    assert cleaner.run_once() == 0


def test_retention_delays_cleanup_and_failures_are_audited(flow, engine):
    client, headers, worker, fake, script = flow
    start(client, headers)
    processed = run_to_end(worker, script, fake)
    assert processed.status == "succeeded"
    root_id = processed.run_id
    backend = OpenAICodeInterpreterBackend(fake)
    now = datetime.now(UTC)
    kept = SandboxCleaner(engine, backend, retention_hours=2)
    # Container bị thay (retired) xóa ngay; file đã upload giữ tới hết retention.
    kept.run_once(now)
    with engine.connect() as conn:
        pending = conn.execute(select(run_files.c.remote_file_id).where(
            run_files.c.root_run_id == root_id, run_files.c.remote_file_id.is_not(None),
            run_files.c.remote_deleted_at.is_(None))).scalars().all()
    assert pending and set(pending) <= fake.active_file_ids()
    fake.fail_delete.add(pending[0])
    kept.run_once(now + timedelta(hours=3))
    assert fake.active_file_ids() & set(pending) == {pending[0]}
    with engine.connect() as conn:
        failed = conn.execute(select(audit_events).where(audit_events.c.event == "sandbox.cleanup_failed",
                                                         audit_events.c.run_id == root_id)).mappings().all()
    assert [(row["call_id"], row["decision"], row["reason_code"]) for row in failed] == [
        (pending[0], "error", "FakeApiError")]
    fake.fail_delete.clear()
    assert kept.run_once(now + timedelta(hours=3)) >= 1  # thử lại ở lượt sau
    assert not (fake.active_file_ids() & set(pending))


def test_seed_is_rejected_when_sandbox_is_off(engine, monkeypatch):
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "off")
    with pytest.raises(TemplateError) as error:
        seed_template(engine, "_sample_sandbox", ORG)
    assert "sandbox_run cần sandbox được bật" in str(error.value)
