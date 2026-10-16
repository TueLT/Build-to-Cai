"""`template_update` và `template_read` của trợ lý quản trị (Spec 065 §5, §6).

- **Dựng nội dung (lúc đề xuất):** thay đổi theo mục được ghép vào Template hiện hành (`content_of` của Spec 061): mục danh
  sách (agents, skills, roles…) theo ID — `content` là JSON các field cần đổi, ghép nông vào mục hiện có (mục mới: đủ field),
  `remove` xóa mục; name/description/shared_instructions thay bằng văn bản; rules/people thay cả mục. Nội dung mới qua đúng các
  khóa của màn sửa Template (`agent_set_locked`, `tool_binding_locked`, `skill_files_locked`), `check_template` và kiểm người
  giám sát như khi lưu (`bind_people` / `_check_supervisor_roles`); lỗi trả model sửa (không tạo thẻ duyệt). Diff trước → sau theo từng mục (unified diff trên YAML của mục) lưu ở `proposals.preview`
  để thẻ duyệt hiện. Văn bản mới giữ ngắt dòng của văn bản cũ ở phần chữ không đổi (`keep_line_breaks`, sửa đổi 12/10/2026):
  model hay viết lại cả khối chỉ để thêm một câu, ngắt dòng khác đi, làm diff thành viết lại cả khối. Nội dung đã giữ ngắt
  dòng là nội dung duy nhất được diff, duyệt và áp.
- **Áp (sau khi requester duyệt):** dựng lại trên Template hiện hành, version phải còn là version lúc đề xuất (không thì
  `template_changed`, đề xuất lại), rồi gọi đúng `TemplateConfigServices.save` của `PUT /admin/template-config` dưới danh tính
  requester (`role.manage` + `agent.configure` trên agent bị sửa, người quản trị cuối cùng, tự gỡ mình…, audit
  `template_config.saved`), `note` = "T-3, T-5: <ghi chú>". Thành công → dòng "Đã xử lý ở Template vN" + `resolved_version`
  trên từng ticket (`TicketServices.record_resolution`); trạng thái ticket vẫn do admin/PA đổi.
- **Quyền = requester ∩ agent:** agent bind tool; mọi kiểm quyền là của requester qua service ghi trực tiếp, nên agent không
  bao giờ áp được thứ admin không tự lưu được.
"""

import copy
import difflib
import json
import re
from dataclasses import dataclass, field
from typing import Any

import yaml
from pydantic import ValidationError
from sqlalchemy import select

from api.errors import ApiError
from persistence.schema import principals, proposals
from task_services.platform import Conflict, NotFound
from template.repository import current_pin

TEXT_SECTIONS = ("name", "description", "shared_instructions")
WHOLE_SECTIONS = ("rules", "people")
LIST_KEYS = {"agents": "member_id", "skills": "skill_id", "corpora": "corpus_id", "tools": "tool_id",
             "effects": "effect_type", "roles": "role_id", "rooms": "id", "triggers": "trigger_id"}
NOTE_MAX_CHARS = 500
READ_MAX_CHARS = 40_000
DIFF_MAX_LINES = 400


class UpdateError(ValueError):
    """Thay đổi không dựng được hoặc không hợp lệ (trả model sửa / kết quả lỗi của tool)."""


class _BlockDumper(yaml.SafeDumper):
    pass


def _str_block(dumper, value: str):
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_BlockDumper.add_representer(str, _str_block)


def as_yaml(value: Any) -> str:
    """YAML dễ đọc (chuỗi nhiều dòng dạng block) cho template_read và diff."""
    if isinstance(value, str):
        return value if value.endswith("\n") else value + "\n"
    return yaml.dump(value, Dumper=_BlockDumper, allow_unicode=True, sort_keys=False, width=120)


@dataclass
class UpdatePlan:
    base_version: int
    sections: dict[str, Any]
    items: list[dict[str, Any]] = field(default_factory=list)
    note: str = ""
    tickets: list[int] = field(default_factory=list)
    # Vòng đời agent (create/enable/disable): chạy sau phần nội dung, mỗi bước một Template version (`AgentLifecycleServices`).
    agent_ops: list[dict[str, Any]] = field(default_factory=list)

    def preview(self) -> dict[str, Any]:
        return {"status": "ok", "kind": "template_update", "base_version": self.base_version, "note": self.note,
                "ticket_refs": [f"T-{number}" for number in self.tickets], "items": self.items,
                "sections": sorted(self.sections), "agent_ops": [f"{op['op']} {op['id']}" for op in self.agent_ops]}


def parse_fields(fields: dict[str, Any]) -> tuple[list[dict[str, Any]], str, list[int]]:
    from task_services.tickets import TicketError, parse_ticket_ref

    try:
        changes = json.loads(str(fields.get("changes") or "[]"))
    except ValueError as exc:
        raise UpdateError(f"changes không phải JSON ({exc})") from exc
    if not isinstance(changes, list) or not changes or not all(isinstance(item, dict) for item in changes):
        raise UpdateError("changes phải là danh sách thay đổi (ít nhất một).")
    numbers: list[int] = []
    for ref in str(fields.get("ticket_ids") or "").split(","):
        if not ref.strip():
            continue
        try:
            number = parse_ticket_ref(ref)
        except TicketError as exc:
            raise UpdateError(str(exc)) from exc
        if number not in numbers:
            numbers.append(number)
    return changes, str(fields.get("note") or "").strip(), numbers


def version_note(numbers: list[int], note: str) -> str:
    """`template_versions.change_note` = "T-3, T-5: <ghi chú>" (≤ 500 ký tự như màn sửa Template)."""
    text = f"{', '.join(f'T-{number}' for number in numbers)}: {note}" if numbers else note
    return text if len(text) <= NOTE_MAX_CHARS else text[: NOTE_MAX_CHARS - 1] + "…"


def _json_content(change: dict[str, Any]) -> Any:
    raw = change.get("content")
    if raw is None:
        raise UpdateError(f"{_label(change)}: thiếu content.")
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise UpdateError(f"{_label(change)}: content phải là JSON ({exc.msg}).") from exc


def _label(change: dict[str, Any]) -> str:
    return f"{change.get('section')}/{change['id']}" if change.get("id") else str(change.get("section"))


_WORD = re.compile(r"(\S+)(\s*)")
# Khoảng trắng chỉ là chỗ ngắt dòng (một dấu cách ↔ một xuống dòng): đổi qua lại là "ngắt dòng lại", không phải sửa nội
# dung. Dòng trống (đoạn mới), thụt lề, nhiều dấu cách giữ đúng như văn bản mới.
_WRAP = {" ", "\n"}


def _keep_text_breaks(before: str, after: str) -> str:
    """Văn bản mới, nhưng ở các đoạn chữ không đổi (cùng dãy từ) thì chỗ chỉ khác ngắt dòng (dấu cách ↔ xuống dòng) lấy
    theo văn bản cũ — diff chỉ còn phần sửa thật. Chữ, dòng trống, thụt lề của văn bản mới giữ nguyên."""
    if before == after:
        return after
    lead_old, lead_new = before[: len(before) - len(before.lstrip())], after[: len(after) - len(after.lstrip())]
    old = _WORD.findall(before[len(lead_old):])
    new = _WORD.findall(after[len(lead_new):])
    words = [word for word, _ in new]
    spaces = [space for _, space in new]
    matcher = difflib.SequenceMatcher(None, [word for word, _ in old], words, autojunk=False)
    for tag, i1, _, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            continue
        # Chỉ khoảng trắng nằm giữa hai từ cùng không đổi; khoảng trắng sát phần sửa theo văn bản mới.
        for offset in range(j2 - j1 - 1):
            old_space, new_space = old[i1 + offset][1], spaces[j1 + offset]
            if old_space in _WRAP and new_space in _WRAP:
                spaces[j1 + offset] = old_space
    return lead_new + "".join(word + space for word, space in zip(words, spaces))


def keep_line_breaks(before: Any, after: Any) -> Any:
    """`_keep_text_breaks` cho mọi chuỗi trong giá trị mới có chuỗi tương ứng (cùng khóa) ở giá trị cũ."""
    if isinstance(before, str) and isinstance(after, str):
        return _keep_text_breaks(before, after)
    if isinstance(before, dict) and isinstance(after, dict):
        return {key: keep_line_breaks(before.get(key), value) for key, value in after.items()}
    return after


def _apply_change(content: dict[str, Any], change: dict[str, Any]) -> tuple[str, str | None, str]:
    """Ghép một thay đổi vào `content` (dạng `content_of` + `people`); trả (section, id, loại thay đổi)."""
    section = change.get("section")
    item_id = change.get("id") or None
    if section in TEXT_SECTIONS:
        if change.get("remove"):
            raise UpdateError(f"{section}: không xóa được, chỉ thay văn bản.")
        value = change.get("content")
        if not isinstance(value, str):
            raise UpdateError(f"{section}: content là văn bản mới.")
        content[section] = keep_line_breaks(content.get(section), value)
        return section, None, "update"
    if section in WHOLE_SECTIONS:
        if change.get("remove"):
            raise UpdateError(f"{section}: không xóa được cả mục.")
        value = _json_content(change)
        if not isinstance(value, dict):
            raise UpdateError(f"{section}: content là JSON object đầy đủ của mục.")
        content[section] = keep_line_breaks(content.get(section), value)
        return section, None, "update"
    key = LIST_KEYS.get(str(section))
    if key is None:
        raise UpdateError(f"section '{section}' không sửa được.")
    if not item_id:
        raise UpdateError(f"{section}: cần id của mục con.")
    items: list[dict[str, Any]] = content[section]
    index = next((i for i, item in enumerate(items) if item.get(key) == item_id), None)
    if change.get("remove"):
        if index is None:
            raise UpdateError(f"{section}/{item_id} không tồn tại.")
        del items[index]
        return section, item_id, "remove"
    value = _json_content(change)
    if not isinstance(value, dict):
        raise UpdateError(f"{_label(change)}: content là JSON object các field cần đổi.")
    if value.get(key, item_id) != item_id:
        raise UpdateError(f"{_label(change)}: không đổi {key} (tạo mục mới với id mới).")
    if index is None:
        items.append({key: item_id, **value})
        return section, item_id, "add"
    items[index] = {**items[index], **keep_line_breaks(items[index], value)}
    return section, item_id, "update"


def _plan_agent_ops(working, version: int, ops: list[dict[str, Any]],
                    taken: set[str] = frozenset()) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Kiểm các thay đổi vòng đời agent trên Template sau phần nội dung (`working`): create dựng được `AgentMember` và qua
    validator Template; enable/disable trúng agent có thật và đổi trạng thái. Trả (bước áp, mục diff). Quyền (`agent.create`,
    `agent.configure`, không tăng quyền) kiểm lúc áp bằng `AgentLifecycleServices` dưới danh tính requester."""
    from api.schemas.configuration import CreateAgentCommand
    from task_services.agent_lifecycle import _validate, _with_new_agent, agent_member_from
    from template.errors import TemplateError

    agents = {agent.member_id: agent for agent in working.agents}
    steps: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for change in ops:
        op, agent_id = change["op"], change.get("id")
        if change.get("section") != "agents" or not agent_id:
            raise UpdateError("op (create/enable/disable) chỉ dùng với section agents và cần id của agent.")
        if agent_id in seen:
            raise UpdateError(f"agents/{agent_id}: mỗi agent một thao tác vòng đời trong một đề xuất.")
        seen.add(agent_id)
        label = f"agents/{agent_id}"
        if op == "create":
            if agent_id in agents:
                raise UpdateError(f"{label} đã tồn tại.")
            # Principal còn lại của agent/người cũ (vd agent đã gỡ khỏi Template): áp sẽ bị 409 sau khi admin duyệt, nên báo
            # ngay lúc đề xuất để model chọn id khác.
            if agent_id in taken:
                raise UpdateError(f"{label}: id đã được dùng (agent hoặc người cũ của org); chọn member_id khác.")
            value = _json_content(change)
            if not isinstance(value, dict):
                raise UpdateError(f"{label}: content là JSON object đủ field của agent mới.")
            try:
                body = CreateAgentCommand.model_validate({**value, "member_id": agent_id, "expected_template_version": version})
                member = agent_member_from(body)
                working = _with_new_agent(working, member)
                _validate(working)
            except ValidationError as exc:
                first = exc.errors()[0]
                raise UpdateError(f"{label}: {'.'.join(str(part) for part in first['loc'])}: {first['msg']}") from exc
            except (ApiError, TemplateError) as exc:
                raise UpdateError(f"{label}: {getattr(exc, 'code', 'invalid')}: {getattr(exc, 'message', str(exc))}") from exc
            agents[agent_id] = member
            shown = {key: val for key, val in member.model_dump(mode="json").items() if val not in (None, "", [], ())}
            steps.append({"op": "create", "id": agent_id, "body": body.model_dump(mode="json")})
            items.append({"section": "agents", "id": agent_id, "change": "create", "diff": _diff(None, shown, label)})
        else:
            current = agents.get(agent_id)
            if current is None:
                raise UpdateError(f"{label} không tồn tại.")
            target = op == "disable"
            if bool(current.disabled) == target:
                raise UpdateError(f"{label} đã {'tắt' if target else 'bật'} rồi.")
            steps.append({"op": op, "id": agent_id})
            items.append({"section": "agents", "id": agent_id, "change": op,
                          "diff": _diff({"disabled": bool(current.disabled)}, {"disabled": target}, label)})
    return steps, items


def _item(content: dict[str, Any], section: str, item_id: str | None) -> Any:
    if item_id is None:
        return content.get(section)
    key = LIST_KEYS[section]
    return next((item for item in content.get(section) or [] if item.get(key) == item_id), None)


def _diff(before: Any, after: Any, label: str) -> str:
    old = [] if before is None else as_yaml(before).splitlines()
    new = [] if after is None else as_yaml(after).splitlines()
    lines = list(difflib.unified_diff(old, new, fromfile=f"{label} (trước)", tofile=f"{label} (sau)", n=3,
                                      lineterm=""))
    if len(lines) > DIFF_MAX_LINES:
        lines = lines[:DIFF_MAX_LINES] + [f"… (còn {len(lines) - DIFF_MAX_LINES} dòng)"]
    return "\n".join(lines)


def plan_update(engine, org: str, fields: dict[str, Any]) -> UpdatePlan:
    """Nội dung mới + kiểm như màn sửa Template + diff, trên Template hiện hành của `org`. Lỗi → `UpdateError`."""
    from task_services import template_writes as writes
    from task_services.member_admin import load_people_state
    from task_services.template_config import (_changed_agent_ids, _check_supervisor_roles, _guard_locked, content_of,
                                               parse_people, people_view)
    from template.errors import TemplateError
    from template.people import PeopleFile, SupervisorAssignment, bind_people

    changes, note, numbers = parse_fields(fields)
    lifecycle = [change for change in changes if change.get("op")]
    changes = [change for change in changes if not change.get("op")]
    touching = {change.get("id") for change in changes if change.get("section") == "agents"}
    for change in lifecycle:
        if change.get("id") in touching:
            raise UpdateError(f"agents/{change.get('id')}: không vừa sửa nội dung vừa tạo/bật/tắt trong một đề xuất; làm lần lượt.")
    with engine.connect() as conn:
        pin = current_pin(conn, org)
        if pin is None:
            raise UpdateError("Org chưa có Template hiện hành.")
        base, users, supervisors = load_people_state(conn, org, pin.version)
    current = content_of(base) | {"people": people_view(org, users, supervisors)}
    updated = copy.deepcopy(current)
    touched: list[tuple[str, str | None, str]] = []
    for change in changes:
        target = _apply_change(updated, change)
        touched = [item for item in touched if item[:2] != target[:2]] + [target]
    sections = {section: updated[section] for section in dict.fromkeys(item[0] for item in touched)
                if updated[section] != current[section]}
    if not sections and not lifecycle:
        raise UpdateError("Không có thay đổi nào so với Template hiện hành.")
    working = base
    if sections:
        try:
            template_sections = {name: value for name, value in sections.items() if name != "people"}
            candidate = writes.template_from_dump(base, template_sections)
            _guard_locked(base, candidate)
            writes.validated(candidate)
            # Người + người giám sát phải khớp Template mới như khi lưu (`save`: đổi role/người → `bind_people`, đổi
            # `supervisor_role` → `_check_supervisor_roles`); không kiểm ở đây thì thẻ duyệt vẫn hiện mà áp lỗi sau khi duyệt.
            if "people" in sections or "roles" in sections:
                new_users, new_supervisors = (parse_people(org, sections["people"]) if "people" in sections
                                              else (users, supervisors))
                bind_people(PeopleFile(people=tuple(new_users.values()), supervisors=tuple(
                    SupervisorAssignment(org_id=org, agent=agent, principal_id=principal)
                    for agent, principal in new_supervisors.items())), candidate)
            elif "agents" in sections:
                with engine.connect() as conn:
                    _check_supervisor_roles(conn, org, pin.version, base, candidate, _changed_agent_ids(base, candidate))
            working = candidate
        except ApiError as exc:
            raise UpdateError(f"{exc.code}: {exc.message}") from exc
        except (TemplateError, Conflict) as exc:
            raise UpdateError(f"invalid_configuration: {exc}") from exc
    agent_ops, op_items = ([], [])
    if lifecycle:
        created = [change.get("id") for change in lifecycle if change.get("op") == "create" and change.get("id")]
        with engine.connect() as conn:
            taken = {row[0] for row in conn.execute(
                select(principals.c.principal_id).where(principals.c.org_id == org,
                                                        principals.c.principal_id.in_(created)))} if created else set()
        agent_ops, op_items = _plan_agent_ops(working, pin.version, lifecycle, taken)
    items = []
    for section, item_id, kind in touched:
        if section not in sections:
            continue
        before, after = _item(current, section, item_id), _item(updated, section, item_id)
        if before == after:
            continue
        label = f"{section}/{item_id}" if item_id else section
        items.append({"section": section, "id": item_id, "change": kind, "diff": _diff(before, after, label)})
    return UpdatePlan(base_version=pin.version, sections=sections, items=[*items, *op_items], note=note, tickets=numbers,
                      agent_ops=agent_ops)


def problem_of(engine, org: str, fields: dict[str, Any]) -> str | None:
    """Câu lỗi cho model (validator của effect lúc đề xuất), None = dựng và kiểm được."""
    try:
        plan_update(engine, org, fields)
    except UpdateError as exc:
        return str(exc)
    return None


def preview_for(engine, org: str, fields: dict[str, Any]) -> dict[str, Any]:
    """`proposals.preview` của thẻ duyệt: diff theo mục + version gốc; lỗi dựng → `blocked` kèm lý do."""
    try:
        return plan_update(engine, org, fields).preview()
    except UpdateError as exc:
        return {"status": "unavailable", "kind": "template_update", "code": "invalid_change", "message": str(exc)}


def proposal_base_version(engine, run_id: str) -> int | None:
    """Version Template lúc đề xuất (preview của proposal `template_update` mới nhất của run)."""
    with engine.connect() as conn:
        preview = conn.execute(select(proposals.c.preview).where(
            proposals.c.run_id == run_id, proposals.c.action == "template_update")
            .order_by(proposals.c.created_seq.desc()).limit(1)).scalar()
    return (preview or {}).get("base_version")


def apply_update(services, requester: str, fields: dict[str, Any], *, idempotency_key: str,
                 base_version: int | None) -> dict[str, Any]:
    """Áp bằng `TemplateConfigServices.save` dưới danh tính requester. Raise `UpdateError` (dựng lỗi / Template đã đổi),
    `Denied` (thiếu quyền), `Conflict`/`ApiError` (khóa của Spec 061)."""
    from api.schemas.template_config import SaveTemplateConfigCommand
    from task_services.template_config import TemplateConfigServices

    org = services.viewer(requester).org_id
    plan = plan_update(services.engine, org, fields)
    if base_version is not None and plan.base_version != base_version:
        raise UpdateError(f"template_changed: Template đã có version mới (v{base_version} → v{plan.base_version}) từ lúc "
                          "đề xuất; đọc lại rồi đề xuất lại.")
    try:
        body = SaveTemplateConfigCommand.model_validate({
            "expected_template_version": plan.base_version, "note": version_note(plan.tickets, plan.note),
            **plan.sections})
    except ValidationError as exc:
        raise UpdateError(f"Nội dung không hợp lệ: {exc}") from exc
    receipt: dict[str, Any] = {}
    version = plan.base_version
    if plan.sections:
        receipt = TemplateConfigServices(services).save(requester, body, idempotency_key)
        version = receipt["template_version"]
    done: list[dict[str, Any]] = []
    if plan.agent_ops:
        from api.schemas.configuration import CreateAgentCommand, SetAgentStatusCommand
        from task_services.agent_lifecycle import AgentLifecycleServices

        lifecycle = AgentLifecycleServices(services)
        for index, step in enumerate(plan.agent_ops):
            key = f"{idempotency_key}:agent:{index}"
            if step["op"] == "create":
                result = lifecycle.create(requester, CreateAgentCommand.model_validate(
                    {**step["body"], "expected_template_version": version}), key)
            else:
                result = lifecycle.set_status(requester, step["id"], SetAgentStatusCommand(
                    expected_template_version=version, disabled=step["op"] == "disable"), key)
            version = result["template_version"]
            done.append({"op": step["op"], "id": step["id"], "template_version": version})
    return {**receipt, "template_version": version, "agent_ops": done, "tickets": plan.tickets,
            "items": [{key: item[key] for key in ("section", "id", "change")} for item in plan.items]}


# --- template_read ---


def read_section(services, requester: str, section: str, item_id: str | None) -> str:
    """Một mục của Template hiện hành dạng YAML, qua `TemplateConfigServices.view` (cần `role.manage`, có audit). Không
    `id` với mục danh sách → danh sách ID + mô tả ngắn."""
    from task_services.template_config import TemplateConfigServices

    view = TemplateConfigServices(services).view(requester)
    content = view["content"]
    header = f"Template v{view['template_version']} — {section}"
    if section in TEXT_SECTIONS or section in WHOLE_SECTIONS:
        body = as_yaml(content.get(section))
    elif item_id:
        item = _item(content, section, item_id)
        if item is None:
            raise NotFound(f"{section}/{item_id}")
        header += f"/{item_id}"
        body = as_yaml(item)
    else:
        key = LIST_KEYS[section]
        lines = []
        for item in content.get(section) or []:
            hint = item.get("display_name") or item.get("name") or item.get("title") or item.get("description") or ""
            # Skill gắn cho agent thì agent phải có đủ required_tools (validator); hiện ngay ở danh sách để khỏi đọc từng skill.
            needs = f" (cần tool: {', '.join(item['required_tools'])})" if item.get("required_tools") else ""
            lines.append(f"- {item.get(key)}: {str(hint)[:120]}{needs}")
        body = "\n".join(lines) + "\n(đọc chi tiết: template_read với id)"
    text = f"{header}\n{body}"
    return text if len(text) <= READ_MAX_CHARS else text[:READ_MAX_CHARS] + "\n… [đã cắt]"

