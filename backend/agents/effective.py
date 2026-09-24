"""Nguồn runtime: DB nếu đã lưu; seed file cho installation chưa chỉnh config."""
from sqlalchemy import select

from agents.registry import AgentConfig, FileAgentRegistry
from agents.catalog import skill_catalog
from persistence.schema import agent_config_bundles, principals


class EffectiveAgentRegistry(FileAgentRegistry):
    def __init__(self, engine, config_dir, org_id):
        super().__init__(config_dir / "agents", config_dir / "models.json")
        self._config_dir = config_dir
        with engine.connect() as conn:
            row = conn.execute(select(agent_config_bundles.c.agents).where(
                agent_config_bundles.c.org_id == org_id)).scalar_one_or_none()
            ids = set(conn.execute(select(principals.c.principal_id).where(
                principals.c.org_id == org_id, principals.c.kind == "agent",
                principals.c.status == "active")).scalars())
        self._agents = {key: agent for key, agent in
            ({key: AgentConfig.model_validate(value) for key, value in row.items()} if row is not None
             else super().agents()).items() if key in ids}

    def skill_instructions(self):
        selected = {key for agent in self.agents().values() for key in agent.skill_ids}
        catalog = skill_catalog(self._config_dir)
        return {key: catalog[key].instructions for key in selected}


def effective_registry(engine, config_dir, org_id):
    """Quy tắc chuyển tiếp (Spec 009, tới Phase F): org có Template dùng version hiện hành,
    org chưa có giữ nguồn DB bundle/seed file như trước."""
    from template.repository import load_template_registry

    registry = load_template_registry(engine, org_id, models_file=config_dir / "models.json")
    return registry if registry is not None else EffectiveAgentRegistry(engine, config_dir, org_id)
