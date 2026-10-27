"""Nguồn của agent gốc và nguồn của agent con (Spec 040) trên PostgreSQL + HTTP + runner thật, Template `_sample` K1.

Message của agent gốc giữ đủ lineage nguồn (kiểm quyền như cũ), nhưng `child_source_ids` đánh dấu nguồn do agent con
thu thập mà agent gốc không tự dẫn; trao đổi giữa agent của agent con hiện các nguồn đó ở kết quả của nó. Model giả,
dữ liệu tổng hợp của Template; không gọi model/network thật.
"""

import pytest
from sqlalchemy import select

from harness.runtime.types import FinalOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import runs
from test_agent_threads import ThreadFlowModel, _conversation_of, _main, _start, _thread, _threads, _worker
from test_template_platform import ANALYST, MANAGER, ORCH, sample, seed  # noqa: F401
from test_unified_graph_flow import UnifiedFlowModel

# Spec 176: dùng corpus làm nguồn; chạy trên đường kho tri thức legacy.
pytestmark = pytest.mark.usefixtures("legacy_knowledge")


class UncitedRootModel(UnifiedFlowModel):
    """Như K1, nhưng agent gốc tổng hợp không dẫn nguồn nào của agent con."""

    def decide(self, c):
        if c.agent_id == ORCH and c.child_results:
            type(self).contexts.append(c)
            return FinalOutcome(summary="Đã tổng hợp (không trích nguồn)")
        return super().decide(c)


def _root_answer(client, headers, engine, database_url, monkeypatch, model):
    _start(client, headers, engine, monkeypatch, model)
    with postgres_checkpointer(database_url) as cp:
        root = _worker(engine, cp).poll_once()
    assert root.status == "succeeded", root
    conversation_id = _conversation_of(engine, root.run_id)
    answer = _main(client, headers, conversation_id)[-1]
    assert (answer["author_ref"], answer["run_id"]) == (ORCH, root.run_id)
    return conversation_id, answer


def test_child_sources_not_cited_by_root_are_marked_and_shown_in_thread(sample, engine, database_url, monkeypatch):
    client, _, headers = sample
    conversation_id, answer = _root_answer(client, headers, engine, database_url, monkeypatch, UncitedRootModel)
    # Sửa đổi Spec 050: nút "báo cáo của agent con" là của message gốc (không phải nguồn con); lineage = nguồn thật.
    reports = [source for source in answer["source_refs"] if source["source_kind"] == "agent_report"]
    assert [item["agent_id"] for item in reports] == [ANALYST]
    lineage = [source["source_id"] for source in answer["source_refs"] if source["source_kind"] != "agent_report"]
    assert lineage, "message gốc vẫn giữ lineage nguồn của agent con"
    assert set(lineage) <= {item for source in answer["source_refs"] for item in source["derived_from"]}
    # Agent gốc không dẫn nguồn nào: mọi nguồn là của agent con.
    assert answer["child_source_ids"] == lineage

    top = next(thread for thread in _threads(client, headers, conversation_id) if thread["to_agent_ref"] == ANALYST)
    result = _thread(client, headers, conversation_id, top["thread_id"])["items"][-1]
    assert result["kind"] == "result"
    assert set(lineage) <= {source["source_id"] for source in result["source_refs"]}

    # Tin của người không có nguồn con.
    first = _main(client, headers, conversation_id)[0]
    assert (first["author_ref"], first["child_source_ids"]) == (MANAGER, [])


def test_child_sources_cited_by_root_stay_on_root_message(sample, engine, database_url, monkeypatch):
    client, _, headers = sample
    _, answer = _root_answer(client, headers, engine, database_url, monkeypatch, ThreadFlowModel)
    # K1: agent gốc dẫn lại citation số liệu của agent con → nguồn đó là của agent gốc; quy định do agent cháu đọc
    # (agent gốc không dẫn) là nguồn con, hiện trong trao đổi.
    with engine.connect() as conn:
        report = conn.execute(select(runs.c.output).where(runs.c.run_id == answer["run_id"])).scalar_one()["report"]
    cited = set(report["source_refs"])
    # Sửa đổi Spec 050: nút báo cáo của agent con không phải nguồn con.
    lineage = [source["source_id"] for source in answer["source_refs"] if source["source_kind"] != "agent_report"]
    assert cited & set(lineage)
    assert answer["child_source_ids"] == [source_id for source_id in lineage if source_id not in cited]
    assert answer["child_source_ids"], "nguồn agent gốc không dẫn vẫn được đánh dấu"
