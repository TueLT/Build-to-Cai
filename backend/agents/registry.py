"""Agent registry đọc từ `configs/agents/*.json` và model catalog `configs/models.json`.

Tuần 1 giữ cấu hình trong repo để review qua PR; API cấu hình (Spec 007) sẽ thay nguồn này.
`config_version` tính từ nội dung nên run pin được đúng phiên bản đang chạy.
"""

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer

from domain.canonical import canonical_json


class ModelBinding(BaseModel):
    """Model đã pin trong catalog; agent chỉ tham chiếu qua model_ref."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: Literal["openai"]
    model: str = Field(min_length=1)
    note: str | None = None


class AgentConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    role: str
    delegation_role: Literal["coordinator", "specialist"]
    model_ref: str = Field(min_length=1)
    delegate_agent_ids: tuple[str, ...] = ()
    supervisor_agent_id: str | None = None
    instructions: str = Field(min_length=1)
    description: str = ""
    tool_ids: tuple[str, ...] | None = None
    skill_ids: tuple[str, ...] = ()
    config_revision: int = 0
    # Chỉ agent từ Template: tuyến báo cáo (member) và corpus được bind (dùng ở Phase D).
    # Khác `supervisor_agent_id` (cạnh relay specialist → coordinator của runtime legacy).
    reports_to_agent_id: str | None = None
    corpus_ids: tuple[str, ...] = ()

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        value = handler(self)
        # Giữ digest của snapshot cũ trước khi thêm các field editor.
        for field in ("description", "tool_ids", "skill_ids", "config_revision", "reports_to_agent_id", "corpus_ids"):
            if field not in self.model_fields_set:
                value.pop(field, None)
        return value

    @property
    def config_version(self) -> str:
        return hashlib.sha256(canonical_json(self.model_dump(mode="json")).encode("utf-8")).hexdigest()[:16]


class UnknownAgent(LookupError):
    pass


class UnknownModelRef(LookupError):
    pass


class FileAgentRegistry:
    def __init__(self, agents_dir: Path, models_file: Path) -> None:
        self._agents_dir = agents_dir
        self._models_file = models_file
        self._agents: dict[str, AgentConfig] | None = None
        self._models: dict[str, ModelBinding] | None = None

    def agents(self) -> dict[str, AgentConfig]:
        if self._agents is None:
            configs = [
                AgentConfig.model_validate(json.loads(path.read_text(encoding="utf-8")))
                for path in sorted(self._agents_dir.glob("*.json"))
            ]
            self._agents = {config.agent_id: config for config in configs}
        return self._agents

    def get(self, agent_id: str) -> AgentConfig:
        try:
            return self.agents()[agent_id]
        except KeyError as exc:
            raise UnknownAgent(agent_id) from exc

    def model_binding(self, model_ref: str) -> ModelBinding:
        if self._models is None:
            raw = json.loads(self._models_file.read_text(encoding="utf-8"))
            self._models = {key: ModelBinding.model_validate(value) for key, value in raw["models"].items()}
        try:
            return self._models[model_ref]
        except KeyError as exc:
            raise UnknownModelRef(model_ref) from exc

    def binding_for_agent(self, agent_id: str) -> ModelBinding:
        return self.model_binding(self.get(agent_id).model_ref)
