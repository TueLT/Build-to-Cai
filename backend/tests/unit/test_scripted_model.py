"""Model scripted cho E2E (Spec 011 §5): tất định, chỉ bật khi CAI_ENV=test, placeholder lấy từ context."""

import json
from datetime import date
from pathlib import Path

import pytest

from agents.snapshot import TemplatePin
from harness.coordination import runner
from harness.runtime.scripted_model import ScriptError, ScriptedModelPort, load_model_script
from harness.runtime.types import (
    ChildResult, EffectOption, HumanTaskResult, MemberCard, MetricsResult, MetricWindow, ModelContext, SourceRef,
)
from runtime_config import ConfigurationError

E2E_SCRIPTS = Path(__file__).resolve().parents[3] / "tests" / "e2e" / "model-scripts"


class Registry:
    template_pin = TemplatePin(org_id="org-x", version=7, digest="d")

    def skills_for_agent(self, agent_id):
        return [("check-list", "1. Làm theo danh sách.")] if agent_id == "leaf" else []


def context(agent="coord", phase="act", **extra) -> ModelContext:
    return ModelContext(run_id="run-1", agent_id=agent, phase=phase, objective=extra.pop("objective", "Việc tổng hợp"),
                        scope_ref="scope", **extra)


def member(principal_id, *relations, kind="user"):
    return MemberCard(principal_id=principal_id, kind=kind, display_name=principal_id, position="p",
                      availability="available", relations=list(relations))


def source(source_id):
    return SourceRef(source_id=source_id, connection_ref="c", provider="fixture", locator="fixture://x",
                     source_version="1", content_hash="h", citation_ref="c", synthetic=True, access_ref="a")


def write_script(tmp_path, name, rules):
    path = tmp_path / name
    path.write_text(json.dumps({"format_version": 1, "rules": rules}), encoding="utf-8")
    return path


def test_rules_match_by_agent_phase_and_context_fields(tmp_path):
    write_script(tmp_path, "a.json", [
        {"agent": "coord", "phase": "act", "outcome": {"outcome_kind": "delegate", "assignments": [
            {"delegation_key": "k", "target_agent_id": "$task_candidate", "objective": "Kiểm tra"}]}},
        {"agent": "coord", "when": ["child_results"], "outcome": {"outcome_kind": "final", "summary": "Người: {human_results}"}},
    ])
    write_script(tmp_path, "b.json", [
        {"agent": "leaf", "unless": ["metrics_results"], "outcome": {
            "outcome_kind": "tool_request", "tool": "metrics_query", "metric_query": {
                "metric_id": "m", "window_start": "2026-09-01", "window_end": "2026-09-02", "dimensions": {}}}},
        {"agent": "leaf", "outcome": {"outcome_kind": "final",
                                      "summary": "skill={requested_skill}; gán={bound_skills}; v{template_version}; {x}"}},
    ])
    model = ScriptedModelPort(load_model_script(tmp_path), Registry())

    plan = model.decide(context(members=[member("user-a", "requester"), member("user-b", "task_candidate")]))
    assert plan.outcome_kind == "delegate"
    assert [(a.target_agent_id, a.allowed_scope_ref) for a in plan.assignments] == [("user-b", "scripted")]

    human = HumanTaskResult(assignee_ref="user-b", outcome="done", summary="Đã kiểm")
    done = model.decide(context(phase="synthesize", child_results={"k": ChildResult(
        assignment_id="a", delegation_key="k", child_run_id=None, agent_id="user-b", status="succeeded",
        assignee_kind="user", human_result=human)}))
    assert (done.outcome_kind, done.summary) == ("final", "Người: done - Đã kiểm")

    assert model.decide(context(agent="leaf")).outcome_kind == "tool_request"
    metrics = MetricsResult(status="ok", metric_id="m", window=MetricWindow(start=date(2026, 9, 1), end=date(2026, 9, 2)),
                            unit="u", formula_ref="f", source_refs=[source("s1")])
    requested = model.decide(context(agent="leaf", objective="/check-list làm đi", metrics_results=[metrics]))
    # Chỉ token đã biết được thay; `{x}` giữ nguyên.
    assert requested.summary == "skill=check-list; gán=check-list; v7; {x}"
    plain = model.decide(context(agent="leaf", objective="/khac làm đi", metrics_results=[metrics]))
    assert plain.summary.startswith("skill=không có;")


def test_effect_candidate_and_metric_sources_come_from_context(tmp_path):
    path = write_script(tmp_path, "s.json", [{"agent": "coord", "outcome": {
        "outcome_kind": "human_request", "wait_reason": "approval", "proposal": {
            "action": "assign", "recipient_ref": "$effect_candidate", "payload": {
                "title": "T", "summary": "S", "source_refs": "$metric_source_ids"}}}}])
    model = ScriptedModelPort(load_model_script(path), Registry())
    metrics = MetricsResult(status="ok", metric_id="m", window=MetricWindow(start=date(2026, 9, 1), end=date(2026, 9, 2)),
                            unit="u", formula_ref="f", source_refs=[source("s2")])
    child = ChildResult(assignment_id="a", delegation_key="k", child_run_id="r", agent_id="leaf", status="succeeded",
                        metrics_results=[metrics])
    effect = EffectOption(effect_type="assign", recipient_role="r", payload_schema={},
                          candidates=[member("user-c", "effect_candidate")])
    outcome = model.decide(context(child_results={"k": child}, effects=[effect]))
    assert outcome.proposal.recipient_ref == "user-c" and outcome.proposal.payload.source_refs == ["s2"]
    # Không có ứng viên: không đoán người nhận.
    empty = model.decide(context(child_results={"k": child}, effects=[effect.model_copy(update={"candidates": []})]))
    assert (empty.outcome_kind, empty.code) == ("failure", "script_invalid")


def test_no_matching_rule_is_failure_not_guess(tmp_path):
    path = write_script(tmp_path, "s.json", [{"agent": "coord", "phase": "act",
                                              "outcome": {"outcome_kind": "final", "summary": "x"}}])
    outcome = ScriptedModelPort(load_model_script(path), Registry()).decide(context(agent="other"))
    assert (outcome.outcome_kind, outcome.code) == ("failure", "script_no_match")


def test_latency_holds_the_turn_like_a_real_model(tmp_path, monkeypatch):
    slept = []
    monkeypatch.setattr("harness.runtime.scripted_model.time.sleep", slept.append)
    path = write_script(tmp_path, "s.json", [{"agent": "coord", "latency_ms": 1500,
                                              "outcome": {"outcome_kind": "final", "summary": "x"}}])
    outcome = ScriptedModelPort(load_model_script(path), Registry()).decide(context())
    assert (outcome.outcome_kind, slept) == ("final", [1.5])
    with pytest.raises(ScriptError):
        load_model_script(write_script(tmp_path, "slow.json", [{"agent": "coord", "latency_ms": 60001,
                                                                "outcome": {"outcome_kind": "final", "summary": "x"}}]))


def test_invalid_or_missing_script_is_rejected(tmp_path):
    with pytest.raises(ScriptError):
        load_model_script(tmp_path / "missing.json")
    with pytest.raises(ScriptError):
        load_model_script(write_script(tmp_path, "bad.json", [{"agent": "a", "outcome": {}, "extra": 1}]))


def test_repo_e2e_scripts_load():
    assert len(load_model_script(E2E_SCRIPTS).rules) >= 8


def test_repo_load_scripts_load():
    """Kịch bản kiểm tải A7 (Spec 150): mọi lượt có độ trễ giả."""
    rules = load_model_script(E2E_SCRIPTS.parents[2] / "tools" / "load" / "model-scripts").rules
    assert rules and all(rule.latency_ms > 0 for rule in rules)


@pytest.mark.parametrize("environment", ["local", "demo", "production"])
def test_scripted_provider_only_in_test_environment(monkeypatch, environment):
    monkeypatch.setenv("CAI_ENV", environment)
    monkeypatch.setenv("CAI_MODEL_PROVIDER", "scripted")
    monkeypatch.setenv("CAI_MODEL_SCRIPT", str(E2E_SCRIPTS))
    with pytest.raises(ConfigurationError, match="CAI_ENV=test"):
        runner.model_provider_from_env()


def test_scripted_provider_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.delenv("CAI_MODEL_PROVIDER", raising=False)
    assert runner.model_provider_from_env() == ("openai", None)
    monkeypatch.setenv("CAI_MODEL_PROVIDER", "other")
    with pytest.raises(ConfigurationError):
        runner.model_provider_from_env()
    monkeypatch.setenv("CAI_MODEL_PROVIDER", "scripted")
    monkeypatch.delenv("CAI_MODEL_SCRIPT", raising=False)
    with pytest.raises(ConfigurationError, match="CAI_MODEL_SCRIPT"):
        runner.model_provider_from_env()
    monkeypatch.setenv("CAI_MODEL_SCRIPT", str(tmp_path / "missing.json"))
    with pytest.raises(ConfigurationError):
        runner.model_provider_from_env()
    monkeypatch.setenv("CAI_MODEL_SCRIPT", str(E2E_SCRIPTS))
    assert runner.model_provider_from_env() == ("scripted", E2E_SCRIPTS)
