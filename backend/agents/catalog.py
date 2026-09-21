"""Catalog chỉ mô tả capability đã có; không cấp quyền dữ liệu/tool."""
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

TOOL_IDS = ("read_metrics", "retrieve_evidence")


class SkillDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    skill_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    instructions: str = Field(min_length=1, max_length=30000)


def skill_catalog(config_dir: Path) -> dict[str, SkillDefinition]:
    items = [SkillDefinition.model_validate(json.loads(p.read_text(encoding="utf-8")))
             for p in sorted((config_dir / "skills").glob("*.json"))]
    if len({s.skill_id for s in items}) != len(items):
        raise ValueError("skill_id trùng trong catalog")
    return {s.skill_id: s for s in items}


def effective_tools(agent) -> tuple[str, ...]:
    if agent.tool_ids is not None:
        return agent.tool_ids
    # Tương thích seed cũ: leaf specialist có hai port; model/policy chọn tool thực tế.
    return TOOL_IDS if agent.delegation_role == "specialist" and not agent.supervisor_agent_id else ()
