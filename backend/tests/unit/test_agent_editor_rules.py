import hashlib
import json
from types import SimpleNamespace


from agents.registry import AgentConfig
from agents.snapshot import RuntimeSnapshot, SnapshotAgentRegistry
from domain.canonical import canonical_json
from harness.runtime.openai_model import OpenAIModelPort


def agent(key, role="coordinator", targets=()):
    return AgentConfig(agent_id=key, display_name=key, role="Analyst", delegation_role=role,
        model_ref="m", instructions="Instructions", delegate_agent_ids=targets)


# Luật topology delegation (vòng, specialist delegate, tham chiếu lạ) nằm trong validator của
# Template: xem CASES của `test_template_loader`; config editor lưu qua `check_template`.


def test_old_snapshot_digest_is_preserved_with_new_editor_fields():
    raw = dict(schema_version=1, context_contract_version=1,
        agents=[dict(agent_id="a", display_name="A", role="test", delegation_role="coordinator",
            model_ref="m", delegate_agent_ids=[], supervisor_agent_id=None, instructions="Old")],
        models={"m":dict(provider="openai",model="old",note=None)}, max_output_tokens=100, model_timeout_seconds=10.0)
    expected = hashlib.sha256(canonical_json(raw).encode()).hexdigest()
    assert RuntimeSnapshot.model_validate(json.loads(json.dumps(raw))).version == expected


def test_selected_skill_role_and_tools_enter_model_instructions():
    config = agent("a", "specialist").model_copy(update={"skill_ids":("s",), "tool_ids":()})
    snapshot = RuntimeSnapshot(context_contract_version=1, agents=(config,),
        models={"m":{"provider":"openai","model":"test"}}, max_output_tokens=100,
        model_timeout_seconds=10, skills={"s":"Use the selected test skill"})
    model = OpenAIModelPort(None, SnapshotAgentRegistry(snapshot), max_output_tokens=100, request_timeout_seconds=10)
    text = model._instructions(config.instructions, SimpleNamespace(agent_id="a",phase="act"))
    assert "Use the selected test skill" in text
    assert "Role chuyên môn: Analyst" in text
    assert "Tool khả dụng theo config: không có" in text
