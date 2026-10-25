"""Quy tắc duyệt (Spec 167): quy tắc của mình và của tổ chức, mức theo ứng dụng, "Luôn cho phép" và sửa bản nháp trên thẻ.

- Quy tắc của mình: owner rule S2 (`preference.read`/`preference.write` trên principal của chính mình), như preference.
- Quy tắc / mức ứng dụng / thiết lập của tổ chức: người quản trị thiết lập model của tổ chức (`agent.configure` trên mọi
  agent, Spec 033) — `ModelSettingsServices._authorize_all`.
- Tạo quy tắc có Idempotency-Key (`idempotency_keys`); sửa có `expected_version`; mọi thay đổi có audit
  `approval_rule.created|updated|deleted`, `approval_settings.updated`.
- Thẻ duyệt (§5, §6): `card_extras` cho người duyệt của phiếu effect đang chờ (`rule_offer`, `editable_fields`) và bản sửa
  đã duyệt (`edited`); `prepare_edit` dựng payload decision của bản sửa; `remember_from_card` tạo quy tắc "Luôn cho phép"
  sau khi decision đã ghi. Điều kiện kiểm ở server, không tin client.
"""
import uuid
from typing import Any

from sqlalchemy import delete, func, insert, select, update

from api.errors import ApiError
from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from persistence.approval_rules import members_can_allow
from persistence.audit import append_audit
from persistence.schema import approval_rules, decisions, idempotency_keys, org_approval_settings
from persistence.user_preferences import effective_approval_mode
from task_services.platform import Conflict, Denied, NotFound, PlatformServices
from template.approval_edits import EditRejected, apply_edits, editable_fields
from template.approval_rules import effect_connector, rule_limit
from template.effects import write_tool

MAX_OWN_RULES = 50
MAX_ORG_RULES = 100
APP_LEVELS = ("ask", "default", "allow_all")
# Lý do "Luôn cho phép" không có trên thẻ ngoài mã của `rule_limit`.
NOT_ALLOWED_BY_ORG = "members_cannot_allow"
AUTO_DISABLED = "auto_disabled"
# Quy tắc chỉ áp cho effect của requester: người duyệt khác requester (duyệt giao việc của người khác) không có offer.
NOT_REQUESTER = "not_requester"
CREATE_OPERATION = "approval_rule.create"
_RULE_FIELDS = ("rule_id", "behavior", "text", "agent_id", "action", "connector_id", "origin", "version", "created_at",
                "updated_at")


def _invalid(message: str, code: str = "invalid_approval_rule") -> ApiError:
    return ApiError(422, code, message)


def _rule_view(row: Any, *, applies: bool = True) -> dict[str, Any]:
    data = dict(row._mapping)
    return {**{key: data[key] for key in _RULE_FIELDS}, "owner": "org" if data["owner_id"] is None else "me",
            "applies": applies}


class ApprovalRuleServices:
    def __init__(self, services: PlatformServices):
        self.services = services
        self.engine = services.engine

    # --- quyền ---

    def _own(self, caller: str, action: Action, digest: dict | None = None):
        context = self.services.viewer(caller)
        self.services.authorize(context, action, ResourceType.PREFERENCE, context.initiator_user_id,
                                payload_digest=content_digest({**digest, "requester": caller}) if digest else None)
        return context

    def _org_admin(self, caller: str, digest: dict):
        from task_services.model_settings import ModelSettingsServices

        context = self.services.viewer(caller)
        ModelSettingsServices(self.services)._authorize_all(context, content_digest({**digest, "requester": caller}))
        return context

    def _authorize_scope(self, caller: str, scope: str, digest: dict, *, write: bool = True):
        if scope == "org":
            context = self._org_admin(caller, digest)
            return context, None
        context = self._own(caller, Action.PREFERENCE_WRITE if write else Action.PREFERENCE_READ, digest)
        return context, context.initiator_user_id

    def _can_manage_org(self, caller: str) -> bool:
        """Probe quyền quản trị (decision nào cũng ghi audit, như `can_manage` của Spec 056)."""
        try:
            self._org_admin(caller, {"operation": "approval_rule.can_manage_org"})
        except Denied:
            return False
        return True

    # --- đọc ---

    def overview(self, caller: str) -> dict[str, Any]:
        context = self._own(caller, Action.PREFERENCE_READ)
        org, me = context.org_id, context.initiator_user_id
        with self.engine.connect() as conn:
            allowed = members_can_allow(conn, org)
            settings = conn.execute(select(org_approval_settings.c.version).where(
                org_approval_settings.c.org_id == org)).scalar_one_or_none()
            rows = conn.execute(select(approval_rules).where(
                approval_rules.c.org_id == org,
                (approval_rules.c.owner_id.is_(None)) | (approval_rules.c.owner_id == me),
            ).order_by(approval_rules.c.created_at, approval_rules.c.rule_id)).all()
            apps = self._apps(conn, org, rows, me)
        return {
            "rules": [_rule_view(row, applies=allowed or row.behavior != "allow_auto")
                      for row in rows if row.owner_id == me and row.origin != "app_level"],
            "org_rules": [_rule_view(row) for row in rows if row.owner_id is None and row.origin != "app_level"],
            "apps": apps,
            "members_can_allow": allowed,
            "settings_version": settings or 0,
            "max_rules": MAX_OWN_RULES,
            "can_manage_org": self._can_manage_org(caller),
        }

    def _apps(self, conn, org: str, rows, me: str) -> list[dict[str, Any]]:
        """Ứng dụng có tool ghi trong Template hiện hành (mục danh mục connector) và mức của mình / của tổ chức."""
        from integrations.mcp_client import McpCallError, directory_entry
        from template.repository import current_pin, load_template

        pin = current_pin(conn, org)
        if pin is None:
            return []
        template = load_template(conn, org, pin.version)
        apps: dict[str, dict[str, Any]] = {}
        for binding in template.tools:
            tool = write_tool(template, binding.tool_id)
            if tool is None or tool[1].directory_id is None or tool[1].directory_id in apps:
                continue
            try:
                entry = directory_entry(tool[1])
            except McpCallError:
                entry = None
            apps[tool[1].directory_id] = {
                "connector_id": tool[1].directory_id, "name": entry.name if entry else tool[1].directory_id,
                "human_only": entry is None or entry.human_approval, "level": "default", "org_level": "default"}
        for row in rows:
            if row.origin != "app_level" or row.connector_id not in apps:
                continue
            level = "ask" if row.behavior == "ask_first" else "allow_all"
            apps[row.connector_id]["org_level" if row.owner_id is None else "level"] = level
        return sorted(apps.values(), key=lambda item: item["name"].casefold())

    # --- ghi ---

    def create(self, caller: str, body: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        scope = body.get("scope") or "own"
        fields = {key: body.get(key) for key in ("behavior", "text", "agent_id", "action", "connector_id")}
        digest = {"operation": CREATE_OPERATION, "scope": scope, **fields}
        context, owner = self._authorize_scope(caller, scope, digest)
        org = context.org_id
        with self.engine.begin() as conn:
            previous = conn.execute(select(idempotency_keys.c.payload_digest, idempotency_keys.c.result_ref).where(
                idempotency_keys.c.org_id == org, idempotency_keys.c.requester_id == context.initiator_user_id,
                idempotency_keys.c.operation == CREATE_OPERATION,
                idempotency_keys.c.idempotency_key == idempotency_key)).one_or_none()
            if previous is not None:
                if previous.payload_digest != content_digest(digest):
                    raise Conflict("Idempotency-Key đã được dùng cho quy tắc khác.")
                row = conn.execute(select(approval_rules).where(
                    approval_rules.c.rule_id == previous.result_ref["rule_id"])).one_or_none()
                if row is None:
                    raise NotFound(previous.result_ref["rule_id"])
                return _rule_view(row)
            self._check_allow(conn, org, owner, fields["behavior"])
            row = self._insert(conn, org, owner, caller, origin="settings", **fields)
            conn.execute(insert(idempotency_keys).values(
                org_id=org, requester_id=context.initiator_user_id, operation=CREATE_OPERATION,
                idempotency_key=idempotency_key, payload_digest=content_digest(digest),
                result_ref={"rule_id": row.rule_id}))
            return _rule_view(row)

    def _check_allow(self, conn, org: str, owner: str | None, behavior: str) -> None:
        if owner is not None and behavior == "allow_auto" and not members_can_allow(conn, org):
            raise ApiError(403, NOT_ALLOWED_BY_ORG, "Tổ chức không cho thành viên thêm quy tắc Tự cho phép.")

    def _insert(self, conn, org: str, owner: str | None, caller: str, *, origin: str, behavior: str, text: str,
                agent_id: str | None = None, action: str | None = None, connector_id: str | None = None):
        count = conn.execute(select(func.count()).select_from(approval_rules).where(
            approval_rules.c.org_id == org,
            approval_rules.c.owner_id.is_(None) if owner is None else approval_rules.c.owner_id == owner)).scalar_one()
        limit = MAX_ORG_RULES if owner is None else MAX_OWN_RULES
        if count >= limit:
            raise _invalid(f"Tối đa {limit} quy tắc.", "too_many_approval_rules")
        rule_id = f"arule_{uuid.uuid4().hex}"
        row = conn.execute(insert(approval_rules).values(
            rule_id=rule_id, org_id=org, owner_id=owner, behavior=behavior, text=text.strip(), agent_id=agent_id,
            action=action, connector_id=connector_id, origin=origin, created_by=caller).returning(approval_rules)).one()
        append_audit(conn, org_id=org, actor_id=caller, event="approval_rule.created", resource_type="approval_rule",
                     resource_id=rule_id, decision="allow", subject_id=owner, reason_code=f"{behavior}_{origin}",
                     payload_digest=content_digest({"text": row.text, "agent_id": agent_id, "action": action,
                                                    "connector_id": connector_id}))
        return row

    def _owned_rule(self, caller: str, rule_id: str, digest: dict):
        context = self.services.viewer(caller)
        with self.engine.connect() as conn:
            row = conn.execute(select(approval_rules).where(
                approval_rules.c.org_id == context.org_id, approval_rules.c.rule_id == rule_id)).one_or_none()
        if row is None or (row.owner_id is not None and row.owner_id != context.initiator_user_id):
            # Quy tắc của người khác: như không có (không lộ là có).
            self._own(caller, Action.PREFERENCE_WRITE, digest)
            raise NotFound(rule_id)
        self._authorize_scope(caller, "org" if row.owner_id is None else "own", digest)
        return context, row

    def update(self, caller: str, rule_id: str, body: dict[str, Any]) -> dict[str, Any]:
        digest = {"operation": "approval_rule.update", "rule_id": rule_id, "behavior": body["behavior"],
                  "text": body["text"], "expected_version": body["expected_version"]}
        context, row = self._owned_rule(caller, rule_id, digest)
        if row.origin == "app_level":
            raise _invalid("Mức theo ứng dụng đổi ở mục Quyền theo ứng dụng.")
        with self.engine.begin() as conn:
            self._check_allow(conn, context.org_id, row.owner_id, body["behavior"])
            updated = conn.execute(update(approval_rules).where(
                approval_rules.c.rule_id == rule_id, approval_rules.c.version == body["expected_version"],
            ).values(behavior=body["behavior"], text=body["text"].strip(), version=approval_rules.c.version + 1,
                     updated_at=func.now()).returning(approval_rules)).one_or_none()
            if updated is None:
                raise Conflict("Quy tắc đã được sửa ở nơi khác. Tải lại trước khi lưu.")
            append_audit(conn, org_id=context.org_id, actor_id=caller, event="approval_rule.updated",
                         resource_type="approval_rule", resource_id=rule_id, decision="allow", subject_id=row.owner_id,
                         reason_code=body["behavior"], payload_digest=content_digest({"text": updated.text}))
        return _rule_view(updated)

    def delete(self, caller: str, rule_id: str) -> None:
        context, row = self._owned_rule(caller, rule_id, {"operation": "approval_rule.delete", "rule_id": rule_id})
        with self.engine.begin() as conn:
            self._delete(conn, context.org_id, row, caller)

    @staticmethod
    def _delete(conn, org: str, row, caller: str) -> None:
        conn.execute(delete(approval_rules).where(approval_rules.c.rule_id == row.rule_id))
        append_audit(conn, org_id=org, actor_id=caller, event="approval_rule.deleted", resource_type="approval_rule",
                     resource_id=row.rule_id, decision="allow", subject_id=row.owner_id, reason_code=row.behavior)

    def set_app_level(self, caller: str, connector_id: str, *, scope: str, level: str) -> dict[str, Any]:
        digest = {"operation": "approval_rule.app_level", "scope": scope, "connector_id": connector_id, "level": level}
        context, owner = self._authorize_scope(caller, scope, digest)
        org = context.org_id
        with self.engine.begin() as conn:
            rows = conn.execute(select(approval_rules).where(approval_rules.c.org_id == org)).all()
            app = next((item for item in self._apps(conn, org, rows, context.initiator_user_id)
                        if item["connector_id"] == connector_id), None)
            if app is None:
                raise NotFound(connector_id)
            if level == "allow_all" and app["human_only"]:
                raise _invalid("Ứng dụng này đăng bài, chi tiền hoặc nhắn khách hàng: mọi thao tác ghi luôn cần người duyệt.",
                               "app_always_human")
            if level == "allow_all":
                self._check_allow(conn, org, owner, "allow_auto")
            current = next((row for row in rows if row.origin == "app_level" and row.connector_id == connector_id
                            and row.owner_id == owner), None)
            if current is not None:
                self._delete(conn, org, current, caller)
            if level != "default":
                behavior = "ask_first" if level == "ask" else "allow_auto"
                text = (f"Luôn hỏi trước mọi thao tác ghi của {app['name']}" if level == "ask"
                        else f"Cho phép mọi thao tác ghi của {app['name']} (trừ việc luôn cần người duyệt)")
                self._insert(conn, org, owner, caller, origin="app_level", behavior=behavior, text=text,
                             connector_id=connector_id)
            rows = conn.execute(select(approval_rules).where(approval_rules.c.org_id == org)).all()
            return next(item for item in self._apps(conn, org, rows, context.initiator_user_id)
                        if item["connector_id"] == connector_id)

    def set_org_settings(self, caller: str, *, members_can_allow: bool, expected_version: int) -> dict[str, Any]:
        context = self._org_admin(caller, {"operation": "approval_settings.update",
                                           "members_can_allow": members_can_allow,
                                           "expected_version": expected_version})
        org = context.org_id
        with self.engine.begin() as conn:
            current = conn.execute(select(org_approval_settings).where(
                org_approval_settings.c.org_id == org).with_for_update()).one_or_none()
            version = current.version if current is not None else 0
            if version != expected_version:
                raise Conflict("Thiết lập đã được sửa ở nơi khác. Tải lại trước khi lưu.")
            if current is None:
                conn.execute(insert(org_approval_settings).values(org_id=org, members_can_allow=members_can_allow,
                                                                  updated_by=caller))
            else:
                conn.execute(update(org_approval_settings).where(org_approval_settings.c.org_id == org).values(
                    members_can_allow=members_can_allow, version=version + 1, updated_by=caller, updated_at=func.now()))
            append_audit(conn, org_id=org, actor_id=caller, event="approval_settings.updated",
                         resource_type="approval_settings", resource_id=org, decision="allow",
                         reason_code=f"members_can_allow_{'true' if members_can_allow else 'false'}")
        return {"members_can_allow": members_can_allow, "settings_version": version + 1}

    # --- thẻ duyệt (§5, §6) ---

    def card_extras(self, org: str, viewer: str, proposal: dict[str, Any], run: dict[str, Any]) -> dict[str, Any]:
        """`rule_offer` / `rule_offer_blocked` / `editable_fields` cho người duyệt của phiếu effect đang chờ; `edited`
        (trường trước → sau) cho phiếu đã duyệt bản sửa."""
        from template.effects import pinned_effect

        extras: dict[str, Any] = {"rule_offer": None, "rule_offer_blocked": None, "editable_fields": [], "edited": None}
        with self.engine.connect() as conn:
            pinned = pinned_effect(conn, proposal["run_id"], proposal["action"])
            edit = conn.execute(select(decisions.c.payload).where(
                decisions.c.org_id == org, decisions.c.proposal_id == proposal["proposal_id"],
                decisions.c.revision == proposal["revision"], decisions.c.choice == "approve")).scalar_one_or_none()
            if isinstance(edit, dict) and isinstance(edit.get("effect_payload"), dict):
                extras["edited"] = _edited_view(proposal["payload"], edit)
            if pinned is None or _status(proposal["status"]) != "pending" or viewer != proposal["approver_ref"]:
                return extras
            template, effect = pinned
            extras["editable_fields"] = [item.__dict__ for item in editable_fields(template, effect, proposal["payload"])]
            blocked = self._offer_blocked(conn, org, viewer, run["initiator_id"], template, effect)
        if blocked is not None:
            extras["rule_offer_blocked"] = blocked
        else:
            extras["rule_offer"] = _offer(template, effect, run["agent_id"])
        return extras

    @staticmethod
    def _offer_blocked(conn, org: str, viewer: str, requester: str, template, effect) -> str | None:
        if viewer != requester:
            return NOT_REQUESTER
        limit = rule_limit(template, effect)
        if limit is not None:
            return limit
        if effective_approval_mode(conn, org, viewer) != "auto":
            return AUTO_DISABLED
        if not members_can_allow(conn, org):
            return NOT_ALLOWED_BY_ORG
        return None

    def prepare_edit(self, org: str, proposal: dict[str, Any], edits: dict[str, str]) -> dict[str, Any] | None:
        """Payload decision của bản sửa (`effect_payload`, `edited_digest`, `edited_paths`); None khi không đổi gì."""
        from template.effects import pinned_effect

        with self.engine.connect() as conn:
            pinned = pinned_effect(conn, proposal["run_id"], proposal["action"])
        if pinned is None:
            raise _invalid("Phiếu này không sửa được.", "approval_not_editable")
        try:
            result = apply_edits(pinned[0], pinned[1], action=proposal["action"],
                                 recipient_ref=proposal["recipient_ref"], payload=proposal["payload"], edits=edits)
        except EditRejected as exc:
            raise _invalid(str(exc), "invalid_approval_edit") from exc
        if result is None:
            return None
        payload, digest, paths = result
        return {"effect_payload": payload, "edited_digest": digest, "edited_paths": paths}

    def check_offer(self, org: str, viewer: str, proposal: dict[str, Any]) -> dict[str, Any]:
        """Quy tắc "Luôn cho phép" hợp lệ cho phiếu (như `rule_offer` của thẻ); 422 khi không được (§5). Kiểm trước khi
        ghi decision để decision không được ghi khi quy tắc sẽ bị từ chối."""
        from persistence.schema import runs
        from template.effects import pinned_effect

        with self.engine.connect() as conn:
            pinned = pinned_effect(conn, proposal["run_id"], proposal["action"])
            run = conn.execute(select(runs.c.agent_id, runs.c.initiator_id).where(
                runs.c.run_id == proposal["run_id"])).one()
            blocked = "not_effect" if pinned is None else self._offer_blocked(conn, org, viewer, run.initiator_id,
                                                                              *pinned)
            count = conn.execute(select(func.count()).select_from(approval_rules).where(
                approval_rules.c.org_id == org, approval_rules.c.owner_id == viewer)).scalar_one()
        if blocked is not None:
            raise _invalid("Không thể luôn cho phép việc này.", f"always_allow_{blocked}")
        if count >= MAX_OWN_RULES:
            raise _invalid(f"Tối đa {MAX_OWN_RULES} quy tắc.", "too_many_approval_rules")
        return _offer(*pinned, run.agent_id)

    def remember_from_card(self, org: str, caller: str, offer: dict[str, Any], text: str | None) -> None:
        """Quy tắc `allow_auto` của người duyệt (= requester) phạm vi agent + hành động; đã có quy tắc thẻ cùng phạm vi thì
        chỉ giữ cái cũ (không nhân đôi)."""
        with self.engine.begin() as conn:
            exists = conn.execute(select(approval_rules.c.rule_id).where(
                approval_rules.c.org_id == org, approval_rules.c.owner_id == caller,
                approval_rules.c.origin == "card", approval_rules.c.behavior == "allow_auto",
                approval_rules.c.agent_id == offer["agent_id"], approval_rules.c.action == offer["action"],
            ).limit(1)).scalar_one_or_none()
            if exists is None:
                self._insert(conn, org, caller, caller, origin="card", behavior="allow_auto",
                             text=(text or "").strip() or offer["text"], agent_id=offer["agent_id"],
                             action=offer["action"])


def _status(value: Any) -> str:
    return getattr(value, "value", value)


def _offer(template, effect, agent_id: str) -> dict[str, Any]:
    """`rule_offer` của thẻ: câu mặc định + phạm vi (agent + hành động); `connector_id` chỉ để hiển thị."""
    agent = next((member for member in template.agents if member.member_id == agent_id), None)
    what = effect.description or effect.effect_type
    who = agent.display_name if agent is not None else agent_id
    return {"text": f"Cho phép {who}: {what} mà không cần hỏi lại"[:300], "agent_id": agent_id,
            "action": effect.effect_type, "connector_id": effect_connector(template, effect)}


def _edited_view(original: dict[str, Any], edit: dict[str, Any]) -> dict[str, Any]:
    edited = edit["effect_payload"]

    def value(payload: dict[str, Any], path: str) -> Any:
        return (payload.get("fields") or {}).get(path.removeprefix("fields.")) if path.startswith("fields.") \
            else payload.get(path)

    return {"fields": [{"path": path, "before": value(original, path), "after": value(edited, path)}
                       for path in edit.get("edited_paths") or []],
            "digest": edit.get("edited_digest")}

