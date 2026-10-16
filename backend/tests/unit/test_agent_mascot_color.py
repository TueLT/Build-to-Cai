"""`mascot_color` của agent: chỉ hiển thị, không khai thì không xuất hiện trong Template (digest cũ giữ nguyên)."""

import pytest
from pydantic import ValidationError

from api.schemas.configuration import AgentSummary, CreateAgentCommand
from tests.template_fixtures import load_template_dir
from template.model import AgentMember
from tests.unit.test_template_loader import TEMPLATES

BASE = dict(member_id="kho-moi", display_name="Kho mới", position="Quản kho", supervisor_role="quan-ly",
            model_ref="model-x", instructions="Làm việc.")


def test_unset_mascot_color_is_not_serialized():
    member = AgentMember(**BASE)
    assert member.mascot_color is None
    assert "mascot_color" not in member.model_dump(mode="json")


def test_chosen_mascot_color_round_trips():
    member = AgentMember(**BASE, mascot_color="teal")
    assert member.model_dump(mode="json")["mascot_color"] == "teal"
    assert AgentMember.model_validate(member.model_dump(mode="json")).mascot_color == "teal"


def test_unknown_mascot_color_is_rejected():
    with pytest.raises(ValidationError):
        AgentMember(**BASE, mascot_color="rainbow")


def test_api_schemas_accept_the_same_palette():
    command = CreateAgentCommand(expected_template_version=1, member_id="kho-moi", display_name="Kho mới",
                                 position="Quản kho", instructions="Làm việc.", supervisor_role="quan-ly",
                                 mascot_color="orange")
    assert command.mascot_color == "orange"
    assert AgentSummary(agent_id="a", name="A", description="", role="r", mascot_color="brown").mascot_color == "brown"
    with pytest.raises(ValidationError):
        AgentSummary(agent_id="a", name="A", description="", role="r", mascot_color="rainbow")


def test_existing_templates_do_not_declare_a_color():
    # Màu chỉ có khi admin chọn: Template mẫu hiện có không bị đổi nội dung vì field mới.
    template = load_template_dir(TEMPLATES / "_sample")
    assert all(agent.mascot_color is None for agent in template.agents)
