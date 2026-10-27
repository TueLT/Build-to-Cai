"""`template_update` và `template_read` của trợ lý quản trị (Spec 065 §5–6, Spec 090).

- **Template dạng cây file (Spec 090 §1):** đúng những file `template:export` ghi cho định nghĩa org đang ghim, cộng
  `people.yaml` (`task_services.template_files`). `template_read` liệt kê cây hoặc trả nguyên văn một file.
- **Đề xuất (Spec 090 §4):** `edits` (thay một đoạn / tạo file / xóa file skill) áp lần lượt trên text của version hiện
  hành → parse bằng model từng file của loader → dựng cho org với giá trị slot của org. File agent mới = tạo agent (cộng phần
  platform tự thêm như màn Agents: `agent.execute` cho supervisor_role, `delegates` của cha; người giám sát là requester),
  đổi `disabled` = bật/tắt, bớt agent bị chặn. Kiểm trên cả bản cuối như khi lưu: khóa của màn Template, `check_template`,
  người và người giám sát. Lỗi trả model sửa (không tạo thẻ duyệt). Diff theo file (unified diff giữa bản dựng chuẩn của
  base và của bản cuối) lưu ở `proposals.preview` để thẻ duyệt hiện, kèm cảnh báo quyền chưa đủ (Spec 095): khoảng hở
  (role, agent, corpus) mới so với base, chỉ là thông tin, không chặn duyệt.
- **Áp (sau khi requester duyệt):** dựng lại trên Template hiện hành, version phải còn là version lúc đề xuất (không thì
  `template_changed`, đề xuất lại), rồi gọi đúng `TemplateConfigServices.save` của `PUT /admin/template-config` dưới danh tính
  requester, kèm agent tạo mới / bật tắt (Spec 090 §5): một transaction, một version, lỗi thì không ghi gì. `note` =
  "T-3, T-5: <ghi chú>". Thành công → dòng "Đã xử lý ở Template vN" + `resolved_version` trên từng ticket.
- **Quyền = requester ∩ agent:** agent bind tool; mọi kiểm quyền là của requester qua service ghi trực tiếp, nên agent không
  bao giờ áp được thứ admin không tự lưu được. Proposal dạng cũ (`changes` theo mục) không áp được: `proposal_outdated`.
- **Template org không dùng (Spec 087 §5, §11 sửa 19/10/2026):** `template_id` chọn một định nghĩa org gốc sở hữu mà không
  dùng (Template của space; org gốc chỉ chạy Template quản trị). Cây file là định nghĩa mới nhất (giá trị giả cho slot khi
  dựng thử, file ghi lại `slot:NAME`), không có `people.yaml` (người thuộc org, vào space ở tab Spaces); áp = version định
  nghĩa mới qua cùng `TemplateConfigServices.save` (`template_id` trong body), tạo/bật/tắt agent được; space đang dùng chỉ
  đổi khi admin nâng version ở tab Spaces.
"""

import difflib
import json
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select

from api.errors import ApiError
from persistence.schema import orgs, principals, proposals
from task_services.platform import Conflict, NotFound
from task_services.template_files import (
    PEOPLE_FILE, FileEditError, TreeFile, apply_edits, file_tree, people_text, rebuild,
)
from template.loader import TemplateDefinition, definition_files, definition_of
from template.policy import access_gaps
from template.repository import current_pin

NOTE_MAX_CHARS = 500
READ_MAX_CHARS = 40_000
DIFF_MAX_LINES = 400
EDITS_MAX = 20


class UpdateError(ValueError):
    """Thay đổi không dựng được hoặc không hợp lệ (trả model sửa / kết quả lỗi của tool)."""


@dataclass
class UpdatePlan:
    base_version: int
    # Mục đổi theo dạng của màn Template (`content_of` + `people`), đưa thẳng vào `TemplateConfigServices.save`.
    sections: dict[str, Any]
    files: list[dict[str, Any]] = field(default_factory=list)
    created: list[str] = field(default_factory=list)
    toggled: list[str] = field(default_factory=list)
    note: str = ""
    tickets: list[int] = field(default_factory=list)
    # Định nghĩa org sở hữu mà không dùng (None = Template org đang dùng); tên để thẻ duyệt ghi rõ Template nào.
    template_id: str | None = None
    template_name: str | None = None
    # Spec 095: role chạy được agent nhưng chưa đọc được corpus của agent — chỉ khoảng hở mới so với base.
    access_warnings: list[dict[str, str]] = field(default_factory=list)

    def preview(self) -> dict[str, Any]:
        return {"status": "ok", "kind": "template_update", "base_version": self.base_version, "note": self.note,
                "ticket_refs": [f"T-{number}" for number in self.tickets], "files": self.files,
                "agents_created": self.created, "agents_toggled": self.toggled,
                **({"template_id": self.template_id, "template_name": self.template_name} if self.template_id else {}),
                **({"access_warnings": self.access_warnings} if self.access_warnings else {})}


@dataclass
class _State:
    version: int
    base: Any
    users: dict[str, Any]
    supervisors: dict[str, str]
    definition: TemplateDefinition
    slot_values: dict[str, str]
    # Định nghĩa org không dùng (`template_id` của tool): không có người, giá trị slot là giá trị giả của bản dựng thử.
    template_id: str | None = None

    @property
    def unused(self) -> bool:
        return self.template_id is not None


def parse_fields(fields: dict[str, Any]) -> tuple[list[dict[str, Any]], str, list[int]]:
    from task_services.tickets import TicketError, parse_ticket_ref

    if "edits" not in fields and "changes" in fields:
        raise UpdateError("proposal_outdated: đề xuất dạng cũ (changes theo mục) không còn áp được; đọc lại file bằng "
                          "template_read rồi đề xuất lại bằng edits.")
    try:
        edits = json.loads(str(fields.get("edits") or "[]"))
    except ValueError as exc:
        raise UpdateError(f"edits không phải JSON ({exc})") from exc
    if not isinstance(edits, list) or not edits or not all(isinstance(item, dict) for item in edits):
        raise UpdateError("edits phải là danh sách thay đổi (ít nhất một).")
    if len(edits) > EDITS_MAX:
        raise UpdateError(f"edits tối đa {EDITS_MAX} phần tử; tách thành nhiều đề xuất.")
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
    return edits, str(fields.get("note") or "").strip(), numbers


def version_note(numbers: list[int], note: str) -> str:
    """`template_versions.change_note` = "T-3, T-5: <ghi chú>" (≤ 500 ký tự như màn sửa Template)."""
    text = f"{', '.join(f'T-{number}' for number in numbers)}: {note}" if numbers else note
    return text if len(text) <= NOTE_MAX_CHARS else text[: NOTE_MAX_CHARS - 1] + "…"


def template_id_of(fields: dict[str, Any]) -> str | None:
    """`template_id` của đề xuất/lời đọc: rỗng = Template org đang dùng."""
    return str(fields.get("template_id") or "").strip() or None


def _load_state(conn, org: str, template_id: str | None = None) -> _State:
    """Version hiện hành của Template org đang dùng, hoặc (`template_id` khác Template đó) định nghĩa mới nhất của một
    Template org gốc sở hữu mà không dùng."""
    from task_services.member_admin import load_people_state
    from task_services.template_config import _probe_template
    from template.definition import parse_slots, probe_values
    from template.store import latest_definition, pinned_definition

    pin = current_pin(conn, org)
    pinned = pinned_definition(conn, org)
    if pin is None or pinned is None:
        raise UpdateError("Org chưa có Template hiện hành.")
    in_use = conn.execute(select(orgs.c.template_id).where(orgs.c.org_id == org)).scalar_one_or_none()
    if template_id is not None and template_id != in_use:
        latest = latest_definition(conn, org, template_id)
        if latest is None:
            raise UpdateError(f"template_not_found: org không sở hữu Template '{template_id}'; template_read không có "
                              "template_id liệt kê Template org đang dùng và các Template của space.")
        definition = TemplateDefinition(latest.content)
        return _State(latest.version, _probe_template(latest.content, org), {}, {}, definition,
                      probe_values(parse_slots(latest.content.get("slots"))), template_id)
    base, users, supervisors = load_people_state(conn, org, pin.version)
    return _State(pin.version, base, users, supervisors, TemplateDefinition(pinned[0]), pinned[1])


def _people(org: str, users: dict[str, Any], supervisors: dict[str, str]) -> dict[str, Any]:
    from task_services.template_config import people_view

    return people_view(org, users, supervisors)


def _tree(state: _State, org: str) -> dict[str, TreeFile]:
    return file_tree(state.definition, None if state.unused else _people(org, state.users, state.supervisors))


def _diff(before: str | None, after: str | None, path: str) -> str:
    old = [] if before is None else before.splitlines()
    new = [] if after is None else after.splitlines()
    lines = list(difflib.unified_diff(old, new, fromfile=f"{path} (trước)", tofile=f"{path} (sau)", n=3, lineterm=""))
    if len(lines) > DIFF_MAX_LINES:
        lines = lines[:DIFF_MAX_LINES] + [f"… (còn {len(lines) - DIFF_MAX_LINES} dòng)"]
    return "\n".join(lines)


def _file_items(state: _State, org: str, candidate, people: dict[str, Any], created: list[str],
                toggled: dict[str, bool]) -> list[dict[str, Any]]:
    """Một mục mỗi file đổi: bản dựng chuẩn của base so với của bản cuối (thấy cả phần platform tự thêm)."""
    before = {path: item.text for path, item in _tree(state, org).items()}
    final = definition_of(candidate, slots=state.definition.slots, slot_values=state.slot_values)
    after = {item.path: item.text for item in definition_files(final)}
    if not state.unused:
        after[PEOPLE_FILE] = people_text(people)
    items = []
    for path in [*before, *(path for path in after if path not in before)]:
        old, new = before.get(path), after.get(path)
        if old == new or (old is None and path in before) or (new is None and path in after):
            continue  # không đổi, hoặc file byte (chỉ manifest)
        agent_id = path.removeprefix("agents/").removesuffix(".yaml") if path.startswith("agents/") else None
        if old is None:
            change = "create" if agent_id in created else "add"
        elif new is None:
            change = "remove"
        elif agent_id in toggled:
            change = "disable" if toggled[agent_id] else "enable"
        else:
            change = "update"
        items.append({"path": path, "change": change, "diff": _diff(old, new, path)})
    return items


def access_warnings(base, candidate) -> list[dict[str, str]]:
    """Spec 095 §1: khoảng hở của bản cuối không có ở base, sắp theo (role, agent, corpus), kèm tên để thẻ duyệt hiện.
    Spec 176: kho tri thức đã tháo, không còn khoảng hở corpus để cảnh báo."""
    from knowledge import legacy

    if not legacy.WIRED:
        return []
    roles = {role.role_id: role.title for role in candidate.roles}
    agents = {agent.member_id: agent.display_name for agent in candidate.agents}
    corpora = {corpus.corpus_id: corpus.description for corpus in candidate.corpora}
    return [{"role_id": role_id, "role_title": roles[role_id], "agent_id": agent_id, "agent_name": agents[agent_id],
             "corpus_id": corpus_id, "corpus_description": corpora[corpus_id]}
            for role_id, agent_id, corpus_id in sorted(access_gaps(candidate) - access_gaps(base))]


def access_warning_text(warnings: list[dict[str, str]]) -> str:
    """Câu cho model (kết quả đề xuất đã áp): nêu từng khoảng hở để trợ lý nói với admin và hỏi có cấp `readers` không."""
    gaps = "; ".join(f"role {item['role_id']} dùng được agent {item['agent_id']} nhưng không đọc được corpus "
                     f"{item['corpus_id']}" for item in warnings)
    return (f"Cảnh báo quyền (không chặn): {gaps}. Corpus chỉ cấp qua readers trong corpora.yaml; báo admin và hỏi có thêm "
            "role vào readers không (đề xuất mới).")


def plan_update(engine, org: str, fields: dict[str, Any], requester: str | None = None) -> UpdatePlan:
    """Áp `edits` lên version hiện hành của `org` + kiểm như màn sửa Template + diff theo file. Lỗi → `UpdateError`.
    `requester`: người giám sát của agent tạo mới (người tạo, Spec 014)."""
    from task_services import template_writes as writes
    from task_services.agent_lifecycle import with_agent_links
    from task_services.template_config import (AgentChanges, _changed_agent_ids, _check_supervisor_roles,
                                               _guard_locked, content_of, parse_people)
    from template.errors import TemplateError
    from template.people import PeopleFile, SupervisorAssignment, bind_people

    edits, note, numbers = parse_fields(fields)
    with engine.connect() as conn:
        parent = conn.execute(select(orgs.c.parent_org_id).where(orgs.c.org_id == org)).scalar_one_or_none()
        if parent is not None:  # Spec 087 §5: định nghĩa của space thuộc org cha
            raise UpdateError(f"template_managed_by_parent: Template của org {org} do org {parent} quản lý; sửa ở org "
                              "cha.")
        state = _load_state(conn, org, template_id_of(fields))
    base = state.base
    try:
        files, changed = apply_edits(_tree(state, org), edits)
        if not changed:
            raise UpdateError("no_changes: các edit không đổi gì so với Template hiện hành.")
        candidate, people_data = rebuild(state.definition, files, changed, org, state.slot_values)
    except FileEditError as exc:
        raise UpdateError(str(exc)) from exc
    base_agents = {agent.member_id: agent for agent in base.agents}
    created = [agent.member_id for agent in candidate.agents if agent.member_id not in base_agents]
    toggled = {agent.member_id: agent.disabled for agent in candidate.agents
               if agent.member_id in base_agents and agent.disabled != base_agents[agent.member_id].disabled}
    for agent in candidate.agents:
        if agent.member_id in created:
            candidate = with_agent_links(candidate, agent)
    if state.unused and people_data is not None:
        raise UpdateError(f"{PEOPLE_FILE}: Template '{state.template_id}' không có người (người thuộc org); thêm người vào "
                          "org ở Template org đang dùng, rồi admin gắn người và role vào space ở Quản trị › Spaces.")
    try:
        users, supervisors = (parse_people(org, people_data) if people_data is not None
                              else (state.users, state.supervisors))
    except ApiError as exc:
        raise UpdateError(f"{PEOPLE_FILE}: {exc.message}") from exc
    people_changed = users != state.users or supervisors != state.supervisors
    bound = dict(supervisors)
    if created:
        if requester is None and not state.unused:
            raise UpdateError("Không xác định được người tạo agent.")
        with engine.connect() as conn:
            taken = {row[0] for row in conn.execute(select(principals.c.principal_id).where(
                principals.c.org_id == org, principals.c.principal_id.in_(created)))}
        if taken:
            raise UpdateError(f"agents/{sorted(taken)[0]}.yaml: id đã được dùng (agent hoặc người cũ của org); chọn "
                              "member_id khác.")
        # Spec 014: người giám sát của agent mới là người tạo (requester); ghi đè nếu file người khai khác. Định nghĩa
        # không dùng: người giám sát lấy từ người của space khi mở/nâng.
        if not state.unused:
            bound |= {agent_id: requester for agent_id in created}
    before_content, after_content = content_of(base), content_of(candidate)
    sections = {name: value for name, value in after_content.items() if value != before_content[name]}
    if people_changed:
        sections["people"] = _people(org, users, supervisors)
    if not sections:
        raise UpdateError("no_changes: các edit không đổi gì so với Template hiện hành.")
    try:
        _guard_locked(base, candidate, AgentChanges(created=tuple(created), toggled=tuple(toggled)))
        candidate = writes.validated(candidate)
        # Người + người giám sát phải khớp Template mới như khi lưu (`save`: đổi role/người hay tạo agent →
        # `bind_people`, đổi `supervisor_role` → `_check_supervisor_roles`). Định nghĩa không dùng không có người.
        if state.unused:
            pass
        elif people_changed or "roles" in sections or created:
            bind_people(PeopleFile(people=tuple(users.values()), supervisors=tuple(
                SupervisorAssignment(org_id=org, agent=agent, principal_id=principal)
                for agent, principal in bound.items())), candidate)
        elif "agents" in sections:
            with engine.connect() as conn:
                _check_supervisor_roles(conn, org, state.version, base, candidate, _changed_agent_ids(base, candidate))
    except ApiError as exc:
        raise UpdateError(f"{exc.code}: {exc.message}") from exc
    except (TemplateError, Conflict) as exc:
        raise UpdateError(f"invalid_configuration: {exc}") from exc
    items = _file_items(state, org, candidate, _people(org, users, bound), created, toggled)
    return UpdatePlan(base_version=state.version, sections=sections, files=items, created=created,
                      toggled=list(toggled), note=note, tickets=numbers, template_id=state.template_id,
                      template_name=base.name if state.unused else None,
                      access_warnings=access_warnings(base, candidate))


def problem_of(engine, org: str, fields: dict[str, Any], requester: str | None = None) -> str | None:
    """Câu lỗi cho model (validator của effect lúc đề xuất), None = dựng và kiểm được."""
    try:
        plan_update(engine, org, fields, requester)
    except UpdateError as exc:
        return str(exc)
    return None


def preview_for(engine, org: str, fields: dict[str, Any], requester: str | None = None) -> dict[str, Any]:
    """`proposals.preview` của thẻ duyệt: diff theo file + version gốc; lỗi dựng → `unavailable` kèm lý do."""
    try:
        return plan_update(engine, org, fields, requester).preview()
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
    """Áp bằng `TemplateConfigServices.save` dưới danh tính requester, một version. Raise `UpdateError` (dựng lỗi /
    Template đã đổi / proposal cũ), `Denied` (thiếu quyền), `Conflict`/`ApiError` (khóa của Spec 061)."""
    from api.schemas.template_config import SaveTemplateConfigCommand
    from task_services.template_config import AgentChanges, TemplateConfigServices

    org = services.viewer(requester).org_id
    plan = plan_update(services.engine, org, fields, requester)
    if base_version is not None and plan.base_version != base_version:
        raise UpdateError(f"template_changed: Template đã có version mới (v{base_version} → v{plan.base_version}) từ lúc "
                          "đề xuất; đọc lại rồi đề xuất lại.")
    try:
        body = SaveTemplateConfigCommand.model_validate({
            "expected_template_version": plan.base_version, "note": version_note(plan.tickets, plan.note),
            **({"template_id": plan.template_id} if plan.template_id else {}), **plan.sections})
    except ValidationError as exc:
        raise UpdateError(f"Nội dung không hợp lệ: {exc}") from exc
    receipt = TemplateConfigServices(services).save(
        requester, body, idempotency_key, AgentChanges(created=tuple(plan.created), toggled=tuple(plan.toggled)))
    return {**receipt, "tickets": plan.tickets, "template_id": plan.template_id, "template_name": plan.template_name,
            "files": [{key: item[key] for key in ("path", "change")} for item in plan.files],
            "access_warnings": plan.access_warnings}


# --- template_read ---


def read_file(services, requester: str, path: str | None, from_line: int | None = None,
              template_id: str | None = None) -> str:
    """Danh sách file của Template hiện hành, hoặc nguyên văn một file (từ `from_line`), qua `TemplateConfigServices.view`
    (cần `role.manage`, có audit). `template_id`: định nghĩa org sở hữu mà không dùng (Template của space). Danh sách file
    kèm các Template org có, để agent biết sửa Template nào."""
    from task_services.template_config import TemplateConfigServices

    view = TemplateConfigServices(services).view(requester)
    org = view["org_id"]
    with services.engine.connect() as conn:
        state = _load_state(conn, org, template_id)
    tree = _tree(state, org)
    header = (f"Template {state.template_id} ({state.base.name}) v{state.version} — org không dùng; space dùng Template này "
              "chỉ đổi khi admin nâng version ở Quản trị › Spaces" if state.unused else f"Template v{state.version}")
    if not path:
        lines = [f"{header} — {len(tree)} file (path, kích thước; * = chỉ đọc)"]
        for item in tree.values():
            mark = "" if item.editable else " *"
            hint = f" — {item.hint}" if item.hint else ""
            lines.append(f"- {item.path} ({item.size} B){mark}{hint}")
        lines.append("(đọc một file: template_read với path; sửa: template_update với edits"
                     + (f" và template_id={state.template_id})" if state.unused else ")"))
        others = [item for item in view.get("templates") or [] if item["template_id"] != (state.template_id or
                                                                                          view["template_id"])]
        if others:
            lines.append("Template khác của org (đọc/sửa bằng template_id):")
            lines += [f"- {item['template_id']} ({item['name']}): "
                      + ("org đang dùng" if item["in_use"] else f"{item['spaces']} space đang dùng") for item in others]
        return "\n".join(lines)
    clean = path.strip().removeprefix("./").lstrip("/")
    item = tree.get(clean)
    if item is None:
        raise NotFound(f"file:{clean}")
    if item.text is None:
        return f"{header} — {clean}: file byte ({item.size} B), chỉ đọc; không xem được nội dung ở đây."
    lines = item.text.splitlines(keepends=True)
    start = max(1, from_line or 1)
    chosen, size = [], 0
    for line in lines[start - 1:]:
        if chosen and size + len(line) > READ_MAX_CHARS:
            break
        chosen.append(line)
        size += len(line)
    end = start + len(chosen) - 1
    more = f"; đọc tiếp: from_line={end + 1}" if end < len(lines) else ""
    readonly = "" if item.editable else ", chỉ đọc"
    return f"{header} — {clean} (dòng {start}–{end} / {len(lines)}{readonly}{more})\n" + "".join(chosen)
