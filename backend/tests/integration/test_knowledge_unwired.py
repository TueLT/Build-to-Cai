"""Spec 176: kho tri thức đã tháo; Template version cũ còn `corpora.yaml` vẫn chạy, run không nạp corpus.

Template `_sample` (corpus `stock-policy` full_context bind cho policy-reader) + luồng K1 của `test_unified_graph_flow` trên
PostgreSQL + runner thật, không bật kho tri thức legacy. Model scripted, dữ liệu tổng hợp; không gọi model/network thật.
"""

from sqlalchemy import func, select

from persistence.run_configs import load_snapshot
from persistence.schema import assignments, corpus_snapshots, corpus_states
from test_template_platform import ORCH, ORG, READER, sample, seed  # noqa: F401
from test_unified_graph_flow import UnifiedFlowModel, run_flow, settings_for, tree


def test_old_version_with_corpora_runs_without_loading_them(sample, engine, database_url, monkeypatch):  # noqa: F811
    client, _, headers = sample
    processed = run_flow(client, headers, engine, database_url, monkeypatch, settings_for())
    assert processed.status == "succeeded", processed
    assert tree(engine, processed.run_id)[READER].status == "succeeded"

    # Không corpus trong context (mục lục, full_context, tool definition của knowledge_search).
    assert {c.agent_id for c in UnifiedFlowModel.contexts} >= {ORCH, READER}
    assert all(not c.knowledge_results and not c.corpora for c in UnifiedFlowModel.contexts)
    with engine.connect() as conn:
        stored = conn.execute(select(assignments.c.result).where(
            assignments.c.parent_run_id == processed.run_id)).scalar_one()
        snapshot = load_snapshot(conn, processed.run_id)
        written = conn.execute(select(func.count()).select_from(corpus_snapshots)
                               .where(corpus_snapshots.c.org_id == ORG)).scalar_one()
        states = conn.execute(select(func.count()).select_from(corpus_states)
                              .where(corpus_states.c.org_id == ORG)).scalar_one()
    assert stored["knowledge_results"] == []
    # Run không ghim corpus, agent không có tool hay corpus kho tri thức; không snapshot, không trạng thái tự nạp.
    assert snapshot.corpus_snapshots == {}
    assert all(not {"knowledge_search", "knowledge_read"} & set(agent.tool_ids or ()) and not agent.corpus_ids
               for agent in snapshot.agents)
    assert (written, states) == (0, 0)
