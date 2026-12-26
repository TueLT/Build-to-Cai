"""Gói `cai-bundle` (ADR 030; Spec 160, Spec 161): đọc zip an toàn, manifest, skill theo chuẩn Agent Skills, định nghĩa
Template đi một vòng xuất → nhập giữ nguyên digest. Không DB."""

import io
import stat
import zipfile
from datetime import UTC, datetime

import pytest

from template.bundle import (
    BUNDLE_MANIFEST, KIND_SKILLS, KIND_SPACE, KIND_TEMPLATE, SPACE_FILE, BundleError, definition_bundle_files,
    definition_meta, load_bundle_definition, read_bundle, read_skills, read_upload, read_zip, skill_bundle_files,
    slugify, space_manifest, standard_skill_text, write_bundle,
)
from template.loader import dump_yaml, load_definition_dir
from tests.template_fixtures import FIXTURE_TEMPLATES

NOW = datetime(2026, 10, 21, 8, 0, tzinfo=UTC)


def raw_zip(entries: list[tuple[str | zipfile.ZipInfo, bytes]], compression=zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    raw_backslashes: list[tuple[bytes, bytes]] = []
    with zipfile.ZipFile(buffer, "w", compression=compression) as archive:
        for name, content in entries:
            if isinstance(name, str) and "\\" in name:
                # `ZipInfo` tự đổi `\\` thành `/` trên Windows. Ghi tên an toàn rồi
                # phục hồi byte gốc để test đúng một file zip thực sự độc hại.
                safe = name.replace("\\", "/")
                raw_backslashes.append((safe.encode(), name.encode()))
                name = safe
            archive.writestr(name, content)
    data = buffer.getvalue()
    for safe, raw in raw_backslashes:
        data = data.replace(safe, raw)
    return data


def code_of(call) -> str:
    with pytest.raises(BundleError) as info:
        call()
    return info.value.code


def no_blob(digest: str) -> bytes:
    raise AssertionError(f"không cần blob {digest}")


@pytest.fixture(scope="module")
def sample():
    return load_definition_dir(FIXTURE_TEMPLATES / "_sample")


# --- Zip an toàn ---


@pytest.mark.parametrize("name", ["../evil.txt", "a/../../evil.txt", "/etc/passwd", "C:/x.txt", "a\\b.txt", "a/./b",
                                  "bad\x01name"])
def test_unsafe_paths_are_rejected(name):
    assert code_of(lambda: read_zip(raw_zip([(name, b"x")]))) == "bundle_invalid"


def test_symlink_and_duplicate_entries_are_rejected():
    link = zipfile.ZipInfo("skills/link")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    assert code_of(lambda: read_zip(raw_zip([(link, b"/etc/passwd")]))) == "bundle_invalid"
    with pytest.warns(UserWarning):
        twice = raw_zip([("a.txt", b"1"), ("a.txt", b"2")])
    assert code_of(lambda: read_zip(twice)) == "bundle_invalid"


def test_size_entry_and_ratio_limits():
    assert code_of(lambda: read_zip(b"not a zip")) == "bundle_invalid"
    small = raw_zip([("a.txt", b"x" * 100)])
    with pytest.raises(BundleError) as info:
        read_zip(small, max_bytes=10)
    assert (info.value.code, info.value.status) == ("bundle_too_large", 413)
    bomb = raw_zip([("zeros.bin", b"\0" * 5_000_000)])
    assert len(bomb) < 50_000
    assert code_of(lambda: read_zip(bomb)) == "bundle_invalid"


def test_directories_and_os_junk_are_skipped():
    files = read_zip(raw_zip([("dir/", b""), ("__MACOSX/._a", b"x"), ("dir/.DS_Store", b"x"), ("dir/a.txt", b"ok")]))
    assert files == {"dir/a.txt": b"ok"}


def test_bare_zip_without_manifest_is_a_plain_bundle():
    bundle = read_bundle(raw_zip([("pdf/SKILL.md", b"---\nname: pdf\n---\n")]))
    assert bundle.kind is None and bundle.manifest == {} and list(bundle.files) == ["pdf/SKILL.md"]


# --- Manifest ---


def test_write_then_read_round_trip_is_deterministic():
    files = {"b.txt": b"b", "a/x.md": "Xin chào".encode()}
    data = write_bundle(KIND_SKILLS, files, {"skills": ["x"]}, now=NOW)
    assert data == write_bundle(KIND_SKILLS, dict(reversed(files.items())), {"skills": ["x"]}, now=NOW)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.namelist()[0] == BUNDLE_MANIFEST
    bundle = read_bundle(data)
    assert bundle.kind == KIND_SKILLS and bundle.files == files
    assert bundle.manifest["format"] == "cai-bundle" and bundle.manifest["format_version"] == 1
    assert bundle.manifest["created_at"] == "2026-10-21T08:00:00Z"
    assert [item["path"] for item in bundle.manifest["files"]] == ["a/x.md", "b.txt"]


def _rebuilt(data: bytes, change) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    change(entries)
    return raw_zip(list(entries.items()))


def test_manifest_integrity_and_version():
    data = write_bundle(KIND_SKILLS, {"a/SKILL.md": b"x"}, {}, now=NOW)

    def bump(entries):
        entries[BUNDLE_MANIFEST] = entries[BUNDLE_MANIFEST].replace(b"format_version: 1", b"format_version: 2")

    assert code_of(lambda: read_bundle(_rebuilt(data, bump))) == "bundle_version_unsupported"
    assert code_of(lambda: read_bundle(_rebuilt(data, lambda e: e.update({"a/SKILL.md": b"y"})))) == "bundle_corrupt"
    assert code_of(lambda: read_bundle(_rebuilt(data, lambda e: e.update({"extra.txt": b"y"})))) == "bundle_corrupt"
    assert code_of(lambda: read_bundle(_rebuilt(data, lambda e: e.pop("a/SKILL.md")))) == "bundle_corrupt"
    bad_kind = _rebuilt(data, lambda e: e.update({BUNDLE_MANIFEST: e[BUNDLE_MANIFEST].replace(b"skills", b"robot")}))
    assert code_of(lambda: read_bundle(bad_kind)) == "bundle_invalid"


def test_wrapper_folder_from_compress_folder_is_removed():
    data = write_bundle(KIND_SKILLS, {"a/SKILL.md": b"x"}, {}, now=NOW)
    wrapped = _rebuilt(data, lambda e: e.update({f"export/{k}": e.pop(k) for k in list(e)}))
    assert read_bundle(wrapped).files == {"a/SKILL.md": b"x"}


# --- Template ---


def test_template_bundle_round_trip_keeps_digest(sample):
    files = definition_bundle_files(sample, no_blob)
    assert "template/template.yaml" in files and "template/skills/stock-review/SKILL.md" in files
    data = write_bundle(KIND_TEMPLATE, files, definition_meta(sample, 3), now=NOW)
    bundle = read_bundle(data)
    assert bundle.manifest["template"] == {"template_id": "_sample", "name": sample.content["name"], "version": 3,
                                           "digest": sample.digest}
    loaded = load_bundle_definition(bundle)
    assert loaded.digest == sample.digest and loaded.content == sample.content


def test_template_bundle_imports_as_copy_with_new_id(sample):
    bundle = read_bundle(write_bundle(KIND_TEMPLATE, definition_bundle_files(sample, no_blob), {}, now=NOW))
    copy = load_bundle_definition(bundle, template_id="sample-copy")
    assert copy.template_id == "sample-copy" and copy.digest != sample.digest
    assert copy.content["agents"] == sample.content["agents"]


def test_template_bundle_rejects_stray_files_and_skill_bundles(sample):
    files = definition_bundle_files(sample, no_blob) | {"notes.txt": b"x"}
    assert code_of(lambda: load_bundle_definition(read_bundle(write_bundle(KIND_TEMPLATE, files, {}, now=NOW)))) \
        == "bundle_invalid"
    skills = read_bundle(write_bundle(KIND_SKILLS, {"a/SKILL.md": b"x"}, {}, now=NOW))
    assert code_of(lambda: load_bundle_definition(skills)) == "bundle_kind_mismatch"
    template = read_bundle(write_bundle(KIND_TEMPLATE, definition_bundle_files(sample, no_blob), {}, now=NOW))
    assert code_of(lambda: read_skills(template)) == "bundle_kind_mismatch"


def test_space_manifest_shape(sample):
    space = {"name": " Lớp A ", "template_id": "_sample", "slot_values": {"kho": "folder-a"},
             "members": [{"principal_id": "user-a", "display_name": "A", "role_ids": ["ops-manager"]}]}
    files = definition_bundle_files(sample, no_blob) | {SPACE_FILE: dump_yaml(space).encode()}
    bundle = read_bundle(write_bundle(KIND_SPACE, files, {}, now=NOW))
    assert space_manifest(bundle) == {"name": "Lớp A", "slot_values": {"kho": "folder-a"},
                                      "members": [{"principal_id": "user-a", "display_name": "A",
                                                   "role_ids": ["ops-manager"]}]}
    assert load_bundle_definition(bundle).digest == sample.digest
    for bad in ({"template_id": "x"}, {"name": "A", "slot_values": {"kho": 1}}, {"name": "A", "members": [{"x": 1}]},
                {"name": "A", "members": "user-a"}):
        broken = read_bundle(write_bundle(KIND_SPACE, {SPACE_FILE: dump_yaml(bad).encode()}, {}, now=NOW))
        assert code_of(lambda broken=broken: space_manifest(broken)) == "bundle_invalid"


# --- Skill ---


def test_cai_skill_exports_to_standard_and_imports_back_unchanged(sample):
    skill = next(item for item in sample.render("org-x", {}).skills if item.skill_id == "stock-review")
    text = standard_skill_text(skill)
    assert text.startswith("---\nname: stock-review\n")
    assert "cai-name: Rà soát tồn kho theo kho" in text and "cai-required-tools: metrics_query" in text
    assert "skill_id" not in text
    bundle = read_bundle(write_bundle(KIND_SKILLS, skill_bundle_files([skill], no_blob), {}, now=NOW))
    [item], leftover = read_skills(bundle)
    assert leftover == [] and item.issues == [] and item.source_id == "stock-review"
    assert item.skill.model_dump() == skill.model_dump()


STANDARD_SKILL = b"""---
name: pdf-tools
description: Extract text and tables from PDF files
license: Apache-2.0
allowed-tools: Bash(python:*) Read
compatibility: needs python 3
x-vendor: abc
---

# PDF tools

Run scripts/extract.py on the file.
"""


def test_standard_agent_skill_zip_maps_to_cai():
    data = raw_zip([("pdf-tools/SKILL.md", STANDARD_SKILL), ("pdf-tools/reference.md", b"# Ref\n"),
                    ("pdf-tools/scripts/extract.py", b"print('hi')\n"), ("pdf-tools/assets/logo.png", b"\x89PNG\0"),
                    ("pdf-tools/scripts/__pycache__/x.pyc", b"\0"), ("README.md", b"top level")])
    [item], leftover = read_skills(read_bundle(data))
    assert leftover == ["README.md"] and item.issues == []
    skill = item.skill
    assert (skill.skill_id, skill.name, skill.required_tools) == ("pdf-tools", "Pdf tools", ())
    assert skill.instructions.startswith("# PDF tools")
    assert skill.references == {"reference.md": "# Ref\n", "LICENSE.txt": "Apache-2.0\n"}
    assert sorted(f.path for f in skill.files) == ["assets/logo.png", "scripts/extract.py"]
    assert set(item.blobs.values()) == {b"\x89PNG\0", b"print('hi')\n"}
    notes = " | ".join(item.notes)
    for expected in ("allowed-tools", "compatibility", "x-vendor", "LICENSE.txt", "scripts/"):
        assert expected in notes


def test_invalid_names_binary_references_and_duplicates():
    data = raw_zip([("My Skill/SKILL.md", b"---\nname: My Skill\ndescription: d\n---\nbody\n"),
                    ("other/SKILL.md", b"---\nname: other\ndescription: d\n---\nbody\n"),
                    ("other/data.bin", b"\xff\xfe\x00")])
    first, second = read_skills(read_bundle(data))[0]
    assert first.skill_id == "my-skill" and any("my-skill" in note for note in first.notes)
    assert second.skill is None or second.issues
    assert any("UTF-8" in issue.message for issue in second.issues)
    twice = raw_zip([("a/SKILL.md", b"---\nname: same\ndescription: d\n---\nx\n"),
                     ("b/SKILL.md", b"---\nname: same\ndescription: d\n---\nx\n")])
    assert code_of(lambda: read_skills(read_bundle(twice))) == "bundle_invalid"
    assert code_of(lambda: read_skills(read_bundle(raw_zip([("notes.md", b"x")])))) == "bundle_invalid"


def test_skill_without_front_matter_is_an_issue_not_a_crash():
    [item], _ = read_skills(read_bundle(raw_zip([("plain/SKILL.md", b"just text")])))
    assert item.skill is None and "front matter" in item.issues[0].message


def test_single_skill_md_upload_and_skills_dir_layout():
    bundle = read_upload(b"---\nname: notes\ndescription: Take notes\n---\nWrite notes.\n", "SKILL.md")
    [item], _ = read_skills(bundle)
    assert item.skill.skill_id == "notes" and item.source_id == "notes"
    nested = raw_zip([("skills/a/SKILL.md", b"---\nname: a\ndescription: d\n---\nx\n"),
                      ("skills/a/references/r.md", b"r")])
    [item], _ = read_skills(read_bundle(nested))
    assert item.source_id == "skills/a" and item.skill.references == {"references/r.md": "r"}


def test_slugify():
    assert slugify("Phân tích Dữ liệu!") == "phan-tich-du-lieu"
    assert slugify("***") == "skill"
    assert len(slugify("a" * 200)) == 63
