"""Spec 063 §3 (C1, C4): skill dạng thư mục (load/export, pin, `skill_load(id, path)`), routine theo ngày trong tuần và
đề xuất routine của protocol native. Dữ liệu tổng hợp."""

import hashlib
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agents.snapshot import RuntimeSnapshot, SnapshotAgentRegistry, TemplatePin
from harness.runtime.native_protocol import BUILTIN_FUNCTIONS, NativeCatalog
from harness.runtime.routine_effects import routine_args_from_fields, routine_proposal
from harness.runtime.skills import SkillLoader
from harness.runtime.types import OUTCOME_ADAPTER, SkillQuery
from task_services.routines import next_daily
from template.errors import TemplateError
from template.loader import export_template_dir, template_content, template_digest, \
    template_from_content
from tests.template_fixtures import load_template_dir
from template.runtime import TemplateAgentRegistry
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
MODELS = REPO / "configs" / "models.json"
SKILL = "stock-review"
ANALYST = "stock-analyst"
SCRIPT = b"def deck():\r\n    return 'ok'\r\n"  # CRLF giữ nguyên byte
ASSET = bytes(range(256))
REFERENCE = "# Ví dụ\r\n\r\nĐọc bảng tồn kho theo kho.\n"


def _folder_sample(tmp_path: Path) -> Path:
    directory = tmp_path / "_sample"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample", directory)
    skill = directory / "skills" / SKILL
    (skill / "references").mkdir()
    (skill / "references" / "examples.md").write_bytes(REFERENCE.encode())
    (skill / "scripts").mkdir()
    (skill / "scripts" / "deck.py").write_bytes(SCRIPT)
    (skill / "assets" / "img").mkdir(parents=True)
    (skill / "assets" / "img" / "logo.bin").write_bytes(ASSET)
    (skill / "LICENSE.txt").write_bytes("Apache License 2.0 (mẫu)\n".encode())
    (skill / "scripts" / "__pycache__").mkdir()
    (skill / "scripts" / "__pycache__" / "deck.cpython-312.pyc").write_bytes(b"\0")
    (skill / ".hidden").write_text("x", encoding="utf-8")
    return directory


def test_skill_folder_loads_text_and_blob_files(tmp_path):
    template = load_template_dir(_folder_sample(tmp_path))
    skill = next(item for item in template.skills if item.skill_id == SKILL)
    assert skill.references == {"LICENSE.txt": "Apache License 2.0 (mẫu)\n", "references/examples.md": REFERENCE}
    assert [(f.path, f.size) for f in skill.files] == [("assets/img/logo.bin", 256), ("scripts/deck.py", len(SCRIPT))]
    assert template.skill_blob(hashlib.sha256(SCRIPT).hexdigest()) == SCRIPT
    # SKILL.md vẫn là thân skill; file kèm không vào prompt.
    assert "Ví dụ" not in skill.prompt_text
    # Nội dung DB: manifest, không có byte; dựng lại từ DB không mang byte.
    content = template_content(template)
    stored = next(item for item in content["skills"] if item["skill_id"] == SKILL)
    assert stored["files"][1] == {"path": "scripts/deck.py", "sha256": hashlib.sha256(SCRIPT).hexdigest(),
                                  "size": len(SCRIPT)}
    assert template_from_content(content).skill_blob(hashlib.sha256(SCRIPT).hexdigest()) is None


def test_export_writes_folder_back_byte_identical(tmp_path):
    template = load_template_dir(_folder_sample(tmp_path))
    out = tmp_path / "out"
    export_template_dir(template, out)
    skill = out / "skills" / SKILL
    assert (skill / "SKILL.md").is_file()
    assert (skill / "scripts" / "deck.py").read_bytes() == SCRIPT
    assert (skill / "assets" / "img" / "logo.bin").read_bytes() == ASSET
    assert (skill / "references" / "examples.md").read_bytes() == REFERENCE.encode()
    assert not (skill / "scripts" / "__pycache__").exists()
    assert template_digest(load_template_dir(out)) == template_digest(template)
    # Template đọc từ DB (không byte): export lấy byte từ kho blob; thiếu kho → lỗi rõ.
    from_db = template_from_content(template_content(template))
    with pytest.raises(LookupError):
        export_template_dir(from_db, tmp_path / "out2")
    blobs = {hashlib.sha256(SCRIPT).hexdigest(): SCRIPT, hashlib.sha256(ASSET).hexdigest(): ASSET}
    export_template_dir(from_db, tmp_path / "out3", blob=blobs.__getitem__)
    assert (tmp_path / "out3" / "skills" / SKILL / "scripts" / "deck.py").read_bytes() == SCRIPT


def test_flat_skill_file_still_loads_and_exports_as_folder(tmp_path):
    directory = tmp_path / "_sample"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample", directory)
    folder = directory / "skills" / SKILL
    (directory / "skills" / f"{SKILL}.md").write_bytes((folder / "SKILL.md").read_bytes())
    shutil.rmtree(folder)
    flat = load_template_dir(directory)
    assert flat.skills == load_template_dir(FIXTURE_TEMPLATES / "_sample").skills
    export_template_dir(flat, tmp_path / "out")
    assert (tmp_path / "out" / "skills" / SKILL / "SKILL.md").is_file()
    assert template_digest(load_template_dir(tmp_path / "out")) == template_digest(flat)


def test_skill_file_caps_and_binary_outside_blob_dirs(tmp_path, monkeypatch):
    directory = _folder_sample(tmp_path)
    monkeypatch.setenv("CAI_TEMPLATE_SKILL_FILE_MAX_BYTES", "100")
    with pytest.raises(TemplateError, match=r"skills/stock-review/assets/img/logo.bin: .*vượt trần 100 byte"):
        load_template_dir(directory)
    monkeypatch.delenv("CAI_TEMPLATE_SKILL_FILE_MAX_BYTES")
    monkeypatch.setenv("CAI_TEMPLATE_SKILL_MAX_BYTES", "300")
    with pytest.raises(TemplateError, match=r"skills/stock-review: .*vượt trần 300 byte"):
        load_template_dir(directory)
    monkeypatch.delenv("CAI_TEMPLATE_SKILL_MAX_BYTES")
    (directory / "skills" / SKILL / "references" / "bad.bin").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(TemplateError, match="phải là text UTF-8"):
        load_template_dir(directory)


def _snapshot(tmp_path):
    template = load_template_dir(_folder_sample(tmp_path))
    pin = TemplatePin(org_id=template.org_id, version=1, digest=template_digest(template))
    registry = TemplateAgentRegistry(template, pin, MODELS, revisions={},
                                     active_agent_ids={a.member_id for a in template.agents})
    return template, RuntimeSnapshot.capture(registry, max_output_tokens=100, model_timeout_seconds=5)


def test_snapshot_pins_skill_files_and_old_snapshots_have_none(tmp_path):
    template, snapshot = _snapshot(tmp_path)
    assert set(snapshot.skill_files) == {SKILL}
    registry = SnapshotAgentRegistry(snapshot)
    assert registry.skill_folder(SKILL).references["references/examples.md"] == REFERENCE
    assert [(skill_id, item.path) for skill_id, item in registry.skill_blob_files(ANALYST)] == [
        (SKILL, "assets/img/logo.bin"), (SKILL, "scripts/deck.py")]
    # Template không có file kèm: snapshot không ghi field (digest snapshot cũ giữ nguyên).
    plain = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    pin = TemplatePin(org_id=plain.org_id, version=1, digest=template_digest(plain))
    plain_snapshot = RuntimeSnapshot.capture(
        TemplateAgentRegistry(plain, pin, MODELS, revisions={}, active_agent_ids={a.member_id for a in plain.agents}),
        max_output_tokens=100, model_timeout_seconds=5)
    assert "skill_files" not in plain_snapshot.model_dump(mode="json")


def test_skill_load_lists_files_and_reads_one_file(tmp_path):
    template, snapshot = _snapshot(tmp_path)
    registry = SnapshotAgentRegistry(snapshot)
    blobs = {item.sha256: template.skill_blob(item.sha256) for skill in template.skills for item in skill.files}
    loader = SkillLoader(registry.skills_for_agent, lambda: 6000, folder=registry.skill_folder, blob=blobs.__getitem__)
    body = loader.run(SkillQuery(skill_id=SKILL), agent_id=ANALYST, call_id="c1")
    text = body.limitations[0]
    assert body.status == "ok" and "references/examples.md" in text and "scripts/deck.py (" in text
    assert "/work/skills/stock-review/" in text
    reference = loader.run(SkillQuery(skill_id=SKILL, path="references/examples.md"), agent_id=ANALYST, call_id="c2")
    assert reference.status == "ok" and "Đọc bảng tồn kho theo kho." in reference.limitations[0]
    script = loader.run(SkillQuery(skill_id=SKILL, path="scripts/deck.py"), agent_id=ANALYST, call_id="c3")
    assert script.status == "ok" and "def deck()" in script.limitations[0]
    binary = loader.run(SkillQuery(skill_id=SKILL, path="assets/img/logo.bin"), agent_id=ANALYST, call_id="c4")
    assert binary.status == "error" and "nhị phân" in binary.error.message
    missing = loader.run(SkillQuery(skill_id=SKILL, path="references/none.md"), agent_id=ANALYST, call_id="c5")
    assert missing.status == "error" and "không có file" in missing.error.message
    # Agent không bind skill → không đọc được file của skill đó.
    other = loader.run(SkillQuery(skill_id=SKILL, path="scripts/deck.py"), agent_id="sample-orchestrator", call_id="c6")
    assert other.status == "error" and other.error.code == "not_allowed"


# --- C4: routine theo ngày trong tuần ---


def test_next_daily_respects_weekdays_in_routine_timezone():
    # Thứ Bảy 10/10/2026 08:00 giờ VN → lần sau của 07:00 thứ 2–6 là thứ Hai 12/10 07:00 (+07:00).
    after = datetime(2026, 10, 10, 1, 0, tzinfo=UTC)
    assert next_daily("07:00", "Asia/Ho_Chi_Minh", after, [1, 2, 3, 4, 5]) == datetime(2026, 10, 12, 0, 0, tzinfo=UTC)
    assert next_daily("07:00", "Asia/Ho_Chi_Minh", after) == datetime(2026, 10, 11, 0, 0, tzinfo=UTC)
    assert next_daily("07:00", "Asia/Ho_Chi_Minh", after, [6]) == datetime(2026, 10, 17, 0, 0, tzinfo=UTC)


def test_routine_function_becomes_effect_proposal_and_round_trips():
    function = BUILTIN_FUNCTIONS["routine_create"]()
    outcome = function.outcome('{"task_content": "Liệt kê xe chưa sẵn sàng", "frequency": null, "schedule": "07:00", '
                               '"timezone": "Asia/Ho_Chi_Minh", "weekdays": [5, 1, 2, 3, 4], "every_hours": null, '
                               '"until_time": null, "month_day": null, "run_on": null, "ends_on": null, '
                               '"agent_id": null, "enabled": null}')
    parsed = OUTCOME_ADAPTER.validate_python(outcome)
    assert parsed.wait_reason == "approval" and parsed.proposal.action == "routine_create"
    assert parsed.proposal.recipient_ref == "tool:routine_create"
    assert parsed.proposal.payload.fields == {"task_content": "Liệt kê xe chưa sẵn sàng", "schedule": "07:00",
                                              "timezone": "Asia/Ho_Chi_Minh", "weekdays": "1,2,3,4,5"}
    assert "Thứ 2–Thứ 6" in parsed.proposal.payload.title
    catalog = NativeCatalog([BUILTIN_FUNCTIONS[name]() for name in ("routine_create", "routine_update")])
    name, args = catalog.arguments_for(outcome)
    assert name == "routine_create" and args["weekdays"] == [1, 2, 3, 4, 5]
    update = routine_proposal("routine_update", {"routine_id": "routine_x", "weekdays": [], "enabled": False})
    assert update["payload"]["fields"] == {"routine_id": "routine_x", "weekdays": "", "enabled": False}
    assert routine_args_from_fields("routine_update", update["payload"]["fields"])["weekdays"] == []
