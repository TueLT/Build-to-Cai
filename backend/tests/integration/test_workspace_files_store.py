"""Built-in `workspace_files` (Spec 031 §1) trên PostgreSQL thật: list/read/write file của cây run qua
`PgSandboxStore` — trần số file/byte, `.meta.json`, tên ASCII, luật `source.read`.

Dữ liệu tổng hợp; không gọi server/model. Quyền `source.read` mô phỏng bằng callable (gate thật kiểm ở
`PlatformServices.authorize`, có audit).
"""

import uuid

from persistence.sandbox import PgSandboxStore
from harness.runtime.workspace import WorkspaceFilesTool
from persistence.schema import execution_scopes, principals, runs
from sqlalchemy import insert
from sqlalchemy.dialects.postgresql import insert as pg_insert

ORG = "org-workspace"
CSV = b"ten,gia_tri\nso_don,42\n"


def seed(engine, org=ORG) -> dict[str, str]:
    suffix = uuid.uuid4().hex[:8]
    with engine.begin() as conn:
        conn.execute(pg_insert(principals).values(principal_id=f"u-{org}", org_id=org, kind="user",
                                                  display_name="u").on_conflict_do_nothing(
            index_elements=["principal_id"]))
        scope = f"scope-ws-{suffix}"
        conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=org, initiator_user_id=f"u-{org}"))
        ids = {name: f"run-ws-{suffix}-{name}" for name in ("root", "child")}
        for name, run_id in ids.items():
            conn.execute(insert(runs).values(
                run_id=run_id, org_id=org, initiator_id=f"u-{org}", agent_id=name, execution_scope_ref=scope,
                parent_run_id=None if name == "root" else ids["root"], objective="FIXTURE", status="running"))
    return ids


def make_tool(engine, permits=lambda scope, source: True, *, max_files: int = 5) -> \
        tuple[WorkspaceFilesTool, PgSandboxStore]:
    store = PgSandboxStore(engine, max_file_bytes=10_000, max_files=max_files)
    return WorkspaceFilesTool(store, permits=permits, max_chars=1000), store


def test_list_read_write_on_real_store(engine):
    ids = seed(engine)
    tool, store = make_tool(engine)
    exported = store.store_tool_result(run_id=ids["root"], agent_id="root", tool_id="export_tinh_trang_xe",
                                       call_id="c1", source_id="mcp:export_tinh_trang_xe:c1", content=CSV)
    # list: run con đang chạy không thấy file của cha/cây khác.
    result = tool.run(_q("list"), run_id=ids["child"], agent_id="child", scope_ref="s", call_id="c2")
    assert result.status == "ok"
    assert "chưa có file" in result.evidence[0].excerpt

    # run gốc thấy file export của chính nó (run con đang chạy không đóng góp).
    result = tool.run(_q("list"), run_id=ids["root"], agent_id="root", scope_ref="s", call_id="c3")
    assert exported.name in result.evidence[0].excerpt

    # write: tên do agent chọn, hạ về tên an toàn; file mới thấy được ngay ở lượt sau.
    written = tool.run(_q("write", name="tổng hợp.csv", content="a,b\n1,2\n"), run_id=ids["root"], agent_id="root",
                       scope_ref="s", call_id="c4")
    assert written.status == "ok"
    listed = tool.run(_q("list"), run_id=ids["root"], agent_id="root", scope_ref="s", call_id="c5")
    assert "tong-hop.csv" in listed.evidence[0].excerpt

    # read theo tên (bỏ dấu ASCII khớp), có chunk; đọc file export theo file_id.
    chunk = tool.run(_q("read", name="tong-hop.csv"), run_id=ids["root"], agent_id="root", scope_ref="s", call_id="c6")
    assert chunk.status == "ok" and "1,2" in chunk.evidence[0].excerpt
    by_origin = tool.run(_q("read", file_id=exported.file_id), run_id=ids["root"], agent_id="root", scope_ref="s",
                         call_id="c7")
    assert by_origin.status == "ok" and "so_don,42" in by_origin.evidence[0].excerpt
    assert by_origin.evidence[0].source_ref.source_id == "mcp:export_tinh_trang_xe:c1"


def test_write_budget_rejection_is_structured_error(engine):
    ids = seed(engine)
    tool, _ = make_tool(engine, max_files=1)
    first = tool.run(_q("write", name="mot.txt", content="1"), run_id=ids["root"], agent_id="root", scope_ref="s",
                     call_id="c1")
    assert first.status == "ok"
    second = tool.run(_q("write", name="hai.txt", content="2"), run_id=ids["root"], agent_id="root", scope_ref="s",
                      call_id="c2")
    assert second.status == "error"
    assert second.error.code == "not_allowed"
    assert "REUSE" in second.error.message or "file" in second.error.message


def test_read_denied_without_source_read(engine):
    ids = seed(engine)
    tool, store = make_tool(engine, permits=lambda scope, source: False)
    row = store.store_tool_result(run_id=ids["root"], agent_id="root", tool_id="export", call_id="c1",
                                  source_id="mcp:export:c1", content=CSV)
    result = tool.run(_q("read", name=row.name), run_id=ids["root"], agent_id="root",
                      scope_ref="s", call_id="c2")
    assert result.status == "error"
    assert result.error.code == "not_allowed"


def _q(op: str, **kwargs) -> dict:
    from harness.runtime.types import WorkspaceQuery

    return WorkspaceQuery.model_validate({"op": op, **kwargs})
