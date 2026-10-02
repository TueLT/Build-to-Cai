"""Spec 052 trên PostgreSQL: file kết quả tool tự mô tả (`run_files.args/meta`, `.meta.json`, tên theo digest), tái dùng
file trong cùng request (dòng `reused`), trần số file, memo theo cây run/org, dọn memo, artifact của cây con.

Dữ liệu tổng hợp; không gọi server/model.
"""

import json
import uuid

import pytest
from sqlalchemy import insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from persistence.sandbox import PgSandboxStore, RunFileRejected, run_artifacts
from persistence.schema import execution_scopes, principals, run_files, runs, tool_call_memos
from persistence.tool_memos import PgToolMemos, purge_finished_memos

ORG, OTHER_ORG = "org-memo", "org-memo-khac"
CSV = b"vehicle_id,trang_thai,as_of\nX1,san_sang,2026-09-28T06:00:00+07:00\n"
ARGS = {"view": "vehicle_status_asof", "time_to": "2026-09-28 06:00"}
META = {"as_of": "2026-09-28T06:00:00+07:00", "rows": 1, "dataset": {"digest": "a" * 64}}


def seed(engine, org=ORG) -> dict[str, str]:
    """Run gốc + hai run con (anh em) của một request."""
    suffix = uuid.uuid4().hex[:8]
    with engine.begin() as conn:
        conn.execute(pg_insert(principals).values(principal_id=f"u-{org}", org_id=org, kind="user",
                                                  display_name="u").on_conflict_do_nothing(
            index_elements=["principal_id"]))
        scope = f"scope-memo-{suffix}"
        conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=org, initiator_user_id=f"u-{org}"))
        ids = {name: f"run-memo-{suffix}-{name}" for name in ("root", "a", "b")}
        for name, run_id in ids.items():
            conn.execute(insert(runs).values(
                run_id=run_id, org_id=org, initiator_id=f"u-{org}", agent_id=name, execution_scope_ref=scope,
                parent_run_id=None if name == "root" else ids["root"], objective="FIXTURE", status="running"))
    return ids


def finish(engine, *run_ids):
    with engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.run_id.in_(run_ids)).values(status="succeeded"))


def test_tool_result_file_is_self_describing_and_named_by_args_and_content(engine):
    ids = seed(engine)
    store = PgSandboxStore(engine, max_file_bytes=10_000, max_files=2)
    first = store.store_tool_result(run_id=ids["a"], agent_id="a", tool_id="export_tinh_trang_xe", call_id="c1",
                                    source_id="mcp:export_tinh_trang_xe:c1", content=CSV, args=ARGS, meta=META)
    same = store.store_tool_result(run_id=ids["b"], agent_id="b", tool_id="export_tinh_trang_xe", call_id="c2",
                                   source_id="mcp:export_tinh_trang_xe:c2", content=CSV, args=ARGS, meta=META)
    assert first.name == same.name and first.name.startswith("export-tinh-trang-xe-") and first.name.endswith(".csv")
    # Trần 2 file: `.meta.json` không tính, file thứ ba (dữ liệu khác) bị chặn.
    with pytest.raises(RunFileRejected):
        store.store_tool_result(run_id=ids["a"], agent_id="a", tool_id="export_tinh_trang_xe", call_id="c3",
                                source_id="mcp:export_tinh_trang_xe:c3", content=CSV + b"X2,sua_chua,x\n",
                                args={**ARGS, "time_to": "2026-09-29 06:00"}, meta=META)
    files = store.visible_files(ids["a"])
    by_name = {item.name: item for item in files}
    assert set(by_name) == {first.name, f"{first.name}.meta.json"}
    sidecar = json.loads(store.file_content(by_name[f"{first.name}.meta.json"].file_id))
    assert sidecar == {"file": first.name, "tool": "export_tinh_trang_xe", "args": ARGS, "meta": META,
                       "source_id": "mcp:export_tinh_trang_xe:c1"}
    listed = by_name[first.name]
    assert (listed.tool_id, listed.args, listed.meta["as_of"], listed.origin) == (
        "export_tinh_trang_xe", ARGS, META["as_of"], "tool_call")


def test_reused_file_is_visible_to_sibling_not_counted_and_read_from_original(engine):
    ids = seed(engine)
    store = PgSandboxStore(engine, max_file_bytes=10_000, max_files=1)
    original = store.store_tool_result(run_id=ids["a"], agent_id="a", tool_id="export_tinh_trang_xe", call_id="c1",
                                       source_id="mcp:export_tinh_trang_xe:c1", content=CSV, args=ARGS, meta=META)
    assert store.reuse_file(run_id=ids["b"], agent_id="b", file_id=original.file_id) is not None
    assert store.reuse_file(run_id=ids["b"], agent_id="b", file_id=original.file_id) is not None  # idempotent
    sibling = {item.name: item for item in store.visible_files(ids["b"])}
    assert set(sibling) == {original.name, f"{original.name}.meta.json"}
    assert (sibling[original.name].origin, sibling[f"{original.name}.meta.json"].origin) == ("reused", "meta")
    assert store.file_content(sibling[original.name].file_id) == CSV
    assert store.produced_budget(ids["root"]) == 0  # trần 1: chỉ file gốc được đếm
    finish(engine, ids["a"], ids["b"])
    # Run gốc thấy file một lần (dòng tái dùng trỏ tới file gốc cũng thấy được → bỏ).
    assert [item.name for item in store.visible_files(ids["root"]) if item.origin != "meta"] == [original.name]
    # Không qua request khác.
    other = seed(engine)
    assert store.reuse_file(run_id=other["a"], agent_id="a", file_id=original.file_id) is None
    # Artifact của cây con: lời gọi + meta rút gọn (không hash), số dòng, nguồn.
    (artifact,) = run_artifacts(engine, ids["b"])
    assert artifact == {"file_id": original.file_id, "name": original.name, "tool_id": "export_tinh_trang_xe",
                        "args": ARGS, "meta": {"as_of": META["as_of"], "rows": 1}, "row_count": 1,
                        "source_id": "mcp:export_tinh_trang_xe:c1"}


def test_memo_is_scoped_to_request_and_org_and_purged_when_tree_ends(engine):
    ids, other = seed(engine), seed(engine, OTHER_ORG)
    memos = PgToolMemos(engine)
    result = {"tool_id": "export_tinh_trang_xe", "call_id": "c1", "status": "ok"}
    memos.store(ids["a"], "k1", tool_id="export_tinh_trang_xe", call_id="c1", data_version="v", result=result,
                file_id=None)
    memos.store(ids["b"], "k1", tool_id="export_tinh_trang_xe", call_id="c2", data_version="v", result=result,
                file_id=None)  # song song cùng khóa: dòng đầu thắng
    hit = memos.lookup(ids["b"], "k1")
    assert hit is not None and hit.call_id == "c1" and hit.result == result
    assert memos.lookup(ids["root"], "k2") is None
    assert memos.lookup(seed(engine)["a"], "k1") is None and memos.lookup(other["a"], "k1") is None
    assert purge_finished_memos(engine) == 0 or memos.lookup(ids["a"], "k1") is not None
    finish(engine, ids["root"])
    purge_finished_memos(engine)
    assert memos.lookup(ids["a"], "k1") is None
    with engine.connect() as conn:
        assert conn.execute(select(tool_call_memos).where(tool_call_memos.c.root_run_id == ids["root"])).first() is None
        assert conn.execute(select(run_files.c.file_id).where(run_files.c.root_run_id == ids["root"])).first() is None
