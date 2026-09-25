"""Template version → cấu hình runtime hiện có (Spec 009 §1, §2).

Agent member của Template được ánh xạ sang `AgentConfig` để graph/snapshot/editor dùng lại:

| Template            | AgentConfig                          |
| ------------------- | ------------------------------------ |
| member_id           | agent_id                             |
| display_name        | display_name                         |
| position            | role (role chuyên môn, không cấp quyền) |
| responsibilities    | description                          |
| delegation          | delegation_role, delegate_agent_ids  |
| tools / corpora     | tool_ids / corpus_ids                |
| skills              | skill_ids                            |
| reports_to (agent)  | reports_to_agent_id                  |

`supervisor_agent_id` giữ None: field này là cạnh relay specialist → coordinator, không phải tuyến
báo cáo; Template cấm specialist delegate nên không có cạnh relay. Người giám sát
(con người) nằm ở `member_profiles`, không nằm trong AgentConfig.

Skill bind cho agent vào `RuntimeSnapshot.skills` (skill_id → văn bản skill đã dựng) lúc tạo
request, nên run giữ đúng nội dung skill của Template version đã pin.
"""

from pathlib import Path

from agents.registry import AgentConfig, AgentRegistry
from agents.snapshot import TemplatePin
from template.model import AgentMember, Template


def agent_config(member: AgentMember, *, revision: int) -> AgentConfig:
    return AgentConfig(
        agent_id=member.member_id,
        display_name=member.display_name,
        role=member.position,
        description=member.responsibilities,
        delegation_role=member.delegation.role,
        model_ref=member.model_ref,
        delegate_agent_ids=member.delegation.delegates,
        instructions=member.instructions,
        tool_ids=member.tools,
        skill_ids=member.skills,
        config_revision=revision,
        reports_to_agent_id=member.reports_to,
        corpus_ids=member.corpora,
    )


class TemplateAgentRegistry(AgentRegistry):
    """Registry của org: agent lấy từ Template version hiện hành, model từ catalog platform.

    Chỉ gồm agent có principal đang active. `template_pin` được RuntimeSnapshot.capture ghi vào
    snapshot để run giữ đúng version.
    """

    def __init__(
        self,
        template: Template,
        pin: TemplatePin,
        models_file: Path,
        *,
        revisions: dict[str, int],
        active_agent_ids: set[str],
    ) -> None:
        super().__init__(models_file, {
            member.member_id: agent_config(member, revision=revisions.get(member.member_id, 0))
            for member in template.agents
            if member.member_id in active_agent_ids
        })
        self.template = template
        self.template_pin = pin

    def skill_instructions(self) -> dict[str, str]:
        """Skill mà agent trong registry đang bind; snapshot chỉ giữ phần cần cho run."""
        bound = {skill_id for agent in self.agents().values() for skill_id in agent.skill_ids}
        return {skill.skill_id: skill.prompt_text for skill in self.template.skills if skill.skill_id in bound}

    @property
    def skill_catalog(self) -> list[dict[str, str]]:
        """Skill của Template (id, tên, khi nào dùng) để editor cho chọn; không kèm thân."""
        return [{"skill_id": skill.skill_id, "name": skill.name, "description": skill.description}
                for skill in self.template.skills]

    @property
    def tool_catalog(self) -> list[str]:
        """Tool đã binding trong tools.yaml; editor chỉ cho chọn trong tập này."""
        return [tool.tool_id for tool in self.template.tools]
