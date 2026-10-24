"""Cấu hình agent của runtime và model catalog của platform (`configs/models.json`).

Agent lấy từ Template version hiện hành (`template.runtime.TemplateAgentRegistry`, Spec 009 §1);
không còn nguồn file `configs/agents`. `config_version` tính từ nội dung nên run pin được đúng
phiên bản đang chạy.
"""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from domain.canonical import canonical_json
from harness.runtime.types import DebateConfig


# Spec 120: `openai` = Responses API; `anthropic` = Messages API; `openai_compatible` = endpoint tương thích OpenAI khai
# trong khối `endpoints` của catalog (vLLM, Ollama, model tự host).
ModelProvider = Literal["openai", "anthropic", "openai_compatible"]
PROVIDERS: tuple[str, ...] = ("openai", "anthropic", "openai_compatible")


class ModelEndpoint(BaseModel):
    """Endpoint tương thích OpenAI (Spec 120 §5) trong khối `endpoints` của `configs/models.json`. Khóa không nằm trong
    file: `api_key_env` là tên biến môi trường của worker (bỏ trống = endpoint không cần khóa)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    base_url: str = Field(pattern=r"^https?://")
    api: Literal["chat_completions", "responses"] = "chat_completions"
    api_key_env: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]*$")
    note: str | None = None


class ModelBinding(BaseModel):
    """Model đã pin trong catalog; agent chỉ tham chiếu qua model_ref."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: ModelProvider
    model: str = Field(min_length=1)
    note: str | None = None
    # Spec 026: model nhận ảnh làm input. None/không khai = có (model OpenAI hiện dùng đều nhận ảnh); `false` → ảnh
    # đính kèm chỉ còn metadata kèm ghi chú hạn chế.
    image_input: bool | None = None
    # AB-19: mức suy nghĩ của reasoning model (Responses API `reasoning.effort`). None/không khai = mặc định của provider
    # (không gửi tham số). Model từ chối tham số thì port gọi lại không có nó và nhớ theo model.
    reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = None
    # Spec 055 §7: cửa sổ context của model (token, theo tài liệu của provider) — ngưỡng tóm tắt hội thoại tính theo %
    # của số này; `max_input_tokens` là trần input thật (provider tách phần output khỏi cửa sổ), dùng cho lỗi
    # `history_too_long`. None/không khai = không biết: không tóm tắt, history theo trần cũ.
    context_window_tokens: int | None = Field(default=None, gt=0)
    max_input_tokens: int | None = Field(default=None, gt=0)
    # Spec 120 §5: tên endpoint trong khối `endpoints` (chỉ và bắt buộc với `openai_compatible`).
    endpoint: str | None = Field(default=None, min_length=1)
    # Spec 120 §6: model_ref dự phòng theo thứ tự, dùng khi model này không gọi được (hết retry, khóa/model không dùng
    # được, mạch mở). Chỉ một tầng: dự phòng của model dự phòng không được dùng.
    fallbacks: tuple[str, ...] = ()
    # Spec 170 (step 5): công cụ computer use gốc của provider (`native`) hay bộ function của platform (`functions`).
    # None = `functions`.
    computer_tool: Literal["native", "functions"] | None = None

    @model_validator(mode="after")
    def _check_endpoint(self):
        if (self.provider == "openai_compatible") != (self.endpoint is not None):
            raise ValueError("endpoint chỉ khai (và bắt buộc) với provider openai_compatible")
        if len(set(self.fallbacks)) != len(self.fallbacks):
            raise ValueError("fallbacks trùng model_ref")
        return self

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        # Không khai thì không ghi, để snapshot run đã pin (và digest) không đổi.
        value = handler(self)
        for key in ("image_input", "reasoning_effort", "context_window_tokens", "max_input_tokens", "endpoint",
                    "computer_tool"):
            if getattr(self, key) is None:
                value.pop(key, None)
        if not self.fallbacks:
            value.pop("fallbacks", None)
        return value

    @property
    def route_key(self) -> str:
        """Định danh model theo provider (`provider/model`, kèm endpoint): bucket, mạch và transcript theo khóa này."""
        if self.provider == "openai_compatible":
            return f"{self.provider}:{self.endpoint}/{self.model}"
        return f"{self.provider}/{self.model}"


class AgentBudget(BaseModel):
    """Budget riêng của agent do Template khai (Spec 036, Spec 170 §13): trần một run của agent này thay trần chung (nâng
    hoặc hạ), trong trần platform; trường không khai dùng trần mặc định của agent (`agents.run_limits`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_model_steps: int | None = Field(default=None, gt=0)
    max_tokens: int | None = Field(default=None, gt=0)

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        value = handler(self)
        return {key: item for key, item in value.items() if item is not None}


class AgentConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    role: str
    model_ref: str = Field(min_length=1)
    # Agent được giao việc (Spec 015): mọi agent chạy cùng một graph, không còn vai coordinator/specialist.
    delegate_agent_ids: tuple[str, ...] = ()
    instructions: str = Field(min_length=1)
    description: str = ""
    # None (chỉ khi dựng tay trong test) = không có tool nào.
    tool_ids: tuple[str, ...] | None = None
    skill_ids: tuple[str, ...] = ()
    config_revision: int = 0
    # Tuyến báo cáo (member) và corpus được bind của agent trong Template.
    reports_to_agent_id: str | None = None
    corpus_ids: tuple[str, ...] = ()
    # Spec 014: agent bị tắt vẫn nằm trong snapshot (cha còn khai trong delegates) nhưng không nhận việc mới.
    disabled: bool = False
    # Spec 019: `interaction` (tranh luận) của agent moderator, pin trong snapshot của run.
    interaction: DebateConfig | None = None
    # Spec 036, Spec 170 §13: budget một run riêng của agent (Template `budget`), nâng hoặc hạ tới trần platform.
    budget: AgentBudget | None = None
    # Legacy (Spec 042, trước sửa đổi 10/10/2026 của Spec 062): khối `planning` của snapshot đã pin trước đó, giữ nguyên
    # để snapshot cũ còn đọc được và khớp version (không backfill); Template không còn sinh field này. Agent lập kế hoạch
    # được khi bind built-in tool `plan_update` (`runner.plan_policy_for`).
    planning: dict[str, Any] | None = None
    # Spec 054 §8: mức suy nghĩ riêng của agent (Template `reasoning_effort`), pin trong snapshot của run; ghi đè
    # `reasoning_effort` của mục catalog. None = theo catalog.
    reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        value = handler(self)
        # Field không khai thì không ghi (snapshot gọn, digest ổn định).
        for field in ("description", "tool_ids", "skill_ids", "config_revision", "reports_to_agent_id", "corpus_ids",
                      "disabled", "interaction", "budget", "planning", "reasoning_effort"):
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


class AgentRegistry:
    """Agent đã resolve + model catalog; lớp con cấp agent (Template), catalog đọc lazy từ file."""

    def __init__(self, models_file: Path, agents: Mapping[str, AgentConfig] | None = None) -> None:
        self._models_file = models_file
        self._agents: dict[str, AgentConfig] = dict(agents or {})
        self._models: dict[str, ModelBinding] | None = None
        self._endpoints: dict[str, ModelEndpoint] = {}

    def agents(self) -> dict[str, AgentConfig]:
        return self._agents

    def get(self, agent_id: str) -> AgentConfig:
        try:
            return self.agents()[agent_id]
        except KeyError as exc:
            raise UnknownAgent(agent_id) from exc

    def _load(self) -> dict[str, ModelBinding]:
        if self._models is None:
            models, endpoints = load_catalog(self._models_file)
            self._endpoints = endpoints
            self._models = models
        return self._models

    def model_binding(self, model_ref: str) -> ModelBinding:
        try:
            return self._load()[model_ref]
        except KeyError as exc:
            raise UnknownModelRef(model_ref) from exc

    def endpoints(self) -> dict[str, ModelEndpoint]:
        self._load()
        return dict(self._endpoints)

    def binding_for_agent(self, agent_id: str) -> ModelBinding:
        return self.model_binding(self.get(agent_id).model_ref)


def load_catalog(models_file: Path) -> tuple[dict[str, ModelBinding], dict[str, ModelEndpoint]]:
    """Khối `models` và `endpoints` của catalog; kiểm endpoint và model dự phòng tham chiếu đúng mục có trong file."""
    raw = json.loads(models_file.read_text(encoding="utf-8"))
    endpoints = {key: ModelEndpoint.model_validate(value) for key, value in (raw.get("endpoints") or {}).items()}
    models = {key: ModelBinding.model_validate(value) for key, value in raw["models"].items()}
    for ref, binding in models.items():
        if binding.endpoint is not None and binding.endpoint not in endpoints:
            raise ValueError(f"models.json: {ref} dùng endpoint không có trong khối endpoints: {binding.endpoint}")
        for fallback in binding.fallbacks:
            if fallback == ref or fallback not in models:
                raise ValueError(f"models.json: {ref} có model dự phòng không hợp lệ: {fallback}")
    return models, endpoints


def fallback_chain(registry: Any, model_ref: str) -> list[tuple[str, ModelBinding]]:
    """[model chính, *dự phòng] của `model_ref`; dự phòng không còn trong catalog/snapshot thì bỏ qua."""
    primary = registry.model_binding(model_ref)
    chain = [(model_ref, primary)]
    for ref in primary.fallbacks:
        try:
            chain.append((ref, registry.model_binding(ref)))
        except UnknownModelRef:
            continue
    return chain
