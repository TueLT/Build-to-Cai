"""Template `interaction` (Spec 019 §1, acceptance 1), snapshot, model port và model scripted cho tranh luận.

Template test `_sample_debate` (org riêng, người tổng hợp); `_sample`/`_sample_b` không đổi.
"""

import json
from pathlib import Path

import pytest

from agents.snapshot import RuntimeSnapshot, SnapshotAgentRegistry, TemplatePin
from harness.coordination.runner import debate_config_for
from harness.runtime.openai_model import OpenAIModelPort, _Decision, _to_outcome
from harness.runtime.scripted_model import ScriptedModelPort, load_model_script
from harness.runtime.types import (
    OUTCOME_ADAPTER, DebateArgument, DebateConfig, DebateJudgment, DebateOption, DebateRound, DebateState,
    ModelContext,
)
from template.errors import TemplateError
from template.loader import template_digest
from tests.template_fixtures import load_template_dir
from template.model import Template
from template.runtime import TemplateAgentRegistry, agent_config
from template.validate import validate_template
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
TEMPLATES = FIXTURE_TEMPLATES
MODERATOR, A, B = "debate-moderator", "option-a-advocate", "option-b-advocate"


def debate_template() -> Template:
    return load_template_dir(TEMPLATES / "_sample_debate")


def with_interaction(**changes) -> Template:
    template = debate_template()
    agents = []
    for agent in template.agents:
        if agent.member_id == MODERATOR:
            data = agent.model_dump()
            data["interaction"] = {**data["interaction"], **changes}
            agent = type(agent).model_validate(data)
        agents.append(agent)
    return template.model_copy(update={"agents": tuple(agents)})


def issues(template: Template, **kwargs) -> list[str]:
    return [f"{issue.file}: {issue.path}: {issue.message}" for issue in validate_template(
        template, model_refs={"model-coordinator", "model-specialist"}, full_context_max=50_000, **kwargs)]


# --- Acceptance 1: validator ---


def test_valid_interaction_loads_and_maps_to_runtime_config():
    template = debate_template()
    moderator = next(agent for agent in template.agents if agent.member_id == MODERATOR)
    assert moderator.interaction.participants == (A, B) and moderator.interaction.judge == "requester"
    config = agent_config(moderator, revision=0)
    assert config.interaction == DebateConfig(participants=(A, B), max_rounds=3, stop="consensus_or_max_rounds",
                                              judge="requester")
    # Agent không khai interaction: không có field (snapshot/digest của Template cũ không đổi).
    other = next(agent for agent in template.agents if agent.member_id == A)
    assert "interaction" not in other.model_dump() and "interaction" not in agent_config(other, revision=0).model_dump()


def test_samples_without_interaction_keep_content_shape():
    for name in ("_sample", "_sample_b"):
        for agent in load_template_dir(TEMPLATES / name).model_dump(mode="json")["agents"]:
            assert "interaction" not in agent


def test_judge_defaults_to_requester():
    template = debate_template()
    data = template.agents[0].model_dump()
    data["interaction"].pop("judge")
    assert type(template.agents[0]).model_validate(data).interaction.judge == "requester"


@pytest.mark.parametrize(("changes", "expected"), [
    ({"participants": [A]}, "interaction.participants: tranh luận cần ít nhất 2 participant (đang có 1)"),
    ({"participants": []}, "interaction.participants: tranh luận cần ít nhất 2 participant (đang có 0)"),
    ({"participants": [A, A]}, f"interaction.participants[1]: participant '{A}' khai trùng"),
    ({"participants": [A, MODERATOR]}, "interaction.participants[1]: moderator không tham gia tranh luận của chính mình"),
    ({"participants": [A, "ghost-agent"]}, "interaction.participants[1]: participant 'ghost-agent' không tồn tại"),
    ({"max_rounds": 6}, "interaction.max_rounds: max_rounds 6 phải từ 1 tới CAI_DEBATE_MAX_ROUNDS=5"),
    ({"max_rounds": 0}, "interaction.max_rounds: max_rounds 0 phải từ 1 tới CAI_DEBATE_MAX_ROUNDS=5"),
])
def test_invalid_interaction_is_reported_clearly(changes, expected):
    found = issues(with_interaction(**changes))
    assert any(expected in item and item.startswith(f"agents/{MODERATOR}.yaml") for item in found), found


def test_participant_must_be_a_delegate():
    template = debate_template()
    agents = tuple(agent.model_copy(update={"delegates": (A,)}) if agent.member_id == MODERATOR else agent
                   for agent in template.agents)
    found = issues(template.model_copy(update={"agents": agents}))
    assert f"agents/{MODERATOR}.yaml: interaction.participants[1]: participant '{B}' phải nằm trong delegates của moderator" in found


def test_max_rounds_ceiling_comes_from_env(monkeypatch):
    template = debate_template()  # max_rounds 3 ≤ trần mặc định 5
    monkeypatch.setenv("CAI_DEBATE_MAX_ROUNDS", "2")
    assert any("CAI_DEBATE_MAX_ROUNDS=2" in item for item in issues(template))
    monkeypatch.setenv("CAI_DEBATE_MAX_ROUNDS", "3")
    assert issues(template) == []
    from runtime_config import ConfigurationError
    for bad in ("0", "-1", "abc"):
        monkeypatch.setenv("CAI_DEBATE_MAX_ROUNDS", bad)
        with pytest.raises(ConfigurationError):
            issues(template)


@pytest.mark.parametrize("field, value", [("mode", "swarm"), ("stop", "never"), ("judge", "anyone")])
def test_invalid_enum_values_are_rejected_on_load(tmp_path, field, value):
    import shutil
    target = tmp_path / "_sample_debate"
    shutil.copytree(TEMPLATES / "_sample_debate", target)
    path = target / "agents" / f"{MODERATOR}.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace(
        {"mode": "mode: debate", "stop": "stop: consensus_or_max_rounds", "judge": "judge: requester"}[field],
        f"{field}: {value}"), encoding="utf-8")
    with pytest.raises(TemplateError) as caught:
        load_template_dir(target)
    assert f"agents/{MODERATOR}.yaml: interaction.{field}" in str(caught.value)


def test_runtime_clamps_max_rounds_to_current_ceiling():
    config = agent_config(debate_template().agents[0], revision=0)
    assert debate_config_for(config, 2).max_rounds == 2
    assert debate_config_for(config, 5).max_rounds == 3
    assert debate_config_for(agent_config(debate_template().agents[1], revision=0), 5) is None


def test_interaction_is_pinned_in_snapshot():
    template = debate_template()
    pin = TemplatePin(org_id=template.org_id, version=1, digest=template_digest(template))
    registry = TemplateAgentRegistry(template, pin, REPO / "configs" / "models.json", revisions={},
                                     active_agent_ids={agent.member_id for agent in template.agents})
    snapshot = RuntimeSnapshot.capture(registry, max_output_tokens=100, model_timeout_seconds=10)
    restored = SnapshotAgentRegistry(RuntimeSnapshot.model_validate(json.loads(json.dumps(snapshot.model_dump(mode="json")))))
    assert restored.get(MODERATOR).interaction.participants == (A, B)
    assert restored.get(A).interaction is None


# --- Model port (OpenAI) và model scripted ---


def _decision(**overrides) -> _Decision:
    body = {key: None for key in _Decision.model_fields}
    body |= {"outcome_kind": "final", "summary": "x"} | overrides
    return _Decision.model_validate(body)


def test_openai_decision_maps_debate_outcomes():
    opened = OUTCOME_ADAPTER.validate_python(_to_outcome(_decision(outcome_kind="open_debate", debate_question="Chọn gì?")))
    assert opened.outcome_kind == "open_debate" and opened.question == "Chọn gì?"
    assessed = OUTCOME_ADAPTER.validate_python(_to_outcome(_decision(
        outcome_kind="debate_assessment", consensus=True, agreed_points=["x"], open_points=[])))
    assert assessed.consensus is True and assessed.agreed_points == ["x"]
    summary = OUTCOME_ADAPTER.validate_python(_to_outcome(_decision(
        outcome_kind="debate_summary", agreed_points=[], recommendation="r", conclusion=None, debate_limitations=["l"],
        disputed_points=[{"point": "p", "positions": [{"participant_id": A, "position": "q", "source_refs": ["s"]}]}])))
    assert summary.disputed_points[0].positions[0].source_refs == ["s"] and summary.limitations == ["l"]
    with pytest.raises(Exception):
        OUTCOME_ADAPTER.validate_python(_to_outcome(_decision(outcome_kind="open_debate", debate_question="  ")))


def test_openai_instructions_mention_debate_only_for_moderator():
    template = debate_template()
    pin = TemplatePin(org_id=template.org_id, version=1, digest=template_digest(template))
    registry = TemplateAgentRegistry(template, pin, REPO / "configs" / "models.json", revisions={},
                                     active_agent_ids={agent.member_id for agent in template.agents})
    port = OpenAIModelPort(None, registry, max_output_tokens=100, request_timeout_seconds=10)
    base = ModelContext(run_id="r", agent_id=MODERATOR, phase="act", objective="o", scope_ref="s")
    option = DebateOption(participants=[A, B], max_rounds=3, stop="consensus_or_max_rounds", judge="requester")
    with_option = port._instructions("x", base.model_copy(update={"debate_option": option}))
    assert "open_debate" in with_option
    assert "open_debate" not in port._instructions("x", base)


def debate_context(rounds: int, *, phase="debate_assess", judgments=()) -> ModelContext:
    state = DebateState(question="Câu hỏi?", config=DebateConfig(participants=(A, B), max_rounds=3),
                        rounds=[DebateRound(round=n, arguments=[DebateArgument(participant_id=A, status="succeeded")])
                                for n in range(1, rounds + 1)], judgments=list(judgments))
    return ModelContext(run_id="r", agent_id=MODERATOR, phase=phase, objective="o", scope_ref="s", debate=state)


def test_scripted_model_matches_debate_round_and_fills_debate_tokens(tmp_path):
    script = tmp_path / "debate.json"
    script.write_text(json.dumps({"rules": [
        {"agent": MODERATOR, "phase": "debate_assess", "debate_round": 1,
         "outcome": {"outcome_kind": "debate_assessment", "consensus": False}},
        {"agent": MODERATOR, "phase": "debate_assess", "debate_round": 2,
         "outcome": {"outcome_kind": "debate_assessment", "consensus": True}},
        {"agent": MODERATOR, "phase": "act", "when": ["debate"],
         "outcome": {"outcome_kind": "final", "summary": "Q={debate_question}; J={debate_judgment}"}},
    ]}), encoding="utf-8")
    model = ScriptedModelPort(load_model_script(script), registry=None)
    assert model.decide(debate_context(1)).consensus is False
    assert model.decide(debate_context(2)).consensus is True
    assert model.decide(debate_context(3)).outcome_kind == "failure"  # không rule nào khớp vòng 3
    judged = debate_context(2, phase="act", judgments=[DebateJudgment(
        choice="side", participant_id=A, text="Chọn A", actor_id="u", after_round=2)])
    assert model.decide(judged).summary == f"Q=Câu hỏi?; J=side {A} Chọn A"
