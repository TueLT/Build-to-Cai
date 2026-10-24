"""Template dạng cây file cho trợ lý quản trị (Spec 090 §1, §3, §4).

- **Cây file:** đúng những file `template:export` ghi cho định nghĩa org đang ghim (`definition_files`, định dạng 3:
  `org:self`, `slot:NAME`), cộng `people.yaml` (người + người giám sát của org, cùng định dạng file người của seed). File
  byte (`scripts/`, `assets/`, `artifacts/`) và `eval/`, `fixtures/` chỉ đọc.
- **Sửa:** `apply_edits` áp lần lượt trên text: thay một đoạn (`old_str` khớp đúng một chỗ), tạo file, xóa file skill.
- **Dựng lại:** `rebuild` parse các file đã đổi bằng chính model từng file của loader (lỗi có path + trường, YAML sai có
  dòng), ghép vào định nghĩa, rồi dựng cho org với giá trị slot của org (như seed). Mọi kiểm còn lại (khóa, `check_template`,
  người, quyền) là của `template_update`/`TemplateConfigServices`, như màn Template.

Module không đọc DB; caller đưa định nghĩa, giá trị slot và người.
"""

import copy
import re
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from task_services.agent_lifecycle import DEFAULT_MODEL_REF
from template.definition import PROBE_ORG, definition_from_probe, fill_probes, probe_values, render_content
from template.errors import Issue, pydantic_issues
from template.loader import (
    AGENTS_DIR, SECTION_FILES, SHARED_INSTRUCTIONS_FILE, SKILLS_DIR, TEMPLATE_FILE, TemplateDefinition,
    _parse, definition_files, dump_yaml, parse_definition_meta, parse_skill_text, parse_yaml_text, retired_planning_issue,
    template_content, template_from_content,
)
from template.model import SKILL_ENTRY_FILE, AgentMember, DefinitionMeta, Template, is_skill_blob_path

PEOPLE_FILE = "people.yaml"
_TOP_FILES = frozenset({TEMPLATE_FILE, SHARED_INSTRUCTIONS_FILE, PEOPLE_FILE, *SECTION_FILES})
_SLUG = r"[a-z0-9][a-z0-9-]{0,62}"
_AGENT_PATH = re.compile(rf"^{AGENTS_DIR}/({_SLUG})\.yaml$")
_SKILL_PATH = re.compile(rf"^{SKILLS_DIR}/({_SLUG})/(.+)$")
# `template.yaml`: chỉ tên, mô tả và phạm vi mặc định (Spec 047) sửa được; template_id, format_version, slots giữ như
# định nghĩa (Spec 087).
_META_EDITABLE = frozenset({"name", "description", "default_scopes"})


class FileEditError(ValueError):
    """Sửa không áp được (mã + câu cho model sửa); không tạo thẻ duyệt."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


@dataclass(frozen=True)
class TreeFile:
    path: str
    text: str | None  # None = file byte trong kho blob (chỉ thấy tên và kích thước)
    size: int
    editable: bool
    hint: str = ""


def _skill_parts(path: str) -> tuple[str, str] | None:
    match = _SKILL_PATH.match(path)
    return (match.group(1), match.group(2)) if match else None


def is_editable(path: str) -> bool:
    """File sửa/tạo được (Spec 090 §1). Không gồm file byte, `artifacts/`, `eval/`, `fixtures/`."""
    if path in _TOP_FILES or _AGENT_PATH.match(path):
        return True
    parts = _skill_parts(path)
    return parts is not None and not is_skill_blob_path(parts[1]) and ".." not in parts[1].split("/")


def people_text(people: dict[str, Any]) -> str:
    """`people.yaml`: `{people, supervisors}` như mục `people` của màn Template (định dạng file người của seed). Trường
    trống (null) của người bỏ đi cho gọn; đọc lại vẫn ra mặc định."""
    rows = [{key: value for key, value in person.items() if value is not None} for person in people.get("people") or []]
    return dump_yaml({**people, "people": rows})


def file_tree(definition: TemplateDefinition, people: dict[str, Any] | None) -> dict[str, TreeFile]:
    """Cây file của định nghĩa + `people.yaml` (không có khi `people` là None: định nghĩa org không dùng), theo thứ tự
    export."""
    probe = template_from_content(render_content(definition.content, PROBE_ORG, probe_values(definition.slots)))
    hints = {f"{AGENTS_DIR}/{agent.member_id}.yaml": agent.display_name + (" (đang tắt)" if agent.disabled else "")
             for agent in probe.agents}
    hints |= {f"{SKILLS_DIR}/{skill.skill_id}/{SKILL_ENTRY_FILE}": skill.name + (
        f" (cần tool: {', '.join(skill.required_tools)})" if skill.required_tools else "") for skill in probe.skills}
    tree: dict[str, TreeFile] = {}
    for item in definition_files(definition):
        editable = item.text is not None and is_editable(item.path)
        tree[item.path] = TreeFile(item.path, item.text, item.size, editable, hints.get(item.path, ""))
    if people is not None:
        text = people_text(people)
        tree[PEOPLE_FILE] = TreeFile(PEOPLE_FILE, text, len(text.encode("utf-8")), True)
    return tree


def _clean_path(raw: Any) -> str:
    path = str(raw or "").strip().removeprefix("./").lstrip("/")
    if not path or "\\" in path or ".." in path.split("/"):
        raise FileEditError("path_not_editable", f"path '{raw}' không hợp lệ (đường dẫn tương đối như agents/<id>.yaml)")
    return path


def apply_edits(tree: dict[str, TreeFile], edits: list[dict[str, Any]]) -> tuple[dict[str, str | None], list[str]]:
    """Áp `edits` theo thứ tự trên text của cây. Trả (nội dung mới của mọi file text + `None` cho file byte, path đã đổi
    theo thứ tự lần đầu đổi). Path đã xóa không còn trong kết quả."""
    files: dict[str, str | None] = {path: item.text for path, item in tree.items()}
    changed: list[str] = []

    def touch(path: str) -> None:
        if path not in changed:
            changed.append(path)

    for index, edit in enumerate(edits, 1):
        if not isinstance(edit, dict):
            raise FileEditError("invalid_edit", f"edits[{index}] phải là object")
        path = _clean_path(edit.get("path"))
        label = f"edits[{index}] {path}"
        modes = [mode for mode in ("old_str", "create", "delete") if edit.get(mode) not in (None, False)]
        if len(modes) != 1:
            raise FileEditError("invalid_edit", f"{label}: mỗi edit đúng một dạng: old_str + new_str, create, hoặc "
                                                "delete: true")
        mode = modes[0]
        if mode == "create":
            if path in files:
                raise FileEditError("path_exists", f"{label}: file đã có; sửa bằng old_str/new_str")
            if not is_editable(path):
                raise FileEditError("path_not_editable", f"{label}: không tạo được file ở đây (tạo được agents/<id>.yaml, "
                                                         "skills/<id>/SKILL.md, file text của skill, file mục còn thiếu "
                                                         "như rooms.yaml)")
            files[path] = str(edit["create"])
            touch(path)
            continue
        if path not in files:
            raise FileEditError("path_not_found", f"{label}: không có file này; template_read không path để xem danh sách")
        if mode == "delete":
            if _AGENT_PATH.match(path):
                raise FileEditError("agent_delete_blocked", f"{label}: không xóa agent; tắt bằng disabled: true (xóa hẳn ở "
                                                            "màn Template khi agent đã tắt và không còn tham chiếu)")
            parts = _skill_parts(path)
            if parts is None or files[path] is None:
                raise FileEditError("file_delete_blocked", f"{label}: chỉ xóa được file skill (SKILL.md = cả skill, "
                                                           "hoặc file text của skill); mục khác sửa nội dung")
            if parts[1] == SKILL_ENTRY_FILE:
                prefix = f"{SKILLS_DIR}/{parts[0]}/"
                for other in [key for key in files if key.startswith(prefix)]:
                    del files[other]
                    touch(other)
            else:
                del files[path]
                touch(path)
            continue
        text = files[path]
        if text is None or not is_editable(path):
            raise FileEditError("path_not_editable", f"{label}: file chỉ đọc (file byte, artifacts/, eval/, fixtures/)")
        old, new = str(edit["old_str"]), edit.get("new_str")
        if not old:
            raise FileEditError("invalid_edit", f"{label}: old_str rỗng; chép đoạn cần thay từ file")
        if new is None:
            raise FileEditError("invalid_edit", f"{label}: thiếu new_str (chuỗi rỗng để xóa đoạn)")
        count = text.count(old)
        if count == 0:
            raise FileEditError("old_str_not_found", f"{label}: old_str không có trong file; template_read lại file và "
                                                     "chép đúng từng ký tự")
        if count > 1:
            raise FileEditError("old_str_not_unique", f"{label}: old_str khớp {count} chỗ; thêm dòng xung quanh cho duy nhất")
        files[path] = text.replace(old, str(new), 1)
        touch(path)
    return files, [path for path in changed if files.get(path) != tree.get(path, TreeFile(path, None, 0, False)).text]


def _yaml(files: dict[str, str | None], path: str) -> Any:
    data, read_issues = parse_yaml_text(files[path] or "", path)
    if read_issues:
        raise FileEditError("invalid_yaml", "\n".join(str(issue) for issue in read_issues))
    return data


def rebuild(definition: TemplateDefinition, files: dict[str, str | None], changed: list[str], org_id: str,
            slot_values: dict[str, str]) -> tuple[Template, Any]:
    """Bản dựng cho org từ cây đã sửa + dữ liệu `people.yaml` (None khi không đổi). Lỗi file → `FileEditError`."""
    slots = definition.slots
    probe = template_from_content(render_content(definition.content, PROBE_ORG, probe_values(slots)))
    content = probe.model_dump(mode="json")
    issues: list[Issue] = []

    def probed(data: Any, label: str) -> Any:
        filled, probe_issues = fill_probes(data, slots, label)
        issues.extend(probe_issues)
        return filled

    people: Any = None
    agents = {agent["member_id"]: agent for agent in content["agents"]}
    agent_order = list(agents)
    skills = {skill["skill_id"]: skill for skill in content["skills"]}
    skill_order = list(skills)
    touched_skills: list[str] = []
    for path in changed:
        if path == PEOPLE_FILE:
            people = _yaml(files, path)
            if not isinstance(people, dict):
                issues.append(Issue(path, "", "phải là mapping có people và supervisors"))
        elif path == TEMPLATE_FILE:
            meta, meta_issues = parse_definition_meta(_yaml(files, path), path)
            issues.extend(meta_issues)
            if meta is not None:
                base, _ = parse_definition_meta({key: definition.content.get(key) for key in DefinitionMeta.model_fields
                                                 if key in definition.content})
                locked = sorted(key for key in DefinitionMeta.model_fields
                                if key not in _META_EDITABLE and getattr(meta, key) != getattr(base, key))
                if locked:
                    raise FileEditError("template_file_locked", f"{path}: chỉ sửa được name, description, "
                                                                f"default_scopes (không đổi {', '.join(locked)})")
                content["name"], content["description"] = meta.name, meta.description
                content["default_scopes"] = {connector: scope.model_dump(mode="json")
                                             for connector, scope in meta.default_scopes.items()}
        elif path == SHARED_INSTRUCTIONS_FILE:
            content["shared_instructions"] = (files.get(path) or "").strip()
        elif path in SECTION_FILES:
            model, field_name = SECTION_FILES[path]
            parsed, parse_issues = _parse(model, probed(_yaml(files, path), path), path)
            issues.extend(parse_issues)
            if parsed is not None:
                value = parsed if field_name == "rules" else getattr(parsed, field_name)
                content[field_name] = (value.model_dump(mode="json") if field_name == "rules"
                                       else [item.model_dump(mode="json") for item in value])
        elif (match := _AGENT_PATH.match(path)) is not None:
            data = _yaml(files, path)
            retired = retired_planning_issue(data, path)
            if retired is not None:
                issues.append(retired)
                continue
            if isinstance(data, dict) and match.group(1) not in agents and not data.get("model_ref"):
                data = {**data, "model_ref": DEFAULT_MODEL_REF}  # như tạo agent ở màn Agents (Spec 014)
            agent, parse_issues = _parse(AgentMember, probed(data, path), path)
            issues.extend(parse_issues)
            if agent is None:
                continue
            if agent.member_id != match.group(1):
                issues.append(Issue(path, "member_id", f"member_id '{agent.member_id}' phải trùng tên file "
                                                       f"'{match.group(1)}' (không đổi id của agent)"))
                continue
            if agent.member_id not in agents:
                agent_order.append(agent.member_id)
            agents[agent.member_id] = agent.model_dump(mode="json")
        elif (parts := _skill_parts(path)) is not None:
            if parts[0] not in touched_skills:
                touched_skills.append(parts[0])
        else:
            raise FileEditError("path_not_editable", f"{path}: không sửa được file này")
    for skill_id in touched_skills:
        prefix = f"{SKILLS_DIR}/{skill_id}/"
        entry = prefix + SKILL_ENTRY_FILE
        if entry not in files:
            if any(key.startswith(prefix) for key in files):
                issues.append(Issue(entry, "", "thiếu SKILL.md; xóa skill bằng delete SKILL.md"))
            skills.pop(skill_id, None)
            continue
        references = {key.removeprefix(prefix): text for key, text in files.items()
                      if key.startswith(prefix) and key != entry and text is not None}
        base_files = (skills.get(skill_id) or {}).get("files") or []
        skill, skill_issues = parse_skill_text(files[entry] or "", entry, {"references": references, "files": base_files})
        issues.extend(skill_issues)
        if skill is None:
            continue
        if skill.skill_id != skill_id:
            issues.append(Issue(entry, "skill_id", f"skill_id '{skill.skill_id}' phải trùng tên thư mục '{skill_id}'"))
            continue
        if skill_id not in skills:
            skill_order.append(skill_id)
        skills[skill_id] = skill.model_dump(mode="json")
    if issues:
        raise FileEditError("invalid_configuration", "\n".join(str(issue) for issue in issues))
    content["agents"] = [agents[member_id] for member_id in agent_order]
    content["skills"] = [skills[skill_id] for skill_id in skill_order if skill_id in skills]
    try:
        updated = Template.model_validate(content)
    except ValidationError as exc:
        raise FileEditError("invalid_configuration", "\n".join(str(issue) for issue in pydantic_issues("template", exc)))
    body = definition_from_probe(template_content(updated), slots)
    try:
        return template_from_content(render_content(copy.deepcopy(body), org_id, slot_values)), people
    except (ValueError, ValidationError) as exc:
        raise FileEditError("invalid_configuration", str(exc)) from exc

