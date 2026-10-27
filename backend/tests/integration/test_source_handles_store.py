"""Spec 050: bảng `conversation_source_handles` — gán theo lô, idempotent, run con song song, trần history mới.

Dữ liệu tổng hợp; model giả (không gọi model/network thật).
"""

import threading
import uuid

import pytest
from sqlalchemy import insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from domain.message_report import text_with_report
from domain.sources import SOURCE_REF_FIELDS, evidence_refs
from harness.runtime.messages import platform_message
from harness.runtime.source_handles import history_message_cost, source_key
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import conversation_source_handles, conversations, execution_scopes, messages, principals, runs
from persistence.source_handles import PgSourceHandleStore, conversation_handles
from test_agent_threads import ROOT_TEXT, ThreadFlowModel, _conversation_of, _start, _worker
from test_template_platform import MANAGER, ORCH, ORG, sample, seed  # noqa: F401
from persistence.tenancy import in_current_scope

# Spec 176: dùng corpus làm nguồn; chạy trên đường kho tri thức legacy.
pytestmark = pytest.mark.usefixtures("legacy_knowledge")

STORE_ORG = "org-source-handles"


def ref(source_id: str, version: str = "v1") -> dict:
    return {"source_id": source_id, "connection_ref": "c", "provider": "fixture", "locator": f"fixture://{source_id}",
            "source_version": version, "content_hash": "h", "citation_ref": source_id, "synthetic": True,
            "access_ref": source_id}


def sources(*refs: dict) -> dict:
    return {source_key(item["source_id"], item["source_version"]): item for item in refs}


def seed_tree(engine, *, conversation: bool = True) -> tuple[str, list[str]]:
    """Một hội thoại + run gốc + hai run con (dữ liệu tổng hợp)."""
    suffix = uuid.uuid4().hex[:8]
    conversation_id = f"conv-sh-{suffix}" if conversation else None
    with engine.begin() as conn:
        conn.execute(pg_insert(principals).values(principal_id="u-sh", org_id=STORE_ORG, kind="user",
                                                  display_name="u-sh").on_conflict_do_nothing(
            index_elements=["org_id", "principal_id"]))
        scope = f"scope-sh-{suffix}"
        conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=STORE_ORG, initiator_user_id="u-sh"))
        if conversation_id:
            conn.execute(insert(conversations).values(conversation_id=conversation_id, org_id=STORE_ORG,
                                                      created_by="u-sh", target_agent_id="a"))
        ids = [f"run-sh-{suffix}-{name}" for name in ("root", "c1", "c2")]
        for run_id in ids:
            conn.execute(insert(runs).values(
                run_id=run_id, org_id=STORE_ORG, conversation_id=conversation_id, initiator_id="u-sh", agent_id="a",
                execution_scope_ref=scope, parent_run_id=None if run_id == ids[0] else ids[0], objective="FIXTURE",
                status="running"))
    return conversation_id, ids


def test_batch_assignment_is_idempotent_versioned_and_append_only(engine):
    conversation_id, (root, child, _) = seed_tree(engine)
    store = PgSourceHandleStore(engine)
    first = store.assign(root, sources(ref("kb"), ref("mcp:t:1"), ref("mcp:t:2")))
    assert list(first.values()) == ["S1", "S2", "S3"]  # thứ tự xuất hiện
    assert store.assign(root, sources(ref("mcp:t:2"), ref("kb"))) == {"mcp:t:2@v1": "S3", "kb@v1": "S1"}
    # Run con cùng hội thoại: cùng nguồn → cùng số; version mới → handle mới; số cũ không đổi.
    assert store.assign(child, sources(ref("kb", "v2"), ref("kb"))) == {"kb@v2": "S4", "kb@v1": "S1"}
    with engine.connect() as conn:
        assert conversation_handles(conn, STORE_ORG, conversation_id) == {
            "kb@v1": "S1", "mcp:t:1@v1": "S2", "mcp:t:2@v1": "S3", "kb@v2": "S4"}
        stored = conn.execute(select(conversation_source_handles.c.source_ref).where(
            conversation_source_handles.c.conversation_id == conversation_id,
            conversation_source_handles.c.handle_no == 2)).scalar_one()
    assert stored == ref("mcp:t:1")  # SourceRef đủ cho view; audit vẫn đọc messages.source_refs


def test_run_without_conversation_returns_none(engine):
    _, (root, _, _) = seed_tree(engine, conversation=False)
    assert PgSourceHandleStore(engine).assign(root, sources(ref("kb"))) is None


def test_parallel_children_never_share_a_number(engine):
    conversation_id, (_, first, second) = seed_tree(engine)
    store = PgSourceHandleStore(engine)
    shared = [ref(f"shared-{n}") for n in range(5)]
    results: dict[str, dict] = {}
    barrier = threading.Barrier(2)

    def assign(run_id: str, own: str) -> None:
        barrier.wait()
        results[run_id] = store.assign(run_id, sources(*shared, *(ref(f"{own}-{n}") for n in range(5))))

    threads = [threading.Thread(target=in_current_scope(assign), args=(first, "a")),
               threading.Thread(target=in_current_scope(assign), args=(second, "b"))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    for key in sources(*shared):
        assert results[first][key] == results[second][key]
    with engine.connect() as conn:
        numbers = conn.execute(select(conversation_source_handles.c.handle_no).where(
            conversation_source_handles.c.conversation_id == conversation_id)).scalars().all()
    assert sorted(numbers) == list(range(1, 16))


def test_handles_shared_by_root_and_child_runs_and_history_budget_skips_with_note(sample, engine, database_url,
                                                                                  monkeypatch):
    client, services, headers = sample
    _start(client, headers, engine, monkeypatch, ThreadFlowModel)
    with postgres_checkpointer(database_url) as cp:
        root = _worker(engine, cp).poll_once()
    assert root.status == "succeeded", root
    conversation_id = _conversation_of(engine, root.run_id)
    with engine.connect() as conn:
        handles = conversation_handles(conn, ORG, conversation_id)
        numbers = sorted(int(item[1:]) for item in handles.values())
        # Spec 054: hội thoại chính có thêm câu tiến độ của agent gốc; tin cần kiểm là câu trả lời cuối.
        final = conn.execute(select(messages).where(
            messages.c.message_id == f"msg:{root.run_id}:final")).mappings().one()
    # Một dãy cho cả cây run (gốc + con), không trùng, không khoảng trống.
    assert handles and numbers == list(range(1, len(numbers) + 1))
    # Message lưu SourceRef đủ 9 field (audit không cần bảng handle), text không chứa handle. Sửa đổi Spec 050
    # (04/10/2026): kèm phần hiển thị và nút báo cáo của agent con (không phải nguồn, không có handle).
    sources = evidence_refs(final["source_refs"])
    assert sources and all(set(SOURCE_REF_FIELDS) <= item.keys() for item in sources)
    assert all(len(item) == 9 for item in sources)
    assert all(source_key(item["source_id"], item["source_version"]) in handles for item in sources)

    # History đưa vào model chữ của tin + report nối dòng (Spec 054 §4).
    cost = history_message_cost(text_with_report(final["text"], final["report"]), sources, dict(handles),
                                set())
    assert cost > len(final["text"])  # trần đếm cả handle + chú giải
    note = platform_message("history.over_budget", author=ORCH, chars=str(cost))
    assert cost - 1 - len(note) >= len(ROOT_TEXT)
    monkeypatch.setenv("CAI_CONTEXT_HISTORY_CHARS", str(cost - 1))
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(MANAGER),
                         json={"target_agent_id": ORCH, "text": "Tóm tắt lại giúp tôi."})
    assert posted.status_code == 202, posted.text
    with postgres_checkpointer(database_url) as cp:
        second = _worker(engine, cp).poll_once()
    assert second.status == "succeeded", second
    # Message mới nhất vượt phần trần còn lại → ghi chú; vòng lặp tiếp tục, message cũ hơn vẫn vào (không `break`).
    history = [(m.author_ref, m.text) for m in ThreadFlowModel.contexts[-1].history]
    assert history == [(MANAGER, ROOT_TEXT), (ORCH, note)]
