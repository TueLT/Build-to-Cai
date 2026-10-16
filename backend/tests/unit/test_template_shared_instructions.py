"""Quy ước chung của Template (Spec 048): `AGENTS.md` → load/validate/export, pin theo snapshot, đứng đầu prompt mọi agent.

Template mẫu `_sample` có `AGENTS.md` tổng hợp; `_sample_b` không có (Template cũ giữ nguyên nội dung/digest).
"""

import shutil
from pathlib import Path

import pytest

from agents.snapshot import RuntimeSnapshot, SnapshotAgentRegistry, TemplatePin
from harness.runtime.openai_model import OpenAIModelPort
from harness.runtime.guardrails import PLATFORM_GUARDRAILS
from harness.runtime.types import ModelContext
from template.errors import TemplateError
from template.loader import export_template_dir, template_content, template_digest
from tests.template_fixtures import load_template_dir
from template.model import Template
from template.runtime import TemplateAgentRegistry
from template.validate import SHARED_INSTRUCTIONS_MAX_ENV, estimate_tokens
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
TEMPLATES = FIXTURE_TEMPLATES
MODELS = REPO / "configs" / "models.json"
ANALYST, ORCH = "stock-analyst", "sample-orchestrator"


def copy_sample(tmp_path: Path, name: str = "_sample") -> Path:
    target = tmp_path / name
    shutil.copytree(TEMPLATES / name, target)
    return target


def errors(directory: Path) -> str:
    with pytest.raises(TemplateError) as exc:
        load_template_dir(directory)
    return str(exc.value)


def _snapshot(template: Template, version: int = 1) -> RuntimeSnapshot:
    pin = TemplatePin(org_id=template.org_id, version=version, digest=template_digest(template))
    registry = TemplateAgentRegistry(template, pin, MODELS, revisions={},
                                     active_agent_ids={a.member_id for a in template.agents})
    return RuntimeSnapshot.capture(registry, max_output_tokens=100, model_timeout_seconds=5)


def _prompt(snapshot: RuntimeSnapshot, agent_id: str, protocol: str) -> str:
    registry = SnapshotAgentRegistry(snapshot)
    model = OpenAIModelPort(None, registry, max_output_tokens=100, request_timeout_seconds=10, protocol=protocol)
    context = ModelContext(run_id="run-fixture", agent_id=agent_id, phase="act", objective="Rà soát kho", scope_ref="s")
    return model._instructions(registry.get(agent_id).instructions, context)


def test_agents_md_is_loaded_stored_and_round_trips(tmp_path):
    template = load_template_dir(TEMPLATES / "_sample")
    text = (TEMPLATES / "_sample" / "AGENTS.md").read_text(encoding="utf-8")
    assert template.shared_instructions == text.strip() and template.shared_instructions.startswith("# Quy ước chung")
    assert template_content(template)["shared_instructions"] == template.shared_instructions
    written = export_template_dir(template, tmp_path / "out")
    assert tmp_path / "out" / "AGENTS.md" in written
    again = load_template_dir(tmp_path / "out")
    assert template_digest(again) == template_digest(template) and again.shared_instructions == template.shared_instructions
    # Nội dung DB dựng lại được (field nằm trong `template_versions.content`).
    assert Template.model_validate(template_content(template)) == template


def test_template_without_agents_md_keeps_content_and_digest(tmp_path):
    without = load_template_dir(TEMPLATES / "_sample_b")
    assert without.shared_instructions == "" and "shared_instructions" not in template_content(without)
    export_template_dir(without, tmp_path / "out")
    assert not (tmp_path / "out" / "AGENTS.md").exists()
    directory = copy_sample(tmp_path)
    (directory / "AGENTS.md").unlink()
    plain = load_template_dir(directory)
    assert template_digest(plain) != template_digest(load_template_dir(TEMPLATES / "_sample"))
    assert "shared_instructions" not in template_content(plain)


@pytest.mark.parametrize("content, reason", [
    ("  \n\n", "AGENTS.md rỗng"),
    ("Quy ước: dùng khóa sk-FIXTURE000000000000000000 khi gọi API", "giống secret"),
])
def test_agents_md_rejects_blank_and_secret_content(tmp_path, content, reason):
    directory = copy_sample(tmp_path)
    (directory / "AGENTS.md").write_text(content, encoding="utf-8")
    message = errors(directory)
    assert "AGENTS.md" in message and reason in message


def test_agents_md_must_be_a_utf8_file(tmp_path):
    directory = copy_sample(tmp_path)
    (directory / "AGENTS.md").write_bytes("Quy ước".encode("utf-16"))
    assert "chỉ nhận file text UTF-8" in errors(directory)
    (directory / "AGENTS.md").unlink()
    (directory / "AGENTS.md").mkdir()
    assert "AGENTS.md phải là file" in errors(directory)


def test_agents_md_token_cap_from_env(tmp_path, monkeypatch):
    directory = copy_sample(tmp_path)
    size = estimate_tokens(load_template_dir(directory).shared_instructions)
    monkeypatch.setenv(SHARED_INSTRUCTIONS_MAX_ENV, str(size))
    load_template_dir(directory)
    monkeypatch.setenv(SHARED_INSTRUCTIONS_MAX_ENV, str(size - 1))
    message = errors(directory)
    assert "AGENTS.md" in message and f"vượt cap {size - 1}" in message
    monkeypatch.setenv(SHARED_INSTRUCTIONS_MAX_ENV, "0")
    with pytest.raises(Exception):
        load_template_dir(directory)


@pytest.mark.parametrize("protocol", ["decision", "native"])
def test_shared_conventions_head_every_agent_prompt_and_grant_nothing(protocol):
    template = load_template_dir(TEMPLATES / "_sample")
    snapshot = _snapshot(template)
    for agent in template.agents:
        prompt = _prompt(snapshot, agent.member_id, protocol)
        assert prompt.startswith(PLATFORM_GUARDRAILS)
        assert prompt[len(PLATFORM_GUARDRAILS):].startswith("Quy ước chung của team")
        assert "không cấp quyền" in prompt.split("<<<quy ước chung>>>")[0]
        assert prompt.index(template.shared_instructions) < prompt.index(agent.instructions)
        assert prompt.count("<<<quy ước chung>>>") == 1 and "<<<hết quy ước chung>>>" in prompt


def test_snapshot_pins_shared_conventions_across_template_edit():
    template = load_template_dir(TEMPLATES / "_sample")
    pinned = _snapshot(template, version=1)
    assert pinned.shared_instructions == template.shared_instructions
    assert pinned.model_dump(mode="json")["shared_instructions"] == template.shared_instructions
    edited = _snapshot(template.model_copy(update={"shared_instructions": "Quy ước mới sau khi sửa."}), version=2)
    assert pinned.version != edited.version
    # Run đang chạy giữ snapshot cũ: sửa AGENTS.md (version mới) không đổi prompt của run.
    assert template.shared_instructions in _prompt(pinned, ANALYST, "native")
    assert "Quy ước mới" not in _prompt(pinned, ANALYST, "native")
    assert "Quy ước mới sau khi sửa." in _prompt(edited, ANALYST, "native")
    # Đọc lại snapshot đã lưu (JSON) cho cùng prompt.
    restored = RuntimeSnapshot.model_validate(pinned.model_dump(mode="json"))
    assert _prompt(restored, ORCH, "decision") == _prompt(pinned, ORCH, "decision")


def test_snapshot_without_shared_conventions_keeps_old_shape():
    template = load_template_dir(TEMPLATES / "_sample_b")
    snapshot = _snapshot(template)
    assert "shared_instructions" not in snapshot.model_dump(mode="json")
    agent = template.agents[0].member_id
    assert "Quy ước chung của team" not in _prompt(snapshot, agent, "native")
    assert SnapshotAgentRegistry(snapshot).shared_instructions == ""
