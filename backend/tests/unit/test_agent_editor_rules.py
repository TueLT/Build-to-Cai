import hashlib
import json
from types import SimpleNamespace


from agents.registry import AgentConfig
from agents.snapshot import RuntimeSnapshot, SnapshotAgentRegistry
from domain.canonical import canonical_json
from harness.runtime.openai_model import OpenAIModelPort


def agent(key, targets=()):
    return AgentConfig(agent_id=key, display_name=key, role="Analyst",
        model_ref="m", instructions="Instructions", delegate_agent_ids=targets)


# Luật topology delegation (vòng, specialist delegate, tham chiếu lạ) nằm trong validator của
# Template: xem CASES của `test_template_loader`; config editor lưu qua `check_template`.


def test_snapshot_digest_ignores_unset_editor_fields():
    raw = dict(schema_version=1, context_contract_version=1,
        agents=[dict(agent_id="a", display_name="A", role="test", model_ref="m", delegate_agent_ids=[],
                     instructions="Old")],
        models={"m":dict(provider="openai",model="old",note=None)}, max_output_tokens=100, model_timeout_seconds=10.0)
    expected = hashlib.sha256(canonical_json(raw).encode()).hexdigest()
    assert RuntimeSnapshot.model_validate(json.loads(json.dumps(raw))).version == expected


def test_pre_unified_graph_snapshot_is_retired_not_parsed():
    """Snapshot trước Spec 015 (có `delegation_role`, không `graph_version`) → graph_version_retired."""
    import pytest

    from persistence.run_configs import GraphVersionRetired, check_graph_version
    raw = dict(schema_version=1, context_contract_version=1,
        agents=[dict(agent_id="a", display_name="A", role="test", delegation_role="coordinator",
            model_ref="m", delegate_agent_ids=[], supervisor_agent_id=None, instructions="Old")],
        models={"m":dict(provider="openai",model="old",note=None)}, max_output_tokens=100, model_timeout_seconds=10.0)
    with pytest.raises(GraphVersionRetired) as caught:
        check_graph_version(raw, "run-old")
    assert caught.value.code == "graph_version_retired"
    from agents.snapshot import GRAPH_VERSION
    check_graph_version({**raw, "graph_version": GRAPH_VERSION}, "run-new")  # phiên bản hiện hành: không raise
    # Spec 019 thêm node tranh luận (GRAPH_VERSION 3): run pin graph hợp nhất bản 2 cũng bị retire.
    with pytest.raises(GraphVersionRetired):
        check_graph_version({**raw, "graph_version": 2}, "run-v2")


def test_selected_skill_role_and_tools_enter_model_instructions():
    config = agent("a").model_copy(update={"skill_ids":("s",), "tool_ids":()})
    snapshot = RuntimeSnapshot(context_contract_version=1, agents=(config,),
        models={"m":{"provider":"openai","model":"test"}}, max_output_tokens=100,
        model_timeout_seconds=10, skills={"s":"Use the selected test skill"})
    model = OpenAIModelPort(None, SnapshotAgentRegistry(snapshot), max_output_tokens=100, request_timeout_seconds=10)
    text = model._instructions(config.instructions, SimpleNamespace(agent_id="a",phase="act"))
    assert "Use the selected test skill" in text
    assert "Role chuyên môn: Analyst" in text
    # `memory` (F16) là binding mặc định của mọi agent: tool_ids rỗng vẫn còn memory trong danh sách.
    assert "Tool khả dụng theo config: memory" in text
    from harness.runtime.source_handles import PLAIN_LANGUAGE_RULE

    assert PLAIN_LANGUAGE_RULE in text  # review UX 04/10 (#1): protocol decision cũng có quy tắc chữ cho người đọc
