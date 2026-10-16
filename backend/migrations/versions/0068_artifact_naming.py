"""Đổi tên thẻ HTML thành artifact (Spec 084): bảng, cột, constraint, index, trigger của workspace theo người.

- `workspace_widgets` → `artifacts`, `workspace_widget_versions` → `artifact_versions`, `workspace_widget_states` →
  `artifact_states`, `workspace_widget_data` → `artifact_data`; cột `widget_id` → `artifact_id`, `widget_version` →
  `artifact_version`. Constraint/index đổi theo naming convention của `persistence.schema`; trigger và function chặn sửa
  version đổi tên (thân function báo tên bảng mới).
- `artifact_versions.source_kind`: CHECK nhận cả hai tên; 0069 chuyển dòng cũ sang `artifact_render` (cùng các dữ liệu đã
  lưu khác) rồi chỉ nhận tên mới.
- `workspace_layouts` và ref trong `items` (`platform:` / `user:` / `template:`) không đổi.

Chỉ `ALTER … RENAME`, không chuyển dữ liệu khi nâng. Hạ cấp đổi tên ngược; dòng `artifact_render` đổi về `widget_render`
(tắt trigger trong lúc đổi) để CHECK cũ còn đúng. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None

# (bảng cũ, bảng mới)
_TABLES = (
    ("workspace_widgets", "artifacts"),
    ("workspace_widget_versions", "artifact_versions"),
    ("workspace_widget_states", "artifact_states"),
    ("workspace_widget_data", "artifact_data"),
)
# (bảng mới, cột cũ, cột mới)
_COLUMNS = (
    ("artifacts", "widget_id", "artifact_id"),
    ("artifact_versions", "widget_id", "artifact_id"),
    ("artifact_states", "widget_version", "artifact_version"),
    ("artifact_data", "widget_version", "artifact_version"),
)
# (bảng mới, constraint cũ, constraint mới) — trừ CHECK `source_kind` (dựng lại với giá trị mới).
_CONSTRAINTS = (
    ("artifacts", "pk_workspace_widgets", "pk_artifacts"),
    ("artifacts", "ck_workspace_widgets_current_version_positive", "ck_artifacts_current_version_positive"),
    ("artifacts", "ck_workspace_widgets_title_length", "ck_artifacts_title_length"),
    ("artifacts", "fk_workspace_widgets_org_id_owner_principal_id_principals",
     "fk_artifacts_org_id_owner_principal_id_principals"),
    ("artifact_versions", "pk_workspace_widget_versions", "pk_artifact_versions"),
    ("artifact_versions", "ck_workspace_widget_versions_version_positive", "ck_artifact_versions_version_positive"),
    ("artifact_versions", "ck_workspace_widget_versions_title_length", "ck_artifact_versions_title_length"),
    ("artifact_versions", "ck_workspace_widget_versions_size_nonnegative", "ck_artifact_versions_size_nonnegative"),
    ("artifact_versions", "fk_workspace_widget_versions_org_id_widget_id_workspace_widgets",
     "fk_artifact_versions_org_id_artifact_id_artifacts"),
    ("artifact_versions", "fk_workspace_widget_versions_org_id_created_by_principals",
     "fk_artifact_versions_org_id_created_by_principals"),
    ("artifact_states", "pk_workspace_widget_states", "pk_artifact_states"),
    ("artifact_states", "ck_workspace_widget_states_version_positive", "ck_artifact_states_version_positive"),
    ("artifact_states", "fk_workspace_widget_states_org_id_principal_id_principals",
     "fk_artifact_states_org_id_principal_id_principals"),
    ("artifact_data", "pk_workspace_widget_data", "pk_artifact_data"),
    ("artifact_data", "fk_workspace_widget_data_org_id_principal_id_principals",
     "fk_artifact_data_org_id_principal_id_principals"),
)


def _immutable_function(name: str, table: str) -> str:
    return (f"CREATE OR REPLACE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$\n"
            f"        BEGIN RAISE EXCEPTION '{table} is immutable'; END; $$")


def upgrade():
    for old, new in _TABLES:
        op.execute(f"ALTER TABLE {old} RENAME TO {new}")
    for table, old, new in _COLUMNS:
        op.execute(f"ALTER TABLE {table} RENAME COLUMN {old} TO {new}")
    for table, old, new in _CONSTRAINTS:
        op.execute(f"ALTER TABLE {table} RENAME CONSTRAINT {old} TO {new}")
    op.execute("ALTER INDEX ix_workspace_widgets_org_owner RENAME TO ix_artifacts_org_owner")
    op.execute("ALTER TABLE artifact_versions DROP CONSTRAINT ck_workspace_widget_versions_source_kind")
    op.execute("ALTER TABLE artifact_versions ADD CONSTRAINT ck_artifact_versions_source_kind "
               "CHECK (source_kind IN ('artifact_render', 'widget_render'))")
    op.execute("ALTER FUNCTION prevent_workspace_widget_version_mutation() RENAME TO prevent_artifact_version_mutation")
    op.execute(_immutable_function("prevent_artifact_version_mutation", "artifact_versions"))
    op.execute("ALTER TRIGGER workspace_widget_versions_immutable ON artifact_versions RENAME TO "
               "artifact_versions_immutable")


def downgrade():
    op.execute("ALTER TRIGGER artifact_versions_immutable ON artifact_versions RENAME TO "
               "workspace_widget_versions_immutable")
    op.execute("ALTER FUNCTION prevent_artifact_version_mutation() RENAME TO prevent_workspace_widget_version_mutation")
    op.execute(_immutable_function("prevent_workspace_widget_version_mutation", "workspace_widget_versions"))
    op.execute("ALTER TABLE artifact_versions DROP CONSTRAINT ck_artifact_versions_source_kind")
    op.execute("ALTER TABLE artifact_versions DISABLE TRIGGER workspace_widget_versions_immutable")
    op.execute("UPDATE artifact_versions SET source_kind = 'widget_render' WHERE source_kind = 'artifact_render'")
    op.execute("ALTER TABLE artifact_versions ENABLE TRIGGER workspace_widget_versions_immutable")
    op.execute("ALTER TABLE artifact_versions ADD CONSTRAINT ck_workspace_widget_versions_source_kind "
               "CHECK (source_kind IN ('widget_render'))")
    op.execute("ALTER INDEX ix_artifacts_org_owner RENAME TO ix_workspace_widgets_org_owner")
    for table, old, new in reversed(_CONSTRAINTS):
        op.execute(f"ALTER TABLE {table} RENAME CONSTRAINT {new} TO {old}")
    for table, old, new in reversed(_COLUMNS):
        op.execute(f"ALTER TABLE {table} RENAME COLUMN {new} TO {old}")
    for old, new in reversed(_TABLES):
        op.execute(f"ALTER TABLE {new} RENAME TO {old}")
