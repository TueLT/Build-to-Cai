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
