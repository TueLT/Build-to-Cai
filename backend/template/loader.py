"""Đọc/ghi thư mục Template theo layout Spec 009 §1 và tính digest nội dung đã validate.

```
templates/<template_id>/
  template.yaml  roles.yaml  agents/<member_id>.yaml
  corpora.yaml  tools.yaml  rules.yaml  triggers.yaml  effects.yaml   # tuỳ chọn
  rooms.yaml                                                          # tuỳ chọn: phòng (Spec 055 §1)
  skills/<skill_id>.md                                                # tuỳ chọn: front matter YAML + thân
  AGENTS.md                                                           # tuỳ chọn: quy ước chung (Spec 048)
  fixtures/  eval/                                                    # tuỳ chọn, file text UTF-8
```

Nội dung lưu DB là `model_dump(mode="json")` của Template đã validate (kể cả file fixture/eval,
để export ghi lại đủ thư mục); digest là SHA-256 canonical JSON (`domain.canonical`). Export ghi
lại đúng layout nên load(export(x)) cho cùng digest.

Tool connector `mcp` (Spec 012 §3): load gọi discovery (`template.discovery`) để lấy manifest từ
MCP server và ghi vào `tool_manifests` của nội dung; manifest không nằm trong file nào nên export
không ghi ra, load lại sẽ discover lại (cùng server, cùng tool → cùng digest).
"""

import json
import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from domain.canonical import content_digest
from template.errors import Issue, TemplateError, field_path, pydantic_issues
from template.model import (
    FORMAT_VERSION, AgentMember, Corpus, Effect, Role, Room, Rules, Skill, Template, TemplateMeta, ToolBinding, Trigger,
)
from template.secret_scan import scan_data
from template.validate import full_context_max_tokens, validate_template

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_FILE = "template.yaml"
AGENTS_DIR = "agents"
SKILLS_DIR = "skills"
# Spec 048: quy ước chung của team (Markdown thường, không front matter) → `Template.shared_instructions`.
SHARED_INSTRUCTIONS_FILE = "AGENTS.md"
FRONT_MATTER = "---"
DATA_DIRS = ("fixtures", "eval")
# Đề xuất: file fixture/eval lưu kèm version trong DB nên giới hạn kích thước từng file.
MAX_DATA_FILE_BYTES = 1_000_000


class _File(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class _RolesFile(_File):
    roles: tuple[Role, ...] = ()


class _CorporaFile(_File):
    corpora: tuple[Corpus, ...] = ()


class _ToolsFile(_File):
    tools: tuple[ToolBinding, ...] = ()


class _TriggersFile(_File):
    triggers: tuple[Trigger, ...] = ()


class _EffectsFile(_File):
    effects: tuple[Effect, ...] = ()


class _RoomsFile(_File):
    rooms: tuple[Room, ...] = ()


# file → (model, field của Template). rules.yaml là chính model Rules.
SECTION_FILES: dict[str, tuple[type[BaseModel], str]] = {
    "roles.yaml": (_RolesFile, "roles"),
    "corpora.yaml": (_CorporaFile, "corpora"),
    "tools.yaml": (_ToolsFile, "tools"),
    "rules.yaml": (Rules, "rules"),
    "triggers.yaml": (_TriggersFile, "triggers"),
    "effects.yaml": (_EffectsFile, "effects"),
    "rooms.yaml": (_RoomsFile, "rooms"),
}
REQUIRED_FILES = (TEMPLATE_FILE, "roles.yaml")
# Spec 055 §1: file mới tùy chọn; Template không có phòng thì export không ghi file này (thư mục export như trước).
OMIT_WHEN_EMPTY = frozenset({"rooms.yaml"})


class _Loader(yaml.SafeLoader):
    """SafeLoader không tự đổi ngày giờ thành datetime và từ chối key trùng."""


_Loader.yaml_implicit_resolvers = {
    key: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def _construct_mapping(loader: _Loader, node: yaml.MappingNode) -> dict:
    loader.flatten_mapping(node)
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=True)
        if key in seen:
            raise yaml.constructor.ConstructorError(None, None, f"key trùng '{key}'", key_node.start_mark)
        seen.add(key)
    return loader.construct_mapping(node, deep=True)


_Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


class _Dumper(yaml.SafeDumper):
    """Chuỗi nhiều dòng (instructions) ghi dạng block `|` cho dễ đọc/diff."""


def _represent_str(dumper: _Dumper, value: str):
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style="|" if "\n" in value else None)


_Dumper.add_representer(str, _represent_str)


def default_models_file() -> Path:
    return Path(os.environ.get("CAI_CONFIG_DIR", REPO_ROOT / "configs")) / "models.json"


def load_model_refs(models_file: Path | None = None) -> set[str]:
    raw = json.loads((models_file or default_models_file()).read_text(encoding="utf-8"))
    return set(raw["models"])


def load_model_providers(models_file: Path | None = None) -> dict[str, str]:
    """model_ref → provider trong catalog model (Spec 024: `code_sandbox` chỉ cho provider openai)."""
    raw = json.loads((models_file or default_models_file()).read_text(encoding="utf-8"))
    return {name: str(entry.get("provider", "")) for name, entry in raw["models"].items() if isinstance(entry, dict)}


def read_yaml(path: Path, label: str) -> tuple[Any, list[Issue]]:
    try:
        return yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader), []
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        return None, [Issue(label, "", f"YAML không hợp lệ: {exc}")]


def _parse(model: type[BaseModel], data: Any, label: str) -> tuple[BaseModel | None, list[Issue]]:
    issues = [Issue(label, field_path(loc), reason) for loc, reason in scan_data(data)]
    try:
        return model.model_validate({} if data is None else data), issues
    except ValidationError as exc:
        return None, issues + pydantic_issues(label, exc)


def _read_data_files(directory: Path) -> tuple[dict[str, str], list[Issue]]:
    files, issues = {}, []
    for name in DATA_DIRS:
        base = directory / name
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            relative = path.relative_to(directory).as_posix()
            if any(part.startswith(".") for part in path.relative_to(directory).parts) or path.is_dir():
                continue
            if path.stat().st_size > MAX_DATA_FILE_BYTES:
                issues.append(Issue(relative, "", f"file vượt {MAX_DATA_FILE_BYTES} byte"))
                continue
            try:
                files[relative] = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                issues.append(Issue(relative, "", "chỉ nhận file text UTF-8"))
    return files, issues


def _split_front_matter(text: str) -> tuple[str, str] | None:
    """`---` / YAML / `---` / thân. None nếu file không mở đầu bằng front matter đóng đủ."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip() != FRONT_MATTER:
        return None
    for index in range(1, len(lines)):
        if lines[index].rstrip() == FRONT_MATTER:
            return "".join(lines[1:index]), "".join(lines[index + 1:])
    return None


def _read_skill(path: Path, label: str) -> tuple[Skill | None, list[Issue]]:
    """Skill: front matter (skill_id, name, description, required_tools) + thân Markdown = instructions.

    Secret trong skill do `validate_template` kiểm (áp cả cho Template đọc từ DB).
    """
    try:
        split = _split_front_matter(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        return None, [Issue(label, "", "chỉ nhận file text UTF-8")]
    if split is None:
        return None, [Issue(label, "", "thiếu front matter YAML (mở và đóng bằng dòng ---)")]
    header, body = split
    try:
        data = yaml.load(header, Loader=_Loader)
    except yaml.YAMLError as exc:
        return None, [Issue(label, "", f"front matter YAML không hợp lệ: {exc}")]
    if not isinstance(data, dict):
        return None, [Issue(label, "", "front matter phải là mapping YAML")]
    if "instructions" in data:
        return None, [Issue(label, "instructions", "instructions là phần thân file, không khai trong front matter")]
    try:
        return Skill.model_validate(data | {"instructions": body.strip()}), []
    except ValidationError as exc:
        return None, pydantic_issues(label, exc)


def _read_shared_instructions(directory: Path) -> tuple[str, list[Issue]]:
    """`AGENTS.md` (Spec 048): Markdown thường, bỏ khoảng trắng đầu/cuối. Không có file → chuỗi rỗng.

    Cap kích thước và secret do `validate_template` kiểm (áp cả cho Template đọc từ DB).
    """
    path = directory / SHARED_INSTRUCTIONS_FILE
    if not path.is_file():
        return "", []
    try:
        text = path.read_text(encoding="utf-8").strip()
    except UnicodeDecodeError:
        return "", [Issue(SHARED_INSTRUCTIONS_FILE, "", "chỉ nhận file text UTF-8")]
    if not text:
        return "", [Issue(SHARED_INSTRUCTIONS_FILE, "", "AGENTS.md rỗng; bỏ file nếu Template không có quy ước chung")]
    return text, []


def _check_layout(directory: Path) -> list[Issue]:
    known = {TEMPLATE_FILE, AGENTS_DIR, SKILLS_DIR, SHARED_INSTRUCTIONS_FILE, *SECTION_FILES, *DATA_DIRS}
    issues = [
        Issue(entry.name, "", "không thuộc layout Template")
        for entry in sorted(directory.iterdir())
        if entry.name not in known and not entry.name.startswith(".")
    ]
    issues += [Issue(name, "", "thiếu file bắt buộc") for name in REQUIRED_FILES if not (directory / name).is_file()]
    agents_dir = directory / AGENTS_DIR
    if not agents_dir.is_dir():
        issues.append(Issue(AGENTS_DIR, "", "thiếu thư mục agents/"))
    else:
        issues += [
            Issue(f"{AGENTS_DIR}/{entry.name}", "", "chỉ nhận file agents/<member_id>.yaml")
            for entry in sorted(agents_dir.iterdir())
            if not entry.name.startswith(".") and not (entry.is_file() and entry.suffix == ".yaml")
        ]
    shared = directory / SHARED_INSTRUCTIONS_FILE
    if shared.exists() and not shared.is_file():
        issues.append(Issue(SHARED_INSTRUCTIONS_FILE, "", "AGENTS.md phải là file"))
    skills_dir = directory / SKILLS_DIR
    if skills_dir.exists():
        if not skills_dir.is_dir():
            issues.append(Issue(SKILLS_DIR, "", "skills phải là thư mục"))
        else:
            issues += [
                Issue(f"{SKILLS_DIR}/{entry.name}", "", "chỉ nhận file skills/<skill_id>.md")
                for entry in sorted(skills_dir.iterdir())
                if not entry.name.startswith(".") and not (entry.is_file() and entry.suffix == ".md")
            ]
    return issues


def load_template_dir(
    directory: Path, *, models_file: Path | None = None, full_context_max: int | None = None,
    discover: bool = True,
) -> Template:
    """Đọc + validate một thư mục Template; lỗi → TemplateError liệt kê đủ file/trường.

    `discover`: kết nối MCP server của binding `mcp` để lấy manifest (seed/validate cần server truy
    cập được). Tắt chỉ để kiểm hình dạng file; Template có binding `mcp` khi đó không qua validate.
    """
    directory = Path(directory)
    if not directory.is_dir():
        raise TemplateError([Issue(str(directory), "", "thư mục Template không tồn tại")])
    issues = _check_layout(directory)
    if issues:
        raise TemplateError(issues)

    data, read_issues = read_yaml(directory / TEMPLATE_FILE, TEMPLATE_FILE)
    issues += read_issues
    retired = retired_format_issue(data)
    if retired is not None:
        # Không parse tiếp: file agent của format cũ sẽ chỉ sinh lỗi trùng lặp (field `delegation`).
        raise TemplateError([retired])
    meta, parse_issues = _parse(TemplateMeta, data, TEMPLATE_FILE) if not read_issues else (None, [])
    issues += parse_issues

    sections: dict[str, Any] = {}
    for name, (model, field) in SECTION_FILES.items():
        path = directory / name
        if not path.is_file():
            continue
        data, read_issues = read_yaml(path, name)
        issues += read_issues
        if read_issues:
            continue
        parsed, parse_issues = _parse(model, data, name)
        issues += parse_issues
        if parsed is not None:
            sections[field] = parsed if field == "rules" else getattr(parsed, field)

    agents = []
    for path in sorted((directory / AGENTS_DIR).glob("*.yaml")):
        label = f"{AGENTS_DIR}/{path.name}"
        data, read_issues = read_yaml(path, label)
        issues += read_issues
        if read_issues:
            continue
        retired_planning = retired_planning_issue(data, label)
        if retired_planning is not None:
            issues.append(retired_planning)
            continue
        agent, parse_issues = _parse(AgentMember, data, label)
        issues += parse_issues
        if agent is not None:
            if agent.member_id != path.stem:
                issues.append(Issue(label, "member_id", f"member_id '{agent.member_id}' phải trùng tên file '{path.stem}'"))
            agents.append(agent)

    skills = []
    for path in sorted((directory / SKILLS_DIR).glob("*.md")) if (directory / SKILLS_DIR).is_dir() else []:
        label = f"{SKILLS_DIR}/{path.name}"
        skill, skill_issues = _read_skill(path, label)
        issues += skill_issues
        if skill is not None:
            if skill.skill_id != path.stem:
                issues.append(Issue(label, "skill_id", f"skill_id '{skill.skill_id}' phải trùng tên file '{path.stem}'"))
            skills.append(skill)

    shared_instructions, shared_issues = _read_shared_instructions(directory)
    issues += shared_issues
    files, file_issues = _read_data_files(directory)
    issues += file_issues
    if issues or meta is None:
        raise TemplateError(issues)

    template = Template(**meta.model_dump(), **sections, agents=tuple(agents), skills=tuple(skills), files=files,
                        shared_instructions=shared_instructions)
    if discover and any(tool.connector == "mcp" for tool in template.tools):
        from template.discovery import discover_tool_manifests

        from template.discovery import scope_issues

        template, discovery_issues = discover_tool_manifests(template)
        discovery_issues += scope_issues(template)
        if discovery_issues:
            raise TemplateError(discovery_issues)
    return check_template(template, models_file=models_file, full_context_max=full_context_max)


def check_template(template: Template, *, models_file: Path | None = None, full_context_max: int | None = None) -> Template:
    issues = validate_template(
        template,
        model_refs=load_model_refs(models_file),
        full_context_max=full_context_max if full_context_max is not None else full_context_max_tokens(),
        model_providers=load_model_providers(models_file),
    )
    if issues:
        raise TemplateError(issues)
    return template


def template_content(template: Template) -> dict[str, Any]:
    """Nội dung JSON lưu vào `template_versions.content`.

    `tool_manifests` rỗng không ghi, để Template không có tool connector giữ nguyên digest như trước M1.
    """
    return template.model_dump(mode="json", exclude={"tool_manifests"} if not template.tool_manifests else None)


def template_digest(template: Template) -> str:
    return content_digest(template_content(template))


def retired_format_issue(data: Any) -> Issue | None:
    """Template khai `format_version` cũ (1): báo rõ cách chuyển thay vì liệt kê lỗi từng field."""
    if not isinstance(data, dict) or data.get("format_version") == FORMAT_VERSION:
        return None
    version = data.get("format_version")
    if version == 1:
        return Issue(TEMPLATE_FILE, "format_version",
                     f"format_version 1 không còn được hỗ trợ; dùng format_version {FORMAT_VERSION} (Spec 015): "
                     "trong agents/<id>.yaml thay khối `delegation: {role, delegates}` bằng `delegates: [...]`")
    return None  # giá trị khác: để Pydantic báo lỗi theo field như mọi lỗi hình dạng


def retired_planning_issue(data: Any, label: str) -> Issue | None:
    """Spec 062 (sửa đổi 10/10/2026): khối `planning` của agent đã bỏ — Template mới khai nó thì báo cách chuyển."""
    if not isinstance(data, dict) or "planning" not in data:
        return None
    return Issue(label, "planning", "khối planning đã bỏ (Spec 062): bind tool `plan` (khai trong tools.yaml, thêm vào "
                                    "tools của agent) và skill hướng dẫn lập kế hoạch có required_tools: [plan]")


def _without_legacy_planning(content: dict[str, Any]) -> dict[str, Any]:
    """Template version lưu trước sửa đổi 10/10/2026 của Spec 062 có thể còn `planning` trong agent: bỏ khi đọc (không
    sửa bản lưu, digest giữ nguyên). Agent đó không lập kế hoạch tới khi Template có version mới bind tool `plan`."""
    agents = content.get("agents") if isinstance(content, dict) else None
    if not isinstance(agents, list) or not any(isinstance(agent, dict) and "planning" in agent for agent in agents):
        return content
    return {**content, "agents": [{key: value for key, value in agent.items() if key != "planning"}
                                  if isinstance(agent, dict) else agent for agent in agents]}


def template_from_content(content: dict[str, Any]) -> Template:
    """Dựng lại Template từ DB; chỉ kiểm hình dạng (đã validate đầy đủ lúc seed).

    Version lưu bằng format cũ (trước Spec 015) không đọc được: DB local cần reset rồi seed lại. Khối `planning` cũ của
    agent (trước Spec 062 sửa đổi 10/10/2026) bị bỏ qua khi đọc; Template mới khai nó thì bị từ chối.
    """
    retired = retired_format_issue(content)
    if retired is not None:
        raise TemplateError([Issue(retired.file, retired.path,
                                   f"{retired.message}. Template version trong DB được seed trước Spec 015: "
                                   "reset DB rồi seed lại Template")])
    return Template.model_validate(_without_legacy_planning(content))


def _dump(value: Any) -> str:
    return yaml.dump(value, Dumper=_Dumper, allow_unicode=True, sort_keys=False, default_flow_style=False, width=100)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def export_template_dir(template: Template, directory: Path) -> list[Path]:
    """Ghi Template ra thư mục rỗng hoặc chưa tồn tại (không trộn với file cũ)."""
    directory = Path(directory)
    if directory.exists() and any(directory.iterdir()):
        raise FileExistsError(f"Thư mục export phải rỗng: {directory}")
    written = []

    def emit(relative: str, text: str) -> None:
        _write(directory / relative, text)
        written.append(directory / relative)

    meta = {field: getattr(template, field) for field in TemplateMeta.model_fields}
    emit(TEMPLATE_FILE, _dump(TemplateMeta(**meta).model_dump(mode="json", exclude_defaults=True)))
    for name, (model, field) in SECTION_FILES.items():
        if name in OMIT_WHEN_EMPTY and not getattr(template, field):
            continue
        value = template.rules if field == "rules" else model(**{field: getattr(template, field)})
        emit(name, _dump(value.model_dump(mode="json", exclude_defaults=True)))
    for agent in template.agents:
        emit(f"{AGENTS_DIR}/{agent.member_id}.yaml", _dump(agent.model_dump(mode="json", exclude_defaults=True)))
    for skill in template.skills:
        header = skill.model_dump(mode="json", exclude={"instructions"})
        emit(f"{SKILLS_DIR}/{skill.skill_id}.md", f"{FRONT_MATTER}\n{_dump(header)}{FRONT_MATTER}\n\n{skill.instructions}\n")
    if template.shared_instructions:
        emit(SHARED_INSTRUCTIONS_FILE, f"{template.shared_instructions}\n")
    for relative, text in sorted(template.files.items()):
        emit(relative, text)
    return written
