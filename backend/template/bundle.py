"""Gói mang đi được `cai-bundle` (ADR 030): đọc/ghi zip an toàn, manifest, skill theo chuẩn Agent Skills (Spec 160) và
định nghĩa Template / space (Spec 161).

- **Ghi:** `write_bundle` dựng zip có `cai-bundle.yaml` ở gốc (loại gói, version định dạng, nguồn, `files` kèm sha256 để
  kiểm toàn vẹn). Gói `template`/`space` có thư mục `template/` = đúng file `template:export` ghi (định dạng 3); gói
  `skills` có mỗi skill một thư mục `<skill_id>/` ở gốc, front matter theo chuẩn Agent Skills (`name`, `description`,
  `metadata.cai-*`).
- **Đọc:** file tải lên là dữ liệu không tin cậy. `read_zip` giải nén trong bộ nhớ và từ chối đường dẫn tuyệt đối, `..`,
  `\\`, ký tự điều khiển, symlink, file mã hóa, tên trùng; áp trần số file, byte nén, byte giải nén và tỉ lệ nén (đọc thật,
  không tin kích thước khai trong zip). `read_bundle` kiểm manifest (`format_version` lạ → `bundle_version_unsupported`,
  sha256 lệch → `bundle_corrupt`). Nội dung sau đó đi qua validate đầy đủ của loader như seed.
- **Skill nhập vào** nhận front matter của cAI (`skill_id`, `name`, `description`, `required_tools`) hoặc chuẩn Agent Skills;
  `allowed-tools` không bao giờ thành quyền hay binding, chỉ thành ghi chú.

Module không đọc DB; service ở `task_services/bundles.py`.
"""

import hashlib
import io
import os
import re
import stat
import tempfile
import unicodedata
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from template.errors import Issue
from template.loader import (
    FRONT_MATTER, SKILLS_DIR, TemplateDefinition, _Loader, _split_front_matter, definition_files, dump_yaml,
    load_definition_dir, parse_skill_text,
)
from template.model import SKILL_ENTRY_FILE, Skill, is_skill_blob_path

BUNDLE_MANIFEST = "cai-bundle.yaml"
BUNDLE_FORMAT = "cai-bundle"
BUNDLE_FORMAT_VERSION = 1
KIND_TEMPLATE, KIND_SKILLS, KIND_SPACE = "template", "skills", "space"
KINDS = (KIND_TEMPLATE, KIND_SKILLS, KIND_SPACE)
TEMPLATE_DIR = "template"
SPACE_FILE = "space.yaml"

MAX_BYTES_ENV = "CAI_BUNDLE_MAX_BYTES"
DEFAULT_MAX_BYTES = 25_000_000
MAX_UNCOMPRESSED_BYTES = 100_000_000
MAX_ENTRIES = 2_000
# Tỉ lệ nén tối đa của một file lớn (> 1 MB giải nén); file text thường nén 3–10 lần.
MAX_RATIO = 100
RATIO_MIN_BYTES = 1_000_000

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# Rác do hệ điều hành thêm khi nén (macOS, Windows): bỏ qua, không báo lỗi.
_JUNK_PREFIXES = ("__MACOSX/",)
_JUNK_NAMES = frozenset({".DS_Store", "Thumbs.db", "desktop.ini"})
_SKILL_SKIP_DIRS = frozenset({"__pycache__"})
_SKILL_SKIP_SUFFIXES = (".pyc", ".pyo")
_LICENSE_FILE = re.compile(r"^(?:LICEN[CS]E|COPYING)(?:\.[A-Za-z0-9]+)?$", re.IGNORECASE)
_STANDARD_KEYS = frozenset({"name", "description", "license", "compatibility", "metadata", "allowed-tools"})


class BundleError(ValueError):
    """Gói không đọc được (mã lỗi API + câu cho người dùng); `status` là HTTP status của route."""

    def __init__(self, code: str, message: str, status: int = 422) -> None:
        self.code = code
        self.status = status
        super().__init__(message)


def max_bundle_bytes() -> int:
    raw = os.environ.get(MAX_BYTES_ENV, "").strip()
    try:
        value = int(raw) if raw else DEFAULT_MAX_BYTES
    except ValueError:
        value = DEFAULT_MAX_BYTES
    return value if value > 0 else DEFAULT_MAX_BYTES


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


@dataclass(frozen=True)
class Bundle:
    """Gói đã đọc an toàn. `kind` None = zip không có `cai-bundle.yaml` (zip skill theo chuẩn Agent Skills)."""

    kind: str | None
    manifest: dict[str, Any]
    files: dict[str, bytes]
    digest: str


# --- Đọc ---


def _clean_name(raw: str) -> str:
    """Tên file trong zip → đường dẫn tương đối POSIX, hoặc `BundleError` nếu không an toàn."""
    name = raw
    if not name or "\\" in name or _CONTROL.search(name) or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise BundleError("bundle_invalid", f"Đường dẫn không hợp lệ trong gói: {raw!r}")
    parts = name.rstrip("/").split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise BundleError("bundle_invalid", f"Đường dẫn không hợp lệ trong gói: {raw!r}")
    return "/".join(parts)


def _is_junk(name: str) -> bool:
    return name.startswith(_JUNK_PREFIXES) or PurePosixPath(name).name in _JUNK_NAMES


def _raw_zip_has_backslash(data: bytes) -> bool:
    """Kiểm tên gốc trong central directory trước khi `zipfile` chuẩn hoá `\\` trên Windows."""
    eocd = data.rfind(b"PK\x05\x06")
    if eocd < 0 or eocd + 22 > len(data):
        return False
    size = int.from_bytes(data[eocd + 12:eocd + 16], "little")
    offset = int.from_bytes(data[eocd + 16:eocd + 20], "little")
    end, cursor = offset + size, offset
    if end > len(data):
        return False
    while cursor < end:
        if data[cursor:cursor + 4] != b"PK\x01\x02" or cursor + 46 > end:
            return False
        name_size = int.from_bytes(data[cursor + 28:cursor + 30], "little")
        extra_size = int.from_bytes(data[cursor + 30:cursor + 32], "little")
        comment_size = int.from_bytes(data[cursor + 32:cursor + 34], "little")
        name = data[cursor + 46:cursor + 46 + name_size]
        if b"\\" in name:
            return True
        cursor += 46 + name_size + extra_size + comment_size
    return False


def read_zip(data: bytes, *, max_bytes: int | None = None) -> dict[str, bytes]:
    """Giải nén an toàn trong bộ nhớ (ADR 030 §4): path → byte (bỏ thư mục và file rác của hệ điều hành)."""
    limit = max_bytes or max_bundle_bytes()
    if len(data) > limit:
        raise BundleError("bundle_too_large", f"Gói vượt {limit // 1_000_000} MB.", 413)
    if _raw_zip_has_backslash(data):
        raise BundleError("bundle_invalid", "Đường dẫn trong gói không được chứa dấu \\.")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError) as exc:
        raise BundleError("bundle_invalid", "File không phải zip hợp lệ.") from exc
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ENTRIES:
            raise BundleError("bundle_too_large", f"Gói có quá {MAX_ENTRIES} file.", 413)
        files: dict[str, bytes] = {}
        total = 0
        for info in infos:
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise BundleError("bundle_invalid", f"Gói có symlink: {info.filename!r}")
            if info.flag_bits & 0x1:
                raise BundleError("bundle_invalid", f"Gói có file mã hóa: {info.filename!r}")
            name = _clean_name(info.filename)
            if info.is_dir() or _is_junk(name):
                continue
            if name in files:
                raise BundleError("bundle_invalid", f"Gói có hai file cùng tên: {name}")
            if info.file_size > RATIO_MIN_BYTES and info.file_size > MAX_RATIO * max(info.compress_size, 1):
                raise BundleError("bundle_invalid", f"Tỉ lệ nén của {name} bất thường; gói bị từ chối.")
            remaining = MAX_UNCOMPRESSED_BYTES - total
            try:
                with archive.open(info) as stream:
                    content = stream.read(remaining + 1)
            except (zipfile.BadZipFile, RuntimeError, OSError, EOFError, NotImplementedError) as exc:
                raise BundleError("bundle_invalid", f"Không đọc được {name} trong gói.") from exc
            if len(content) > remaining:
                raise BundleError("bundle_too_large", f"Gói giải nén vượt {MAX_UNCOMPRESSED_BYTES // 1_000_000} MB.", 413)
            total += len(content)
            files[name] = content
    return files


def _strip_wrapper(files: dict[str, bytes]) -> dict[str, bytes]:
    """Zip tạo bằng "nén thư mục" có một thư mục bọc ngoài: gỡ nó khi manifest nằm ngay bên trong."""
    if BUNDLE_MANIFEST in files:
        return files
    tops = {name.split("/", 1)[0] for name in files}
    if len(tops) == 1:
        top = next(iter(tops))
        if f"{top}/{BUNDLE_MANIFEST}" in files:
            return {name.removeprefix(f"{top}/"): content for name, content in files.items()}
    return files


def _parse_manifest(content: bytes) -> dict[str, Any]:
    try:
        data = yaml.load(content.decode("utf-8"), Loader=_Loader)
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise BundleError("bundle_invalid", f"{BUNDLE_MANIFEST} không đọc được: {exc}") from exc
    if not isinstance(data, dict) or data.get("format") != BUNDLE_FORMAT:
        raise BundleError("bundle_invalid", f"{BUNDLE_MANIFEST} không phải manifest cai-bundle.")
    version = data.get("format_version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise BundleError("bundle_invalid", f"{BUNDLE_MANIFEST}: format_version phải là số nguyên ≥ 1.")
    if version > BUNDLE_FORMAT_VERSION:
        raise BundleError("bundle_version_unsupported",
                          f"Gói định dạng {version} mới hơn bản cAI này hiểu ({BUNDLE_FORMAT_VERSION}); cập nhật cAI rồi nhập lại.")
    if data.get("kind") not in KINDS:
        raise BundleError("bundle_invalid", f"{BUNDLE_MANIFEST}: kind phải là một trong {', '.join(KINDS)}.")
    return data


def _check_integrity(manifest: dict[str, Any], files: dict[str, bytes]) -> None:
    listed = manifest.get("files")
    if not isinstance(listed, list):
        raise BundleError("bundle_corrupt", f"{BUNDLE_MANIFEST} thiếu danh sách files.")
    seen: set[str] = set()
    for item in listed:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise BundleError("bundle_corrupt", f"{BUNDLE_MANIFEST}: mục files không hợp lệ.")
        path = item["path"]
        content = files.get(path)
        if content is None:
            raise BundleError("bundle_corrupt", f"Gói thiếu file {path} (có trong manifest).")
        if item.get("sha256") != sha256(content) or item.get("size") != len(content):
            raise BundleError("bundle_corrupt", f"File {path} không khớp manifest (gói bị sửa hoặc hỏng).")
        seen.add(path)
    extra = sorted(set(files) - seen)
    if extra:
        raise BundleError("bundle_corrupt", f"File không có trong manifest: {', '.join(extra[:5])}")


def read_bundle(data: bytes, *, max_bytes: int | None = None) -> Bundle:
    files = _strip_wrapper(read_zip(data, max_bytes=max_bytes))
    digest = sha256(data)
    manifest_bytes = files.pop(BUNDLE_MANIFEST, None)
    if manifest_bytes is None:
        return Bundle(None, {}, files, digest)
    manifest = _parse_manifest(manifest_bytes)
    _check_integrity(manifest, files)
    return Bundle(manifest["kind"], manifest, files, digest)


def read_upload(data: bytes, filename: str | None) -> Bundle:
    """File tải lên ở màn nhập skill: zip, hoặc một file `SKILL.md` (Markdown) = gói một skill không manifest."""
    if not data.startswith(b"PK") and (filename or "").lower().endswith(".md"):
        if len(data) > max_bundle_bytes():
            raise BundleError("bundle_too_large", "File vượt trần.", 413)
        return Bundle(None, {}, {SKILL_ENTRY_FILE: data}, sha256(data))
    return read_bundle(data)


# --- Ghi ---


def write_bundle(kind: str, files: dict[str, bytes], meta: dict[str, Any], *, now: datetime | None = None) -> bytes:
    """Zip `kind` với manifest ở gốc; `files` theo đường dẫn trong gói (thứ tự ghi = thứ tự sắp xếp, tất định)."""
    if kind not in KINDS:
        raise ValueError(kind)
    stamp = (now or datetime.now(UTC)).replace(microsecond=0)
    manifest = {"format": BUNDLE_FORMAT, "format_version": BUNDLE_FORMAT_VERSION, "kind": kind,
                "created_at": stamp.isoformat().replace("+00:00", "Z"), **meta,
                "files": [{"path": path, "sha256": sha256(content), "size": len(content)}
                          for path, content in sorted(files.items())]}
    buffer = io.BytesIO()
    date_time = stamp.timetuple()[:6]
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, content in [(BUNDLE_MANIFEST, dump_yaml(manifest).encode("utf-8")), *sorted(files.items())]:
            info = zipfile.ZipInfo(path, date_time=date_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, content)
    return buffer.getvalue()


def definition_bundle_files(definition: TemplateDefinition, blob: Callable[[str], bytes]) -> dict[str, bytes]:
    """File của định nghĩa dưới `template/` (như `template:export`); byte skill/artifact lấy từ định nghĩa hoặc `blob`."""
    files: dict[str, bytes] = {}
    for item in definition_files(definition):
        if item.text is not None:
            content = item.text.encode("utf-8")
        else:
            content = definition.blobs.get(item.sha256) or blob(item.sha256)
        files[f"{TEMPLATE_DIR}/{item.path}"] = content
    return files


def definition_meta(definition: TemplateDefinition, version: int | None) -> dict[str, Any]:
    content = definition.content
    return {"template": {"template_id": content["template_id"], "name": content.get("name", ""),
                         **({"version": version} if version is not None else {}), "digest": definition.digest}}


def load_bundle_definition(bundle: Bundle, *, template_id: str | None = None, discover: bool = True,
                           models_file: Path | None = None) -> TemplateDefinition:
    """Định nghĩa trong gói `template`/`space`: ghi `template/` ra thư mục tạm rồi đọc + validate bằng loader như seed
    (lỗi → `TemplateError` có file + trường). `template_id`: nhập thành bản sao với id khác."""
    if bundle.kind not in (KIND_TEMPLATE, KIND_SPACE):
        raise BundleError("bundle_kind_mismatch", "Đây không phải gói Template hay space.")
    prefix = f"{TEMPLATE_DIR}/"
    stray = sorted(name for name in bundle.files if not name.startswith(prefix) and name != SPACE_FILE)
    if stray:
        raise BundleError("bundle_invalid", f"File không thuộc Template trong gói: {', '.join(stray[:5])}")
    with tempfile.TemporaryDirectory(prefix="cai-bundle-") as tmp:
        root = Path(tmp)
        for name, content in bundle.files.items():
            if not name.startswith(prefix):
                continue
            target = root / name.removeprefix(prefix)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        if template_id is not None:
            _rewrite_template_id(root, template_id)
        return load_definition_dir(root, discover=discover, models_file=models_file)


def _rewrite_template_id(root: Path, template_id: str) -> None:
    path = root / "template.yaml"
    if not path.is_file():
        return  # loader báo thiếu file bắt buộc
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)
    except (UnicodeDecodeError, yaml.YAMLError):
        return  # loader báo lỗi YAML có dòng
    if isinstance(data, dict):
        data["template_id"] = template_id
        path.write_text(dump_yaml(data), encoding="utf-8")


def space_manifest(bundle: Bundle) -> dict[str, Any]:
    """`space.yaml` của gói space (đã kiểm hình dạng): `name`, tùy chọn `slot_values`, `members`."""
    content = bundle.files.get(SPACE_FILE)
    if content is None:
        raise BundleError("bundle_invalid", f"Gói space thiếu {SPACE_FILE}.")
    try:
        data = yaml.load(content.decode("utf-8"), Loader=_Loader)
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise BundleError("bundle_invalid", f"{SPACE_FILE} không đọc được: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not data["name"].strip():
        raise BundleError("bundle_invalid", f"{SPACE_FILE} cần name.")
    slots = data.get("slot_values") or {}
    if not isinstance(slots, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in slots.items()):
        raise BundleError("bundle_invalid", f"{SPACE_FILE}: slot_values phải là mapping tên → chuỗi.")
    members = data.get("members") or []
    if not isinstance(members, list):
        raise BundleError("bundle_invalid", f"{SPACE_FILE}: members phải là danh sách.")
    clean = []
    for member in members:
        if not isinstance(member, dict) or not isinstance(member.get("principal_id"), str):
            raise BundleError("bundle_invalid", f"{SPACE_FILE}: mỗi member cần principal_id.")
        roles = member.get("role_ids") or []
        if not isinstance(roles, list) or not all(isinstance(role, str) for role in roles):
            raise BundleError("bundle_invalid", f"{SPACE_FILE}: role_ids phải là danh sách chuỗi.")
        clean.append({"principal_id": member["principal_id"], "display_name": str(member.get("display_name") or ""),
                      "role_ids": list(roles)})
    return {"name": data["name"].strip()[:200], "slot_values": dict(slots), "members": clean}


# --- Skill theo chuẩn Agent Skills (Spec 160) ---


def slugify(value: str) -> str:
    """Id skill hợp lệ gần nhất (chữ thường, số, gạch nối; ≤ 63 ký tự)."""
    text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    text = re.sub(r"-{2,}", "-", text)[:63].strip("-")
    return text or "skill"


def is_slug(value: str) -> bool:
    return bool(_SLUG.match(value))


def standard_skill_text(skill: Skill) -> str:
    """`SKILL.md` theo chuẩn Agent Skills: `name` = skill_id, `metadata.cai-*` giữ tên hiển thị và tool cần."""
    metadata = {"cai-name": skill.name}
    if skill.required_tools:
        metadata["cai-required-tools"] = " ".join(skill.required_tools)
    header = {"name": skill.skill_id, "description": skill.description, "metadata": metadata}
    return f"{FRONT_MATTER}\n{dump_yaml(header)}{FRONT_MATTER}\n\n{skill.instructions}\n"


def skill_bundle_files(skills: Iterable[Skill], blob: Callable[[str], bytes]) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for skill in skills:
        folder = skill.skill_id
        files[f"{folder}/{SKILL_ENTRY_FILE}"] = standard_skill_text(skill).encode("utf-8")
        for path, text in skill.references.items():
            files[f"{folder}/{path}"] = text.encode("utf-8")
        for item in skill.files:
            files[f"{folder}/{item.path}"] = blob(item.sha256)
    return files


@dataclass
class ImportedSkill:
    """Một skill đọc từ gói. `skill` None khi không đọc được (`issues`). `blobs`: sha256 → byte của `scripts/`/`assets/`."""

    source_id: str
    skill: Skill | None
    blobs: dict[str, bytes] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def skill_id(self) -> str:
        return self.skill.skill_id if self.skill is not None else self.source_id


def _skill_groups(files: dict[str, bytes]) -> tuple[dict[str, dict[str, bytes]], list[str]]:
    """Nhóm file theo thư mục skill: `SKILL.md` ở gốc (một skill), `<dir>/SKILL.md`, hoặc `skills/<dir>/SKILL.md`.
    Trả (nhóm theo id nguồn, file không thuộc skill nào)."""
    if SKILL_ENTRY_FILE in files:
        return {"": dict(files)}, []
    roots: list[str] = []
    for name in files:
        parts = name.split("/")
        if parts[-1] != SKILL_ENTRY_FILE:
            continue
        if len(parts) == 2 or (len(parts) == 3 and parts[0] == SKILLS_DIR):
            roots.append("/".join(parts[:-1]))
    groups: dict[str, dict[str, bytes]] = {}
    leftover: list[str] = []
    for name, content in files.items():
        root = next((item for item in roots if name.startswith(f"{item}/")), None)
        if root is None:
            leftover.append(name)
            continue
        groups.setdefault(root, {})[name.removeprefix(f"{root}/")] = content
    return dict(sorted(groups.items())), sorted(leftover)


def _metadata_value(metadata: Any, key: str) -> str | None:
    if isinstance(metadata, dict) and isinstance(metadata.get(key), str) and metadata[key].strip():
        return metadata[key].strip()
    return None


def _cai_header(data: dict[str, Any], source_id: str, notes: list[str]) -> dict[str, Any]:
    """Front matter chuẩn Agent Skills → front matter của cAI (Spec 160 Quyết định 3)."""
    raw_name = data.get("name") if isinstance(data.get("name"), str) else source_id.rsplit("/", 1)[-1]
    skill_id = raw_name.strip()
    if not is_slug(skill_id):
        fixed = slugify(skill_id)
        notes.append(f"id '{skill_id}' không hợp lệ ở cAI, đổi thành '{fixed}'")
        skill_id = fixed
    metadata = data.get("metadata")
    display = _metadata_value(metadata, "cai-name") or skill_id.replace("-", " ").capitalize()
    tools = (_metadata_value(metadata, "cai-required-tools") or "").split()
    if data.get("allowed-tools"):
        notes.append(f"allowed-tools ({data['allowed-tools']}) bị bỏ qua: tool của agent do Template cấp, không do skill")
    if data.get("compatibility"):
        notes.append(f"compatibility: {data['compatibility']}")
    unknown = sorted(key for key in data if key not in _STANDARD_KEYS)
    if unknown:
        notes.append(f"khóa front matter bị bỏ qua: {', '.join(unknown)}")
    header: dict[str, Any] = {"skill_id": skill_id, "name": display, "description": data.get("description")}
    if tools:
        header["required_tools"] = tools
    return header


def parse_imported_skill(source_id: str, files: dict[str, bytes]) -> ImportedSkill:
    """Một thư mục skill trong gói → Skill (validate hình dạng như loader). Trần kích thước, token, secret và tool kiểm
    sau bằng `check_template` trên Template đích."""
    label = f"{source_id}/{SKILL_ENTRY_FILE}" if source_id else SKILL_ENTRY_FILE
    result = ImportedSkill(source_id or "skill", None)
    try:
        text = files[SKILL_ENTRY_FILE].decode("utf-8")
    except UnicodeDecodeError:
        result.issues.append(Issue(label, "", "SKILL.md phải là text UTF-8"))
        return result
    split = _split_front_matter(text)
    if split is None:
        result.issues.append(Issue(label, "", "thiếu front matter YAML (mở và đóng bằng dòng ---)"))
        return result
    header_text, body = split
    try:
        data = yaml.load(header_text, Loader=_Loader)
    except yaml.YAMLError as exc:
        result.issues.append(Issue(label, "", f"front matter YAML không hợp lệ: {exc}"))
        return result
    if not isinstance(data, dict):
        result.issues.append(Issue(label, "", "front matter phải là mapping YAML"))
        return result
    license_text = data.get("license") if isinstance(data.get("license"), str) else None
    if "skill_id" not in data:
        data = _cai_header(data, source_id, result.notes)
    if not source_id:
        result.source_id = str(data.get("skill_id") or "skill")
    references: dict[str, str] = {}
    manifest: list[dict[str, Any]] = []
    for name, content in sorted(files.items()):
        parts = name.split("/")
        if name == SKILL_ENTRY_FILE or name.endswith(_SKILL_SKIP_SUFFIXES) \
                or any(part.startswith(".") or part in _SKILL_SKIP_DIRS for part in parts):
            continue
        if is_skill_blob_path(name):
            digest = sha256(content)
            manifest.append({"path": name, "sha256": digest, "size": len(content)})
            result.blobs[digest] = content
            continue
        try:
            references[name] = content.decode("utf-8")
        except UnicodeDecodeError:
            result.issues.append(Issue(f"{result.source_id}/{name}", "",
                                       "file ngoài scripts/, assets/ phải là text UTF-8"))
    if license_text and not any(_LICENSE_FILE.match(name) for name in references):
        references["LICENSE.txt"] = f"{license_text}\n"
        result.notes.append("license ghi vào LICENSE.txt")
    cai_text = f"{FRONT_MATTER}\n{dump_yaml(data)}{FRONT_MATTER}\n\n{body.strip()}\n"
    skill, issues = parse_skill_text(cai_text, label, {"references": references, "files": manifest})
    result.skill = skill
    result.issues.extend(issues)
    if any(item.startswith("scripts/") for item in (entry["path"] for entry in manifest)):
        result.notes.append("có scripts/: mã chạy trong sandbox khi agent có tool chạy code")
    return result


def read_skills(bundle: Bundle) -> tuple[list[ImportedSkill], list[str]]:
    """Skill trong gói `skills` (hoặc zip/SKILL.md không manifest). Trả (skill, file bị bỏ qua vì không thuộc skill nào)."""
    if bundle.kind not in (None, KIND_SKILLS):
        raise BundleError("bundle_kind_mismatch", "Đây là gói Template hoặc space; nhập ở mục Nhập Template.")
    groups, leftover = _skill_groups(bundle.files)
    if not groups:
        raise BundleError("bundle_invalid", "Không tìm thấy SKILL.md nào trong file (cần <skill>/SKILL.md).")
    skills = [parse_imported_skill(source_id, files) for source_id, files in groups.items()]
    ids = [item.skill_id for item in skills]
    duplicates = sorted({item for item in ids if ids.count(item) > 1})
    if duplicates:
        raise BundleError("bundle_invalid", f"Gói có nhiều skill cùng id: {', '.join(duplicates)}")
    return skills, leftover
