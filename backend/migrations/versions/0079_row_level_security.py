"""Row-level security theo tenant trên mọi bảng của org (Spec 110, ADR 020).

- Vai trò nhóm `cai_app_rw` (NOLOGIN, không BYPASSRLS): quyền DML trên mọi bảng, không DDL, không TRUNCATE. Vai trò đăng
  nhập của app (`CAI_DATABASE_URL`) là thành viên của nhóm này; vai trò chạy migration (chủ bảng) đi qua RLS vì sở hữu
  bảng (không đặt FORCE). Migration cần CREATEROLE khi nhóm chưa có.
- Hàm `cai_rls_*`: đọc `cai.org` / `cai.scope` mà app đặt ở đầu mỗi transaction (`persistence.tenancy`). Cây tenant = org
  gốc của `cai.org` và các org con của nó (Spec 087: org con có cha là org gốc).
- Policy `tenant_isolation` trên mọi bảng có cột org (`persistence.rls.enable_org_rls`); `orgs` cho phép ghi org con mới
  của tenant; `template_defs`/`template_def_blobs` theo `owner_org_id`.

Bảng không có cột org không bật RLS: `alembic_version` (app chỉ đọc), `google_signin_states` (luồng đăng nhập chưa có danh
tính), `model_rate_buckets`/`model_rate_waiters` (bộ giới hạn TPM dùng chung của deployment). SQL tường minh, không import
`persistence.schema`.
"""
from alembic import op

from persistence.rls import APP_ROLE, disable_org_rls, enable_org_rls, tenant_predicate

revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None

ORG_TABLES = (
    "agent_config_bundles", "agent_config_revisions", "agent_pins", "artifact_data", "artifact_states",
    "artifact_versions", "artifacts", "assignments", "audit_events", "channel_identities", "conversation_files",
    "conversation_source_handles", "conversation_summaries", "conversation_summary_jobs", "conversations", "corpora",
    "corpus_snapshots", "corpus_states", "decisions", "effects", "email_outbox", "execution_scopes", "google_identities",
    "idempotency_keys", "identity_link_codes", "knowledge_chunks", "knowledge_index_current", "member_profiles",
    "memory_file_revisions", "memory_files", "messages", "notifications", "org_model_settings", "outbox_events",
    "principals", "proposals", "receipts", "role_memberships", "routine_occurrences", "routines",
    "run_config_snapshots", "run_debate_arguments", "run_debates", "run_files", "run_plans", "run_replies",
    "run_steps", "run_tree_budgets", "run_usage", "runs", "runtime_outcomes", "sandbox_containers",
    "sandbox_executions", "scope_entries", "tasks", "template_blobs", "template_change_dismissals",
    "template_current", "template_versions", "ticket_comments", "ticket_counters", "tickets", "tool_call_memos",
    "turn_requests", "user_preferences", "user_sessions", "workspace_layouts",
)
OWNER_ORG_TABLES = ("template_defs", "template_def_blobs")
READ_ONLY_TABLES = ("alembic_version",)

FUNCTIONS = """
CREATE FUNCTION cai_rls_is_system() RETURNS boolean LANGUAGE sql STABLE PARALLEL SAFE AS
$$ SELECT coalesce(current_setting('cai.scope', true), '') = 'system' $$;

CREATE FUNCTION cai_rls_org() RETURNS text LANGUAGE sql STABLE PARALLEL SAFE AS
$$ SELECT nullif(current_setting('cai.org', true), '') $$;

-- Org gốc (tenant) của `cai.org`; org chưa có dòng `orgs` là gốc của chính nó. SECURITY DEFINER: đọc `orgs` không qua
-- policy của chính bảng đó (tránh đệ quy).
CREATE FUNCTION cai_rls_tenant() RETURNS text LANGUAGE sql STABLE SECURITY DEFINER PARALLEL SAFE
SET search_path = pg_catalog, public AS
$$ SELECT coalesce((SELECT o.parent_org_id FROM orgs o WHERE o.org_id = cai_rls_org()), cai_rls_org()) $$;

-- Mọi org của tenant: org gốc và các org con. Rỗng khi không có phạm vi (policy không cho thấy dòng nào).
CREATE FUNCTION cai_rls_tenant_orgs() RETURNS text[] LANGUAGE sql STABLE SECURITY DEFINER PARALLEL SAFE
SET search_path = pg_catalog, public AS
$$ SELECT CASE WHEN t.root IS NULL THEN ARRAY[]::text[]
               ELSE ARRAY[t.root] || ARRAY(SELECT o.org_id FROM orgs o WHERE o.parent_org_id = t.root) END
   FROM (SELECT cai_rls_tenant() AS root) t $$;
"""


def _ensure_role() -> None:
    # Vai trò là của cả cluster: nhiều database (test song song) có thể cùng tạo, nên bỏ qua lỗi trùng.
    op.execute(f"""
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
    BEGIN
      CREATE ROLE {APP_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
    EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
    END;
  END IF;
END $$""")


def upgrade():
    _ensure_role()
    op.execute(FUNCTIONS)
    op.execute("CREATE INDEX IF NOT EXISTS ix_orgs_parent_org_id ON orgs (parent_org_id)")
    for table in ORG_TABLES:
        for statement in enable_org_rls(table):
            op.execute(statement)
    for table in OWNER_ORG_TABLES:
        for statement in enable_org_rls(table, column="owner_org_id"):
            op.execute(statement)
    # `orgs`: thấy org của tenant; ghi được org gốc của tenant và org con mới của nó (tạo space trong phạm vi tenant).
    op.execute("ALTER TABLE orgs ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_isolation ON orgs USING {tenant_predicate('org_id')} "
               "WITH CHECK ((SELECT cai_rls_is_system()) OR coalesce(parent_org_id, org_id) = (SELECT cai_rls_tenant()))")
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")
    for table in READ_ONLY_TABLES:
        op.execute(f"REVOKE INSERT, UPDATE, DELETE ON {table} FROM {APP_ROLE}")
    op.execute(f"GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO {APP_ROLE}")
    # Bảng/sequence do vai trò migration tạo sau này (kể cả bảng checkpoint của LangGraph) tự có quyền DML cho app.
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}")
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {APP_ROLE}")


def downgrade():
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE USAGE, SELECT ON SEQUENCES FROM {APP_ROLE}")
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM {APP_ROLE}")
    op.execute(f"REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM {APP_ROLE}")
    op.execute(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {APP_ROLE}")
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {APP_ROLE}")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {APP_ROLE}")
    for table in ("orgs", *OWNER_ORG_TABLES, *ORG_TABLES):
        for statement in disable_org_rls(table):
            op.execute(statement)
    op.execute("DROP INDEX IF EXISTS ix_orgs_parent_org_id")
    for name in ("cai_rls_tenant_orgs", "cai_rls_tenant", "cai_rls_org", "cai_rls_is_system"):
        op.execute(f"DROP FUNCTION IF EXISTS {name}()")
