"""Tạo org mới từ Template khởi đầu (Spec 089 §2), dùng chung cho lệnh `npm run org:create` (`template.cli`) và tự đăng
ký org trên web (Spec 098, `task_services.signup`).

- `render_for_org`: định nghĩa Template khởi đầu với `template_id` = org bỏ tiền tố `org-` và `name` của org, dựng cho
  org; Template phải khai role quản trị `org-admin`.
- `link_google_identity`: liên kết email Google (và `sub`, khi đã biết từ ID token) của admin đầu tiên trong transaction
  của caller, audit `identity.google_linked` (cắt vòng "cần admin để liên kết admin").
"""

import dataclasses
from pathlib import Path

from sqlalchemy import Connection, insert

from persistence.audit import append_audit
from persistence.schema import google_identities
from template.loader import TemplateDefinition
from template.model import Template

# Spec 089: Template khởi đầu của org mới (tài sản của deployment) và role quản trị nó phải khai.
STARTER_DIR = Path(__file__).resolve().parents[2] / "templates" / "starter"
ADMIN_ROLE = "org-admin"
ORG_PREFIX = "org-"


class OrgCreateError(RuntimeError):
    """Không tạo được org (Spec 089): org đã có Template, email đã thuộc người khác, Template thiếu role quản trị."""


def render_for_org(definition: TemplateDefinition, org_id: str, *, name: str | None = None,
                   label: object = STARTER_DIR) -> tuple[TemplateDefinition, Template]:
    """(Định nghĩa đổi `template_id`/`name` theo org, bản dựng cho org); thiếu role `org-admin` → `OrgCreateError`."""
    template_id = org_id.removeprefix(ORG_PREFIX) or org_id
    definition = dataclasses.replace(
        definition, content={**definition.content, "template_id": template_id, **({"name": name} if name else {})})
    template = definition.render(org_id)
    if ADMIN_ROLE not in {role.role_id for role in template.roles}:
        raise OrgCreateError(f"Template {label} không khai role {ADMIN_ROLE}")
    return definition, template


def link_google_identity(conn: Connection, *, org_id: str, principal_id: str, email: str, actor: str,
                         sub: str | None = None) -> None:
    """Email đã chuẩn hóa (lowercase); trùng email/`sub` của người khác → IntegrityError của transaction caller."""
    conn.execute(insert(google_identities).values(
        org_id=org_id, principal_id=principal_id, email=email, sub=sub, updated_by=actor))
    append_audit(conn, org_id=org_id, actor_id=actor, event="identity.google_linked", resource_type="identity",
                 resource_id=principal_id, decision="allow", reason_code="email_set")
