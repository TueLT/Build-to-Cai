"""Template version → cấu hình runtime hiện có (Spec 009 §1, §2).

Agent member của Template được ánh xạ sang `AgentConfig` để graph/snapshot/editor dùng lại:

| Template            | AgentConfig                          |
| ------------------- | ------------------------------------ |
| member_id           | agent_id                             |
| display_name        | display_name                         |
| position            | role (role chuyên môn, không cấp quyền) |
| responsibilities    | description                          |
| delegates           | delegate_agent_ids                   |
| tools               | tool_ids (bỏ tool kho tri thức, Spec 176) |
| skills              | skill_ids                            |
| reports_to (agent)  | reports_to_agent_id                  |
| interaction         | interaction (Spec 019, tranh luận)   |

Mọi agent chạy cùng một graph (Spec 015), không còn vai coordinator/specialist. Người giám sát
(con người) nằm ở `member_profiles`, không nằm trong AgentConfig.

Kho tri thức đã tháo (Spec 176): `corpora` của agent và binding `knowledge_*` của Template version cũ vẫn nạp được
nhưng không vào AgentConfig, nên run không có tool kho tri thức và không nạp corpus.

Skill bind cho agent vào `RuntimeSnapshot.skills` (skill_id → văn bản skill đã dựng) lúc tạo
request, nên run giữ đúng nội dung skill của Template version đã pin. Quy ước chung `AGENTS.md` (Spec 048) pin cùng cách
vào `RuntimeSnapshot.shared_instructions`.
"""

from pathlib import Path

from typing import Any

from agents.registry import AgentBudget, AgentConfig, AgentRegistry
from agents.snapshot import TemplatePin
from agents.tool_catalog import BUILTIN_TOOL_DEFINITIONS, RETIRED_TOOL_IDS
from harness.runtime.types import DebateConfig
from knowledge import legacy
from template.connectors import DIRECTORY_REF_PREFIX
from template.model import AgentMember, Template


def tool_views(template: Template) -> list[dict[str, Any]]:
    """Tool đã bind trong `tools.yaml` kèm risk tier (Spec 012 §7) cho UI; không URL, không credential.

    Built-in lấy tier từ định nghĩa chuẩn; tool connector lấy tier Template khai trong binding và mô tả
    của binding (hoặc mô tả server trong manifest đã pin nếu binding không khai). `connector_id` là mục danh mục
    connector (`server_ref: directory:<id>`, Spec 016); None với built-in và `server_ref: env:NAME`.
    """
    manifests = {manifest.tool_id: manifest for manifest in template.tool_manifests}
    views = []
    for binding in template.tools:
        if binding.tool_id in RETIRED_TOOL_IDS and not legacy.WIRED:
            continue  # Spec 176: không gắn được cho agent nữa
        definition = BUILTIN_TOOL_DEFINITIONS.get(binding.tool_id)
        if definition is not None:
            views.append({"tool_id": binding.tool_id, "description": binding.description or definition.description,
                          "connector": binding.connector, "remote_tool": None,
                          "risk_tier": definition.risk_tier.value, "builtin": True, "connector_id": None})
            continue
        manifest = manifests.get(binding.tool_id)
        server_ref = str(binding.params.get("server_ref") or "")
        views.append({"tool_id": binding.tool_id,
                      "description": binding.description or (manifest.description if manifest else ""),
                      "connector": binding.connector, "remote_tool": str(binding.params.get("remote_tool") or "") or None,
                      "risk_tier": str(binding.params.get("risk_tier", "RX")), "builtin": False,
                      "connector_id": server_ref.removeprefix(DIRECTORY_REF_PREFIX)
                      if server_ref.startswith(DIRECTORY_REF_PREFIX) else None})
    return views


def agent_config(member: AgentMember, *, revision: int) -> AgentConfig:
    return AgentConfig(
        agent_id=member.member_id,
        display_name=member.display_name,
        role=member.position,
        description=member.responsibilities,
        model_ref=member.model_ref,
        delegate_agent_ids=member.delegates,
        instructions=member.instructions,
        tool_ids=member.tools if legacy.WIRED else tuple(tool for tool in member.tools if tool not in RETIRED_TOOL_IDS),
        skill_ids=member.skills,
        config_revision=revision,
        reports_to_agent_id=member.reports_to,
        corpus_ids=member.corpora if legacy.WIRED else (),
        **({"disabled": True} if member.disabled else {}),
        **({"interaction": DebateConfig(participants=member.interaction.participants,
                                        max_rounds=member.interaction.max_rounds, stop=member.interaction.stop,
                                        judge=member.interaction.judge)} if member.interaction else {}),
        **({"budget": AgentBudget(**member.budget.model_dump())} if member.budget else {}),
        **({"reasoning_effort": member.reasoning_effort} if member.reasoning_effort else {}),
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
        corpus_pins: dict[str, str] | None = None,
    ) -> None:
        super().__init__(models_file, {
            member.member_id: agent_config(member, revision=revisions.get(member.member_id, 0))
            for member in template.agents
            if member.member_id in active_agent_ids
        })
        self.template = template
        self.template_pin = pin
        # Spec 032 §1: snapshot hiện hành của corpus Drive; RuntimeSnapshot.capture ghim vào run.
        self.corpus_pins: dict[str, str] = dict(corpus_pins or {})

    @property
    def shared_instructions(self) -> str:
        """Quy ước chung của Template (`AGENTS.md`, Spec 048); RuntimeSnapshot.capture pin vào run."""
        return self.template.shared_instructions

    def skill_instructions(self) -> dict[str, str]:
        """Skill mà agent trong registry đang bind; snapshot chỉ giữ phần cần cho run."""
        bound = {skill_id for agent in self.agents().values() for skill_id in agent.skill_ids}
        return {skill.skill_id: skill.prompt_text for skill in self.template.skills if skill.skill_id in bound}

    def skill_folders(self) -> dict[str, dict]:
        """Spec 063 §3: file kèm (text + manifest blob) của skill đang bind có file kèm; snapshot pin cùng thân skill."""
        bound = {skill_id for agent in self.agents().values() for skill_id in agent.skill_ids}
        return {skill.skill_id: {"references": dict(skill.references),
                                 "files": [item.model_dump(mode="json") for item in skill.files]}
                for skill in self.template.skills
                if skill.skill_id in bound and (skill.references or skill.files)}

    @property
    def skill_catalog(self) -> list[dict[str, str]]:
        """Skill của Template (id, tên, khi nào dùng) để editor cho chọn; không kèm thân."""
        return [{"skill_id": skill.skill_id, "name": skill.name, "description": skill.description}
                for skill in self.template.skills]

    @property
    def tool_catalog(self) -> list[str]:
        """Tool đã binding trong tools.yaml mà editor cho gắn vào `tools` của agent.

        Spec 091 §2: gồm cả tool connector ghi (W/X) — gắn vào agent là effect ngầm, agent đề xuất và chờ duyệt, không gọi
        trực tiếp. Tool built-in gọi trực tiếp được mọi tier — kể cả `memory` (F16) vì chỉ ghi vào kho riêng của agent.
        """
        return [view["tool_id"] for view in tool_views(self.template)]

    @property
    def tool_options(self) -> list[dict[str, Any]]:
        """Chi tiết của `tool_catalog` (cùng thứ tự) cho editor: mô tả, connector, risk tier (W/X của connector = cần
        duyệt)."""
        return [{key: view[key] for key in ("tool_id", "description", "connector", "risk_tier")}
                for view in tool_views(self.template)]
