"""SQL row-level security theo org cho migration (Spec 110 §2, ADR 020).

Bảng mới có cột org phải bật policy trong chính migration tạo bảng, nếu không `tests/integration/test_rls_policies.py`
fail:

    from persistence.rls import enable_org_rls

    def upgrade():
        op.execute("CREATE TABLE widgets (org_id TEXT NOT NULL, ...)")
        for statement in enable_org_rls("widgets"):
            op.execute(statement)

    def downgrade():
        for statement in disable_org_rls("widgets"):
            op.execute(statement)
        op.execute("DROP TABLE widgets")

Bảng không có cột org phải được khai trong `RLS_EXEMPT_TABLES` (kèm lý do) của test đó. Policy chỉ gọi các hàm SQL của
migration 0078 (`cai_rls_is_system`, `cai_rls_tenant_orgs`), nên đổi cách tính tenant là đổi hàm, không sửa policy của
từng bảng. Module này chỉ sinh SQL (không import schema), migration cũ gọi lại được mãi: không đổi nghĩa các hàm ở đây.
"""

POLICY_NAME = "tenant_isolation"
APP_ROLE = "cai_app_rw"

_ALLOWED = "((SELECT cai_rls_is_system()) OR {column} = ANY ((SELECT cai_rls_tenant_orgs())::text[]))"


def tenant_predicate(column: str = "org_id") -> str:
    """Biểu thức policy: phạm vi hệ thống, hoặc `column` thuộc cây tenant của phạm vi hiện hành.

    Hai sub-select không phụ thuộc dòng nên PostgreSQL tính một lần mỗi câu lệnh (InitPlan), không gọi hàm theo từng dòng.
    """
    if not column.replace("_", "").isalnum():
        raise ValueError(f"tên cột không hợp lệ: {column!r}")
    return _ALLOWED.format(column=column)


def enable_org_rls(table: str, column: str = "org_id") -> list[str]:
    """Bật RLS và tạo policy đọc/ghi theo tenant cho `table` (cột org là `column`)."""
    _check_identifier(table)
    predicate = tenant_predicate(column)
    return [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"CREATE POLICY {POLICY_NAME} ON {table} USING {predicate} WITH CHECK {predicate}",
    ]


def disable_org_rls(table: str) -> list[str]:
    _check_identifier(table)
    return [
        f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table}",
        f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY",
    ]


def _check_identifier(name: str) -> None:
    if not name.replace("_", "").isalnum() or not name[0].isalpha():
        raise ValueError(f"tên bảng không hợp lệ: {name!r}")
