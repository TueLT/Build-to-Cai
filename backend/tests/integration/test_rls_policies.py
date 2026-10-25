"""Row-level security theo tenant (Spec 110, ADR 020) trên PostgreSQL thật.

- Mọi bảng có cột org bật RLS và có policy `tenant_isolation`; bảng không có cột org phải nằm trong `RLS_EXEMPT_TABLES`
  kèm lý do. Thread khác thêm bảng mới mà quên `persistence.rls.enable_org_rls` thì test này fail.
- Vai trò của app trong test (như ở production) không superuser, không BYPASSRLS, không sở hữu bảng, không DDL/TRUNCATE.
- Hành vi: không phạm vi → không thấy/không ghi được gì; phạm vi tenant → chỉ org gốc và các space của nó; tạo space mới
  trong phạm vi tenant được, tạo org của tenant khác không được; phạm vi hệ thống thấy mọi org; `tenant_scope` không mở
  rộng từ phạm vi tenant sang tenant khác.

Dữ liệu tổng hợp; org dùng tiền tố `rls-` riêng của file này.
"""

import uuid

import pytest
from sqlalchemy import insert, select, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from persistence.db import require_rls_role
from persistence.schema import orgs, principals
from persistence.tenancy import bypasses_rls, no_scope, system_scope, tenant_scope
from persistence.app_role import ensure_app_role
from persistence.rls import APP_ROLE

pytestmark = pytest.mark.goal("B1")  # Spec 110: cô lập tenant bằng RLS

ORG_COLUMNS = ("org_id", "owner_org_id")
# Bảng không có cột org (không bật RLS) và lý do; thêm bảng như vậy phải khai ở đây.
RLS_EXEMPT_TABLES = {
    "alembic_version": "Phiên bản schema của Alembic; app chỉ có quyền SELECT.",
    "google_signin_states": "State/nonce một lần của luồng đăng nhập Google, trước khi có danh tính (chỉ lưu hash).",
    "model_rate_buckets": "Token bucket TPM dùng chung của deployment theo khóa API, không chứa dữ liệu org.",
    "model_rate_waiters": "Hàng chờ của bộ giới hạn TPM dùng chung (holder, số token), không chứa dữ liệu org.",
    "rate_limit_windows": "Bộ đếm giới hạn tần suất trước khi có danh tính (Spec 112 §7): bucket là HMAC, không chứa dữ liệu org.",
}
# Bảng checkpoint của LangGraph (tạo ngoài Alembic) không có cột org: chỉ worker đọc theo thread id của run; không route
# API nào đọc. Ghi nhận ở Spec 110 §4.
LANGGRAPH_PREFIX = "checkpoint"


def _tables(conn) -> dict[str, dict]:
    rows = conn.execute(text("""
        SELECT c.relname AS name, c.relrowsecurity AS rls, c.relforcerowsecurity AS force,
               array_agg(a.attname::text) FILTER (WHERE a.attname IS NOT NULL) AS columns
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        LEFT JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
        GROUP BY c.relname, c.relrowsecurity, c.relforcerowsecurity""")).mappings().all()
    return {row["name"]: dict(row) for row in rows}


def _policies(conn) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for row in conn.execute(text(
            "SELECT tablename, policyname, cmd, qual, with_check FROM pg_policies WHERE schemaname = 'public'")).mappings():
        out.setdefault(row["tablename"], []).append(dict(row))
    return out


def test_every_org_table_has_a_tenant_policy(owner_engine):
    with owner_engine.connect() as conn:
        tables, policies = _tables(conn), _policies(conn)
    missing, unexpected_exempt, unknown = [], [], []
    for name, table in sorted(tables.items()):
        if name.startswith(LANGGRAPH_PREFIX):
            continue
        org_column = next((column for column in ORG_COLUMNS if column in (table["columns"] or [])), None)
        if org_column is None:
            if name not in RLS_EXEMPT_TABLES:
                unknown.append(name)
            continue
        if name in RLS_EXEMPT_TABLES:
            unexpected_exempt.append(name)
        table_policies = [p for p in policies.get(name, []) if p["policyname"] == "tenant_isolation"]
        if not table["rls"] or not table_policies:
            missing.append(name)
            continue
        policy = table_policies[0]
        # Đọc và ghi đều theo tenant (một policy ALL có cả USING và WITH CHECK).
        assert policy["cmd"] == "ALL", (name, policy)
        assert "cai_rls_tenant_orgs" in policy["qual"] and policy["with_check"], (name, policy)
    assert not missing, f"Bảng có cột org nhưng chưa bật policy (dùng persistence.rls.enable_org_rls): {missing}"
    assert not unknown, f"Bảng không có cột org chưa khai trong RLS_EXEMPT_TABLES: {unknown}"
    assert not unexpected_exempt, f"Bảng có cột org không được miễn RLS: {unexpected_exempt}"


def test_exempt_tables_still_exist(owner_engine):
    with owner_engine.connect() as conn:
        tables = _tables(conn)
    assert set(RLS_EXEMPT_TABLES) <= set(tables), "Xóa khỏi RLS_EXEMPT_TABLES bảng không còn tồn tại"


def test_app_role_cannot_bypass_rls(engine):
    assert bypasses_rls(engine) is None
    require_rls_role(engine, "production")  # không raise
    with engine.connect() as conn:
        role = conn.execute(text(
            "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname = current_user")).one()
    assert role == (False, False, False, False)


def test_ensure_app_role_is_idempotent_and_skips_a_single_role_setup(owner_engine, engine):
    """`python -m persistence.app_role ensure` (deploy): chạy lại vẫn ra cùng vai trò (không lỗi, giữ vai trò đã có); hai URL
    cùng vai trò thì không làm gì."""
    owner_url = owner_engine.url.render_as_string(hide_password=False)
    app_url = engine.url.render_as_string(hide_password=False)
    assert ensure_app_role(owner_url, app_url) == engine.url.username
    assert ensure_app_role(owner_url, app_url) == engine.url.username
    assert ensure_app_role(owner_url, owner_url) is None
    with engine.connect() as conn:
        member = conn.execute(text("SELECT pg_has_role(current_user, :group, 'MEMBER')"), {"group": APP_ROLE}).scalar()
    assert member is True


def test_owner_role_is_refused_in_production(owner_engine):
    assert bypasses_rls(owner_engine) is not None
    with pytest.raises(RuntimeError, match="row-level security"):
        require_rls_role(owner_engine, "production")


@pytest.mark.parametrize("statement", [
    "TRUNCATE principals",
    "CREATE TABLE rls_should_not_exist (a int)",
    "ALTER TABLE principals DISABLE ROW LEVEL SECURITY",
    "DROP POLICY tenant_isolation ON principals",
    "INSERT INTO alembic_version (version_num) VALUES ('x')",
])
def test_app_role_has_no_ddl(engine, statement):
    with system_scope("test: quyền của vai trò app"), pytest.raises((ProgrammingError, DBAPIError)):
        with engine.begin() as conn:
            conn.execute(text(statement))


@pytest.fixture(scope="module")
def tenants(engine):
    """Hai tenant tổng hợp: A (gốc + một space) và B (gốc), mỗi org một người."""
    suffix = uuid.uuid4().hex[:8]
    a, a_space, b = f"rls-a-{suffix}", f"rls-a-{suffix}-space", f"rls-b-{suffix}"
    with system_scope("test: seed tenant"), engine.begin() as conn:
        conn.execute(insert(orgs), [
            {"org_id": a, "name": "A", "created_by": "test"},
            {"org_id": b, "name": "B", "created_by": "test"},
        ])
        conn.execute(insert(orgs).values(org_id=a_space, parent_org_id=a, name="A space", created_by="test"))
        conn.execute(insert(principals), [
            {"principal_id": f"u-{org}", "org_id": org, "kind": "user", "display_name": org}
            for org in (a, a_space, b)])
    return {"a": a, "a_space": a_space, "b": b}


def _visible(engine, *orgs_: str) -> set[str]:
    with engine.connect() as conn:
        return set(conn.execute(select(principals.c.org_id).where(principals.c.org_id.in_(orgs_))).scalars())


def test_no_scope_sees_nothing_and_writes_nothing(engine, tenants):
    with no_scope():
        assert _visible(engine, *tenants.values()) == set()
        with pytest.raises(DBAPIError, match="row-level security"), engine.begin() as conn:
            conn.execute(insert(principals).values(principal_id="u-x", org_id=tenants["a"], kind="user",
                                                   display_name="x"))


def test_tenant_scope_sees_root_and_spaces_only(engine, tenants):
    a, a_space, b = tenants["a"], tenants["a_space"], tenants["b"]
    with no_scope():
        for acting in (a, a_space):
            with tenant_scope(acting):
                assert _visible(engine, a, a_space, b) == {a, a_space}
        with tenant_scope(b):
            assert _visible(engine, a, a_space, b) == {b}


def test_tenant_scope_cannot_write_or_move_rows_into_another_tenant(engine, tenants):
    a, b = tenants["a"], tenants["b"]
    with no_scope(), tenant_scope(b):
        with pytest.raises(DBAPIError, match="row-level security"), engine.begin() as conn:
            conn.execute(insert(principals).values(principal_id="u-intruder", org_id=a, kind="user", display_name="x"))
        with engine.begin() as conn:
            changed = conn.execute(text("UPDATE principals SET display_name = 'hacked' WHERE org_id = :a"), {"a": a})
            assert changed.rowcount == 0
            deleted = conn.execute(text("DELETE FROM principals WHERE org_id = :a"), {"a": a})
            assert deleted.rowcount == 0
        with pytest.raises(DBAPIError, match="row-level security"), engine.begin() as conn:
            conn.execute(text("UPDATE principals SET org_id = :a WHERE org_id = :b"), {"a": a, "b": b})
    with engine.connect() as conn:
        name = conn.execute(select(principals.c.display_name).where(principals.c.org_id == a)).scalar_one()
    assert name == a


def test_tenant_can_open_a_space_but_not_in_another_tenant(engine, tenants):
    a, b = tenants["a"], tenants["b"]
    new_space = f"{a}-new"
    with no_scope(), tenant_scope(a):
        with engine.begin() as conn:
            conn.execute(insert(orgs).values(org_id=new_space, parent_org_id=a, name="Mới", created_by="test"))
            # Cùng transaction: org con vừa tạo thuộc tenant ngay ở câu lệnh kế tiếp.
            conn.execute(insert(principals).values(principal_id="u-new", org_id=new_space, kind="user",
                                                   display_name="Mới"))
        with pytest.raises(DBAPIError, match="row-level security"), engine.begin() as conn:
            conn.execute(insert(orgs).values(org_id=f"{b}-stolen", parent_org_id=b, name="x", created_by="test"))
        assert new_space in _visible(engine, new_space)


def test_tenant_scope_never_widens_to_another_tenant(engine, tenants):
    a, b = tenants["a"], tenants["b"]
    with no_scope(), tenant_scope(a), tenant_scope(b):
        assert _visible(engine, a, b) == {a}


def test_system_scope_sees_every_tenant(engine, tenants):
    with no_scope(), system_scope("test: quét mọi tenant"):
        assert _visible(engine, *tenants.values()) == set(tenants.values())


def test_policy_is_evaluated_once_per_statement(engine, tenants):
    """Hàm tenant nằm trong InitPlan (tính một lần mỗi câu lệnh), không gọi theo từng dòng; vẫn dùng được index.

    Tắt seq scan cho câu EXPLAIN: bảng nhỏ thì planner có thể chọn seq scan tùy thống kê (chạy chung nhiều test thì đỏ ngẫu
    nhiên); policy chặn index thì planner vẫn phải seq scan và test vẫn đỏ."""
    with no_scope(), tenant_scope(tenants["a"]), engine.connect() as conn:
        conn.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(conn.execute(text(
            "EXPLAIN SELECT * FROM principals WHERE org_id = :a AND principal_id = 'u-x'"), {"a": tenants["a"]}).scalars())
    assert "InitPlan" in plan and "Index" in plan, plan
