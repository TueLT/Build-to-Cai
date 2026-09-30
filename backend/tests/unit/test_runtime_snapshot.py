import json

import pytest
from pydantic import ValidationError

from agents.registry import AgentConfig, AgentRegistry
from agents.snapshot import RuntimeSnapshot, SnapshotAgentRegistry


def write_config(path, *, instruction="original", model="old-model", delegates=()):
    (path / "agents").mkdir(exist_ok=True)
    (path / "agents" / "agent.json").write_text(json.dumps(dict(agent_id="agent", display_name="Agent",
        role="worker", model_ref="main", instructions=instruction,
        delegate_agent_ids=list(delegates))), encoding="utf-8")
    (path / "models.json").write_text(json.dumps({"models": {"main": {"provider": "openai", "model": model}}}), encoding="utf-8")


def capture(path, tokens=100):
    # Nguồn cấu hình (Template/editor) đọc lại mỗi lần capture; snapshot phải độc lập với nguồn.
    agent = AgentConfig.model_validate(json.loads((path / "agents" / "agent.json").read_text(encoding="utf-8")))
    return RuntimeSnapshot.capture(AgentRegistry(path / "models.json", {agent.agent_id: agent}),
        max_output_tokens=tokens, model_timeout_seconds=10)


def test_snapshot_survives_file_edit_and_json_reload(tmp_path):
    write_config(tmp_path, delegates=("agent",))
    snapshot = capture(tmp_path)
    persisted = snapshot.model_dump_json()
    write_config(tmp_path, instruction="changed", model="new-model")
    restored = RuntimeSnapshot.model_validate_json(persisted)
    registry = SnapshotAgentRegistry(restored)
    assert registry.get("agent").instructions == "original"
    assert registry.get("agent").delegate_agent_ids == ("agent",)
    assert registry.binding_for_agent("agent").model == "old-model"
    assert restored.max_output_tokens == 100
    assert restored.model_timeout_seconds == 10
    assert restored.version == snapshot.version != capture(tmp_path).version
    assert "api_key" not in persisted


def test_model_settings_change_version(tmp_path):
    write_config(tmp_path)
    assert capture(tmp_path, 100).version != capture(tmp_path, 200).version


def test_snapshot_rejects_dangling_delegate(tmp_path):
    write_config(tmp_path, delegates=("missing",))
    with pytest.raises(ValidationError):
        capture(tmp_path)


def test_old_snapshot_without_context_provenance_contract_rejected(tmp_path):
    write_config(tmp_path)
    saved = capture(tmp_path).model_dump(mode="json")
    del saved["context_contract_version"]
    with pytest.raises(ValidationError):
        RuntimeSnapshot.model_validate(saved)


def test_org_model_override_applies_to_every_agent_and_pins_its_binding(tmp_path):
    # Spec 032: model org chọn thay model_ref riêng của agent trong snapshot; binding lấy từ catalog.
    write_config(tmp_path)
    models = json.loads((tmp_path / "models.json").read_text(encoding="utf-8"))
    models["models"]["org"] = {"provider": "openai", "model": "org-model"}
    (tmp_path / "models.json").write_text(json.dumps(models), encoding="utf-8")
    agent = AgentConfig.model_validate(json.loads((tmp_path / "agents" / "agent.json").read_text(encoding="utf-8")))
    snapshot = RuntimeSnapshot.capture(AgentRegistry(tmp_path / "models.json", {agent.agent_id: agent}),
        max_output_tokens=100, model_timeout_seconds=10, model_override="org")
    registry = SnapshotAgentRegistry(snapshot)
    assert registry.get("agent").model_ref == "org"
    assert registry.binding_for_agent("agent").model == "org-model"
    assert set(snapshot.models) == {"org"}


def test_org_max_output_tokens_never_exceeds_env_ceiling():
    from persistence.model_settings import OrgModelSettings

    assert OrgModelSettings().effective_max_output_tokens(4000) == 4000
    assert OrgModelSettings(max_output_tokens=1500).effective_max_output_tokens(4000) == 1500
    assert OrgModelSettings(max_output_tokens=3000).effective_max_output_tokens(1000) == 1000
