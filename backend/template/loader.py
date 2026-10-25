"""Đọc/ghi thư mục Template theo layout Spec 009 §1 và tính digest nội dung đã validate.

```
templates/<template_id>/
  template.yaml  roles.yaml  agents/<member_id>.yaml
  corpora.yaml  tools.yaml  rules.yaml  triggers.yaml  effects.yaml   # tuỳ chọn
  rooms.yaml                                                          # tuỳ chọn: phòng (Spec 055 §1)
  skills/<skill_id>/SKILL.md                                          # tuỳ chọn: front matter YAML + thân (Spec 063 §3)
  skills/<skill_id>/references/…  scripts/…  assets/…                 # tuỳ chọn: file của skill
  AGENTS.md                                                           # tuỳ chọn: quy ước chung (Spec 048)
  artifacts/<artifact_key>.artifact.html                              # tuỳ chọn: artifact dùng chung (Spec 068 §2)
  fixtures/  eval/                                                    # tuỳ chọn, file text UTF-8
```

Nội dung lưu DB là `model_dump(mode="json")` của Template đã validate (kể cả file fixture/eval,
để export ghi lại đủ thư mục); digest là SHA-256 canonical JSON (`domain.canonical`). Export ghi
lại đúng layout nên load(export(x)) cho cùng digest.

Skill (Spec 063 §3, C1) là thư mục: `SKILL.md` + file text (`references/…`, `LICENSE.txt`…) vào nội dung Template;
`scripts/`/`assets/` chỉ ghi manifest `{path, sha256, size}` vào nội dung — byte giữ kèm Template (`with_skill_blobs`) để
lúc ghi version (`template.store`) đưa vào kho blob của org. Đọc vẫn nhận skill phẳng cũ `skills/<skill_id>.md` (chưa có
file kèm); export luôn ghi dạng thư mục, file text/blob ghi lại đúng byte.

Artifact (Spec 068 §2): mỗi file `artifacts/<artifact_key>.artifact.html` cùng định dạng file `artifact_render` lưu — dòng đầu
`<!--cai-artifact {"title": …, "description": …, "default_size": …, "default_in_workspace": …, "roles": […], "sources": […]}-->`
rồi đoạn HTML (`sources`, tùy chọn, Spec 068 §7.2: `[{key, agent_id, tool_id, args}]` — nguồn số liệu làm mới được). Nội dung
Template chỉ giữ manifest (field ở dòng đầu + `{path, sha256, size}`); byte vào kho blob cùng file skill.
Không có thư mục `artifacts/` thì nội dung và digest không đổi. HTML được kiểm bằng `artifact_html_problem` ở `check_template`.

Định nghĩa (Spec 087 §3): thư mục là định nghĩa định dạng 3 — `template.yaml` không có `org_id`, khai `slots`; resource
của org viết `org:self`, giá trị riêng của nơi dùng viết `slot:NAME`. `load_definition_dir` dựng thử định nghĩa (org
`PROBE_ORG`, giá trị slot giả đúng kiểu) để model và validate hiện có kiểm được, rồi trả `TemplateDefinition`;
`load_template_dir(dir, org_id=…)` dựng định nghĩa cho một org (nội dung định dạng 2, như `template_versions`). Thư mục
định dạng 2 (có `org_id`) bị từ chối kèm cách đổi. Export ghi định nghĩa.

Tool connector `mcp` (Spec 012 §3): load gọi discovery (`template.discovery`) để lấy manifest từ
MCP server và ghi vào `tool_manifests` của nội dung; manifest không nằm trong file nào nên export
không ghi ra, load lại sẽ discover lại (cùng server, cùng tool → cùng digest).
"""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from domain.canonical import content_digest
from template.errors import Issue, TemplateError, field_path, pydantic_issues
import hashlib
from collections.abc import Callable

from template.definition import (
    PROBE_ORG, definition_digest, definition_from_probe, definition_from_rendered, definition_issues, fill_probes,
    parse_slots, probe_values, render_content, unprobe,
)
from template.model import (
    DEFINITION_FORMAT_VERSION, FORMAT_VERSION, SKILL_ENTRY_FILE, ARTIFACT_FILE_SUFFIX, ARTIFACTS_DIR, AgentMember, Corpus,
    DefinitionMeta, Effect, Role, Room, Rules, Skill, Slot, Template, TemplateArtifact, ToolBinding, Trigger,
    is_skill_blob_path,
)
from template.secret_scan import scan_data, scan_text
from template.validate import fill_tiers, full_context_max_tokens, validate_template

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_FILE = "template.yaml"
AGENTS_DIR = "agents"
SKILLS_DIR = "skills"
# Spec 048: quy ước chung của team (Markdown thường, không front matter) → `Template.shared_instructions`.
SHARED_INSTRUCTIONS_FILE = "AGENTS.md"
# Spec 162: metadata của danh mục Template (thư viện) cạnh file Template; không thuộc nội dung định nghĩa, loader bỏ qua.
CATALOG_FILE = "library.yaml"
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
    """model_ref → provider trong catalog model (Spec 024: `sandbox_run` chỉ cho provider openai)."""
    raw = json.loads((models_file or default_models_file()).read_text(encoding="utf-8"))
    return {name: str(entry.get("provider", "")) for name, entry in raw["models"].items() if isinstance(entry, dict)}


def read_yaml(path: Path, label: str) -> tuple[Any, list[Issue]]:
    try:
        return parse_yaml_text(path.read_text(encoding="utf-8"), label)
    except UnicodeDecodeError as exc:
        return None, [Issue(label, "", f"YAML không hợp lệ: {exc}")]


def parse_yaml_text(text: str, label: str) -> tuple[Any, list[Issue]]:
    """YAML (không tự đổi ngày giờ, từ chối key trùng); lỗi kèm vị trí dòng/cột trong thông báo."""
    try:
        return yaml.load(text, Loader=_Loader), []
    except yaml.YAMLError as exc:
        return None, [Issue(label, "", f"YAML không hợp lệ: {exc}")]


def _parse(model: type[BaseModel], data: Any, label: str) -> tuple[BaseModel | None, list[Issue]]:
    issues = [Issue(label, field_path(loc), reason) for loc, reason in scan_data(data)]
    try:
        return model.model_validate({} if data is None else data), issues
    except ValidationError as exc:
        return None, issues + pydantic_issues(label, exc)


def parse_definition_meta(data: Any, label: str = TEMPLATE_FILE) -> tuple[DefinitionMeta | None, list[Issue]]:
    """`template.yaml` → `DefinitionMeta` của bản dựng thử: `slot:NAME` trong `default_scopes` (Spec 047) đổi sang giá
    trị giả theo `slots` của chính file, như file agent/section (chỗ dùng slot kiểm sau bằng `definition_issues`)."""
    if not isinstance(data, dict) or "default_scopes" not in data:
        return _parse(DefinitionMeta, data, label)
    head = {key: value for key, value in data.items() if key != "default_scopes"}
    meta, issues = _parse(DefinitionMeta, head, label)
    if meta is None:
        return None, issues
    filled, probe_issues = fill_probes({"default_scopes": data["default_scopes"]}, meta.slots, label)
    if probe_issues:
        return None, issues + probe_issues
    return _parse(DefinitionMeta, {**head, **filled}, label)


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


# File không đưa vào skill khi đọc thư mục (cache của Python, file ẩn).
_SKILL_SKIP_DIRS = frozenset({"__pycache__"})
_SKILL_SKIP_SUFFIXES = (".pyc", ".pyo")


def _read_skill(path: Path, label: str, extra: dict[str, Any] | None = None) -> tuple[Skill | None, list[Issue]]:
    """Skill: front matter (skill_id, name, description, required_tools) + thân Markdown = instructions.

    `extra`: `references`/`files` của thư mục skill (Spec 063 §3). Secret trong skill do `validate_template` kiểm (áp cả
    cho Template đọc từ DB).
    """
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None, [Issue(label, "", "chỉ nhận file text UTF-8")]
    return parse_skill_text(text, label, extra)


def parse_skill_text(text: str, label: str, extra: dict[str, Any] | None = None) -> tuple[Skill | None, list[Issue]]:
    """Nội dung `SKILL.md` → Skill (như `_read_skill`); dùng cho file sửa trong bộ nhớ (Spec 090)."""
    split = _split_front_matter(text)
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
    for key in ("references", "files"):
        if key in data:
            return None, [Issue(label, key, f"{key} là file trong thư mục skill, không khai trong front matter")]
    try:
        return Skill.model_validate(data | {"instructions": body.strip()} | (extra or {})), []
    except ValidationError as exc:
        return None, pydantic_issues(label, exc)


def _read_skill_dir(directory: Path, label: str) -> tuple[Skill | None, dict[str, bytes], list[Issue]]:
    """Thư mục skill (Spec 063 §3): `SKILL.md` + file kèm. File text (ngoài `scripts/`, `assets/`) đọc nguyên byte UTF-8
    (không đổi xuống dòng) vào `references`; `scripts/`/`assets/` → manifest + byte (sha256 → byte). Bỏ file/thư mục ẩn,
    `__pycache__`, `.pyc`. Trần kích thước do `validate_template` kiểm."""
    entry = directory / SKILL_ENTRY_FILE
    if not entry.is_file():
        return None, {}, [Issue(label, "", f"thiếu {SKILL_ENTRY_FILE}")]
    references: dict[str, str] = {}
    files: list[dict[str, Any]] = []
    blobs: dict[str, bytes] = {}
    issues: list[Issue] = []
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory)
        parts = relative.parts
        if any(part.startswith(".") or part in _SKILL_SKIP_DIRS for part in parts) or path.is_dir():
            continue
        name = relative.as_posix()
        if name == SKILL_ENTRY_FILE or name.endswith(_SKILL_SKIP_SUFFIXES):
            continue
        file_label = f"{label}/{name}"
        content = path.read_bytes()
        if is_skill_blob_path(name):
            digest = hashlib.sha256(content).hexdigest()
            files.append({"path": name, "sha256": digest, "size": len(content)})
            blobs[digest] = content
            try:
                reason = scan_text(content.decode("utf-8"))
            except UnicodeDecodeError:
                reason = None  # nhị phân (ảnh, mẫu docx…): không quét chuỗi
            if reason:
                issues.append(Issue(file_label, "", reason))
            continue
        try:
            references[name] = content.decode("utf-8")
        except UnicodeDecodeError:
            issues.append(Issue(file_label, "", "file ngoài scripts/, assets/ phải là text UTF-8"))
    skill, skill_issues = _read_skill(entry, f"{label}/{SKILL_ENTRY_FILE}", {"references": references, "files": files})
    return skill, blobs, issues + skill_issues


# Thư mục cũ không còn đọc: báo rõ cách đổi thay vì "không thuộc layout".
_LEGACY_ENTRIES = {"widgets": "đổi tên thành artifacts/ và đuôi file .widget.html thành .artifact.html (Spec 084)"}
# Field của thẻ khai ở dòng đầu file (`artifact_key` lấy theo tên file, `file` do loader tính).
_ARTIFACT_HEADER_FIELDS = frozenset(TemplateArtifact.model_fields) - {"artifact_key", "file"}


def _read_artifacts(directory: Path) -> tuple[list[TemplateArtifact], dict[str, bytes], list[Issue]]:
    """Thư mục `artifacts/` (Spec 068 §2): mỗi file `<artifact_key>.artifact.html`, dòng đầu JSON mang tiêu đề và cấu hình hiển
    thị. HTML do `check_template` kiểm (`artifact_html_problem`); secret quét như file skill."""
    from harness.runtime.types import parse_artifact_header

    base = directory / ARTIFACTS_DIR
    if not base.is_dir():
        return [], {}, []
    artifacts: list[TemplateArtifact] = []
    blobs: dict[str, bytes] = {}
    issues: list[Issue] = []
    for path in sorted(base.iterdir()):
        if path.name.startswith("."):
            continue
        label = f"{ARTIFACTS_DIR}/{path.name}"
        if not path.is_file() or not path.name.endswith(ARTIFACT_FILE_SUFFIX):
            issues.append(Issue(label, "", f"chỉ nhận file {ARTIFACTS_DIR}/<artifact_key>{ARTIFACT_FILE_SUFFIX}"))
            continue
        content = path.read_bytes()
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            issues.append(Issue(label, "", "chỉ nhận file text UTF-8"))
            continue
        header, _ = parse_artifact_header(text)
        if header is None:
            issues.append(Issue(label, "", 'thiếu dòng đầu <!--cai-artifact {"title": …}--> (một dòng JSON, kết thúc bằng -->)'))
            continue
        unknown = sorted(set(header) - _ARTIFACT_HEADER_FIELDS)
        if unknown:
            issues.append(Issue(label, unknown[0], "field không hỗ trợ ở dòng đầu (chỉ nhận "
                                                   f"{', '.join(sorted(_ARTIFACT_HEADER_FIELDS))})"))
            continue
        reason = scan_text(text)
        if reason:
            issues.append(Issue(label, "", reason))
        digest = hashlib.sha256(content).hexdigest()
        data = header | {"artifact_key": path.name.removesuffix(ARTIFACT_FILE_SUFFIX),
                         "file": {"path": label, "sha256": digest, "size": len(content)}}
        try:
            artifacts.append(TemplateArtifact.model_validate(data))
        except ValidationError as exc:
            issues += pydantic_issues(label, exc)
            continue
        blobs[digest] = content
    return artifacts, blobs, issues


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
    known = {TEMPLATE_FILE, AGENTS_DIR, SKILLS_DIR, ARTIFACTS_DIR, SHARED_INSTRUCTIONS_FILE, CATALOG_FILE, *SECTION_FILES,
             *DATA_DIRS}
    issues = [
        Issue(entry.name, "", _LEGACY_ENTRIES.get(entry.name, "không thuộc layout Template"))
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
    artifacts_dir = directory / ARTIFACTS_DIR
    if artifacts_dir.exists() and not artifacts_dir.is_dir():
        issues.append(Issue(ARTIFACTS_DIR, "", "artifacts phải là thư mục"))
    shared = directory / SHARED_INSTRUCTIONS_FILE
    if shared.exists() and not shared.is_file():
        issues.append(Issue(SHARED_INSTRUCTIONS_FILE, "", "AGENTS.md phải là file"))
    skills_dir = directory / SKILLS_DIR
    if skills_dir.exists():
        if not skills_dir.is_dir():
            issues.append(Issue(SKILLS_DIR, "", "skills phải là thư mục"))
        else:
            # Spec 063 §3: thư mục skills/<skill_id>/ (có SKILL.md); file phẳng skills/<skill_id>.md cũ vẫn đọc được.
            issues += [
                Issue(f"{SKILLS_DIR}/{entry.name}", "", "chỉ nhận thư mục skills/<skill_id>/ (có SKILL.md) hoặc file "
                                                        "skills/<skill_id>.md")
                for entry in sorted(skills_dir.iterdir())
                if not entry.name.startswith(".") and not (entry.is_file() and entry.suffix == ".md")
                and not entry.is_dir()
            ]
    return issues


@dataclass(frozen=True)
class TemplateDefinition:
    """Định nghĩa Template (Spec 087): nội dung định dạng 3 (`template_defs.content`) + byte file skill/artifact mà loader
    đọc từ thư mục (rỗng khi dựng từ DB: byte nằm trong kho blob của org sở hữu)."""

    content: dict[str, Any]
    blobs: dict[str, bytes] = field(default_factory=dict)

    @property
    def template_id(self) -> str:
        return self.content["template_id"]

    @property
    def slots(self) -> dict[str, Slot]:
        return parse_slots(self.content.get("slots"))

    @property
    def digest(self) -> str:
        return definition_digest(self.content)

    def render(self, org_id: str, slot_values: dict[str, str] | None = None, *, models_file: Path | None = None,
               full_context_max: int | None = None) -> Template:
        """Bản dựng cho `org_id` (Spec 087 §4). Định nghĩa đã qua validate khi dựng thử; có slot thì giá trị thật được
        validate lại (`slot_missing`/`slot_invalid` → `SlotError`)."""
        template = template_from_content(render_content(self.content, org_id, slot_values or {}))
        template = template.with_skill_blobs(dict(self.blobs))
        if self.slots:
            template = check_template(template, models_file=models_file, full_context_max=full_context_max)
        return template


def definition_of(template: Template, *, slots: dict[str, Slot] | None = None,
                  slot_values: dict[str, str] | None = None) -> TemplateDefinition:
    """Định nghĩa của một bản dựng (Spec 087 §5): đường sửa Template, export. Byte loader đã đọc đi theo."""
    content = definition_from_rendered(template_content(template), slots=slots, slot_values=slot_values)
    return TemplateDefinition(content, dict(template._skill_blobs))


def _format_2_issue(data: Any) -> Issue | None:
    if not isinstance(data, dict) or data.get("format_version") != FORMAT_VERSION:
        return None
    return Issue(TEMPLATE_FILE, "format_version",
                 f"định dạng {FORMAT_VERSION} không còn đọc được (Spec 087): đặt format_version: {DEFINITION_FORMAT_VERSION}, "
                 "bỏ org_id, đổi mọi org:<org_id> trong roles.yaml thành org:self; org nhận khi seed (--org)")


def load_template_dir(
    directory: Path, *, org_id: str, slot_values: dict[str, str] | None = None, models_file: Path | None = None,
    full_context_max: int | None = None, discover: bool = True,
) -> Template:
    """Đọc + validate thư mục định nghĩa rồi dựng cho `org_id` (Spec 087 §4); lỗi → TemplateError."""
    definition = load_definition_dir(directory, models_file=models_file, full_context_max=full_context_max,
                                     discover=discover)
    return definition.render(org_id, slot_values, models_file=models_file, full_context_max=full_context_max)


def load_definition_dir(
    directory: Path, *, models_file: Path | None = None, full_context_max: int | None = None,
    discover: bool = True, check: bool = True,
) -> TemplateDefinition:
    """Đọc + validate một thư mục định nghĩa Template; lỗi → TemplateError liệt kê đủ file/trường.

    Validate trên bản dựng thử (org `PROBE_ORG`, giá trị slot giả); chỗ dùng `slot:` kiểm trên định nghĩa
    (`definition_issues`).

    `discover`: kết nối MCP server của binding `mcp` để lấy manifest (seed/validate cần server truy
    cập được). Tắt chỉ để kiểm hình dạng file; Template có binding `mcp` khi đó không qua validate.

    `check=False` (Spec 162, trang thư viện): chỉ đọc và parse file (lỗi hình dạng vẫn là TemplateError), không discover,
    không validate; nội dung chưa có manifest và tier suy ra nên chỉ dùng để hiển thị, không để lưu.
    """
    directory = Path(directory)
    if not directory.is_dir():
        raise TemplateError([Issue(str(directory), "", "thư mục Template không tồn tại")])
    issues = _check_layout(directory)
    if issues:
        raise TemplateError(issues)

    data, read_issues = read_yaml(directory / TEMPLATE_FILE, TEMPLATE_FILE)
    issues += read_issues
    retired = retired_format_issue(data) or _format_2_issue(data)
    if retired is not None:
        # Không parse tiếp: file agent của format cũ sẽ chỉ sinh lỗi trùng lặp (field `delegation`).
        raise TemplateError([retired])
    meta, parse_issues = parse_definition_meta(data) if not read_issues else (None, [])
    issues += parse_issues
    slots = meta.slots if meta is not None else {}

    def probe(data: Any, label: str) -> Any:
        filled, probe_issues = fill_probes(data, slots, label)
        issues.extend(probe_issues)
        return filled

    sections: dict[str, Any] = {}
    for name, (model, field) in SECTION_FILES.items():
        path = directory / name
        if not path.is_file():
            continue
        data, read_issues = read_yaml(path, name)
        issues += read_issues
        if read_issues:
            continue
        parsed, parse_issues = _parse(model, probe(data, name), name)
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
        agent, parse_issues = _parse(AgentMember, probe(data, label), label)
        issues += parse_issues
        if agent is not None:
            if agent.member_id != path.stem:
                issues.append(Issue(label, "member_id", f"member_id '{agent.member_id}' phải trùng tên file '{path.stem}'"))
            agents.append(agent)

    skills, skill_blobs = [], {}
    skills_root = directory / SKILLS_DIR
    entries = sorted(entry for entry in skills_root.iterdir() if not entry.name.startswith(".")) \
        if skills_root.is_dir() else []
    for path in entries:
        label = f"{SKILLS_DIR}/{path.name}"
        if path.is_dir():
            skill, blobs, skill_issues = _read_skill_dir(path, label)
            skill_blobs.update(blobs)
            stem, label = path.name, f"{label}/{SKILL_ENTRY_FILE}"
        else:
            skill, skill_issues = _read_skill(path, label)
            stem = path.stem
        issues += skill_issues
        if skill is not None:
            if skill.skill_id != stem:
                issues.append(Issue(label, "skill_id", f"skill_id '{skill.skill_id}' phải trùng tên thư mục/file '{stem}'"))
            skills.append(skill)

    shared_instructions, shared_issues = _read_shared_instructions(directory)
    issues += shared_issues
    artifacts, artifact_blobs, artifact_issues = _read_artifacts(directory)
    issues += artifact_issues
    files, file_issues = _read_data_files(directory)
    issues += file_issues
    if issues or meta is None:
        raise TemplateError(issues)

    template = Template(format_version=FORMAT_VERSION, org_id=PROBE_ORG, template_id=meta.template_id, name=meta.name,
                        description=meta.description, **sections, agents=tuple(agents), skills=tuple(skills),
                        files=files, shared_instructions=shared_instructions, artifacts=tuple(artifacts),
                        default_scopes=meta.default_scopes)
    if not check:
        template = template.with_skill_blobs(skill_blobs | artifact_blobs)
        return TemplateDefinition(definition_from_probe(template_content(template), slots), skill_blobs | artifact_blobs)
    if discover and any(tool.connector == "mcp" for tool in template.tools):
        from template.discovery import discover_tool_manifests

        from template.discovery import scope_issues

        template, discovery_issues = discover_tool_manifests(template)
        discovery_issues += scope_issues(template)
        if discovery_issues:
            raise TemplateError(discovery_issues)
    # Byte gắn trước khi kiểm: `check_template` kiểm HTML của `artifacts/` (Spec 068 §2).
    template = template.with_skill_blobs(skill_blobs | artifact_blobs)
    template = check_template(template, models_file=models_file, full_context_max=full_context_max)
    content = definition_from_probe(template_content(template), slots)
    slot_issues = definition_issues(content)
    if slot_issues:
        raise TemplateError(slot_issues)
    return TemplateDefinition(content, skill_blobs | artifact_blobs)


def check_template(template: Template, *, models_file: Path | None = None, full_context_max: int | None = None) -> Template:
    """Template đã kiểm, sau khi điền `risk_tier` suy ra cho binding `mcp` không khai (Spec 091 §1); caller lưu bản trả về."""
    template = fill_tiers(template)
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
    return Issue(label, "planning", "khối planning đã bỏ (Spec 062): bind tool `plan_update` (khai trong tools.yaml, thêm vào "
                                    "tools của agent) và skill hướng dẫn lập kế hoạch có required_tools: [plan]")


def _without_legacy_planning(content: dict[str, Any]) -> dict[str, Any]:
    """Template version lưu trước sửa đổi 10/10/2026 của Spec 062 có thể còn `planning` trong agent: bỏ khi đọc (không
    sửa bản lưu, digest giữ nguyên). Agent đó không lập kế hoạch tới khi Template có version mới bind tool `plan_update`."""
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


def dump_yaml(value: Any) -> str:
    """YAML như file export ghi (chuỗi nhiều dòng dạng block, giữ thứ tự khóa)."""
    return _dump(value)


def export_template_dir(template: Template, directory: Path,
                        blob: Callable[[str], bytes] | None = None) -> list[Path]:
    """Ghi định nghĩa của một bản dựng (không slot) ra thư mục; xem `export_definition_dir`."""
    return export_definition_dir(definition_of(template), directory, blob)


@dataclass(frozen=True)
class DefinitionFile:
    """Một file của thư mục định nghĩa: text (`text`), hoặc byte nằm trong kho blob (`sha256`; `scripts/`/`assets/` của
    skill, file `artifacts/`). Dùng chung cho export và cây file của trợ lý quản trị (Spec 090 §1)."""

    path: str
    text: str | None = None
    sha256: str | None = None
    size: int = 0


def definition_files(definition: TemplateDefinition) -> list[DefinitionFile]:
    """Các file export ghi cho định nghĩa, theo thứ tự ghi (định dạng 3, Spec 087).

    Dựng qua bản dựng thử (giá trị slot giả) để dùng lại model của từng file, rồi đổi giá trị giả về `slot:NAME` và
    `org:self`. File text của skill ghi đúng chuỗi; file blob chỉ có manifest (byte do caller lấy).
    """
    slots = definition.slots
    template = template_from_content(render_content(definition.content, PROBE_ORG, probe_values(slots)))
    files: list[DefinitionFile] = []

    def text(relative: str, value: str) -> None:
        files.append(DefinitionFile(relative, text=value, size=len(value.encode("utf-8"))))

    def data(relative: str, value: Any) -> None:
        text(relative, _dump(unprobe(value, slots)))

    # Slot ghi theo tên: định nghĩa đọc từ DB giữ thứ tự key của jsonb, bản dựng lại xếp theo tên; cùng định nghĩa thì
    # cùng template.yaml (thẻ template_update không có diff giả, export tất định).
    meta = DefinitionMeta(format_version=DEFINITION_FORMAT_VERSION, template_id=template.template_id, name=template.name,
                          description=template.description, slots=dict(sorted(slots.items())),
                          default_scopes=template.default_scopes)
    data(TEMPLATE_FILE, meta.model_dump(mode="json", exclude_defaults=True))
    for name, (model, field_name) in SECTION_FILES.items():
        if name in OMIT_WHEN_EMPTY and not getattr(template, field_name):
            continue
        value = template.rules if field_name == "rules" else model(**{field_name: getattr(template, field_name)})
        data(name, value.model_dump(mode="json", exclude_defaults=True))
    for agent in template.agents:
        data(f"{AGENTS_DIR}/{agent.member_id}.yaml", agent.model_dump(mode="json", exclude_defaults=True))
    for skill in template.skills:
        folder = f"{SKILLS_DIR}/{skill.skill_id}"
        text(f"{folder}/{SKILL_ENTRY_FILE}", skill_entry_text(skill))
        for relative, value in sorted(skill.references.items()):
            text(f"{folder}/{relative}", value)
        for item in skill.files:
            files.append(DefinitionFile(f"{folder}/{item.path}", sha256=item.sha256, size=item.size))
    for artifact in template.artifacts:
        files.append(DefinitionFile(artifact.file.path, sha256=artifact.file.sha256, size=artifact.file.size))
    if template.shared_instructions:
        text(SHARED_INSTRUCTIONS_FILE, f"{template.shared_instructions}\n")
    for relative, value in sorted(template.files.items()):
        text(relative, value)
    return files


def skill_entry_text(skill: Skill) -> str:
    """`SKILL.md` của skill: front matter (mọi field trừ thân và file kèm) + thân."""
    header = skill.model_dump(mode="json", exclude={"instructions", "references", "files"})
    return f"{FRONT_MATTER}\n{_dump(header)}{FRONT_MATTER}\n\n{skill.instructions}\n"


def export_definition_dir(definition: TemplateDefinition, directory: Path,
                          blob: Callable[[str], bytes] | None = None) -> list[Path]:
    """Ghi định nghĩa Template (định dạng 3, Spec 087) ra thư mục rỗng hoặc chưa tồn tại (không trộn với file cũ); file
    là `definition_files`, load lại thư mục cho cùng định nghĩa (cùng digest).

    Spec 063 §3: skill ghi dạng thư mục; file text của skill, byte `scripts/`/`assets/` và file `artifacts/` (Spec 068)
    ghi lại đúng byte. Byte lấy từ định nghĩa (loader đã đọc) hoặc `blob(sha256)` (kho blob của org sở hữu, định nghĩa
    đọc từ DB); thiếu → `LookupError`.
    """
    directory = Path(directory)
    if directory.exists() and any(directory.iterdir()):
        raise FileExistsError(f"Thư mục export phải rỗng: {directory}")
    written = []
    for item in definition_files(definition):
        target = directory / item.path
        target.parent.mkdir(parents=True, exist_ok=True)
        if item.text is not None:
            target.write_bytes(item.text.encode("utf-8"))
        else:
            content = definition.blobs.get(item.sha256)
            if content is None:
                if blob is None:
                    raise LookupError(f"thiếu byte của {item.path} (cần kho blob của org)")
                content = blob(item.sha256)
            target.write_bytes(content)
        written.append(target)
    return written
