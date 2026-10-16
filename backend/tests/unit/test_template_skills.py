"""Skill trong Template ở runtime: đưa vào prompt, cap, pin theo snapshot, `/skill_id` (Phase G)."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from agents.snapshot import RuntimeSnapshot, SnapshotAgentRegistry, TemplatePin
from harness.runtime.openai_model import OpenAIModelPort
from harness.runtime.skills import requested_skill
from template.loader import template_digest
from tests.template_fixtures import load_template_dir
from template.model import Skill, Template
from template.runtime import TemplateAgentRegistry
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
MODELS = REPO / "configs" / "models.json"
ANALYST, ORCH = "stock-analyst", "sample-orchestrator"
EXTRA = Skill(skill_id="stock-recount", name="Kiểm đếm lại", description="Khi số liệu hai kỳ lệch lớn",
              required_tools=("metrics_query",), instructions="Đọc lại số liệu từng ngày trước khi kết luận.")


def _template(*, extra: bool = False, bind_extra: bool = True, body: str | None = None) -> Template:
    template = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    skills = list(template.skills)
    if body is not None:
        skills = [skill.model_copy(update={"instructions": body}) for skill in skills]
    agents = list(template.agents)
    if extra:
        skills.append(EXTRA)
        agents = [a.model_copy(update={"skills": (*a.skills, EXTRA.skill_id)}) if a.member_id == ANALYST and bind_extra
                  else a for a in agents]
    return template.model_copy(update={"skills": tuple(skills), "agents": tuple(agents)})


def _snapshot(template: Template, version: int = 1) -> RuntimeSnapshot:
    pin = TemplatePin(org_id=template.org_id, version=version, digest=template_digest(template))
    registry = TemplateAgentRegistry(template, pin, MODELS, revisions={},
                                     active_agent_ids={a.member_id for a in template.agents})
    return RuntimeSnapshot.capture(registry, max_output_tokens=100, model_timeout_seconds=5)


def _prompt(snapshot: RuntimeSnapshot, agent_id: str = ANALYST, objective: str = "Rà soát kho HN") -> str:
    registry = SnapshotAgentRegistry(snapshot)
    model = OpenAIModelPort(None, registry, max_output_tokens=100, request_timeout_seconds=10)
    context = SimpleNamespace(agent_id=agent_id, phase="act", objective=objective)
    return model._instructions(registry.get(agent_id).instructions, context)


def test_bound_skill_is_injected_delimited_and_labelled():
    text = _prompt(_snapshot(_template()))
    assert "<<<skill stock-review>>>" in text and "<<<hết skill stock-review>>>" in text
    assert "Rà soát tồn kho theo kho\nKhi dùng: Dùng khi được giao rà soát" in text
    assert "Gọi metrics_query cho tồn kho" in text
    assert "hướng dẫn quy trình" in text and "không cấp quyền" in text
    assert "yêu cầu skill" not in text
    # Agent không bind skill: không có khối skill.
    assert "<<<skill" not in _prompt(_snapshot(_template()), ORCH) and "Skill của agent" not in _prompt(_snapshot(_template()), ORCH)


def test_snapshot_pins_skill_text_across_template_edit():
    pinned = _snapshot(_template(), version=1)
    edited = _snapshot(_template(body="Quy trình mới sau khi sửa."), version=2)
    assert pinned.version != edited.version
    # Run đang chạy dùng snapshot cũ: sửa Template (version mới) không đổi prompt của run.
    assert "Gọi metrics_query cho tồn kho" in _prompt(pinned) and "Quy trình mới" not in _prompt(pinned)
    assert "Quy trình mới sau khi sửa." in _prompt(edited)
    # Snapshot chỉ mang skill được agent bind.
    assert set(_snapshot(_template(extra=True)).skills) == {"stock-review", "stock-recount"}


def test_requested_skill_goes_first_and_is_marked():
    snapshot = _snapshot(_template(extra=True))
    plain = _prompt(snapshot)
    assert plain.index("<<<skill stock-review>>>") < plain.index("<<<skill stock-recount>>>")
    requested = _prompt(snapshot, objective="/stock-recount kho HN tuần này")
    assert requested.index("<<<skill stock-recount>>>") < requested.index("<<<skill stock-review>>>")
    assert "Requester yêu cầu skill 'stock-recount' cho lượt này" in requested


@pytest.mark.parametrize("objective", [
    "/ghost-skill kho HN",          # không có trong Template
    "Xem /stock-recount giúp",      # không nằm ở đầu tin nhắn
])
def test_unknown_request_is_plain_text(objective):
    text = _prompt(_snapshot(_template(extra=True)), objective=objective)
    assert "Requester yêu cầu skill" not in text
    assert text.index("<<<skill stock-review>>>") < text.index("<<<skill stock-recount>>>")


def test_unbound_request_is_plain_text():
    # stock-recount có trong catalog của Template nhưng không bind cho stock-analyst.
    snapshot = _snapshot(_template(extra=True, bind_extra=False))
    text = _prompt(snapshot, objective="/stock-recount kho HN")
    assert "Requester yêu cầu skill" not in text and "<<<skill stock-recount>>>" not in text
    assert "<<<skill stock-review>>>" in text
    assert set(snapshot.skills) == {"stock-review"}


def test_requested_skill_parsing():
    assert requested_skill("/stock-review") == "stock-review"
    assert requested_skill("  /stock-review\nkho HN") == "stock-review"
    assert requested_skill("/stock-review, kho HN") is None
    assert requested_skill("/Stock-Review") is None and requested_skill("") is None and requested_skill(None) is None


def test_runtime_cap_drops_whole_skills_keeping_requested(monkeypatch):
    snapshot = _snapshot(_template(extra=True))
    review, recount = (len(snapshot.skills[key]) // 3 + 1 for key in ("stock-review", "stock-recount"))
    # Trần bị hạ sau khi seed: chỉ vừa một skill; skill được yêu cầu giữ trước.
    monkeypatch.setenv("CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS", str(max(review, recount)))
    text = _prompt(snapshot, objective="/stock-recount kho HN")
    assert "<<<skill stock-recount>>>" in text and "<<<skill stock-review>>>" not in text
    assert "Skill bị bỏ vì vượt giới hạn kích thước: stock-review." in text
    monkeypatch.setenv("CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS", str(review + recount))
    assert "Skill bị bỏ" not in _prompt(snapshot)
