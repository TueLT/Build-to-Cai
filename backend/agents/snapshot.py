"""Cấu hình execution có version, không chứa credentials hoặc quyền đã cache."""
import hashlib
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator, model_serializer

from agents.registry import AgentConfig, AgentRegistry, ModelBinding, UnknownAgent, UnknownModelRef
from domain.canonical import canonical_json


# Phiên bản code graph của harness (Spec 015 §3, Q15.14). Checkpoint LangGraph resume theo tên node nên
# run chỉ chạy tiếp trên đúng phiên bản graph đã pin; đổi cấu trúc graph thì tăng số này. 2 = graph hợp
# nhất (Spec 015); 3 = thêm node tranh luận có điều phối (Spec 019). Snapshot thiếu field (tạo trước Spec
# 015) coi như phiên bản 1.
GRAPH_VERSION = 3


class TemplatePin(BaseModel):
    """Template version mà run pin (Spec 009 §1): run giữ version này tới khi kết thúc."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    org_id: str = Field(min_length=1)
    version: int = Field(ge=1)
    digest: str = Field(min_length=1)


class PinnedSkillFile(BaseModel):
    """File `scripts/`/`assets/` của skill (Spec 063 §3): byte trong kho blob của org theo `sha256`."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    path: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(ge=0)


class PinnedSkillFolder(BaseModel):
    """File kèm của một skill run pin (Spec 063 §3): text (`references/…`) nguyên văn + manifest blob."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    references: dict[str, str] = Field(default_factory=dict)
    files: tuple[PinnedSkillFile, ...] = ()


class RuntimeSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Literal[1] = 1
    context_contract_version: Literal[1]
    agents: tuple[AgentConfig, ...]
    models: dict[str, ModelBinding]
    max_output_tokens: int = Field(gt=0)
    model_timeout_seconds: float = Field(gt=0)
    skills: dict[str, str] = Field(default_factory=dict)
    # Template version run pin. Runtime từ chối snapshot thiếu field này (run tạo trước khi có
    # Template phải tạo request mới); field vẫn optional để đọc được và báo lỗi rõ ràng.
    template: TemplatePin | None = None
    # Phiên bản graph run pin (Spec 015 §3); khác GRAPH_VERSION hiện hành → `graph_version_retired`.
    graph_version: int | None = None
    # Thiết lập của org (Spec 033), chỉ pin khi org ghi đè; thiếu = giá trị env của worker (run cũ giữ nguyên digest).
    max_model_steps: int | None = Field(default=None, gt=0)
    tree_max_model_steps: int | None = Field(default=None, gt=0)
    reasoning_summary: Literal["off", "auto", "detailed"] | None = None
    # Spec 036: budget token (vào + ra) của một run / cả cây và thời gian chạy (giây) của cây; như budget lượt model,
    # chỉ pin khi khác env (thiếu = env của worker).
    max_tokens: int | None = Field(default=None, gt=0)
    tree_max_tokens: int | None = Field(default=None, gt=0)
    tree_max_seconds: int | None = Field(default=None, gt=0)
    # Spec 032 §1: snapshot nội dung corpus nguồn Drive (corpus_id → snapshot_id) run ghim lúc tạo request; corpus Drive
    # không có trong map = chưa nạp (pending) lúc tạo request. Làm mới corpus không đổi nội dung của run đã ghim.
    corpus_snapshots: dict[str, str] = Field(default_factory=dict)
    # Spec 043: giao thức quyết định của model, pin lúc tạo run (run không đổi protocol giữa chừng; run con thừa kế).
    # Chỉ ghi khi `native`; thiếu = `decision` (run tạo trước spec giữ nguyên digest và hành vi).
    model_protocol: Literal["decision", "native"] | None = None
    # Spec 048: quy ước chung của Template (`AGENTS.md`) run pin cùng Template version; đứng trước instructions của mọi
    # agent. Chỉ ghi khi Template có quy ước chung (run/Template cũ giữ nguyên digest).
    shared_instructions: str | None = Field(default=None, min_length=1)
    # Spec 063 §3 (C1): file kèm của skill dạng thư mục (skill_id → text + manifest blob) run pin cùng thân skill. Chỉ ghi
    # khi có skill bind mang file kèm (run/Template cũ giữ nguyên digest).
    skill_files: dict[str, PinnedSkillFolder] = Field(default_factory=dict)
    # Spec 066 §1: ngữ cảnh của việc giao — `fresh` = việc giao mới không mang trao đổi của việc cũ, chỉ tiếp nối khi model
    # đặt `continue_task`. Thiếu (run pin trước spec) = hành vi cũ của Spec 055 Q6/Q19 (tự liên kết + trí nhớ mọi việc
    # đã xong của agent trong hội thoại).
    task_context: Literal["fresh"] | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        value = handler(self)
        for field in ("skills", "template", "graph_version", "max_model_steps", "tree_max_model_steps",
                      "reasoning_summary", "corpus_snapshots", "max_tokens", "tree_max_tokens", "tree_max_seconds",
                      "model_protocol", "shared_instructions", "skill_files", "task_context"):
            if field not in self.model_fields_set:
                value.pop(field, None)
        return value

    @model_validator(mode="after")
    def validate_references(self):
        ids = {agent.agent_id for agent in self.agents}
        if len(ids) != len(self.agents):
            raise ValueError("agent_id trùng trong snapshot")
        if (self.max_model_steps is not None and self.tree_max_model_steps is not None
                and self.tree_max_model_steps < self.max_model_steps):
            raise ValueError("budget cây nhỏ hơn budget một run")
        if (self.max_tokens is not None and self.tree_max_tokens is not None
                and self.tree_max_tokens < self.max_tokens):
            raise ValueError("budget token của cây nhỏ hơn budget token một run")
        for agent in self.agents:
            if not set(agent.skill_ids) <= self.skills.keys():
                raise ValueError("Skill đã chọn không có instructions trong snapshot")
            if agent.model_ref not in self.models:
                raise ValueError("model_ref không có trong snapshot")
            if not set(agent.delegate_agent_ids) <= ids:
                raise ValueError("delegate agent không có trong snapshot")
        return self

    @property
    def version(self) -> str:
        return hashlib.sha256(canonical_json(self.model_dump(mode="json")).encode()).hexdigest()

    @classmethod
    def capture(cls, registry: AgentRegistry, *, max_output_tokens: int, model_timeout_seconds: float,
                model_override: str | None = None, max_model_steps: int | None = None,
                tree_max_model_steps: int | None = None, reasoning_summary: str | None = None,
                max_tokens: int | None = None, tree_max_tokens: int | None = None,
                tree_max_seconds: int | None = None, model_protocol: str | None = None):
        """Thiết lập của org (Spec 033): `model_override` = model_ref áp cho mọi agent thay model riêng; budget lượt model
        và chế độ tóm tắt suy nghĩ chỉ ghi vào snapshot khi khác None (None = worker dùng env). `model_protocol` (Spec
        043) chỉ ghi khi `native`."""
        agents = tuple(sorted(registry.agents().values(), key=lambda item: item.agent_id))
        if model_override is not None:
            agents = tuple(agent.model_copy(update={"model_ref": model_override}) for agent in agents)
        extra = {"skills": registry.skill_instructions()} if hasattr(registry, "skill_instructions") else {}
        folders = registry.skill_folders() if hasattr(registry, "skill_folders") else {}
        if folders:
            extra["skill_files"] = folders
        pin = getattr(registry, "template_pin", None)
        if pin is not None:
            extra["template"] = pin
        for key, value in (("max_model_steps", max_model_steps), ("tree_max_model_steps", tree_max_model_steps),
                           ("reasoning_summary", reasoning_summary), ("max_tokens", max_tokens),
                           ("tree_max_tokens", tree_max_tokens), ("tree_max_seconds", tree_max_seconds)):
            if value is not None:
                extra[key] = value
        if model_protocol not in (None, "decision"):
            extra["model_protocol"] = model_protocol
        corpus_pins = getattr(registry, "corpus_pins", None)
        if corpus_pins:
            extra["corpus_snapshots"] = dict(corpus_pins)
        shared = getattr(registry, "shared_instructions", None)
        if shared:
            extra["shared_instructions"] = shared
        return cls(**extra, graph_version=GRAPH_VERSION, task_context="fresh", context_contract_version=1, agents=agents, models=_pinned_models(registry, agents),
                   max_output_tokens=max_output_tokens, model_timeout_seconds=model_timeout_seconds)


class SnapshotAgentRegistry:
    def __init__(self, snapshot: RuntimeSnapshot):
        # Defensive copy: frozen models không tự đóng băng nested dict.
        self._snapshot = RuntimeSnapshot.model_validate(snapshot.model_dump(mode="json"))

    def agents(self):
        return {agent.agent_id: agent for agent in self._snapshot.agents}

    def get(self, agent_id):
        try:
            return self.agents()[agent_id]
        except KeyError as exc:
            raise UnknownAgent(agent_id) from exc

    def model_binding(self, model_ref):
        try:
            return self._snapshot.models[model_ref]
        except KeyError as exc:
            raise UnknownModelRef(model_ref) from exc

    def binding_for_agent(self, agent_id):
        return self.model_binding(self.get(agent_id).model_ref)

    @property
    def template_pin(self) -> TemplatePin | None:
        return self._snapshot.template

    @property
    def corpus_pins(self) -> dict[str, str]:
        """Snapshot corpus Drive run đã ghim (Spec 032 §1)."""
        return dict(self._snapshot.corpus_snapshots)

    @property
    def shared_instructions(self) -> str:
        """Quy ước chung của Template run đã pin (Spec 048); rỗng khi Template không có `AGENTS.md`."""
        return self._snapshot.shared_instructions or ""

    def skills_for_agent(self, agent_id) -> list[tuple[str, str]]:
        """(skill_id, văn bản) theo thứ tự bind của agent, lấy từ snapshot đã pin của run."""
        return [(key, self._snapshot.skills[key]) for key in self.get(agent_id).skill_ids]

    def skill_folder(self, skill_id: str) -> PinnedSkillFolder | None:
        """File kèm của skill (Spec 063 §3) run đã pin; None = skill không có file kèm (hoặc snapshot cũ)."""
        return self._snapshot.skill_files.get(skill_id)

    def skill_blob_files(self, agent_id) -> list[tuple[str, PinnedSkillFile]]:
        """(skill_id, file) `scripts/`/`assets/` của các skill bind cho agent — mount vào sandbox (`/work/skills/…`)."""
        return [(key, item) for key in self.get(agent_id).skill_ids
                for item in (self._snapshot.skill_files.get(key) or PinnedSkillFolder()).files]


def _pinned_models(registry: AgentRegistry, agents: tuple[AgentConfig, ...]) -> dict[str, ModelBinding]:
    """Model của mọi agent cùng model dự phòng của chúng (Spec 120 §6): run giữ đúng chuỗi dự phòng lúc tạo."""
    models: dict[str, ModelBinding] = {}
    for agent in agents:
        binding = registry.model_binding(agent.model_ref)
        models[agent.model_ref] = binding
        for ref in binding.fallbacks:
            try:
                models.setdefault(ref, registry.model_binding(ref))
            except UnknownModelRef:
                continue
    return models
