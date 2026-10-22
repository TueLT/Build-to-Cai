"""Function calling gốc (Spec 043) trên PostgreSQL + HTTP + runner thật, Template `_sample`.

Port OpenAI thật (dựng request append-only của Spec 046, đọc response), client OpenAI giả (`tests.sandbox_support`): không gọi OpenAI. Cùng một
kịch bản chạy ở protocol `decision` (structured output `_Decision`) và `native` (function call): cây run gốc + 2 run con
+ lời gọi tool + phiếu duyệt effect phải ra **cùng** trạng thái, phiếu duyệt, citation và effect. Model scripted, dữ liệu
tổng hợp; không chứng minh chất lượng suy luận của model thật.
"""

import json
from dataclasses import replace
from datetime import timedelta

from sqlalchemy import select

from harness.coordination import runner
from harness.runtime.openai_model import _Decision
from harness.runtime.transcript import check_transcript
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import assignments, run_config_snapshots, runs
from tests.sandbox_support import (
    FakeOpenAI, FakeResponse, function_call, native_context, native_response, request_context,
)
from test_effect_routing import start_chat
from test_template_platform import ANALYST, CONFIG, MANAGER, ORCH, ORG, READER, REVIEWER, sample, seed  # noqa: F401

METRIC = {"metric_id": "don-xuat-tre", "window_start": "2026-09-08", "window_end": "2026-09-10",
          "dimensions": [{"name": "kho", "values": ["kho-a"]}], "baseline_ref": None}
OBJECTIVE = "Phân tích đơn xuất trễ cho test"


def report(statement: str, refs: list[str]) -> dict:
    return {"observations": [{"statement": statement, "claim_type": "metric", "source_refs": refs,
                              "metric_id": "don-xuat-tre", "formula_ref": None}],
            "hypotheses": [], "limitations": ["Dữ liệu tổng hợp."], "recommended_action": None, "source_refs": refs}


def plan(context: dict) -> tuple[str, dict]:
    """Bước logic của agent theo context (giống nhau ở hai protocol): (function native, đối số)."""
    agent = context["agent_id"]
    if agent == ORCH and not context.get("child_results"):
        return "delegate", {"assignments": [
            {"delegation_key": "metrics", "target_agent_id": ANALYST, "objective": OBJECTIVE, "input_refs": [],
             "plan_step_id": None},
            {"delegation_key": "policy", "target_agent_id": READER, "objective": OBJECTIVE, "input_refs": [],
             "plan_step_id": None}]}
    if agent == ANALYST and not context.get("metrics_results"):
        return "metrics_query", METRIC
    if agent == ANALYST:
        # Spec 050: model thấy handle nguồn và cite bằng handle; port quy đổi về source_id trước khi kiểm.
        refs = sorted({ref for result in context["metrics_results"] for ref in result["source_refs"]})
        return "final_answer", {"summary": "Đã đọc số liệu tổng hợp", "report": report("Đơn xuất trễ kho-a", refs)}
    if agent == READER:
        return "final_answer", {"summary": "Đã đối chiếu quy định kho", "report": None}
    refs = sorted({ref for child in context["child_results"].values() for ref in child["citations"]})
    (effect,) = [item for item in context["effects"] if item["kind"] != "tool"]
    observation = report("Đơn xuất trễ ở kho-a tăng trong dữ liệu tổng hợp.", refs)["observations"]
    return "propose_effect", {"report": report("Đơn xuất trễ ở kho-a tăng trong dữ liệu tổng hợp.", refs), "proposal": {
        "action": effect["effect_type"], "recipient_ref": effect["candidates"][0]["principal_id"], "payload": {
            "title": "Rà soát kho-a", "summary": "Kiểm tra đơn xuất trễ", "observations": observation,
            "hypotheses": [], "limitations": [], "requested_followup": "Kiểm tra thực tế", "source_refs": refs,
            "fields": [{"name": "due_date", "value": "2026-09-30"}]}}}


def as_decision(name: str, args: dict) -> _Decision:
    body = dict.fromkeys(_Decision.model_fields)
    if name == "delegate":
        body.update(outcome_kind="delegate", delegations=[{**item, "allowed_scope_ref": "ignored"}
                                                          for item in args["assignments"]])
    elif name == "metrics_query":
        body.update(outcome_kind="tool_request", tool="metrics_query", metric_query=args)
    elif name == "final_answer":
        body.update(outcome_kind="final", **args)
    else:
        body.update(outcome_kind="human_request", wait_reason="approval", **args)
    return _Decision.model_validate(body)


class Script:
    def __init__(self, protocol: str) -> None:
        self.protocol = protocol
        self.requests: list[tuple[str, dict]] = []
        self.calls = 0

    def __call__(self, request: dict) -> FakeResponse:
        if self.protocol == "native":
            assert "text_format" not in request
            # Mỗi function_call có đúng một output (Spec 046: input chỉ nối thêm).
            check_transcript({"entries": [{"i": item} for item in request["input"]]}, request["tools"])
            context = native_context(request)
        else:
            context = request_context(request)
        self.requests.append((context["agent_id"], request))
        name, args = plan(context)
        if self.protocol == "decision":
            return FakeResponse(output_parsed=as_decision(name, args))
        self.calls += 1
        return native_response(function_call(name, args, f"call_{self.calls}"))


def run_tree(client, headers, engine, database_url, monkeypatch, protocol: str):
    fake = FakeOpenAI()
    script = Script(protocol)
    fake.responses.handler = script
    monkeypatch.setattr(runner, "OpenAI", lambda **kwargs: fake)
    settings = replace(runner.RunnerSettings(CONFIG, ORG, .1, 10, 1000, timedelta(hours=1), 100),
                       model_protocol=protocol)
    start_chat(client, lambda user: headers(user), MANAGER, ORCH, "Phân tích đơn xuất trễ ở kho-a.")
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings)
        processed = worker.poll_once()
        if processed.status == "waiting_children":
            processed = worker.resume_completed_assignments()[0]
        assert processed.status == "waiting_human", processed
        run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
        proposal = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(MANAGER)).json()
        decided = client.post(f"/api/v1/approvals/{run['proposal_id']}/decisions", headers=headers(MANAGER), json={
            "proposal_revision": proposal["revision"], "expected_version": proposal["version"], "choice": "approve"})
        assert decided.status_code == 202, decided.text
        assert worker.resume_decided_runs()[0].status == "succeeded"
    effect = client.get(f"/api/v1/approvals/{run['proposal_id']}/effect", params={"revision": proposal["revision"]},
                        headers=headers(MANAGER)).json()
    with engine.connect() as conn:
        root = conn.execute(select(runs.c.status, runs.c.output).where(runs.c.run_id == processed.run_id)).one()
        children = conn.execute(select(assignments.c.target_agent_id, assignments.c.result, runs.c.status).join(
            runs, runs.c.run_id == assignments.c.child_run_id).where(
            assignments.c.parent_run_id == processed.run_id)).all()
        snapshot = conn.execute(select(run_config_snapshots.c.snapshot).where(
            run_config_snapshots.c.run_id == processed.run_id)).scalar_one()
    return {
        "root_status": root.status, "output": root.output, "snapshot": snapshot, "script": script,
        "proposal": {key: proposal[key] for key in ("action", "recipient_ref", "candidates", "canonical_payload")},
        "effect": (effect["status"], effect["effect_type"], bool(effect["task_ref"])),
        "children": sorted((row.target_agent_id, row.status, row.result.get("summary"),
                            sorted(row.result.get("citations", []))) for row in children),
        "steps": sorted((agent, len([1 for a, _ in script.requests if a == agent]))
                        for agent in {a for a, _ in script.requests}),
    }


def stable(output: dict | None) -> dict | None:
    if output is None:
        return None
    return {key: value for key, value in output.items() if key not in {"effect_key", "task_ref"}}


def test_delegated_tree_with_tools_and_approval_matches_decision_mode(sample, engine, database_url, monkeypatch):
    client, _, headers = sample
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    decided = run_tree(client, headers, engine, database_url, monkeypatch, "decision")
    natived = run_tree(client, headers, engine, database_url, monkeypatch, "native")

    for key in ("root_status", "proposal", "effect", "children", "steps"):
        assert natived[key] == decided[key], key
    assert stable(natived["output"]) == stable(decided["output"])
    assert natived["proposal"]["recipient_ref"] == REVIEWER and natived["effect"] == ("succeeded", "assign_task", True)
    assert ("stock-analyst", "succeeded", "Đã đọc số liệu tổng hợp", ["metrics_query"]) in natived["children"]
    # Protocol pin theo run: snapshot của run native ghi `model_protocol`; run decision không ghi (digest như cũ).
    assert natived["snapshot"]["model_protocol"] == "native" and "model_protocol" not in decided["snapshot"]

    # Request native: function thay schema `_Decision`; kết quả metrics_query trả lại bằng function_call_output.
    requests = natived["script"].requests
    analyst_last = [request for agent, request in requests if agent == ANALYST][-1]
    pairs = [(item["type"], item["call_id"]) for item in analyst_last["input"] if item.get("type")]
    assert [kind for kind, _ in pairs] == ["function_call", "function_call_output"]
    assert pairs[0][1] == pairs[1][1]  # cùng call_id provider đã cấp cho lời gọi metrics_query
    output = next(json.loads(item["output"]) for item in analyst_last["input"]
                  if item.get("type") == "function_call_output")
    (handle,) = output["source_refs"]
    assert output["sources"][0].startswith(f"{handle}: metrics_query")
    orch_first = [request for agent, request in requests if agent == ORCH][0]
    names = [tool.get("name") for tool in orch_first["tools"]]
    assert "delegate" in names and "propose_effect" in names and "metrics_query" not in names  # ORCH không bind tool
    assert all(tool["strict"] for tool in orch_first["tools"])
    reader_first = [request for agent, request in requests if agent == READER][0]
    assert "delegate" not in [tool.get("name") for tool in reader_first["tools"]]  # không có delegates
