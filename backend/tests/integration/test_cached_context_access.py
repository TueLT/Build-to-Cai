"""Cached context không vượt quyền hiện hành sau resume."""
import json
from datetime import UTC, datetime

import pytest

from harness.runtime.context_access import AuthorizedContextModel
from harness.runtime.messages import platform_message
from harness.runtime.types import (FinalOutcome, ModelContext, MetricsResult, MetricWindow,
    KnowledgeResult, Evidence, HistoryMessage)
from integrations.file_source import file_source_ref
from test_basic_chat import chat, ScriptedModel


@pytest.mark.parametrize("kind", ["metrics", "history", "knowledge"])
@pytest.mark.parametrize("revoked", ["user", "agent"])
def test_recheck_cached_data_before_model(chat, kind, revoked):
    source = "cached-source"
    corpus = "cached-corpus"
    path = chat.tmp_path / f"{chat.org}.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    grants = [dict(grant_id="cached-user", principal_type="user", principal_id=chat.owner,
                   action="source.read", resource_type="source", resource_id=source)]
    for principal_type, principal_id in [("user",chat.owner),("agent",chat.agent)]:
        grants.append(dict(grant_id=f"cached-{principal_type}-tool", principal_type=principal_type,
            principal_id=principal_id, action="knowledge.retrieve" if kind == "knowledge" else "source.read",
            resource_type="knowledge" if kind == "knowledge" else "source",
            resource_id=corpus if kind == "knowledge" else source))
    # Tránh duplicate grant user-source cho metrics/history.
    if kind != "knowledge":
        grants = [g for g in grants if g["grant_id"] != "cached-user-tool"]
    active = {**document, "grants":[*document["grants"], *grants]}
    path.write_text(json.dumps(active), encoding="utf-8")
    chat.send("Start")
    with chat.worker(ScriptedModel([FinalOutcome(summary="Started")])) as worker:
        run = worker.poll_once()
    from persistence.harness_stores import PgRunStore
    run = PgRunStore(chat.engine).get(run.run_id)
    ref = file_source_ref(source, json.dumps({"secret":"RESTRICTED_CONTEXT"}), version="v1")
    inputs = {}
    if kind == "metrics":
        inputs["metrics_results"] = [MetricsResult(status="ok", metric_id="metric",
            window=MetricWindow(start="2026-09-01", end="2026-09-02"), dimensions={},
            unit="count", formula_ref="formula", source_refs=[ref], value=12)]
    elif kind == "history":
        inputs["history"] = [HistoryMessage(author_ref=chat.agent, text="RESTRICTED_CONTEXT", source_refs=[ref])]
    else:
        inputs["knowledge_results"] = [KnowledgeResult(status="ok", query_id="q", corpus_refs=[corpus],
            evidence=[Evidence(evidence_id="e", source_ref=ref, passage_locator="p",
                               excerpt="RESTRICTED_CONTEXT", retrieved_at=datetime.now(UTC))])]
    context = ModelContext(run_id=run.run_id, agent_id=chat.agent, phase="act", objective="continue",
                           scope_ref=run.scope_ref, **inputs)
    model = ScriptedModel([FinalOutcome(summary="ok"), FinalOutcome(summary="ok")])
    guarded = AuthorizedContextModel(model, chat.services)
    assert guarded.decide(context).outcome_kind == "final"
    revoke_id = "cached-user" if revoked == "user" else "cached-agent-tool"
    path.write_text(json.dumps({**active,"grants":[g for g in active["grants"] if g["grant_id"] != revoke_id]}), encoding="utf-8")
    if kind == "history":
        # B-1 (audit 01/10): history là tham khảo; message có nguồn bị thu hồi được thay bằng ghi chú, run không chờ
        # quyền, nội dung bị thu hồi không vào model.
        model.outcomes.append(FinalOutcome(summary="ok"))
        assert guarded.decide(context).outcome_kind == "final"
        assert len(model.contexts) == 2
        sent = model.contexts[-1]
        assert [item.text for item in sent.history] == [platform_message("history.source_unavailable")]
        assert "RESTRICTED_CONTEXT" not in sent.model_dump_json()
        path.write_text(json.dumps(active), encoding="utf-8")
        assert guarded.decide(context).outcome_kind == "final"
        assert model.contexts[-1].history[0].text == "RESTRICTED_CONTEXT"
        return
    outcome = guarded.decide(context)
    assert outcome.outcome_kind == "human_request" and outcome.wait_reason == "access"
    assert "RESTRICTED_CONTEXT" not in outcome.model_dump_json()
    assert len(model.contexts) == 1, "Không gửi dữ liệu checkpoint bị revoke vào model"
    path.write_text(json.dumps(active), encoding="utf-8")
    assert guarded.decide(context).outcome_kind == "final"
    assert len(model.contexts) == 2
