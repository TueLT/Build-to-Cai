"""Registry hiệu lực của org: agent từ Template version hiện hành, model từ catalog platform.

Không còn nguồn file (`configs/agents`) hay bundle của config editor cũ: org chưa có Template
raise `TemplateNotConfigured` (Spec 009, Phase F).
"""

from pathlib import Path

from template.repository import load_template_registry
from template.runtime import TemplateAgentRegistry


def effective_registry(engine, config_dir: Path, org_id: str) -> TemplateAgentRegistry:
    """`config_dir` chỉ cấp `models.json` (catalog model của platform)."""
    return load_template_registry(engine, org_id, models_file=Path(config_dir) / "models.json")


def agent_model_binding(engine, config_dir: Path, org_id: str, agent_id: str):
    """Model agent dùng cho request mới: model org chọn (Spec 033) nếu còn trong catalog, không thì model riêng của agent
    trong Template hiện hành."""
    from agents.registry import UnknownModelRef
    from persistence.model_settings import current_model_settings

    registry = effective_registry(engine, config_dir, org_id)
    with engine.connect() as conn:
        override = current_model_settings(conn, org_id).model_ref
    if override is not None:
        try:
            return registry.model_binding(override)
        except UnknownModelRef:
            pass
    return registry.binding_for_agent(agent_id)
