"""Thư viện Template (Spec 162): danh mục của deployment và Template org gốc đang giữ, trang chi tiết, thêm vào org.

- **Quyền:** như màn Template và gói (`TemplateConfigServices._manage`: `role.manage` trên org của người xem, bind digest của
  thao tác; chỉ `local`/`test`/`demo`). Chỉ org gốc có thư viện: Template của space do org cha quản lý → `403
  library_root_only`. Thêm Template có binding `mcp` cần thêm `connector.manage` (như nhập gói).
- **Đọc không gọi mạng:** thẻ và trang chi tiết dựng từ danh mục đọc `check=False` (`template.catalog`) hoặc từ nội dung định
  nghĩa trong DB. Không bao giờ trả người, kết nối hay giá trị slot.
- **Thêm là chép** (Quyết định 3): xem trước đọc mục danh mục đầy đủ (discover + validate như seed) rồi so với định nghĩa
  org giữ bằng đúng kế hoạch của nhập gói (`BundleServices.plan_definition`); lưu bằng `apply_plan` với
  `template_defs.source = catalog:<mục>@<digest nguồn>`, audit `template.added_from_library`.
"""

from typing import Any

from sqlalchemy import func, select

from api.errors import ApiError
from persistence.schema import orgs, template_defs
from task_services import template_writes as writes
from task_services.bundles import BundleServices, TemplatePlan, _note, _probe
from task_services.platform import NotFound
from template.bundle import is_slug
from template.catalog import CatalogEntry, get_entry, load_catalog, load_full, parse_source
from template.connectors import DIRECTORY_REF_PREFIX, WRITE_TIERS
from template.errors import TemplateError
from template.loader import TemplateDefinition
from template.model import Template
from template.store import latest_definition

CONVENTIONS_MAX_CHARS = 1200
TASK_PREVIEW_CHARS = 160
OPERATION_ADD = "template.library_add"


def _short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _excerpt(text: str, limit: int) -> str:
    """Markdown rút gọn giữ xuống dòng (danh sách, đoạn); cắt ở cuối dòng gần trần nhất."""
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text.rfind("\n", 0, limit)
    return text[: cut if cut > limit // 2 else limit - 1].rstrip() + "\n…"


def _app_name(ref: str, directory) -> str:
    if ref.startswith(DIRECTORY_REF_PREFIX) and directory is not None:
        entry = directory.get(ref.removeprefix(DIRECTORY_REF_PREFIX))
        if entry is not None:
            return entry.name
    return ref.removeprefix(DIRECTORY_REF_PREFIX).removeprefix("env:")


def _may_write(tool, ref: str, directory) -> bool:
    """Tool ghi: tier khai W/X; chưa khai (tier suy ra lúc discover, mục danh mục đọc không gọi mạng) thì tính là có thể
    ghi khi server cho phép ghi ở deployment này (`allow_write` của danh mục MCP). Mọi lời gọi ghi luôn qua duyệt."""
    tier = tool.params.get("risk_tier")
    if tier is not None:
        return str(tier) in WRITE_TIERS
    if tool.connector != "mcp" or not ref.startswith(DIRECTORY_REF_PREFIX) or directory is None:
        return False
    entry = directory.get(ref.removeprefix(DIRECTORY_REF_PREFIX))
    return entry is not None and entry.allow_write


def _apps(template: Template) -> list[dict[str, Any]]:
    """Connector Template dùng, theo nhóm (server MCP hoặc connector khác): tên, số tool, số tool ghi, có trong deployment."""
    from integrations.mcp_directory import DirectoryError, load_directory
    from task_services.bundles import _connectors

    try:
        directory = load_directory()
    except DirectoryError:
        directory = None
    available = {item["server_ref"]: item["available"] for item in _connectors(template)}
    groups: dict[str, dict[str, Any]] = {}
    for tool in template.tools:
        if tool.connector is None:
            continue
        ref = str(tool.params.get("server_ref")) if tool.connector == "mcp" else tool.connector
        group = groups.setdefault(ref, {"app_id": ref, "name": _app_name(ref, directory) if tool.connector == "mcp" else ref,
                                        "kind": tool.connector, "tools": [], "writes": 0,
                                        "available": available.get(ref, True)})
        group["tools"].append(tool.tool_id)
        if _may_write(tool, ref, directory):
            group["writes"] += 1
    return sorted(groups.values(), key=lambda item: item["name"].lower())


def _counts(template: Template) -> dict[str, int]:
    return {"agents": len(template.agents), "skills": len(template.skills), "routines": len(template.triggers),
            "apps": len(_apps(template))}


def _detail(template: Template, definition: TemplateDefinition) -> dict[str, Any]:
    names = {agent.member_id: agent.display_name for agent in template.agents}
    return {
        "team": [{"agent_id": agent.member_id, "name": agent.display_name, "position": agent.position,
                  "responsibilities": agent.responsibilities, "skills": list(agent.skills),
                  "reports_to": agent.reports_to, "disabled": agent.disabled, "starters": list(agent.starters)}
                 for agent in template.agents],
        "knowledge": {
            "conventions": _excerpt(template.shared_instructions, CONVENTIONS_MAX_CHARS) if template.shared_instructions else "",
            "corpora": [{"corpus_id": corpus.corpus_id, "description": corpus.description,
                         "source": corpus.source.connector} for corpus in template.corpora],
        },
        "skills": [{"skill_id": skill.skill_id, "name": skill.name, "description": skill.description,
                    "required_tools": list(skill.required_tools)} for skill in template.skills],
        "routines": [{"routine_id": trigger.trigger_id, "schedule": trigger.schedule, "timezone": trigger.timezone,
                      "target": trigger.target, "target_name": names.get(trigger.target, trigger.target),
                      "task": _short(trigger.task_content, TASK_PREVIEW_CHARS)} for trigger in template.triggers],
        "apps": _apps(template),
        "roles": [{"role_id": role.role_id, "title": role.title, "responsibilities": role.responsibilities}
                  for role in template.roles],
        "slots": [{"name": name, "type": slot.type, "required": slot.required, "description": slot.description}
                  for name, slot in sorted(definition.slots.items())],
    }


class LibraryServices:
    def __init__(self, services) -> None:
        self.services = services
        self.engine = services.engine
        self.bundles = BundleServices(services)

    def _context(self, caller: str, payload: dict[str, Any]):
        from task_services.template_config import TemplateConfigServices

        context = TemplateConfigServices(self.services)._manage(caller, writes.digest_of(payload))
        with self.engine.connect() as conn:
            parent = conn.execute(select(orgs.c.parent_org_id).where(orgs.c.org_id == context.org_id)).scalar_one_or_none()
        if parent is not None:
            raise ApiError(403, "library_root_only", "Thư viện Template chỉ có ở tổ chức gốc; Template của space do tổ chức "
                                                     "gốc quản lý.")
        return context

    @staticmethod
    def _entry(entry_id: str) -> CatalogEntry:
        entry = get_entry(entry_id)
        if entry is None:
            raise NotFound(f"catalog:{entry_id}")
        return entry

    # --- Đọc ---

    def _copies(self, conn, org: str) -> dict[str, dict[str, Any]]:
        """Mục danh mục → bản org thêm gần nhất: {template_id, version, current (digest nguồn trùng danh mục)}."""
        rows = conn.execute(select(template_defs.c.template_id, template_defs.c.version, template_defs.c.source,
                                   template_defs.c.created_at)
                            .where(template_defs.c.owner_org_id == org, template_defs.c.source.like("catalog:%"))
                            .order_by(template_defs.c.created_at, template_defs.c.version)).all()
        copies: dict[str, dict[str, Any]] = {}
        for template_id, version, source, _ in rows:
            parsed = parse_source(source)
            if parsed is not None:
                copies[parsed[0]] = {"template_id": template_id, "version": version, "digest": parsed[1]}
        return copies

    def _catalog_card(self, entry: CatalogEntry, org: str, copies: dict[str, dict[str, Any]]) -> dict[str, Any]:
        template = _probe(entry.definition.content, org)
        copy = copies.get(entry.entry_id)
        meta = entry.meta
        return {
            "entry_id": entry.entry_id, "template_id": entry.template_id,
            "title": meta.title.model_dump(), "summary": meta.summary.model_dump(), "category": meta.category,
            "publisher": meta.publisher, "signup": meta.signup, "sample": meta.sample, "counts": _counts(template),
            "in_org": None if copy is None else {
                "template_id": copy["template_id"], "version": copy["version"],
                "current": entry.source_digest.startswith(copy["digest"])},
        }

    def _org_cards(self, conn, org: str, running: str) -> list[dict[str, Any]]:
        ids = list(conn.execute(select(template_defs.c.template_id).where(template_defs.c.owner_org_id == org)
                                .group_by(template_defs.c.template_id)).scalars())
        spaces = dict(conn.execute(select(orgs.c.template_id, func.count()).where(
            orgs.c.parent_org_id == org, orgs.c.status == "active").group_by(orgs.c.template_id)).all())
        cards = []
        for template_id in ids:
            latest = latest_definition(conn, org, template_id)
            cards.append(self._org_card(conn, org, template_id, latest, running, spaces.get(template_id, 0)))
        return sorted(cards, key=lambda card: (not card["in_use"], card["name"].lower(), card["template_id"]))

    def _org_card(self, conn, org: str, template_id: str, latest, running: str, spaces: int) -> dict[str, Any]:
        first = conn.execute(select(template_defs.c.source).where(
            template_defs.c.owner_org_id == org, template_defs.c.template_id == template_id)
            .order_by(template_defs.c.version).limit(1)).scalar_one_or_none()
        parsed = parse_source(first)
        origin = f"catalog:{parsed[0]}" if parsed else "import" if (first or "").startswith("bundle:") else "org"
        template = _probe(latest.content, org)
        return {"template_id": template_id, "name": latest.content.get("name") or template_id,
                "description": latest.content.get("description") or "", "version": latest.version,
                "in_use": template_id == running, "spaces": spaces, "origin": origin, "counts": _counts(template)}

    def view(self, caller: str) -> dict[str, Any]:
        context = self._context(caller, {"operation": "library.read"})
        org = context.org_id
        entries = load_catalog()
        with self.engine.connect() as conn:
            running = conn.execute(select(orgs.c.template_id).where(orgs.c.org_id == org)).scalar_one()
            copies = self._copies(conn, org)
            templates = self._org_cards(conn, org, running)
        return {"catalog": [self._catalog_card(entry, org, copies) for entry in entries], "templates": templates}

    def catalog_detail(self, caller: str, entry_id: str) -> dict[str, Any]:
        context = self._context(caller, {"operation": "library.read", "entry": entry_id})
        org = context.org_id
        entry = self._entry(entry_id)
        with self.engine.connect() as conn:
            copies = self._copies(conn, org)
        card = self._catalog_card(entry, org, copies)
        return {**card, "name": entry.definition.content.get("name") or entry.template_id,
                "description": entry.definition.content.get("description") or "",
                **_detail(_probe(entry.definition.content, org), entry.definition)}

    def template_detail(self, caller: str, template_id: str) -> dict[str, Any]:
        context = self._context(caller, {"operation": "library.read", "template": template_id})
        org = context.org_id
        with self.engine.connect() as conn:
            latest = latest_definition(conn, org, template_id)
            if latest is None:
                raise NotFound(f"template:{template_id}")
            running = conn.execute(select(orgs.c.template_id).where(orgs.c.org_id == org)).scalar_one()
            spaces = conn.execute(select(func.count()).select_from(orgs).where(
                orgs.c.parent_org_id == org, orgs.c.status == "active", orgs.c.template_id == template_id)).scalar_one()
            card = self._org_card(conn, org, template_id, latest, running, spaces)
        definition = TemplateDefinition(latest.content)
        return {**card, **_detail(_probe(latest.content, org), definition)}

    # --- Thêm vào org ---

    def _plan(self, org: str, entry: CatalogEntry, as_template_id: str | None):
        if as_template_id is not None and not is_slug(as_template_id.replace("_", "-")):
            raise ApiError(422, "invalid_template_id", "Id Template chỉ gồm chữ thường, số, gạch nối, gạch dưới.")
        try:
            definition = load_full(entry)
        except TemplateError as exc:
            return TemplatePlan(entry.source_digest, "template", as_template_id or entry.template_id, entry.template_id,
                                None, "invalid", list(exc.issues), name_hint=entry.meta.title.vi)
        if as_template_id:
            definition = TemplateDefinition({**definition.content, "template_id": as_template_id}, definition.blobs)
        return self.bundles.plan_definition(org, definition, digest=definition.digest,
                                            source_template_id=entry.template_id)

    def preview_add(self, caller: str, entry_id: str, as_template_id: str | None = None) -> dict[str, Any]:
        context = self._context(caller, {"operation": "library.add_preview", "entry": entry_id})
        return self._plan(context.org_id, self._entry(entry_id), as_template_id).view()

    def add(self, caller: str, entry_id: str, options: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        as_template_id = options.get("as_template_id") or None
        payload = {"operation": OPERATION_ADD, "entry": entry_id, "expected_digest": options.get("expected_digest"),
                   "as_template_id": as_template_id, "expected_version": options.get("expected_version"),
                   "note": options.get("note")}
        digest = writes.digest_of(payload)
        context = self._context(caller, payload)
        org = context.org_id
        with self.engine.connect() as conn:
            replay = writes.find_replay(conn, org, caller, OPERATION_ADD, idempotency_key, digest)
        if replay is not None:
            return replay
        entry = self._entry(entry_id)
        plan = self._plan(org, entry, as_template_id)
        if plan.definition is not None and plan.digest != options.get("expected_digest"):
            raise ApiError(409, "catalog_changed", "Template trong thư viện đã đổi từ lúc xem trước; xem trước lại.")
        note = _note(options.get("note"), f"Thêm từ thư viện: {entry.meta.title.vi}")
        return self.bundles.apply_plan(context, caller, plan, expected_version=options.get("expected_version"),
                                       idempotency_key=idempotency_key, digest=digest, operation=OPERATION_ADD,
                                       note=note, source=entry.source, audit_event="template.added_from_library")
