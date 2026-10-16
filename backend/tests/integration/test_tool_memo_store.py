"""Spec 052 trên PostgreSQL: file kết quả tool tự mô tả (`run_files.args/meta`, `.meta.json`, tên theo digest), tái dùng
file trong cùng request (dòng `reused`), trần số file, memo theo cây run/org, dọn memo, file của cây con. R-03: trần
file theo run + trần cây, lỗi chỉ cách tái dùng, file cha truyền cho con qua `input_refs`, ứng viên memo phủ lời gọi.

Dữ liệu tổng hợp; không gọi server/model.
"""

import json
import uuid

import pytest
from sqlalchemy import insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from persistence.sandbox import REUSE_HINT, PgSandboxStore, RunFileRejected, run_file_refs, run_tree_files
from persistence.schema import assignments, execution_scopes, principals, run_files, runs, tool_call_memos
from persistence.tool_memos import PgToolMemos, purge_finished_memos

ORG, OTHER_ORG = "org-memo", "org-memo-khac"
CSV = b"vehicle_id,trang_thai,as_of\nX1,san_sang,2026-09-28T06:00:00+07:00\n"
ARGS = {"view": "vehicle_status_asof", "time_to": "2026-09-28 06:00"}
META = {"as_of": "2026-09-28T06:00:00+07:00", "rows": 1, "dataset": {"digest": "a" * 64}}


def seed(engine, org=ORG, children=("a", "b")) -> dict[str, str]:
    """Run gốc + các run con (anh em) của một request."""
    suffix = uuid.uuid4().hex[:8]
    with engine.begin() as conn:
        conn.execute(pg_insert(principals).values(principal_id=f"u-{org}", org_id=org, kind="user",
                                                  display_name="u").on_conflict_do_nothing(
            index_elements=["org_id", "principal_id"]))
        scope = f"scope-memo-{suffix}"
        conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=org, initiator_user_id=f"u-{org}"))
        ids = {name: f"run-memo-{suffix}-{name}" for name in ("root", *children)}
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
    store = PgSandboxStore(engine, max_file_bytes=10_000, max_files=2, max_tree_files=2)
    first = store.store_tool_result(run_id=ids["a"], agent_id="a", tool_id="fleet_export_vehicles", call_id="c1",
                                    source_id="mcp:fleet_export_vehicles:c1", content=CSV, args=ARGS, meta=META)
    same = store.store_tool_result(run_id=ids["b"], agent_id="b", tool_id="fleet_export_vehicles", call_id="c2",
                                   source_id="mcp:fleet_export_vehicles:c2", content=CSV, args=ARGS, meta=META)
    assert first.name == same.name and first.name.startswith("fleet-export-vehicles-") and first.name.endswith(".csv")
    # Trần cây 2 file: `.meta.json` không tính, file thứ ba (dữ liệu khác) bị chặn.
    with pytest.raises(RunFileRejected):
        store.store_tool_result(run_id=ids["a"], agent_id="a", tool_id="fleet_export_vehicles", call_id="c3",
                                source_id="mcp:fleet_export_vehicles:c3", content=CSV + b"X2,sua_chua,x\n",
                                args={**ARGS, "time_to": "2026-09-29 06:00"}, meta=META)
    files = store.visible_files(ids["a"])
    by_name = {item.name: item for item in files}
    assert set(by_name) == {first.name, f"{first.name}.meta.json"}
    sidecar = json.loads(store.file_content(by_name[f"{first.name}.meta.json"].file_id))
    assert sidecar == {"file": first.name, "tool": "fleet_export_vehicles", "args": ARGS, "meta": META,
                       "source_id": "mcp:fleet_export_vehicles:c1"}
    listed = by_name[first.name]
    assert (listed.tool_id, listed.args, listed.meta["as_of"], listed.origin) == (
        "fleet_export_vehicles", ARGS, META["as_of"], "tool_call")


def test_reused_file_is_visible_to_sibling_not_counted_and_read_from_original(engine):
    ids = seed(engine)
    store = PgSandboxStore(engine, max_file_bytes=10_000, max_files=1, max_tree_files=1)
    original = store.store_tool_result(run_id=ids["a"], agent_id="a", tool_id="fleet_export_vehicles", call_id="c1",
                                       source_id="mcp:fleet_export_vehicles:c1", content=CSV, args=ARGS, meta=META)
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
    # File của cây con: lời gọi + meta rút gọn (không hash), số dòng, nguồn.
    (child_file,) = run_tree_files(engine, ids["b"])
    assert child_file == {"file_id": original.file_id, "name": original.name, "tool_id": "fleet_export_vehicles",
                        "args": ARGS, "meta": {"as_of": META["as_of"], "rows": 1}, "row_count": 1,
                        "source_id": "mcp:fleet_export_vehicles:c1"}


def test_memo_is_scoped_to_request_and_org_and_purged_when_tree_ends(engine):
    ids, other = seed(engine), seed(engine, OTHER_ORG)
    memos = PgToolMemos(engine)
    result = {"tool_id": "fleet_export_vehicles", "call_id": "c1", "status": "ok"}
    memos.store(ids["a"], "k1", tool_id="fleet_export_vehicles", call_id="c1", data_version="v", result=result,
                file_id=None)
    memos.store(ids["b"], "k1", tool_id="fleet_export_vehicles", call_id="c2", data_version="v", result=result,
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


def store_export(store, ids, run, call, content=CSV, args=ARGS):
    return store.store_tool_result(run_id=ids[run], agent_id=run, tool_id="fleet_export_vehicles", call_id=call,
                                   source_id=f"mcp:fleet_export_vehicles:{call}", content=content, args=args, meta=META)


def test_file_cap_is_per_run_with_tree_ceiling_and_error_tells_model_to_reuse(engine):
    ids = seed(engine)
    store = PgSandboxStore(engine, max_file_bytes=10_000, max_files=2, max_tree_files=3)
    store_export(store, ids, "a", "c1")
    store_export(store, ids, "a", "c2", content=CSV + b"X2,sua_chua,x\n")
    assert store.produced_budget(ids["a"]) == 0 and store.produced_budget(ids["b"]) == 1
    with pytest.raises(RunFileRejected) as per_run:
        store_export(store, ids, "a", "c3", content=CSV + b"X3,sua_chua,x\n")
    assert per_run.value.code == "not_allowed" and "CAI_SANDBOX_MAX_FILES_PER_RUN=2" in per_run.value.message
    assert REUSE_HINT in per_run.value.message and "input_refs" in per_run.value.message
    # Run khác vẫn export được tới trần của cả cây (3); `.meta.json` không tính.
    store_export(store, ids, "b", "c4", content=CSV + b"X4,sua_chua,x\n")
    assert store.produced_budget(ids["b"]) == 0
    with pytest.raises(RunFileRejected) as per_tree:
        store_export(store, ids, "b", "c5", content=CSV + b"X5,sua_chua,x\n")
    assert "cây run" in per_tree.value.message and "tối đa 3" in per_tree.value.message
    assert REUSE_HINT in per_tree.value.message


def assign(engine, ids, child, input_refs):
    with engine.begin() as conn:
        conn.execute(insert(assignments).values(
            assignment_id=f"as-{ids[child]}", org_id=ORG, parent_run_id=ids["root"], child_run_id=ids[child],
            delegation_key=f"k-{child}", target_agent_id=child, objective="FIXTURE", input_refs=input_refs,
            allowed_scope_ref="s", status="dispatched"))


def test_parent_passes_exported_files_to_confirmation_child_via_input_refs(engine):
    ids = seed(engine, children=("a", "b", "c", "d"))
    store = PgSandboxStore(engine, max_file_bytes=10_000, max_files=1, max_tree_files=3)
    original = store_export(store, ids, "a", "c1")
    unfinished = store_export(store, ids, "b", "c2", content=CSV + b"X2,sua_chua,x\n")
    finish(engine, ids["a"])  # vòng đầu của a xong; b còn chạy (cha chưa thấy file của b)
    other = seed(engine)
    foreign = store_export(PgSandboxStore(engine, max_file_bytes=10_000, max_files=1), other, "a", "c9")
    finish(engine, other["a"])
    # Vòng xác nhận: cha giao c kèm file của a (dạng `rf_…` và `file:rf_…`), file b chưa trả, file request khác.
    assign(engine, ids, "c", [f"file:{original.file_id}", unfinished.file_id, foreign.file_id, "file:cf_" + "0" * 32,
                              original.file_id])
    seen = {item.name: item for item in store.visible_files(ids["c"])}
    assert set(seen) == {original.name, f"{original.name}.meta.json"}
    assert (seen[original.name].origin, seen[original.name].args) == ("reused", ARGS)
    assert store.file_content(seen[original.name].file_id) == CSV
    assert len(store.visible_files(ids["c"])) == 2  # gọi lại không thêm dòng
    # Không tính trần: cây vẫn chỉ đếm 2 file (a, b), c vẫn còn chỗ cho một file của mình.
    assert store.produced_budget(ids["c"]) == 1
    with engine.connect() as conn:
        counted = conn.execute(select(run_files.c.origin).where(run_files.c.run_id == ids["c"])).scalars().all()
    assert sorted(counted) == ["meta", "reused"]
    # Cha truyền tiếp file_id của dòng tái dùng mà cha thấy (run con đã xong) → trỏ về file gốc.
    finish(engine, ids["c"])
    reused_id = next(item.file_id for item in store.visible_files(ids["c"]) if item.origin == "reused")
    assign(engine, ids, "d", [reused_id])
    (passed,) = [item for item in store.visible_files(ids["d"]) if item.origin != "meta"]
    assert passed.name == original.name and store.file_content(passed.file_id) == CSV
    (child_file,) = run_tree_files(engine, ids["c"])
    assert child_file["file_id"] == original.file_id
    assert run_file_refs([f"file:{original.file_id}", original.file_id, "rf_x", None, " "]) == [original.file_id]


def test_memo_candidates_carry_key_and_file_columns_meta_for_covering(engine):
    ids = seed(engine)
    store = PgSandboxStore(engine, max_file_bytes=10_000, max_files=5)
    stored = store_export(store, ids, "a", "c1")
    memos = PgToolMemos(engine)
    result = {"tool_id": "fleet_export_vehicles", "call_id": "c1", "status": "ok", "args": ARGS}
    memos.store(ids["a"], "k1", tool_id="fleet_export_vehicles", call_id="c1", data_version="v", result=result,
                file_id=stored.file_id)
    memos.store(ids["a"], "k2", tool_id="fleet_describe_vehicles", call_id="c2", data_version="v", result=result,
                file_id=None)
    (candidate,) = memos.candidates(ids["b"], "fleet_export_vehicles")
    assert (candidate.memo_key, candidate.file_id, candidate.result["args"]) == ("k1", stored.file_id, ARGS)
    assert candidate.columns == ("vehicle_id", "trang_thai", "as_of") and candidate.meta == META
    assert memos.candidates(seed(engine)["a"], "fleet_export_vehicles") == []  # request khác
