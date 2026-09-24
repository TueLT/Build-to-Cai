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
| reports_to (agent)  | reports_to_agent_id                  |

`supervisor_agent_id` giữ None: ở runtime legacy field này là cạnh relay specialist → coordinator,
không phải tuyến báo cáo; Template cấm specialist delegate nên không có cạnh relay. Người giám sát
(con người) nằm ở `member_profiles`, không nằm trong AgentConfig.
"""

from pathlib import Path

from agents.registry import AgentConfig, FileAgentRegistry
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
        skill_ids=(),
        config_revision=revision,
        reports_to_agent_id=member.reports_to,
        corpus_ids=member.corpora,
    )


class TemplateAgentRegistry(FileAgentRegistry):
    """Registry của org dùng Template: agent lấy từ version hiện hành, model từ catalog platform.

    Chỉ gồm agent có principal đang active (giống EffectiveAgentRegistry). `template_pin` được
    RuntimeSnapshot.capture ghi vào snapshot để run giữ đúng version.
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
        super().__init__(models_file.parent / "agents", models_file)
        self.template = template
        self.template_pin = pin
        self._agents = {
            member.member_id: agent_config(member, revision=revisions.get(member.member_id, 0))
            for member in template.agents
            if member.member_id in active_agent_ids
        }

    def skill_instructions(self) -> dict[str, str]:
        # Template chưa có skill catalog; editor từ chối skill cho org Template.
        return {}

    @property
    def tool_catalog(self) -> list[str]:
        """Tool đã binding trong tools.yaml; editor chỉ cho chọn trong tập này."""
        return [tool.tool_id for tool in self.template.tools]
