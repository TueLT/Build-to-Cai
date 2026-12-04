"""Danh mục Template của deployment (Spec 162): thư mục Template có `library.yaml` trong `templates/`.

- Danh mục là dữ liệu chung của deployment, đọc từ file, giống nhau cho mọi org; không có bảng DB (dữ liệu dùng chung không
  vào bảng theo org, quy tắc RLS của bước 3). `CAI_TEMPLATE_CATALOG_DIRS` (đường dẫn cách nhau theo quy ước hệ điều hành)
  thêm thư mục danh mục, chỉ khi `CAI_ENV=test` (fixture cho test và E2E).
- `library.yaml` mô tả thẻ của mục (tên, câu tóm tắt vi/en, nhóm, có dùng khi tự đăng ký không). Loader Template bỏ qua file
  này nên metadata không vào nội dung định nghĩa.
- Đọc để hiển thị không gọi mạng (`load_definition_dir(check=False)`); thêm vào org hay seed lúc đăng ký đọc lại đầy đủ
  (discover + validate) ở chỗ gọi.
- `source_digest`: digest của mọi file Template trong thư mục (trừ `library.yaml`), không cần mạng; ghi vào
  `template_defs.source` khi thêm để biết danh mục đã có bản mới hơn chưa.
- Mục lỗi (metadata sai, Template không đọc được, trái quy ước TP-4 kiểm được bằng máy) bị bỏ khỏi danh mục và ghi log; `catalog_issues()` liệt kê để test bắt
  trước khi merge.
"""

import hashlib
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError

from template.errors import Issue, TemplateError, pydantic_issues
from template.loader import CATALOG_FILE, REPO_ROOT, TemplateDefinition, load_definition_dir, read_yaml

log = logging.getLogger(__name__)

TEMPLATES_ROOT = REPO_ROOT / "templates"
CATALOG_DIRS_ENV = "CAI_TEMPLATE_CATALOG_DIRS"
CATEGORIES = ("general", "marketing", "sales", "operations", "support")
ADMIN_ROLE = "org-admin"
SOURCE_PREFIX = "catalog:"

Text = Annotated[str, StringConstraints(min_length=1, max_length=200)]


class Localized(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    vi: Text
    en: Text


class CatalogMeta(BaseModel):
    """Nội dung `library.yaml`; khóa lạ là lỗi."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    title: Localized
    summary: Localized
    category: Literal["general", "marketing", "sales", "operations", "support"]
    publisher: Text = "cAI"
    signup: bool = False
    sample: bool = False
    order: int = 100


@dataclass(frozen=True)
class CatalogEntry:
    entry_id: str
    directory: Path
    meta: CatalogMeta
    definition: TemplateDefinition  # đọc để hiển thị (`check=False`): chưa có manifest MCP, không dùng để lưu
    source_digest: str

    @property
    def template_id(self) -> str:
        return self.definition.template_id

    @property
    def source(self) -> str:
        """Giá trị `template_defs.source` khi thêm mục này vào org."""
        return f"{SOURCE_PREFIX}{self.entry_id}@{self.source_digest[:16]}"


def parse_source(source: str | None) -> tuple[str, str] | None:
    """`catalog:<mục>@<digest>` → (mục, digest rút gọn); nguồn khác → None."""
    if not source or not source.startswith(SOURCE_PREFIX):
        return None
    entry_id, _, digest = source.removeprefix(SOURCE_PREFIX).partition("@")
    return (entry_id, digest) if entry_id and digest else None


def catalog_dirs() -> list[Path]:
    """Thư mục chứa các thư mục Template của danh mục: `templates/`, và thêm từ env khi `CAI_ENV=test`."""
    roots = [TEMPLATES_ROOT]
    extra = os.environ.get(CATALOG_DIRS_ENV, "")
    if extra and os.environ.get("CAI_ENV") == "test":
        # Dùng path separator của hệ điều hành để không tách nhầm ký tự ổ đĩa `C:` trên Windows.
        roots += [Path(item) for item in extra.split(os.pathsep) if item]
    return roots


def _template_files(directory: Path) -> list[Path]:
    return sorted(path for path in directory.rglob("*")
                  if path.is_file() and path.name != CATALOG_FILE
                  and not any(part.startswith(".") for part in path.relative_to(directory).parts))


def source_digest(directory: Path) -> str:
    """sha256 trên (đường dẫn tương đối, byte) của mọi file Template trong thư mục, trừ `library.yaml`."""
    hasher = hashlib.sha256()
    for path in _template_files(directory):
        hasher.update(path.relative_to(directory).as_posix().encode("utf-8") + b"\0")
        hasher.update(hashlib.sha256(path.read_bytes()).digest())
    return hasher.hexdigest()


def _signature(directory: Path) -> tuple:
    files = [*_template_files(directory), directory / CATALOG_FILE]
    return tuple((str(path), path.stat().st_mtime_ns, path.stat().st_size) for path in files if path.exists())


def _meta_issues(meta: CatalogMeta, definition: TemplateDefinition) -> list[Issue]:
    """Template dùng khi tự đăng ký phải có role quản trị và không có slot bắt buộc (lúc đăng ký chưa có chỗ điền)."""
    if not meta.signup:
        return []
    issues = []
    roles = {role.get("role_id") for role in definition.content.get("roles", [])}
    if ADMIN_ROLE not in roles:
        issues.append(Issue(CATALOG_FILE, "signup", f"Template dùng khi đăng ký phải khai role {ADMIN_ROLE}"))
    required = sorted(name for name, slot in definition.slots.items() if slot.required)
    if required:
        issues.append(Issue(CATALOG_FILE, "signup", f"Template dùng khi đăng ký không được có slot bắt buộc: "
                                                    f"{', '.join(required)}"))
    return issues


def _convention_issues(definition: TemplateDefinition) -> list[Issue]:
    """Quy ước TP-4 kiểm được bằng máy (`docs/guides/template-guide.md`): có ít nhất một agent đang bật, và agent đang bật nào
    cũng có việc gợi ý (`starters`) hoặc skill để tự giới thiệu và gợi ý việc đầu tiên ở hội thoại trống (Spec 140 ON-3/ON-4).
    Routine của Template luôn bắt đầu tắt (Spec 165) nên không cần kiểm ở đây."""
    agents = [agent for agent in definition.content.get("agents", []) if not agent.get("disabled")]
    if not agents:
        return [Issue(CATALOG_FILE, "agents", "Template trong danh mục phải có ít nhất một agent đang bật")]
    return [Issue(f"agents/{agent.get('member_id')}.yaml", "starters",
                  "agent trong danh mục cần starters hoặc skill để gợi ý việc đầu tiên (TP-4)")
            for agent in agents if not agent.get("starters") and not agent.get("skills")]


def load_entry(directory: Path) -> CatalogEntry:
    """Một mục danh mục; lỗi → TemplateError (file + trường)."""
    data, issues = read_yaml(directory / CATALOG_FILE, CATALOG_FILE)
    if issues:
        raise TemplateError(issues)
    try:
        meta = CatalogMeta.model_validate(data)
    except ValidationError as exc:
        raise TemplateError(pydantic_issues(CATALOG_FILE, exc)) from exc
    definition = load_definition_dir(directory, check=False)
    issues = _meta_issues(meta, definition) + _convention_issues(definition)
    if issues:
        raise TemplateError(issues)
    return CatalogEntry(directory.name, directory, meta, definition, source_digest(directory))


_cache: dict[Path, tuple[tuple, CatalogEntry]] = {}


def _candidates() -> list[Path]:
    found: dict[str, Path] = {}
    for root in catalog_dirs():
        if not root.is_dir():
            continue
        for directory in sorted(root.iterdir()):
            if directory.is_dir() and (directory / CATALOG_FILE).is_file():
                found.setdefault(directory.name, directory)  # trùng tên: thư mục đầu tiên thắng
    return list(found.values())


def catalog_issues() -> dict[str, list[Issue]]:
    """Mục lỗi của danh mục (tên thư mục → lỗi); rỗng là danh mục sạch."""
    problems: dict[str, list[Issue]] = {}
    for directory in _candidates():
        try:
            load_entry(directory)
        except TemplateError as exc:
            problems[directory.name] = list(exc.issues)
    return problems


def load_catalog() -> list[CatalogEntry]:
    """Các mục hợp lệ, theo `order` rồi id; đọc lại thư mục khi file đổi (mtime/kích thước)."""
    entries = []
    for directory in _candidates():
        signature = _signature(directory)
        cached = _cache.get(directory)
        if cached is not None and cached[0] == signature:
            entries.append(cached[1])
            continue
        try:
            entry = load_entry(directory)
        except TemplateError as exc:
            log.error("Bỏ mục danh mục Template %s: %s", directory.name, exc)
            _cache.pop(directory, None)
            continue
        _cache[directory] = (signature, entry)
        entries.append(entry)
    return sorted(entries, key=lambda entry: (entry.meta.order, entry.entry_id))


def get_entry(entry_id: str) -> CatalogEntry | None:
    return next((entry for entry in load_catalog() if entry.entry_id == entry_id), None)


def load_full(entry: CatalogEntry) -> TemplateDefinition:
    """Định nghĩa đầy đủ để lưu (discover tool MCP + validate như seed); lỗi → TemplateError."""
    return load_definition_dir(entry.directory)
