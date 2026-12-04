"""Dựng harness thật từ cấu hình và chạy worker: `python -m harness.coordination.runner`.

Worker cũng là nơi chạy outbox dispatcher: mỗi lượt gán delivery_seq cho event đã commit để
SSE replay có thứ tự bền (Spec 003 §6).

Nhiều process worker chạy song song được (Spec 029 §1, `CAI_WORKER_COUNT` của `npm run dev:all`): claim/reclaim/
resume dùng khóa hàng + lease, routine tick khóa hàng routine (`SKIP LOCKED`), outbox khóa advisory theo
transaction. Việc định kỳ còn lại (dọn sandbox trên provider, proposal hết hạn, retire graph version) chỉ chạy ở worker
leader (`persistence.leader.WorkerLeader`, advisory lock phiên PostgreSQL).

Mọi thông số vận hành (budget, timeout, nhịp poll, hạn approval, lô outbox) đọc từ biến môi trường và
giá trị khởi điểm tại .env.example; thiếu/sai config thì dừng khởi động.
"""

import contextvars
import logging
import os
import signal
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from openai import OpenAI
from sqlalchemy import select
from governance.auth.actions import Action, ResourceType
from env_registry import warn_removed
from governance.crypto import envelope_from_env
from persistence import connector_consents as consents
from persistence.connector_modes import mode_reader
from persistence.orgs import root_org
from persistence.provider_keys import CACHE_SECONDS, ProviderKeyring
from persistence.usage_ledger import UsageLedger
from persistence.schema import role_memberships, runs

from runtime_config import (
    DEFAULT_RUN_MAX_TOKENS, DEFAULT_RUN_TREE_MAX_MODEL_STEPS, DEFAULT_RUN_TREE_MAX_SECONDS, DEFAULT_RUN_TREE_MAX_TOKENS,
    DEFAULT_RUN_TREE_RESERVE_STEPS, DEFAULT_RUN_TREE_RESERVE_TOKENS, ConfigurationError, answer_streaming_enabled,
    apply_tracing_policy, deployment_environment, org_deletion_grace_days, org_export_retention_days, org_requests_per_hour, positive_number, run_budgets_from_env, token_time_budgets_from_env,
    tree_reserve_from_env, cached_input_weight, context_policy_from_env, DEFAULT_BUDGET_CACHED_INPUT_WEIGHT,
    DEFAULT_CONTEXT_CHILD_EVIDENCE_CHARS, DEFAULT_CONTEXT_CLEAR_TRIGGER_CHARS, DEFAULT_CONTEXT_KEEP_TOOL_RESULTS,
    reasoning_summary_max_chars, reasoning_summary_mode, model_protocol, DEFAULT_MODEL_PROTOCOL,
    upload_table_preview_rows, RetrievalSettings, retrieval_settings, ProviderRetrySettings, provider_retry_settings,
    history_compaction_enabled, AgentLimitCeilings, agent_limit_ceilings_from_env, scripted_approval_reviewer,
    notify_interval_seconds,
)

from agents.effective import agent_model_binding, effective_registry
from agents.catalog import effective_tools
from agents.registry import AgentRegistry, UnknownModelRef, fallback_chain
from agents.run_limits import agent_run_limits, widened_tree
from agents.snapshot import GRAPH_VERSION, RuntimeSnapshot, SnapshotAgentRegistry
from persistence.run_configs import (
    GraphVersionRetired, MissingRunConfiguration, PgPinnedRunStore, PgTreeBudget, load_snapshot,
)
from harness.coordination.approval_mode import PgApprovalModes
from harness.coordination.approval_classifier import (
    APPROVAL_CLASSIFIER_MODEL_REF, OpenAIApprovalClassifier, RuleOnlyApprovalClassifier,
)
from harness.coordination.graphs import ProviderBackoff, build_agent_graph, recursion_limit_for
from harness.coordination.orchestrator import Coordinator, InvalidRunState
from harness.coordination.worker import DEFAULT_MAX_ATTEMPTS, DEFAULT_RETRY_BACKOFF_SECONDS, Worker
from observability.logs import configure_logging
from observability.otel import mark_idle, setup_tracing, shutdown_tracing, stage_span
from observability.worker_vitals import WorkerVitals
from mailer.backends import backend_from_env as email_backend_from_env
from mailer.outbox import EmailDispatcher, outbox_metrics
from notify.dispatcher import dispatcher_from_env
from harness.runtime.access_needs import access_question
from harness.runtime.attachments import AttachmentContextModel, FileReader
from harness.runtime.budget import TreeLimits
from harness.runtime.context_window import ContextPolicy
from harness.runtime.context_access import AuthorizedContextModel
from harness.runtime.context_build import ContextBuildBoundary, ContextBuildModel
from harness.runtime.corpus_context import CorpusContextModel
from harness.runtime.delegate_context import DelegateContextModel
from harness.runtime.member_context import MemberContextModel
from harness.runtime.memory_context import MemoryContextModel
from harness.runtime.metering import MeteredClient, Meter, Purpose
from harness.runtime.openai_model import OpenAIModelPort
from harness.runtime.planning import PLAN_TOOL_ID, PlanPolicy
from harness.runtime.pricing import load_prices
from harness.runtime.provider_errors import TransientPolicy, anthropic_client, compatible_client, model_client
from harness.runtime.providers import ProviderRouter
from harness.runtime.rate_limit import RateLimiter
from harness.runtime.sandbox.agentcore_backend import AgentCoreExecBackend, agentcore_client
from harness.runtime.sandbox.config import AGENTCORE, SandboxSettings, sandbox_settings
from harness.runtime.sandbox.docker_backend import DockerExecBackend
from harness.runtime.sandbox.exec_runtime import SandboxExecRuntime
from harness.runtime.sandbox.openai_backend import OpenAICodeInterpreterBackend
from harness.runtime.conversation_files import ConversationFilesContextModel, ConversationFilesTool
from harness.runtime.computer_tool import ComputerToolPort
from computer.executor import ComputerExecutor
from computer.service import IMAGE_REF_PREFIX, ComputerSessions
from computer.settings import computer_settings
from harness.runtime.skills import SkillLoader
from persistence.blobs import default_blob_store
from harness.runtime.sandbox.exec_runtime import SandboxExecRuntime, SkillSandbox
from harness.runtime.types import (
    COMPUTER_TOOL_IDS, NOTIFY_TOOL_ID, PLATFORM_QUERY_TOOL_IDS, ROUTINE_LIST_TOOL_ID, ROUTINE_WRITE_TOOL_IDS, TEMPLATE_UPDATE_TOOL_ID,
)
from task_services.agent_routines import NotifyToolPort, RoutineToolPort, routine_effect_caller
from task_services.ticket_tools import TicketToolPort, template_update_effect_caller
from task_services.usage import UsageAlerts, UsageGate
from harness.runtime.types import (
    FILES_READ_TOOL_ID, FILES_TOOL_IDS, KNOWLEDGE_TOOL_IDS, LOAD_SKILL_TOOL_ID, MEETING_TOOL_ID, METRICS_TOOL_ID,
    SANDBOX_TOOL_ID, TEMPLATE_CHANGE_TOOL_ID, files_tool_id, parse_artifact_header,
)
from harness.runtime.artifact_data import CardSource, TemplateCard
from harness.runtime.sandbox.runtime import SandboxRuntime
from harness.runtime.scripted_model import ScriptError, ScriptedModelPort, load_model_script
from harness.runtime.source_handles import SourceHandleModel
from harness.runtime.tool_context import ToolContextModel
from integrations.google_drive import drive_loader_from_env
from integrations.mcp_client import McpSettings
from integrations.mcp_gateway import McpToolGateway
from integrations.meeting_time import meeting_time_port
from task_services.task_join import PgTaskJoin
from task_services.task_context import PgTaskContext, task_messages_limit
from task_services.template_changes import TemplateChangeToolPort
from integrations.source_registry import TemplateSources
from knowledge import legacy
from knowledge.embedding import OpenAIEmbedder, embedding_client, load_embedding_config
from knowledge.retrieval import RetrievalPipeline, openai_reranker
from memory.model import MemorySettings
from memory.port import memory_tool_port
from memory.service import MemoryService, memory_prompt_block
from observability.factory import tracer_from_env
from observability.tracing import NOOP_TRACER, AnyTracer
from persistence.answer_stream import PgAnswerStream
from persistence.approvals import PgApprovalStore, PgProposalRecorder
from persistence.auto_approvals import PgAutoApprover, requester_texts
from persistence.audit import PgToolCallAudit
from persistence.blobs import BlobGarbageCollector, default_blob_store
from persistence.org_deletion import retry_connector_forgets, run_next_purge
from persistence.org_settings import install as install_org_settings
from persistence.org_export import expire_exports, run_next_export
from persistence.checkpoint import postgres_checkpointer
from persistence.conversation_files import PgRunAttachments
from persistence.debates import PgDebateStore
from persistence.plans import PgPlanPort, PgPlanStore
from persistence.request_waits import PgPauseGate
from persistence.run_steering import PgRunSteering, pending_guidance_ancestor
from persistence.db import create_engine_from_env, database_url, require_rls_role
from persistence.tenancy import in_current_scope
from persistence.effect import PgEffectPort, ToolEffectCall
from persistence.effect_gates import PolicyEffectGates
from persistence.leader import WorkerLeader
from persistence.harness_stores import PgAssignmentStore, PgRunStore
from persistence.model_settings import EnvDefaults, current_model_settings
from persistence.model_rate_limits import PgModelRateLimiter
from persistence.outbox import OutboxDispatcher
from persistence.run_activity import PgRunActivity
from persistence.sandbox import PgRunConversationFiles, PgSandboxStore, SandboxCleaner, run_tree_files
from persistence.source_handles import PgSourceHandleStore
from persistence.tool_memos import PgToolMemos, purge_finished_memos
from persistence.tasks import PgInvestigationTaskSink
from task_services.human_tasks import PgHumanAssignmentPort
from task_services.platform import PlatformServices, Denied
from task_services.routines import RoutineServices
from task_services.task_result_turns import TaskResultTurns
from task_services.rooms import PgMemberQuestions
from template.effects import PgEffectCatalog, evidence_rules_for, template_version
from template.repository import disabled_agent_ids, policy_repository
from template.validate import agent_skills_max_tokens, debate_max_rounds

logger = logging.getLogger("cai.worker")
REPO_ROOT = Path(__file__).resolve().parents[3]


class MissingSetting(RuntimeError):
    pass


class GuidanceWakeHook:
    """Spec 066 §3: đầu mỗi lượt model của run con, đánh thức run tổ tiên đang chờ con có chỉ dẫn mới (cấp cao nhất trước)
    để lượt `guidance_waiting` của nó chạy — và tin `task_message` tới — trước khi run con đọc chỉ dẫn. Cả cây chạy trong
    một lượt worker (giữ lease request gốc) nên quét của worker chỉ tới khi cây ổn định; hook là đường trong lượt.

    Lượt của run tổ tiên chạy đồng bộ trên context riêng (không thừa kế config LangGraph của node run con đang chạy) với
    cùng fence của lượt worker (Spec 044). CAS `waiting_children → running` của `Coordinator.wake_for_guidance` bảo đảm mỗi
    chỉ dẫn chỉ một lượt dù nhiều run con (dispatch song song) cùng gọi."""

    MAX_WAKES = 8

    def __init__(self, engine) -> None:
        self._engine = engine
        self._coordinator: Coordinator | None = None

    def bind(self, coordinator: Coordinator) -> None:
        self._coordinator = coordinator

    def __call__(self, run_id: str) -> None:
        if self._coordinator is None:
            return
        from persistence.lease_fence import current

        fence = current()
        for _ in range(self.MAX_WAKES):
            target = pending_guidance_ancestor(self._engine, run_id)
            # Context mới (không mang config LangGraph của node đang chạy) nhưng giữ phạm vi DB của lượt (Spec 110).
            if target is None or not contextvars.Context().run(in_current_scope(self._wake), fence, target):
                return

    def _wake(self, fence, target: str) -> bool:
        from persistence.lease_fence import holding
        from task_services.org_context import acting_in_org

        with self._engine.connect() as conn:
            org_id = conn.execute(select(runs.c.org_id).where(runs.c.run_id == target)).scalar_one_or_none()
        # Context mới không mang org của lượt: đặt lại org của run (Spec 087 §7).
        with holding(fence), acting_in_org(org_id):
            return self._coordinator.wake_for_guidance(target)


# Trần an toàn cho dispatch song song: mỗi nhánh mở connection DB ngắn hạn (pool SQLAlchemy mặc định
# 5+10) và dispatch lồng nhau nhân số luồng, nên không cho đặt quá cao.
MAX_DISPATCH_CONCURRENCY = 16
# Trần số lượt xử lý mỗi request: vượt nữa chỉ kéo dài thời gian một item lỗi chặn conversation.
MAX_WORKER_ATTEMPTS = 10


def dispatch_concurrency_from_env() -> int:
    """`CAI_DISPATCH_MAX_CONCURRENCY` (T08, Spec 009 §6): số assignment dispatch song song mỗi run cha."""
    value = positive_number("CAI_DISPATCH_MAX_CONCURRENCY", integer=True, default="4")
    if value > MAX_DISPATCH_CONCURRENCY:
        raise ConfigurationError(f"CAI_DISPATCH_MAX_CONCURRENCY không được vượt {MAX_DISPATCH_CONCURRENCY}")
    return value


def worker_lease_from_env() -> tuple[float, int]:
    """`CAI_WORKER_LEASE_SECONDS` (mặc định 600) và `CAI_WORKER_MAX_ATTEMPTS` (mặc định 3), B3/B5.

    Project Lead duyệt 25/09/2026. Lease phải đủ dài hơn nhịp poll để heartbeat (1/3 lease) kịp gia
    hạn; attempts có trần để request lỗi không lặp vô hạn.
    """
    lease = positive_number("CAI_WORKER_LEASE_SECONDS", default="600")
    attempts = positive_number("CAI_WORKER_MAX_ATTEMPTS", integer=True, default=str(DEFAULT_MAX_ATTEMPTS))
    if attempts > MAX_WORKER_ATTEMPTS:
        raise ConfigurationError(f"CAI_WORKER_MAX_ATTEMPTS không được vượt {MAX_WORKER_ATTEMPTS}")
    return lease, attempts


# Trần cho mỗi khoảng backoff: chờ lâu hơn chỉ kéo dài thời gian một item lỗi giữ conversation.
MAX_RETRY_BACKOFF_SECONDS = 3600


def worker_retry_backoff_from_env() -> tuple[float, ...]:
    """`CAI_WORKER_RETRY_BACKOFF_SECONDS` (mặc định `30,120,480`, Project Lead duyệt 25/09/2026).

    Danh sách giây, phân cách bằng dấu phẩy: phần tử thứ n là khoảng chờ trước lượt thử thứ n + 1;
    vượt danh sách thì dùng phần tử cuối. Mỗi giá trị dương, không giảm, không quá trần; tối đa
    `MAX_WORKER_ATTEMPTS` phần tử.
    """
    name = "CAI_WORKER_RETRY_BACKOFF_SECONDS"
    raw = os.environ.get(name, ",".join(str(int(value)) for value in DEFAULT_RETRY_BACKOFF_SECONDS))
    try:
        values = tuple(float(part) for part in raw.split(","))
    except ValueError as exc:
        raise ConfigurationError(f"{name} phải là danh sách số giây phân cách bằng dấu phẩy") from exc
    if not values or len(values) > MAX_WORKER_ATTEMPTS:
        raise ConfigurationError(f"{name} cần từ 1 tới {MAX_WORKER_ATTEMPTS} giá trị")
    if any(not value > 0 or value > MAX_RETRY_BACKOFF_SECONDS for value in values):
        raise ConfigurationError(f"{name}: mỗi giá trị phải dương và không quá {MAX_RETRY_BACKOFF_SECONDS}")
    if any(later < earlier for earlier, later in zip(values, values[1:])):
        raise ConfigurationError(f"{name} phải không giảm (backoff tăng dần)")
    return values


MODEL_PROVIDERS = ("openai", "scripted")


def model_provider_from_env() -> tuple[str, Path | None]:
    """`CAI_MODEL_PROVIDER` (mặc định `openai`) và `CAI_MODEL_SCRIPT` cho model giả lập của E2E.

    `scripted` (Spec 011 §5) chỉ được bật khi `CAI_ENV=test`: model đọc kịch bản tất định, không gọi
    OpenAI. Môi trường khác bật `scripted` thì worker từ chối khởi động; kịch bản thiếu/sai cũng vậy.
    """
    provider = os.environ.get("CAI_MODEL_PROVIDER") or "openai"
    if provider not in MODEL_PROVIDERS:
        raise ConfigurationError(f"CAI_MODEL_PROVIDER phải là một trong: {', '.join(MODEL_PROVIDERS)}")
    if provider == "openai":
        return provider, None
    if deployment_environment() != "test":
        raise ConfigurationError("CAI_MODEL_PROVIDER=scripted chỉ dùng được khi CAI_ENV=test")
    raw = os.environ.get("CAI_MODEL_SCRIPT")
    if not raw:
        raise ConfigurationError("CAI_MODEL_PROVIDER=scripted cần CAI_MODEL_SCRIPT (file hoặc thư mục JSON)")
    path = Path(raw)
    try:
        load_model_script(path)
    except ScriptError as exc:
        raise ConfigurationError(str(exc)) from exc
    return provider, path


def _required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise MissingSetting(f"Chưa đặt {name} (xem .env.example)")
    return value


@dataclass(frozen=True)
class RunnerSettings:
    # Chỉ cấp catalog model `models.json` (và pin embedding); agent/policy/nguồn lấy từ Template.
    config_dir: Path
    # Spec 177: `from_env` không đọc org (worker phục vụ mọi org); test dựng tay để giới hạn worker vào một org.
    org_id: str | None
    poll_seconds: float
    model_timeout_seconds: float
    max_output_tokens: int
    # None = hạn duyệt theo thiết lập của tổ chức của run (Spec 177 §3); test truyền hạn cố định.
    approval_ttl: timedelta | None
    outbox_batch_size: int
    # Spec 009 §6: dispatch song song (CAI_DISPATCH_MAX_CONCURRENCY) và loop budget B4
    # (CAI_RUN_MAX_MODEL_STEPS: số lượt model/tool tối đa mỗi run).
    dispatch_max_concurrency: int = 4
    max_model_steps: int = 16
    # Spec 015 §2: budget lượt model của cả cây run (CAI_RUN_TREE_MAX_MODEL_STEPS).
    tree_max_model_steps: int = DEFAULT_RUN_TREE_MAX_MODEL_STEPS
    # Spec 036: budget token một run / cả cây, thời gian chạy của cây và phần dự trữ cho run gốc.
    max_tokens: int = DEFAULT_RUN_MAX_TOKENS
    tree_max_tokens: int = DEFAULT_RUN_TREE_MAX_TOKENS
    tree_max_seconds: int = DEFAULT_RUN_TREE_MAX_SECONDS
    tree_reserve_steps: int = DEFAULT_RUN_TREE_RESERVE_STEPS
    tree_reserve_tokens: int = DEFAULT_RUN_TREE_RESERVE_TOKENS
    # Spec 170 §13: trần platform cho `budget` của agent và trần mặc định của agent có tool máy tính.
    agent_limits: AgentLimitCeilings = field(default_factory=AgentLimitCeilings)
    # Spec 041: trọng số token vào đã cache trong ngân sách; context gọn (kết quả tool giữ nguyên, trích evidence con).
    cached_input_weight: float = DEFAULT_BUDGET_CACHED_INPUT_WEIGHT
    context_keep_tool_results: int = DEFAULT_CONTEXT_KEEP_TOOL_RESULTS
    context_child_evidence_chars: int = DEFAULT_CONTEXT_CHILD_EVIDENCE_CHARS
    context_clear_trigger_chars: int = DEFAULT_CONTEXT_CLEAR_TRIGGER_CHARS
    # B3/B5: lease của lượt xử lý (heartbeat 1/3 lease) và số lượt tối đa trước dead letter.
    lease_seconds: float = 600
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    # Phase H: backoff giữa các lượt thử của một request (giây).
    retry_backoff_seconds: tuple[float, ...] = DEFAULT_RETRY_BACKOFF_SECONDS
    # Spec 011 §5: `scripted` = model giả lập đọc kịch bản `model_script` (chỉ CAI_ENV=test).
    model_provider: str = "openai"
    model_script: Path | None = None
    # Spec 021: stream chữ câu trả lời cuối của run gốc (CAI_ANSWER_STREAMING).
    answer_streaming: bool = False
    # Spec 024: sandbox chạy code (CAI_SANDBOX_*); None = đọc env lúc dựng worker.
    sandbox: SandboxSettings | None = None
    # Spec 025: tóm tắt suy nghĩ mỗi bước (CAI_REASONING_SUMMARY: off|auto|detailed) và độ dài tối đa lưu theo bước
    # (CAI_REASONING_SUMMARY_MAX_CHARS); None = đọc env lúc dựng worker.
    reasoning_summary: str | None = None
    reasoning_summary_max_chars: int | None = None
    # Truy xuất corpus indexed: hybrid + rerank LLM (CAI_RETRIEVAL_*, CAI_RERANK_*); None = đọc env lúc dựng worker.
    retrieval: RetrievalSettings | None = None
    # Spec 043: giao thức quyết định của model cho run mới (CAI_MODEL_PROTOCOL: native|decision), pin trong snapshot.
    model_protocol: str = DEFAULT_MODEL_PROTOCOL
    # Spec 051: retry trong lượt, lịch chờ provider ngoài lượt, trần TPM ban đầu (CAI_MODEL_TRANSIENT_*,
    # CAI_MODEL_BACKOFF_SCHEDULE_SECONDS, CAI_MODEL_TPM_LIMITS); None = đọc env lúc dựng worker.
    provider_retry: ProviderRetrySettings | None = None
    # Spec 055 §7: history theo ngân sách token + tóm tắt hội thoại. `from_env` đọc CAI_HISTORY_COMPACTION (mặc định bật);
    # dựng tay (test) mặc định tắt để giữ history theo trần cũ của Spec 050 §8.
    history_compaction: bool = False

    @classmethod
    def from_env(cls) -> "RunnerSettings":
        # CAI_ENV bắt buộc như API: thiếu/sai thì worker không khởi động (không mặc định local).
        deployment_environment()
        lease_seconds, max_attempts = worker_lease_from_env()
        poll_seconds = positive_number("CAI_WORKER_POLL_SECONDS")
        if lease_seconds <= poll_seconds:
            raise ConfigurationError("CAI_WORKER_LEASE_SECONDS phải lớn hơn CAI_WORKER_POLL_SECONDS")
        model_provider, model_script = model_provider_from_env()
        max_model_steps, tree_max_model_steps = run_budgets_from_env()
        max_tokens, tree_max_tokens, tree_max_seconds = token_time_budgets_from_env()
        reserve_steps, reserve_tokens = tree_reserve_from_env()
        keep_results, child_chars, clear_trigger = context_policy_from_env()
        debate_max_rounds()  # Spec 019 (D3): trần số vòng tranh luận sai/thiếu thì dừng khởi động
        return cls(
            config_dir=Path(os.environ.get("CAI_CONFIG_DIR", REPO_ROOT / "configs")),
            org_id=None,
            poll_seconds=poll_seconds,
            model_timeout_seconds=positive_number("CAI_MODEL_TIMEOUT_SECONDS"),
            max_output_tokens=positive_number("CAI_MODEL_MAX_OUTPUT_TOKENS", integer=True),
            approval_ttl=None,
            outbox_batch_size=positive_number("CAI_OUTBOX_DISPATCH_BATCH", integer=True),
            dispatch_max_concurrency=dispatch_concurrency_from_env(),
            max_model_steps=max_model_steps,
            tree_max_model_steps=tree_max_model_steps,
            max_tokens=max_tokens,
            tree_max_tokens=tree_max_tokens,
            tree_max_seconds=tree_max_seconds,
            tree_reserve_steps=reserve_steps,
            tree_reserve_tokens=reserve_tokens,
            agent_limits=agent_limit_ceilings_from_env(),
            cached_input_weight=cached_input_weight(),
            context_keep_tool_results=keep_results,
            context_child_evidence_chars=child_chars,
            context_clear_trigger_chars=clear_trigger,
            lease_seconds=lease_seconds,
            max_attempts=max_attempts,
            retry_backoff_seconds=worker_retry_backoff_from_env(),
            model_provider=model_provider,
            model_script=model_script,
            answer_streaming=answer_streaming_enabled(),
            sandbox=sandbox_settings(),
            reasoning_summary=reasoning_summary_mode(),
            reasoning_summary_max_chars=reasoning_summary_max_chars(),
            retrieval=retrieval_settings(),
            model_protocol=model_protocol(),
            provider_retry=provider_retry_settings(),
            history_compaction=history_compaction_enabled(),
        )


class ChildScopes:
    """ChildScopeFactory: scope con do Coordination dẫn xuất, không lấy theo lời model."""

    def __init__(self, services: PlatformServices) -> None:
        self._services = services

    def narrow(self, parent, *, target_agent_id: str) -> str:
        return self._services.narrow_child_scope(parent, target_agent_id=target_agent_id)



class CurrentToolAccess:
    """Adapter nguồn kiểm requester, agent và scope hiện hành trước khi trả dữ liệu.

    Trong lượt dựng context của worker (`ContextBuildModel`), run, run context và viewer đọc một lần mỗi lượt và mọi
    kiểm tra vào cùng lô của lượt (`PlatformServices.authorization_step`); decision và audit như kiểm đơn."""
    def __init__(self, services):
        self.services = services

    def permits(self, scope_ref, action, resource_type, resource_id):
        row = self.services.memo_in_step(("run_of_scope", scope_ref), lambda: self.run_of_scope(scope_ref))
        if row is None:
            return False
        context = self.services.run_context(row.org_id, row.run_id)
        if context is None:
            return False
        try:
            self.services.viewer(context.initiator_user_id, context.org_id)
            self.services.authorize(context, Action(action), ResourceType(resource_type), resource_id)
            return True
        except Denied:
            return False

    def run_of_scope(self, scope_ref):
        with self.services.engine.connect() as conn:
            return conn.execute(select(runs.c.org_id, runs.c.run_id).where(
                runs.c.execution_scope_ref == scope_ref)).first()


def _value(item) -> str:
    """Giá trị chuỗi của enum hoặc chuỗi (scope entry đọc từ DB có thể là chuỗi)."""
    return str(getattr(item, "value", item))


class DebateSourceAccess:
    """DebateSourceAccessPort (Spec 019 D2): participant có được đọc nguồn của bên khác không.

    Tính trên scope con sẽ cấp cho participant (scope của run moderator ∩ grant của agent participant,
    như `narrow_child_scope`), rồi kiểm lại quyền hiện hành của requester qua `authorize` (có audit).
    Không resolve được / lỗi → False (chỉ nhãn citation).
    """

    def __init__(self, services: PlatformServices, policies) -> None:
        self._services = services
        self._policies = policies

    def readable(self, run_id: str, agent_id: str, source_id: str) -> bool:
        from domain.sources import source_resource_id
        from governance.auth.scopes import narrow_scope_entries
        with self._services.engine.connect() as conn:
            row = conn.execute(select(runs.c.org_id, runs.c.execution_scope_ref).where(runs.c.run_id == run_id)).first()
        if row is None or row.execution_scope_ref is None:
            return False
        scope = self._services.resolver.resolve_scope(row.org_id, row.execution_scope_ref)
        if scope is None:
            return False
        resource = source_resource_id(source_id)
        entries = narrow_scope_entries(scope, self._policies.current_policy(row.org_id), agent_id=agent_id)
        if not any(_value(entry.action) == Action.SOURCE_READ.value and _value(entry.resource_type) == ResourceType.SOURCE.value
                   and entry.resource_id == resource for entry in entries):
            return False
        try:
            requester = self._services.viewer(scope.initiator_user_id, row.org_id)
            self._services.authorize(requester, Action.SOURCE_READ, ResourceType.SOURCE, source_id)
        except Denied:
            return False
        return True


def debate_config_for(config, ceiling: int):
    """`interaction` đã pin, `max_rounds` không vượt trần hiện hành `CAI_DEBATE_MAX_ROUNDS` (D3)."""
    interaction = getattr(config, "interaction", None)
    if interaction is None:
        return None
    return interaction.model_copy(update={"max_rounds": min(interaction.max_rounds, ceiling)})


def plan_policy_for(config) -> PlanPolicy | None:
    """Spec 042 / Spec 062 (sửa đổi 10/10/2026): agent lập kế hoạch được khi snapshot đã pin bind built-in tool `plan_update`;
    agent nhận hợp lệ của một bước là chính agent hoặc delegate trong `delegates` (quyền vẫn kiểm khi ghi assignment).
    Snapshot pin trước sửa đổi (khối `planning` cũ, không bind `plan_update`) giữ hành vi lập kế hoạch tới khi run kết thúc,
    nhưng không còn cổng."""
    legacy = getattr(config, "planning", None) or {}
    if PLAN_TOOL_ID not in effective_tools(config) and legacy.get("mode") not in ("required", "optional"):
        return None
    return PlanPolicy(delegates=tuple(config.delegate_agent_ids))


def make_embedder(settings: RunnerSettings, client):
    """Embedder cho corpus indexed (lazy): chỉ đọc pin embedding khi có truy xuất indexed."""
    cache = []

    def get():
        if not cache:
            cache.append(OpenAIEmbedder(client, load_embedding_config(settings.config_dir)))
        return cache[0]

    return get


def unavailable_embedder():
    """Model scripted không có embedding: corpus `indexed` báo lỗi rõ thay vì gọi OpenAI."""
    raise ConfigurationError("model scripted (E2E) không có embedding cho corpus indexed")


def template_sources(engine, template, guard, embedder, corpus_pins: dict[str, str] | None = None,
                     retrieval: RetrievalPipeline | None = None) -> TemplateSources:
    """Nguồn của Template version run đã pin; corpus Drive đọc snapshot run đã ghim (Spec 032 §1). Spec 176: kho tri thức
    đã tháo, `corpora.yaml` của version cũ bị bỏ qua (không nạp full_context/outline đầu run, không truy xuất)."""
    if template.corpora and not legacy.WIRED:
        template = template.model_copy(update={"corpora": []})
    return TemplateSources(template, engine=engine, access_check=guard.permits, embedder=embedder,
                           drive_loader=drive_loader_from_env(), corpus_pins=dict(corpus_pins or {}),
                           retrieval=retrieval)


def retrieval_pipeline(config: RetrievalSettings, client, tracer: AnyTracer,
                       rate_limiter: RateLimiter | None = None) -> RetrievalPipeline:
    """Truy xuất corpus indexed (ADR 010, sửa đổi 01/10/2026): rerank dùng client OpenAI của worker (span `llm` dưới span
    tool `knowledge_search`) và đặt chỗ trong bucket TPM dùng chung (R-05); model scripted không có client → không rerank
    (thứ tự RRF)."""
    reranker = None if client is None else openai_reranker(client, config, wrap=tracer.wrap_openai,
                                                           limiter=rate_limiter)
    return RetrievalPipeline(config, reranker=None if reranker is None else (lambda: reranker),
                             trace=tracer.record_step)


def _catalog_client(settings: "RunnerSettings", provider_client: Any, router: ProviderRouter | None, model_ref: str,
                    tracer: AnyTracer):
    """(client, binding) cho lời gọi phụ theo mục catalog `model_ref` (Spec 120 §6): có router thì client đi qua chuỗi
    [model chính, *dự phòng] (`FailoverClient`), không thì client OpenAI của worker (đã bọc tracing)."""
    registry = AgentRegistry(Path(settings.config_dir) / "models.json")
    binding = registry.model_binding(model_ref)
    if router is None:
        return tracer.wrap_openai(provider_client), binding
    return router.failover_client([item for _, item in fallback_chain(registry, model_ref)]), binding


def approval_classifier(settings: "RunnerSettings", provider_client: Any, tracer: AnyTracer = NOOP_TRACER,
                        rate_limiter: RateLimiter | None = None, transient: TransientPolicy | None = None,
                        router: ProviderRouter | None = None):
    """Bộ duyệt tự động (Spec 054 §7, ADR 014): mục `model-approval-classifier` của catalog `models.json`, cùng client
    và bucket TPM của model port (đã bọc tracing; có router thì qua chuỗi dự phòng của mục). Model scripted (không có
    client) hoặc catalog thiếu mục → None: effect ở chế độ Tự động về requester như không có kết luận. Spec 167 §4: model
    scripted + `CAI_SCRIPTED_APPROVAL_REVIEWER=rules` (local/test) → bộ duyệt giả theo quy tắc."""
    if provider_client is None:
        return RuleOnlyApprovalClassifier() if scripted_approval_reviewer() else None
    try:
        client, binding = _catalog_client(settings, provider_client, router, APPROVAL_CLASSIFIER_MODEL_REF, tracer)
    except UnknownModelRef:
        logger.warning("models.json thiếu %s; bộ duyệt tự động tắt (effect về requester)", APPROVAL_CLASSIFIER_MODEL_REF)
        return None
    return OpenAIApprovalClassifier(client, binding,
                                    max_output_tokens=settings.max_output_tokens,
                                    request_timeout_seconds=settings.model_timeout_seconds, limiter=rate_limiter,
                                    policy=transient)


def history_summarizer(settings: "RunnerSettings", provider_client: Any, transient: TransientPolicy,
                       tracer: AnyTracer = NOOP_TRACER, rate_limiter: RateLimiter | None = None,
                       router: ProviderRouter | None = None):
    """Bộ tóm tắt hội thoại (Spec 055 §7): mục `model-history-summarizer` của catalog `models.json`, cùng client OpenAI
    `max_retries=0` của model port (retry trong lượt theo Spec 051). Model scripted (không client) hoặc catalog thiếu mục →
    (None, None): tóm tắt lỗi → history đầy đủ tới trần thật của model. Trả kèm trần input của model tóm tắt (chia lần
    gọi)."""
    from harness.coordination.history_summarizer import (
        HISTORY_SUMMARIZER_MODEL_REF,
        OpenAIHistorySummarizer,
    )
    if provider_client is None:
        return None, None
    try:
        client, binding = _catalog_client(settings, provider_client, router, HISTORY_SUMMARIZER_MODEL_REF, tracer)
    except UnknownModelRef:
        logger.warning("models.json thiếu %s; không tóm tắt hội thoại được", HISTORY_SUMMARIZER_MODEL_REF)
        return None, None
    summarizer = OpenAIHistorySummarizer(client, binding,
                                         max_output_tokens=settings.max_output_tokens,
                                         request_timeout_seconds=settings.model_timeout_seconds, policy=transient,
                                         limiter=rate_limiter)
    return summarizer, binding.max_input_tokens or binding.context_window_tokens


def model_window_resolver(engine, config_dir: Path):
    """(org, agent) → cửa sổ context của model agent dùng cho request mới: model org chọn (Spec 033) nếu còn trong
    catalog, không thì model riêng của agent trong Template hiện hành. Model không khai `context_window_tokens` → None."""
    from harness.coordination.history_compactor import ModelWindow

    def window_of(org_id: str, agent_id: str):
        binding = agent_model_binding(engine, config_dir, org_id, agent_id)
        if binding.context_window_tokens is None:
            return None
        return ModelWindow(window_tokens=binding.context_window_tokens,
                           input_limit_tokens=binding.max_input_tokens or binding.context_window_tokens)

    return window_of


def tool_effect_previewer(engine, guard):
    """Bản xem trước (dry-run) của effect `kind: tool` lúc ghi proposal (Spec 032 §3): theo Template version run đã pin,
    qua `McpToolGateway.preview_write_tool` (tool chỉ đọc do mục danh mục khai `preview_tool`). Lỗi không chặn đề xuất."""
    from template.effects import pinned_effect

    def preview(run, proposal: dict[str, Any]) -> dict[str, Any] | None:
        if proposal.get("action") == TEMPLATE_UPDATE_TOOL_ID:
            # Spec 065 §6, Spec 090 §4: diff theo file + version gốc (thẻ duyệt của template_update).
            from task_services.template_update import preview_for

            return preview_for(engine, run.org_id, dict((proposal.get("payload") or {}).get("fields") or {}),
                               run.initiator_id)
        with engine.connect() as conn:
            pinned = pinned_effect(conn, run.run_id, proposal.get("action", ""))
        if pinned is None or pinned[1].kind != "tool" or pinned[1].tool is None:
            return None
        template, effect = pinned
        args = dict((proposal.get("payload") or {}).get("fields") or {})
        try:
            return tool_gateway(engine, template, guard).preview_write_tool(
                effect.tool, args, run_id=run.run_id, agent_id=run.agent_id, scope_ref=run.scope_ref)
        except Exception:  # noqa: BLE001 — xem trước là phụ; thiếu thì thẻ duyệt báo không có bản xem trước
            logger.exception("không lấy được bản xem trước của effect tool")
            return {"status": "unavailable", "code": "preview_failed"}

    return preview


def tool_effect_account_mode(engine, guard):
    """Chế độ tài khoản của effect `kind: tool` lúc ghi proposal (Spec 175 §3.5), theo Template version run đã pin; lúc
    thực thi chế độ khác thì effect `account_mode_changed`. None với effect khác hoặc tool không có tài khoản."""
    from template.effects import pinned_effect

    def mode(run, proposal: dict[str, Any]) -> str | None:
        with engine.connect() as conn:
            pinned = pinned_effect(conn, run.run_id, proposal.get("action", ""))
        if pinned is None or pinned[1].kind != "tool" or pinned[1].tool is None:
            return None
        template, effect = pinned
        return tool_gateway(engine, template, guard).tool_account_mode(effect.tool)

    return mode


def tool_gateway(engine, template, guard, files=None) -> McpToolGateway:
    """Gate `tool.execute` cho tool connector của Template version run đã pin (Spec 012 §4).

    `files`: kho file của run cho binding `result: file` (Spec 024 §2). `subject_of`: run_id → initiator, cho
    binding `account: user` (Spec 032) — server chọn token cá nhân theo requester; `consent_of`: người đó đã cho agent
    dùng tài khoản riêng chưa (Spec 164, đồng ý theo org của Template, space có đồng ý riêng). `requester_texts`: chữ
    do người viết của cây run, cho kiểm URL đã thấy (Spec 111 §6). `mode_of`: chế độ tài khoản admin của org gốc chọn cho
    connector (Spec 175 §2)."""
    with engine.connect() as conn:
        connection = root_org(conn, template.org_id)  # Spec 087 §8: space dùng tài khoản kết nối của org gốc
    # Spec 052 B2: memo kết quả tool đọc trong một request (công tắc theo tool ở danh mục connector).
    return McpToolGateway(template, permits=guard.permits, audit=PgToolCallAudit(engine), files=files,
                          subject_of=run_initiator_of(engine), memos=PgToolMemos(engine), connection_org=connection,
                          requester_texts=run_requester_texts_of(engine),
                          consent_of=consent_checker(engine, template.org_id),
                          mode_of=mode_reader(engine, template.org_id))


def source_catalog_for(engine, template, agent_names: dict[str, str]):
    """Tên đọc được của nguồn (sửa đổi Spec 050, 04/10/2026): tool/corpus/agent theo Template version run đã pin, tên mục
    danh mục connector làm dự phòng cho tool không khai tiêu đề, tên file đính kèm hội thoại tra lúc cần. Danh mục lỗi/
    không cấu hình → bỏ dự phòng đó (chỉ là phần hiển thị)."""
    from harness.runtime.source_views import SourceCatalog, catalog_from_template
    from integrations.mcp_directory import load_directory
    from persistence.schema import conversation_files

    try:
        connector_names = {entry.connector_id: entry.name for entry in load_directory().connectors}
    except Exception:  # noqa: BLE001 — danh mục sai cấu hình đã báo ở gate tool; tiêu đề chỉ mất phần dự phòng
        connector_names = {}

    def file_name(file_id: str) -> str | None:
        with engine.connect() as conn:
            return conn.execute(select(conversation_files.c.name).where(
                conversation_files.c.file_id == file_id)).scalar_one_or_none()

    catalog = catalog_from_template(template, connector_names=connector_names, file_name=file_name)
    return SourceCatalog(tools=catalog.tools, corpora=catalog.corpora, agents={**catalog.agents, **agent_names},
                         file_name=file_name)


def run_requester_texts_of(engine):
    """run_id → chữ do người viết của cây run (Spec 111 §6, `persistence.auto_approvals.requester_texts`)."""

    def texts(run_id: str) -> list[str]:
        with engine.connect() as conn:
            return requester_texts(conn, run_id)

    return texts


def run_initiator_of(engine):
    """run_id → principal id của initiator (Spec 032); None khi run không tồn tại (fail closed ở gateway)."""

    def subject_of(run_id: str) -> str | None:
        with engine.connect() as conn:
            return conn.execute(select(runs.c.initiator_id).where(runs.c.run_id == run_id)).scalar()

    return subject_of


def consent_checker(engine, org_id: str):
    """Spec 164: (run_id, agent_id, connector_id, subject_id) → subject đã đồng ý cho agent dùng tài khoản riêng chưa.
    Đồng ý `once` chưa dùng được gắn vào lượt của run ngay trong lần kiểm (transaction riêng)."""

    def consent_of(run_id: str, agent_id: str, connector_id: str, subject_id: str) -> bool:
        with engine.begin() as conn:
            return consents.allowed(conn, org_id=org_id, principal_id=subject_id, connector_id=connector_id,
                                    agent_id=agent_id, turn=consents.turn_of_run(conn, run_id))

    return consent_of


def template_cards_for(engine, template, org_id: str, version: int):
    """(run_id, artifact_key) -> thẻ Template của run đã pin mà requester thấy được, cho `artifact_render artifact_key` (Spec 068
    §8.1). Thẻ có `roles` chỉ hiện cho người giữ một trong các role đó ở Template version đã pin (như `GET /me/workspace`);
    không có thẻ hoặc không thấy -> None (tool trả `artifact_not_found`, không nói thẻ có tồn tại hay không). `html` là phần HTML
    của file thẻ (sau dòng đầu), đọc từ kho blob."""
    initiator_of = run_initiator_of(engine)

    def card(run_id: str, artifact_key: str) -> TemplateCard | None:
        artifact = next((item for item in template.artifacts if item.artifact_key == artifact_key), None)
        if artifact is None:
            return None
        if artifact.roles:
            principal = initiator_of(run_id)
            if principal is None:
                return None
            with engine.connect() as conn:
                held = set(conn.execute(select(role_memberships.c.role_id).where(
                    role_memberships.c.org_id == org_id, role_memberships.c.template_version == version,
                    role_memberships.c.principal_id == principal)).scalars())
            if not held & set(artifact.roles):
                return None
        raw = template.skill_blob(artifact.file.sha256) or default_blob_store().get(org_id, artifact.file.sha256)
        _, html = parse_artifact_header(raw.decode("utf-8"))
        return TemplateCard(artifact_key=artifact.artifact_key, title=artifact.title, html=html,
                            sources=tuple(CardSource(item.key, item.agent_id, item.tool_id) for item in artifact.sources))

    return card


def sandbox_store(engine, config: SandboxSettings) -> PgSandboxStore:
    return PgSandboxStore(engine, max_file_bytes=config.max_file_bytes, max_files=config.max_files_per_run)


def sandbox_runtime(engine, guard, client, config: SandboxSettings, store: PgSandboxStore) -> SandboxRuntime | None:
    """Sandbox hosted của model OpenAI (Spec 024); None khi tắt (`off`), backend docker (Spec 031 — code chạy như tool
    call, không gắn tool hosted vào request) hoặc model scripted (không có client OpenAI).

    File vào container phải còn `source.read` hiện hành trên nguồn tạo ra file (requester ∩ agent ∩ task, có audit).
    """
    if not config.enabled or config.exec_mode or client is None:
        return None

    def permits(scope_ref: str, source_id: str) -> bool:
        return guard.permits(scope_ref, "source.read", "source", source_id)

    return SandboxRuntime(OpenAICodeInterpreterBackend(client), store, permits=permits,
                          max_file_bytes=config.max_file_bytes)


def sandbox_exec_runtime(guard, config: SandboxSettings, store: PgSandboxStore,
                         trace=None) -> SandboxExecRuntime | None:
    """`sandbox_run` backend docker (Spec 031 §2): code chạy trong container trên cùng server như tool call thường.

    File vào run files area phải còn `source.read` hiện hành (cùng luật với backend hosted); daemon Docker được kiểm khi
    dùng lần đầu — lỗi là kết quả có cấu trúc cho run, không làm sập worker. `trace`: span `sandbox:prepare` (Q12).
    """
    if not config.exec_mode:
        return None

    def permits(scope_ref: str, source_id: str) -> bool:
        return guard.permits(scope_ref, "source.read", "source", source_id)

    return SandboxExecRuntime(exec_backend(config), store, permits=permits, max_file_bytes=config.max_file_bytes,
                              trace=trace)


def exec_backend(config: SandboxSettings) -> DockerExecBackend | AgentCoreExecBackend:
    """Backend mà platform là bên chạy code: container Docker trên máy worker (Spec 031 §2) hoặc session AgentCore Code
    Interpreter (Spec 124 §3, deployment AWS)."""
    if config.backend == AGENTCORE:
        return AgentCoreExecBackend(client=agentcore_client(config.agentcore_region),
                                    interpreter_id=config.agentcore_interpreter_id,
                                    exec_timeout_seconds=config.exec_timeout_seconds,
                                    max_output_chars=config.max_output_chars,
                                    session_timeout_seconds=config.agentcore_session_timeout_seconds)
    return DockerExecBackend(image=config.image, workspace_root=config.workspace_dir, cpu=config.cpu,
                             memory_mb=config.memory_mb, exec_timeout_seconds=config.exec_timeout_seconds,
                             max_output_chars=config.max_output_chars)


class _ExecCleanerBackend:
    """Vỏ `cleanup(container_ids, remote_file_ids)` cho `SandboxCleaner` khi platform là bên chạy code: container_id là
    tên `cai-sbx-<root_run_id>` (container Docker hoặc session AgentCore); docker xóa kèm run files area của cây (file
    vẫn nằm trong `run_files`)."""

    def __init__(self, backend: DockerExecBackend | AgentCoreExecBackend) -> None:
        self._backend = backend
        self.name = backend.name

    def cleanup(self, *, container_ids, remote_file_ids):
        return self._backend.cleanup_containers(container_ids)

    def stop_containers(self, container_ids):
        """Idle TTL (Spec 031 §2): hủy container, giữ run files area (cây run chưa kết thúc còn chạy lại được)."""
        return self._backend.stop_containers(container_ids)

    def sandbox_roots(self) -> set[str]:
        """Spec 064: cây run đang có thư mục/container trên máy (job dọn mồ côi)."""
        return self._backend.sandbox_roots()

    def remove_roots(self, root_run_ids):
        return self._backend.remove_roots(root_run_ids)


def sandbox_cleaner(engine, config: SandboxSettings, client) -> SandboxCleaner | None:
    """Job dọn container/file (Spec 024 §3, Spec 031 §1); None khi sandbox tắt, backend docker thiếu daemon-info (docker
    không cần client OpenAI) hoặc không có client OpenAI cho backend hosted."""
    if not config.enabled:
        return None
    if config.exec_mode:
        return SandboxCleaner(engine, _ExecCleanerBackend(exec_backend(config)), retention_hours=config.retention_hours,
                              idle_ttl_seconds=config.idle_ttl_seconds)
    if client is None:
        return None
    return SandboxCleaner(engine, OpenAICodeInterpreterBackend(client), retention_hours=config.retention_hours,
                          idle_ttl_seconds=config.idle_ttl_seconds)


# Nhịp chạy job dọn sandbox trong vòng worker (giây): retention tính theo giờ nên không cần dọn mỗi lượt poll.
SANDBOX_CLEANUP_INTERVAL_SECONDS = 60
# Spec 052 B2: dọn memo tool của cây run đã kết thúc (memo chỉ dùng trong một request).
MEMO_PURGE_INTERVAL_SECONDS = 60


def file_reader(guard, attachments: PgRunAttachments) -> FileReader:
    """Phần đọc file đính kèm của built-in `files_read` (Spec 026; thay `read_file`, Spec 063): trần ký tự mỗi lượt như
    output tool (`CAI_MCP_MAX_OUTPUT_CHARS`); quyền đọc nguồn `file:<file_id>` kiểm lại qua `PlatformServices.authorize`
    (requester còn đọc được hội thoại)."""

    def permits(scope_ref: str, source_id: str) -> bool:
        return guard.permits(scope_ref, "source.read", "source", source_id)

    return FileReader(attachments, permits=permits, max_chars=McpSettings.from_env().max_output_chars)


def computer_tool_port(engine, guard, files: ConversationFilesTool) -> ComputerToolPort:
    """Built-in `browser`/`computer` (Spec 170–172): phiên theo (org, agent, requester, loại), backend theo
    `CAI_COMPUTER_*_BACKEND`; cấu hình sai thì worker không khởi động (fail fast)."""
    sessions = ComputerSessions(engine, settings=computer_settings())
    return ComputerToolPort(engine, guard, ComputerExecutor(sessions), files=files)


def conversation_files_port(engine, services, guard, store: PgSandboxStore,
                            config: SandboxSettings) -> ConversationFilesTool:
    """Built-in `files_list`/`files_read`/`files_save` (Spec 031 §1, tách theo Spec 063; Project Lead 08/10/2026 Q9,
    Q16–Q19): file của hội thoại và file của yêu cầu. File của yêu cầu theo luật `source.read` từng nguồn như
    sandbox; file hội thoại dùng được khi requester ∩
    agent ∩ task đọc được hội thoại theo membership + câu trả lời đã chia sẻ (Q20,
    `PlatformServices.authorize_history_source`, có audit). Trần
    ký tự mỗi lượt như output tool (`CAI_MCP_MAX_OUTPUT_CHARS`); trần byte/số file lưu theo `CAI_SANDBOX_*`.
    """

    def permits(scope_ref: str, source_id: str) -> bool:
        return guard.permits(scope_ref, "source.read", "source", source_id)

    def readable(scope_ref: str, file_id: str, conversation_id: str) -> bool:
        # Danh sách file trong context (`recent_lines`): run và run context đọc một lần mỗi lượt như `CurrentToolAccess`.
        row = services.memo_in_step(("run_of_scope", scope_ref), lambda: guard.run_of_scope(scope_ref))
        if row is None:
            return False
        context = services.run_context(row.org_id, row.run_id)
        if context is None:
            return False
        try:
            services.authorize_history_source(context, f"file:{file_id}", conversation_id=conversation_id)
        except Denied:
            return False
        return True

    files = PgRunConversationFiles(engine, max_file_bytes=config.max_file_bytes,
                                   max_saved_per_run=config.max_files_per_run)
    return ConversationFilesTool(store, files, permits=permits, readable=readable,
                                 max_chars=McpSettings.from_env().max_output_chars)


def tool_effect_caller(engine, guard, services=None):
    """Gọi tool ghi cho effect `kind: tool` đã duyệt (Spec 022) qua cùng gate `tool.execute` của Template đã pin.
    Spec 063 §3 (C4): effect routine của platform (`routine_create`…) gọi service routine dưới danh tính requester.
    Spec 065 §6: `template_update` đã duyệt áp bằng service của `PUT /admin/template-config` dưới danh tính requester."""
    routine_call = routine_effect_caller(services) if services is not None else None
    template_call = template_update_effect_caller(services) if services is not None else None

    def call(request: ToolEffectCall):
        if request.tool_id in ROUTINE_WRITE_TOOL_IDS and routine_call is not None:
            return routine_call(request)
        if request.tool_id == TEMPLATE_UPDATE_TOOL_ID and template_call is not None:
            return template_call(request)
        return tool_gateway(engine, request.template, guard).call_write_tool(
            request.tool_id, request.args, run_id=request.run_id, agent_id=request.agent_id,
            scope_ref=request.scope_ref, effect_key=request.effect_key, account_mode=request.account_mode)

    return call


def tool_effect_permits(engine, guard):
    """Quyền dùng tool của effect tool trong run (requester ∩ agent ∩ scope hiện hành), cho catalog effect."""

    def scope_of(run_id: str) -> str | None:
        with engine.connect() as conn:
            return conn.execute(select(runs.c.execution_scope_ref).where(runs.c.run_id == run_id)).scalar()

    def permits(run_id: str, tool_id: str) -> bool:
        # Trong lượt dựng context: scope của run đọc một lần mỗi lượt (như run/viewer của `CurrentToolAccess`).
        scope_ref = guard.services.memo_in_step(("scope_of_run", run_id), lambda: scope_of(run_id))
        return scope_ref is not None and guard.permits(scope_ref, "tool.execute", "tool", tool_id)             and guard.permits(scope_ref, "source.read", "source", tool_id)

    return permits


def run_activity(engine, settings: RunnerSettings, *, tree_budget: int | None = None,
                 tree_token_budget: int | None = None) -> PgRunActivity:
    """Dòng hoạt động của run (Spec 025): ghi `run_steps` + event outbox và phát ngay (`dispatch_once`) để người xem
    thấy từng bước trong lúc run còn chạy. Tóm tắt suy nghĩ chỉ bật khi `CAI_REASONING_SUMMARY` khác `off`.
    `tree_budget` / `tree_token_budget`: budget lượt / token của cây org ghi đè đã pin trong snapshot (Spec 033, 036);
    None = env."""
    mode = settings.reasoning_summary or reasoning_summary_mode()
    max_chars = settings.reasoning_summary_max_chars or reasoning_summary_max_chars()
    dispatcher = OutboxDispatcher(engine)
    return PgRunActivity(engine, tree_budget=tree_budget or settings.tree_max_model_steps,
                         tree_token_budget=tree_token_budget or settings.tree_max_tokens,
                         cached_input_weight=settings.cached_input_weight,
                         reasoning_max_chars=None if mode == "off" else max_chars,
                         after_commit=lambda: dispatcher.dispatch_once(batch_size=settings.outbox_batch_size))


def tree_limits(settings: RunnerSettings, snapshot: RuntimeSnapshot) -> TreeLimits:
    """Ngân sách cây của run (Spec 036): giá trị org đã pin trong snapshot, thiếu thì env của worker; phần dự trữ cho run
    gốc lấy từ env (không pin). Template có agent chạy dài hơn trần chung (agent máy tính, `budget` nâng trần) thì cây nới
    theo agent rộng nhất (Spec 170 §13)."""
    steps, tokens, seconds = widened_tree(
        snapshot.agents, steps=snapshot.tree_max_model_steps or settings.tree_max_model_steps,
        tokens=snapshot.tree_max_tokens or settings.tree_max_tokens,
        seconds=snapshot.tree_max_seconds or settings.tree_max_seconds,
        run_steps=snapshot.max_model_steps or settings.max_model_steps, run_tokens=snapshot.max_tokens or settings.max_tokens,
        reserve_steps=settings.tree_reserve_steps, reserve_tokens=settings.tree_reserve_tokens,
        ceilings=settings.agent_limits)
    return TreeLimits(steps=steps, tokens=tokens, seconds=seconds, reserve_steps=settings.tree_reserve_steps,
                      reserve_tokens=settings.tree_reserve_tokens, cached_input_weight=settings.cached_input_weight)


def provider_router(settings: RunnerSettings, provider_client: Any, tracer: AnyTracer = NOOP_TRACER,
                    env: Mapping[str, str] | None = None, meter: Meter | None = None) -> ProviderRouter | None:
    """Router provider của worker (Spec 120): OpenAI/Anthropic khi có khóa và endpoint tương thích theo catalog.

    Worker chỉ có endpoint tương thích (ví dụ OpenRouter) vẫn có router; model scripted hoặc deployment không có bất kỳ
    provider khả dụng nào mới trả None.
    """
    env = os.environ if env is None else env
    anthropic_key = env.get("ANTHROPIC_API_KEY")
    endpoints = AgentRegistry(Path(settings.config_dir) / "models.json").endpoints()
    has_compatible = any(endpoint.api_key_env is None or bool(env.get(endpoint.api_key_env))
                         for endpoint in endpoints.values())
    if provider_client is None and not anthropic_key and not has_compatible:
        return None
    return ProviderRouter(openai=provider_client, anthropic=anthropic_client(anthropic_key) if anthropic_key else None,
                          endpoints=endpoints, env=env, compatible_factory=compatible_client, key_factory=byok_client,
                          wrap=tracer.wrap_openai, meter=meter)


def byok_client(provider: str, api_key: str) -> Any:
    """Client SDK trên khóa riêng của org (Spec 121 §5), cùng cấu hình với client deployment (`max_retries=0`, hook)."""
    if provider == "openai":
        return model_client(api_key, factory=OpenAI)
    return anthropic_client(api_key)


def provider_key_cache_seconds(env: Mapping[str, str] | None = None) -> float:
    """`CAI_PROVIDER_KEY_CACHE_SECONDS` (mặc định 60, 0..3600): thay/gỡ khóa riêng của org có hiệu lực sau tối đa chừng
    đó giây (Spec 121 §5)."""
    raw = ((os.environ if env is None else env).get("CAI_PROVIDER_KEY_CACHE_SECONDS") or "").strip()
    if not raw:
        return CACHE_SECONDS
    try:
        value = float(raw)
    except ValueError:
        raise ConfigurationError("CAI_PROVIDER_KEY_CACHE_SECONDS phải là số giây (0..3600)") from None
    if not 0 <= value <= 3600:
        raise ConfigurationError("CAI_PROVIDER_KEY_CACHE_SECONDS phải trong khoảng 0..3600")
    return value


def org_router(router: ProviderRouter | None, keyring: ProviderKeyring, org_id: str,
               ledger: UsageLedger | None = None) -> Any:
    """Router của lượt agent trong org (Spec 121 §5): khóa riêng của org gốc nếu có, khóa deployment nếu không; khóa
    deployment dừng khi tenant tiêu quá hạn mức + phần du di (Spec 122 §4)."""
    if router is None:
        return None
    return router.for_org(org_id, lambda: keyring.credentials(org_id),
                          lambda credential, reason: keyring.mark_invalid(org_id, credential, reason),
                          allowance=None if ledger is None else (lambda: ledger.allowance(org_id)))


def usage_ledger(engine, settings: RunnerSettings, services: PlatformServices) -> UsageLedger:
    """Sổ usage của worker (Spec 122): chi phí theo `configs/prices.json`, cảnh báo ngưỡng cho admin của org gốc."""
    return UsageLedger(engine, load_prices(str(settings.config_dir)), notify=UsageAlerts(services))


def metered(client: Any, ledger: UsageLedger | None, purpose: Purpose | None = None,
            provider: str = "openai") -> Any:
    """Client lời gọi phụ của worker (khóa deployment) có đo usage; None giữ None (model scripted)."""
    if client is None or ledger is None:
        return client
    return MeteredClient(client, ledger, provider=provider, billing="platform", purpose=purpose)


def build_worker(engine, checkpointer, settings: RunnerSettings, tracer: AnyTracer = NOOP_TRACER) -> Worker:
    """`tracer` (Spec 038): bọc graph, client model, port tool và tool ghi của effect; mặc định tắt (không đổi gì)."""
    # Policy sinh từ Template version hiện hành; org chưa có Template fail closed (Spec 009 §9).
    policies = policy_repository(engine)
    services = PlatformServices(engine, policies=policies)
    # Spec 177 §3: múi giờ, giờ làm việc và hạn duyệt theo tổ chức của run.
    install_org_settings(engine)
    guard = CurrentToolAccess(services)
    if settings.model_provider == "scripted":
        # Model giả lập của E2E: kiểm lại môi trường ở đây vì build_worker có thể được gọi trực tiếp.
        if deployment_environment() != "test" or settings.model_script is None:
            raise ConfigurationError("model scripted chỉ dùng được khi CAI_ENV=test và có CAI_MODEL_SCRIPT")
        script = load_model_script(settings.model_script)
        client = None
        embedding_config = None
        provider_client = None
    else:
        script = None
        embedding_config = load_embedding_config(settings.config_dir)
        client = embedding_client(embedding_config)
        openai_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
        provider_client = model_client(openai_key, factory=OpenAI) if openai_key else None
    # Spec 122: mọi lời gọi provider của worker đo usage và chi phí vào sổ; cổng hạn mức chặn việc mới cả với model
    # scripted (không có lời gọi nào để đo).
    ledger = usage_ledger(engine, settings, services)
    auxiliary_provider = embedding_config.provider if embedding_config is not None else "openai"
    embedder = unavailable_embedder if client is None else make_embedder(
        settings, metered(client, ledger, "embedding", auxiliary_provider))
    # Spec 051: model port, sandbox, rerank, bộ duyệt và bộ tóm tắt dùng client `max_retries=0` (tự thử lại, mọi lần thử
    # hiện trong trace) có event hook ghi header rate limit; embedding giữ client thường.
    router = provider_router(settings, provider_client, tracer, meter=ledger)
    if settings.model_provider != "scripted" and router is None:
        raise MissingSetting("Chưa cấu hình provider model khả dụng trong configs/models.json và môi trường")
    # Spec 121: khóa riêng của org, giải mã khi cần (khóa chủ KMS/local chỉ đọc khi có org đặt khóa).
    keyring = ProviderKeyring(engine, envelope_from_env, ttl=provider_key_cache_seconds())
    retry = settings.provider_retry or provider_retry_settings()
    transient = TransientPolicy(max_attempts=retry.max_attempts, max_wait_seconds=retry.max_wait_seconds)
    provider_backoff = ProviderBackoff(schedule=retry.backoff_schedule)
    # Bucket TPM dùng chung theo (khóa API deployment, model), bền trên PostgreSQL (nhiều process worker). Mọi lời gọi
    # Responses API của worker đặt chỗ ở đây (R-05). Embedding không qua bucket: OpenAI giới hạn TPM theo từng model, model
    # embedding có hạn mức riêng, không chung trần với model agent.
    rate_limiter = PgModelRateLimiter(engine, limits=retry.tpm_limits)
    retrieval = retrieval_pipeline(settings.retrieval or retrieval_settings(),
                                   metered(client, ledger, "rerank", auxiliary_provider), tracer, rate_limiter)
    effect = PgEffectPort(engine, gates=PolicyEffectGates(engine, policies=policies),
                          tool_calls=tracer.wrap_effect_call(tool_effect_caller(engine, guard, services)))
    sandbox_config = settings.sandbox or sandbox_settings()
    run_files = sandbox_store(engine, sandbox_config)
    sandbox = sandbox_runtime(engine, guard, metered(provider_client, ledger, "sandbox"), sandbox_config, run_files)
    # Spec 031 §2: backend docker — `sandbox_run` chạy như tool call thường; backend hosted thì None.
    sandbox_exec_port = sandbox_exec_runtime(guard, sandbox_config, run_files, trace=tracer.record_step)
    conversation_files_tool = conversation_files_port(engine, services, guard, run_files, sandbox_config)
    # Spec 170–172: máy tính của agent (trình duyệt/desktop theo requester); phiên mở khi agent bind tool gọi lần đầu.
    computer_port = computer_tool_port(engine, guard, conversation_files_tool)
    effect_catalog = PgEffectCatalog(engine, tool_permits=tool_effect_permits(engine, guard))
    approvals = PgApprovalStore(engine)
    previewer = tool_effect_previewer(engine, guard)
    effect_mode = tool_effect_account_mode(engine, guard)
    classifier = approval_classifier(settings, provider_client, tracer, rate_limiter, transient, router=router)
    compaction = None
    if settings.history_compaction:
        from harness.coordination.history_compactor import HistoryCompactor
        summarizer, summarizer_input = history_summarizer(settings, provider_client, transient, tracer, rate_limiter,
                                                          router=router)
        compaction = HistoryCompactor(engine, summarizer=summarizer,
                                      window_of=model_window_resolver(engine, Path(settings.config_dir)),
                                      backoff_schedule=retry.backoff_schedule, lease_seconds=settings.lease_seconds,
                                      summarizer_input_tokens=summarizer_input, org_id=settings.org_id)
    human_tasks = PgHumanAssignmentPort(services)
    # Spec 055 §6: câu hỏi `ask_member` cho thành viên phòng (thành viên, không phải requester, trần số câu mỗi request).
    member_questions = PgMemberQuestions(services)
    # Spec 062 §5: việc đang chạy của requester và `task_join` (cùng service với route reply/guidance).
    task_join = PgTaskJoin(services)
    # Spec 066: việc đã giao để tiếp nối (`continue_task`) và nhắn vào việc đang chạy (`task_message`).
    task_context = PgTaskContext(services)
    max_task_messages = task_messages_limit()
    debate_access = DebateSourceAccess(services, policies)
    debates = PgDebateStore(engine)
    # Spec 054: event `run.plan_updated` phát ngay sau khi lưu (như dòng hoạt động), không đợi hết lượt worker.
    plan_dispatcher = OutboxDispatcher(engine)
    plans = PgPlanStore(engine, after_commit=lambda: plan_dispatcher.dispatch_once(
        batch_size=settings.outbox_batch_size))
    approval_modes = PgApprovalModes(engine)
    answer_stream = PgAnswerStream(engine) if settings.answer_streaming else None
    default_activity = run_activity(engine, settings)
    default_limits = TreeLimits(steps=settings.tree_max_model_steps, tokens=settings.tree_max_tokens,
                                seconds=settings.tree_max_seconds, reserve_steps=settings.tree_reserve_steps,
                                reserve_tokens=settings.tree_reserve_tokens,
                                cached_input_weight=settings.cached_input_weight)
    context_policy = ContextPolicy(keep_tool_results=settings.context_keep_tool_results,
                                   child_evidence_chars=settings.context_child_evidence_chars,
                                   clear_trigger_chars=settings.context_clear_trigger_chars)
    env_reasoning_mode = settings.reasoning_summary or reasoning_summary_mode()
    # Spec 026: file người dùng đính kèm hội thoại (context, ảnh vào request model, files_read, sandbox).
    attachments = PgRunAttachments(engine)
    preview_rows = upload_table_preview_rows()
    reader = file_reader(guard, attachments)
    # F16: memory bền của agent — port tool cho graph + service cho chỉ mục đầu run (trần theo env).
    memory_settings = MemorySettings.from_env()
    memory_service = MemoryService(memory_settings)
    memory_port = memory_tool_port(engine, guard, memory_service, memory_settings)

    def delegate_permits(run_id: str, target_agent_id: str) -> bool:
        """Requester của run còn quyền chạy agent đích (`agent.execute`), như khi ghi assignment."""
        def org_of_run():
            with engine.connect() as conn:
                return conn.execute(select(runs.c.org_id).where(runs.c.run_id == run_id)).scalar()

        org_id = services.memo_in_step(("org_of_run", run_id), org_of_run)
        context = services.run_context(org_id, run_id) if org_id else None
        if context is None:
            return False
        try:
            viewer = services.viewer(context.initiator_user_id, org_id)
            services.authorize(viewer, Action.AGENT_EXECUTE, ResourceType.AGENT, target_agent_id)
        except Denied:
            return False
        return True

    def family(snapshot: RuntimeSnapshot, *, run_id: str | None = None):
        # Graph code/adapter hiện hành; prompt, model, budget và topology lấy từ run bundle.
        # Nguồn từ binding của Template version đã pin, evidence rule của Template. Snapshot không pin Template (run cũ)
        # hoặc pin phiên bản graph khác (Spec 015 §3) không chạy tiếp được.
        if snapshot.graph_version != GRAPH_VERSION:
            raise GraphVersionRetired(f"snapshot pin graph_version={snapshot.graph_version}, hiện hành {GRAPH_VERSION}")
        if snapshot.template is None:
            raise MissingRunConfiguration("snapshot không pin Template version; cần tạo request mới")
        registry = SnapshotAgentRegistry(snapshot)
        # Ngân sách (lượt model, token, thời gian) và tóm tắt suy nghĩ: giá trị org đã pin (Spec 033, 036), thiếu thì env
        # của worker; trần một run theo agent: `budget` của Template, agent máy tính dùng trần máy tính (Spec 170 §13).
        steps = snapshot.max_model_steps or settings.max_model_steps
        run_tokens = snapshot.max_tokens or settings.max_tokens
        # Recursion limit theo agent chạy dài nhất của snapshot, để budget lượt của agent máy tính chặn trước LangGraph.
        recursion_limit = recursion_limit_for(max(
            (agent_run_limits(agent, steps, run_tokens, settings.agent_limits)[0] for agent in snapshot.agents),
            default=steps))
        limits = tree_limits(settings, snapshot)
        tree_budget = PgTreeBudget(engine, limits)
        if limits == default_limits:
            activity = default_activity
        else:
            activity = run_activity(engine, settings, tree_budget=limits.steps, tree_token_budget=limits.tokens)
        reasoning_mode = "off" if env_reasoning_mode == "off" else (snapshot.reasoning_summary or env_reasoning_mode)
        # Spec 043: protocol pin theo run (thiếu = decision); không đọc env ở đây để run không đổi protocol giữa chừng.
        protocol = snapshot.model_protocol or "decision"
        if script is not None:
            model = ScriptedModelPort(script, registry, protocol=protocol)
        else:
            # Sandbox (Spec 024) chỉ truyền khi bật, để port không có sandbox giữ đúng chữ ký cũ.
            # Tóm tắt suy nghĩ (Spec 025) chỉ truyền khi bật, như sandbox.
            model = OpenAIModelPort(tracer.wrap_openai(provider_client), registry,
                max_output_tokens=snapshot.max_output_tokens, request_timeout_seconds=snapshot.model_timeout_seconds,
                transient=transient, rate_limiter=rate_limiter, trace=tracer.record_step,
                router=org_router(router, keyring, snapshot.template.org_id, ledger),
                **({"sandbox": sandbox} if sandbox is not None else {}),
                **({"sandbox_exec": True} if sandbox_exec_port is not None else {}),
                **({"reasoning_summary": reasoning_mode} if reasoning_mode != "off" else {}),
                attachment_content=lambda file_id: computer_port.image(file_id) if file_id.startswith(
                    IMAGE_REF_PREFIX) else attachments.content(file_id),
                **({"protocol": protocol} if protocol != "decision" else {}))
        # Ranh giới của bước dựng context: audit của mọi kiểm quyền trong lượt ghi một transaction rồi mới gọi port.
        model = ContextBuildBoundary(model)
        # Spec 050: handle nguồn của hội thoại gán theo lô ngay trước port (context đã đủ, đã qua kiểm quyền).
        model = SourceHandleModel(model, PgSourceHandleStore(engine), trace=tracer.record_step)
        model = MemberContextModel(model, engine, registry, effect_catalog=effect_catalog)
        with engine.connect() as conn:
            template = template_version(conn, snapshot.template.org_id, snapshot.template.version)
        sources = template_sources(engine, template, guard, embedder, corpus_pins=snapshot.corpus_snapshots,
                                   retrieval=retrieval)
        if legacy.WIRED:
            model = CorpusContextModel(model, sources.corpus_options)
        tools = tool_gateway(engine, template, guard, files=run_files)
        # Spec 057 §4: built-in calendar_find_free_slots theo binding của Template version đã pin (mục danh mục Google cá nhân).
        meeting = meeting_time_port(engine, guard, template)
        # Spec 058 §8: built-in template_request_change gửi yêu cầu sửa Template thay requester (cùng đường với màn hình).
        template_changes = TemplateChangeToolPort(services)
        routine_tools = RoutineToolPort(services)
        notify_port = NotifyToolPort(engine)
        # Spec 065: ticket + đọc Template/trace của trợ lý quản trị (một port, quyền của requester kiểm trong service).
        ticket_tools = TicketToolPort(services)
        model = ToolContextModel(model, tools.tool_options)
        model = AttachmentContextModel(model, attachments, registry,
                                       sandbox_enabled=sandbox is not None or sandbox_exec_port is not None,
                                       preview_rows=preview_rows)
        # Agent bị tắt (Spec 014): theo snapshot đã pin hoặc đang tắt ở Template hiện hành → ẩn khỏi danh
        # sách delegate và không nhận assignment mới (fail closed); run đang chạy của chính agent vẫn xong.
        with engine.connect() as conn:
            disabled = (frozenset(a.agent_id for a in registry.agents().values() if a.disabled)
                        | disabled_agent_ids(conn, snapshot.template.org_id))
        model = DelegateContextModel(model, registry, delegate_permits, disabled=disabled)
        # Spec 031 §1 (Q19): file hội thoại từ yêu cầu trước (tên + gốc) cho agent bind tool file (Spec 063).
        files_tool = conversation_files_tool.with_agent_names(
            {agent_id: config.display_name for agent_id, config in registry.agents().items()}).with_template_cards(
            # Spec 068 §8.1: `artifact_render artifact_key` hiện thẻ Template của version run đã pin (khung dựng sẵn).
            template_cards_for(engine, template, snapshot.template.org_id, snapshot.template.version))
        model = ConversationFilesContextModel(model, files_tool, registry)
        # F16: chỉ mục memory của agent nạp một lần đầu run; agent không bind `memory` hoặc kho rỗng → không có khối.
        memory_agents = frozenset(agent.agent_id for agent in registry.agents().values()
                                  if "memory" in effective_tools(agent))

        def memory_index_for(agent_id: str, scope_ref: str) -> str:
            if agent_id not in memory_agents:
                return ""
            with engine.connect() as conn:
                org_row = conn.execute(select(runs.c.org_id, runs.c.initiator_id)
                                       .where(runs.c.execution_scope_ref == scope_ref)).first()
            if org_row is None:
                return ""
            # Spec 063 §3 (C6): chỉ mục kho chung của agent + kho riêng của requester (run con: requester của run gốc).
            index = memory_service.index_content(engine, org_row.org_id, agent_id)
            user_index = memory_service.index_content(engine, org_row.org_id, agent_id, org_row.initiator_id)
            return memory_prompt_block(index, memory_settings, user_index)

        model = MemoryContextModel(model, memory_index_for)
        evidence_rules = evidence_rules_for(template)
        context_loader = sources.context_loader()
        investigate_gate = template.rules.investigate_gate
        model = AuthorizedContextModel(model, services)
        # Một phạm vi kiểm quyền cho cả lượt dựng context (Spec 059 áp cho worker) + span `context:build` (Spec 038).
        model = ContextBuildModel(model, services, trace=tracer.record_step)
        run_store = PgPinnedRunStore(engine, snapshot)
        # Spec 062 (sửa đổi 12/10/2026, F5/F6): kế hoạch áp dụng ngay được lưu ngay; giờ của bản theo database.
        plan_port = PgPlanPort(engine, plans, run_store)
        # Spec 063 §3 (C1): file kèm của skill theo snapshot đã pin; byte scripts/assets trong kho blob của org của run.
        skill_org = snapshot.template.org_id
        skill_loader = SkillLoader(registry.skills_for_agent, agent_skills_max_tokens, folder=registry.skill_folder,
                                   blob=lambda digest: default_blob_store().get(skill_org, digest))
        # Spec 063 §3: sandbox_run (docker) mount chỉ đọc scripts/assets của skill bind cho agent ở /work/skills/<id>/.
        skill_sandbox = (SkillSandbox(sandbox_exec_port, registry.skill_blob_files,
                                      lambda digest: default_blob_store().get(skill_org, digest))
                         if isinstance(sandbox_exec_port, SandboxExecRuntime) else sandbox_exec_port)

        def agent_graph(config):
            # Một graph cho mọi agent (Spec 015); port theo binding của agent.
            bound = effective_tools(config)
            # Spec 038: port tool bọc span tracing (tracer tắt trả nguyên port).
            traced = tracer.wrap_tool_port
            # Spec 063 §2: `knowledge_search` và `knowledge_read` dùng chung router corpus của agent. Spec 176: kho tri thức
            # đã tháo; snapshot pin trước đó còn `knowledge_*` cũng không có port.
            knowledge_tools = KNOWLEDGE_TOOL_IDS.intersection(bound) if legacy.WIRED else frozenset()
            files_tools = FILES_TOOL_IDS.intersection(bound)
            knowledge = traced(sources.knowledge_port(config.agent_id)) if knowledge_tools else None
            agent_steps, agent_tokens = agent_run_limits(config, steps, run_tokens, settings.agent_limits)
            return tracer.wrap_graph(build_agent_graph(
                model=model, checkpointer=checkpointer, effect=effect, effect_catalog=effect_catalog,
                evidence_rules=evidence_rules, context_loader=context_loader, max_model_steps=agent_steps,
                max_tokens=agent_tokens,
                metrics=traced(sources.metrics_port()) if METRICS_TOOL_ID in bound else None,
                knowledge=knowledge, retrieval_approvals=knowledge,
                tools=traced(tools) if tools.bound_tools(config.agent_id) else None, tree_budget=tree_budget,
                debate=debate_config_for(config, debate_ceiling), debate_access=debate_access,
                answer_stream=answer_stream, activity=activity,
                files=traced(reader) if FILES_READ_TOOL_ID in bound else None, context_policy=context_policy,
                cached_input_weight=settings.cached_input_weight, planning=plan_policy_for(config),
                plan_store=plan_port,
                memory=traced(memory_port) if "memory" in bound else None,
                meeting=traced(meeting) if MEETING_TOOL_ID in bound else None,
                template_change=traced(template_changes) if TEMPLATE_CHANGE_TOOL_ID in bound else None,
                # Spec 063 §3 (C4, C5): routine của requester và thông báo chuông cho requester.
                routines=traced(routine_tools, tool_id=ROUTINE_LIST_TOOL_ID) if ROUTINE_LIST_TOOL_ID in bound else None,
                notify=notify_port if NOTIFY_TOOL_ID in bound else None,
                computer=traced(computer_port, tool_id=lambda request: request.tool)
                if COMPUTER_TOOL_IDS.intersection(bound) else None,
                computer_tools=COMPUTER_TOOL_IDS.intersection(bound),
                ticket_tools=traced(ticket_tools, tool_id=lambda request: request.tool)
                if PLATFORM_QUERY_TOOL_IDS.intersection(bound) else None,
                ticket_tool_ids=PLATFORM_QUERY_TOOL_IDS.intersection(bound),
                sandbox_exec=traced(skill_sandbox, tool_id=SANDBOX_TOOL_ID)
                if skill_sandbox is not None and SANDBOX_TOOL_ID in bound else None,
                # Span `tool:<files_list|files_read|files_save>` theo op của lời gọi (Spec 063).
                conversation_files=traced(files_tool, tool_id=lambda query: files_tool_id(query.op))
                if files_tools else None,
                knowledge_tools=knowledge_tools, files_tools=files_tools,
                # Spec 062 (D24): `skill_load` cho agent có skill bind (snapshot đã pin), không khai ở Template.
                skills=traced(skill_loader, tool_id=LOAD_SKILL_TOOL_ID)
                if registry.skills_for_agent(config.agent_id) else None,
                pause=pause_gate, provider_backoff=provider_backoff, agent_names=agent_names, steering=steering,
                member_questions=member_questions, access_question=explain_access, source_catalog=catalog,
                task_join=task_join, task_context=task_context, max_task_messages=max_task_messages,
                guidance_wake=guidance_wake),
                metadata=trace_metadata)

        def explain_access(refs: list[str]) -> str | None:
            # Review UX 04/10 (#4): tên nguồn/agent thiếu và role cấp được theo Template version run đã pin.
            return access_question(template, refs)

        debate_ceiling = debate_max_rounds()
        # Spec 045: cờ tạm dừng của request gốc, đọc ở điểm an toàn của graph.
        pause_gate = PgPauseGate(engine)
        # Spec 055 §4: chỉ dẫn và cờ Dừng của riêng run, đọc ở điểm an toàn của graph.
        steering = PgRunSteering(engine)
        # Spec 066 §3: đánh thức run giao việc có chỉ dẫn mới ở đầu lượt model của run con (gắn coordinator bên dưới).
        guidance_wake = GuidanceWakeHook(engine)
        # Spec 066 §1: run pin snapshot trước spec giữ hành vi cũ (tự liên kết việc trước + trí nhớ mọi việc đã xong).
        legacy_context = snapshot.task_context is None
        trace_metadata = {"template_id": template.template_id, "template_version": snapshot.template.version}

        agents = registry.agents()
        # Spec 054 §6: câu platform dựng (tin kế hoạch, câu tiến độ) dùng tên hiển thị, không agent_id.
        agent_names = {agent_id: config.display_name for agent_id, config in agents.items()}
        # Sửa đổi Spec 050 (04/10/2026): tên đọc được của nguồn theo Template version run đã pin (+ tên mục danh mục
        # connector, tên file đính kèm hội thoại) cho danh sách nguồn của câu trả lời.
        catalog = source_catalog_for(engine, template, agent_names)
        # Spec 038: dựng + compile graph của mọi agent (mỗi lượt worker). Lượt tiếp tục run có sẵn (`run_id`): span
        # `graph:build` dưới run; request mới (run chưa tồn tại): metadata `graph_build_ms` của run gốc.
        building = time.perf_counter()
        with tracer.run_step(run_id, "graph:build", {"agents": len(agents)}) if run_id else nullcontext({}) as built:
            graphs = {agent_id: agent_graph(config) for agent_id, config in agents.items()}
            build_ms = round((time.perf_counter() - building) * 1000)
            built["duration_ms"] = build_ms
        for graph in graphs.values():
            if hasattr(type(graph), "note_build"):
                graph.note_build(build_ms)
        delegates = {agent_id: tuple(config.delegate_agent_ids) for agent_id, config in agents.items()}
        recorder = PgProposalRecorder(approvals, approval_ttl=settings.approval_ttl, preview=previewer,
                                      account_mode=effect_mode)
        # Spec 054 §7: bộ duyệt tự động dùng chung recorder (bản xem trước tính một lần); token vào cây run của request.
        auto_approver = (PgAutoApprover(engine, classifier=classifier, recorder=recorder, store=approvals,
                                        budget=tree_budget, tracer=tracer) if classifier is not None else None)
        coordinators = {agent_id: Coordinator(
            coordinator_agent_id=agent_id, graphs=graphs, delegates=delegates, runs=run_store,
            assignments=PgAssignmentStore(engine, legacy_references=legacy_context),
            proposals=recorder, auto_approver=auto_approver,
            child_scopes=ChildScopes(services), task_sink=PgInvestigationTaskSink(engine), human_tasks=human_tasks,
            dispatch_concurrency=settings.dispatch_max_concurrency, recursion_limit=recursion_limit,
            investigate_gate=investigate_gate, disabled_agent_ids=disabled, debates=debates,
            activity=activity, budget=tree_budget, plans=plans, approval_modes=approval_modes,
            child_files=lambda run_id: run_tree_files(engine, run_id),
            child_history=lambda child, assignment: child_history(child, assignment, legacy=legacy_context),
            access_question=explain_access) for agent_id in agents}
        # Mọi coordinator của family có đủ graph của mọi agent: một cái đủ để đẩy run tổ tiên bất kỳ trong cây.
        if coordinators:
            guidance_wake.bind(next(iter(coordinators.values())))
        return coordinators

    def child_history(child, assignment, *, legacy: bool = False):
        """Spec 066 §1–2: trí nhớ của run con = trao đổi của chuỗi việc nó tiếp nối (rỗng khi không tiếp nối), theo
        requester của cây (kiểm quyền hội thoại + nguồn như history gốc). `legacy`: run cũ giữ luật của Spec 055 §5."""
        return services.history_for_child(child.initiator_id, conversation_id=child.conversation_id,
                                          agent_id=child.agent_id, assignment_id=assignment.assignment_id,
                                          legacy=legacy)

    def coordinator_for_agent(org: str, agent_id: str) -> Coordinator:
        # Request mới dùng Template version hiện hành của org của request; org chưa có Template → TemplateNotConfigured.
        # Org lấy từ request, không suy từ id agent: agent cùng id có ở nhiều org (Spec 087 §7).
        registry = effective_registry(engine, settings.config_dir, org)
        # Thiết lập model của org (Spec 033): trần token không vượt env; model org chọn áp cho mọi agent của run. Model
        # đã rời catalog `models.json` sau khi lưu thì bỏ qua (dùng model riêng của agent), không làm hỏng request.
        with engine.connect() as conn:
            org_settings = current_model_settings(conn, org)
        env = EnvDefaults(max_output_tokens=settings.max_output_tokens, max_model_steps=settings.max_model_steps,
                          tree_max_model_steps=settings.tree_max_model_steps, reasoning_summary=env_reasoning_mode,
                          max_tokens=settings.max_tokens, tree_max_tokens=settings.tree_max_tokens,
                          tree_max_seconds=settings.tree_max_seconds)
        effective = org_settings.effective(env)
        model_override = org_settings.model_ref
        if model_override is not None:
            try:
                registry.model_binding(model_override)
            except UnknownModelRef:
                logger.warning("org %s chọn model_ref không còn trong catalog; dùng model của từng agent", org)
                model_override = None
        # Chỉ pin giá trị khác env: snapshot của org không ghi đè giữ nguyên như trước Spec 033.
        differs = lambda value, default: value if value != default else None  # noqa: E731
        snapshot = RuntimeSnapshot.capture(registry, max_output_tokens=effective.max_output_tokens,
            model_timeout_seconds=settings.model_timeout_seconds, model_override=model_override,
            max_model_steps=differs(effective.max_model_steps, env.max_model_steps),
            tree_max_model_steps=differs(effective.tree_max_model_steps, env.tree_max_model_steps),
            reasoning_summary=differs(effective.reasoning_summary, env.reasoning_summary),
            max_tokens=differs(effective.max_tokens, env.max_tokens),
            tree_max_tokens=differs(effective.tree_max_tokens, env.tree_max_tokens),
            tree_max_seconds=differs(effective.tree_max_seconds, env.tree_max_seconds),
            model_protocol=settings.model_protocol)
        coordinators = family(snapshot)
        if agent_id not in coordinators:
            raise MissingSetting(f"agent {agent_id} không có trong Template hiện hành của org")
        return coordinators[agent_id]

    def coordinator_for_run(run_id: str) -> Coordinator:
        with engine.connect() as conn:
            snapshot = load_snapshot(conn, run_id)
            agent_id = conn.execute(select(runs.c.agent_id).where(runs.c.run_id == run_id)).scalar_one()
        coordinators = family(snapshot, run_id=run_id)
        if agent_id not in coordinators:
            raise MissingRunConfiguration(f"Run {run_id} thiếu agent trong snapshot")
        return coordinators[agent_id]

    # Q12 (08/10/2026): backend docker xóa container + run files area của cây ngay khi request xong; job dọn định kỳ
    # của leader vẫn là lưới an toàn khi worker chết giữa chừng.
    tree_cleaner = sandbox_cleaner(engine, sandbox_config, None) if sandbox_config.exec_mode else None
    return Worker(engine, services=services, policies=policies,
        coordinator_for_agent=coordinator_for_agent, coordinator_for_run=coordinator_for_run,
        org_id=settings.org_id, lease_seconds=settings.lease_seconds, max_attempts=settings.max_attempts,
        retry_backoff_seconds=settings.retry_backoff_seconds, compaction=compaction,
        on_request_finished=tree_cleaner.clean_request if tree_cleaner is not None else None,
        usage_gate=UsageGate(engine, allowance=ledger.allowance, config_dir=Path(settings.config_dir),
                             notify=UsageAlerts(services)))


# Bước chạy mỗi lượt mà không phải việc của người dùng: không mở span (Spec 103 §2).
UNTRACED_STAGES = frozenset({"leader lock", "worker metrics"})


def run_stage(name: str, step: Callable[[], Any], default: Any = None) -> Any:
    """Một bước của vòng worker; lỗi chỉ log để bước khác (routine tick, request khác) vẫn chạy. Mỗi bước có việc là
    một span OpenTelemetry (no-op khi tắt); bước không có việc bị bỏ khi xuất."""
    if name in UNTRACED_STAGES:
        try:
            return step()
        except Exception:
            logger.exception("bước %s lỗi; thử lại ở lượt sau", name)
            return default
    with stage_span(name) as span:
        try:
            result = step()
        except Exception as exc:
            span.record_exception(exc)
            logger.exception("bước %s lỗi; thử lại ở lượt sau", name)
            return default
        if not result:
            mark_idle(span)
        return result


def main() -> None:
    # Spec 103 §1: log chữ như cũ ở local, JSON (trace_id, che secret) khi CAI_LOG_FORMAT=json.
    configure_logging("worker")
    # Spec 177: biến đã bỏ còn đặt thì chỉ cảnh báo (giá trị bị bỏ qua).
    warn_removed()
    settings = RunnerSettings.from_env()
    # Spec 112 §7: giới hạn request theo tenant (routine đến hạn đếm theo nó) sai thì worker cũng không chạy.
    org_requests_per_hour()
    # Spec 013 §4/Spec 038: validate tracing; tracing tự động của LangSmith luôn tắt (cAI tự phát span).
    apply_tracing_policy()
    # Spec 103 §2: span OpenTelemetry khi CAI_OTEL_ENABLED=true.
    setup_tracing("cai-worker")
    # Spec 103 §4: SIGTERM (ECS dừng task) đặt cờ; giấc chờ giữa hai lượt bị cắt ngay, lượt đang chạy làm nốt.
    stop = threading.Event()

    def request_stop(*_: object) -> None:
        stop.set()
        logger.info("nhận tín hiệu dừng, kết thúc sau lượt hiện tại")

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)

    engine = create_engine_from_env()
    # Spec 110: ở production vai trò DB của worker không được đi qua row-level security.
    require_rls_role(engine, deployment_environment())
    dispatcher = OutboxDispatcher(engine)
    routines = RoutineServices(PlatformServices(engine, policies=policy_repository(engine)))
    # Spec 085: kết quả của người nhận cho task do effect tạo mở lượt mới cho agent.
    result_turns = TaskResultTurns(routines.platform)
    cleaner = None
    sandbox_cfg = settings.sandbox
    if sandbox_cfg is not None and sandbox_cfg.enabled and sandbox_cfg.exec_mode:
        # Backend docker (Spec 031): không cần client OpenAI, chỉ dọn container + run files area trên máy.
        cleaner = sandbox_cleaner(engine, sandbox_cfg, None)
    elif settings.model_provider == "openai" and sandbox_cfg is not None and sandbox_cfg.enabled:
        cleaner = sandbox_cleaner(engine, sandbox_cfg, OpenAI(api_key=_required("OPENAI_API_KEY")))
    blob_gc = BlobGarbageCollector(engine)
    # Spec 170 §2: phiên máy tính rảnh/quá tuổi/kẹt kết thúc (lưu hồ sơ), lease của run đã dừng nhả, trace cũ được dọn.
    computer_sessions = ComputerSessions(engine, settings=computer_settings())
    blob_store = default_blob_store()
    # Spec 113 §2–§3: hạn tải bản xuất và ân hạn xóa tổ chức sai thì dừng worker ngay.
    org_export_retention_days()
    org_deletion_grace_days()
    # Spec 168 §3: nhịp xét thông báo chưa đọc để gửi push/email (`CAI_NOTIFY_INTERVAL_SECONDS`).
    notify_interval = notify_interval_seconds()
    # Spec 102: outbox email; backend đọc lúc khởi động để cấu hình sai (vd SES thiếu CAI_EMAIL_FROM) dừng worker ngay.
    emails = EmailDispatcher(engine, email_backend_from_env())
    # Spec 168: push/email cho thông báo chưa đọc; khóa VAPID hay base URL sai thì dừng worker ngay (ADR 007).
    notifier = dispatcher_from_env(engine)
    leading_now = threading.Event()
    last_cleanup = 0.0
    last_memo_purge = 0.0
    leader = WorkerLeader(engine)
    # Spec 103 §3–§4: heartbeat cho health check của ECS, metric hàng đợi (EMF) ở leader.
    vitals = WorkerVitals(engine, stop, stall_seconds=settings.lease_seconds)
    vitals.add_source(outbox_metrics)
    vitals.start()
    # Spec 038: tracing LangSmith khi CAI_TRACING_ENABLED=true (gửi nền, lỗi chỉ log); tắt = không gửi gì.
    tracer = tracer_from_env(engine)
    with postgres_checkpointer(database_url()) as checkpointer:
        worker = build_worker(engine, checkpointer, settings, tracer=tracer)
        logger.info("worker sẵn sàng (poll=%ss)", settings.poll_seconds)

        def summary_loop() -> None:
            # Spec 055 §7: tóm tắt hội thoại nền chạy riêng một thread để lời gọi model tóm tắt không chặn vòng claim
            # request; job có lease nên nhiều process worker không tóm trùng.
            while not stop.is_set():
                if not run_stage("history summaries", worker.run_summary_jobs, 0):
                    stop.wait(settings.poll_seconds)

        if settings.history_compaction:
            threading.Thread(target=summary_loop, name="cai-history-summaries", daemon=True).start()

        def export_loop() -> None:
            # Spec 113 §2: dựng archive xuất dữ liệu có thể mất vài phút; thread riêng để không chặn vòng claim request.
            # Bản xuất có lease nên nhiều process worker không dựng trùng.
            while not stop.is_set():
                if run_stage("org exports", lambda: run_next_export(engine, blob_store), None) is None:
                    stop.wait(settings.poll_seconds)

        threading.Thread(target=export_loop, name="cai-org-exports", daemon=True).start()

        def deletion_loop() -> None:
            # Spec 113 §3.3: xóa vĩnh viễn một tenant có thể mất vài phút; thread riêng, lịch xóa có lease nên nhiều
            # process worker không xóa trùng.
            while not stop.is_set():
                if run_stage("org deletions", lambda: run_next_purge(engine, blob_store), None) is None:
                    stop.wait(settings.poll_seconds)

        threading.Thread(target=deletion_loop, name="cai-org-deletions", daemon=True).start()

        def notify_loop() -> None:
            # Spec 168 §3: gửi push là lời gọi HTTP tới dịch vụ push (tới 10 giây mỗi thiết bị) nên chạy thread riêng để
            # không chặn vòng claim request; chỉ process giữ leader gửi, nên không gửi trùng.
            while not stop.is_set():
                if leading_now.is_set():
                    run_stage("notification dispatch", notifier.run_once, 0)
                stop.wait(notify_interval)

        threading.Thread(target=notify_loop, name="cai-notifications", daemon=True).start()
        while not stop.is_set():
            vitals.progress()
            # Spec 029 §1: việc định kỳ không có khóa hàng riêng chỉ chạy ở leader (một process giữ advisory lock).
            leading = run_stage("leader lock", leader.is_leader, False)
            if leading:
                leading_now.set()
            else:
                leading_now.clear()
            if leading:
                run_stage("worker metrics", vitals.emit_metrics_if_due, False)
            if leading and time.monotonic() - last_cleanup >= SANDBOX_CLEANUP_INTERVAL_SECONDS:
                last_cleanup = time.monotonic()
                if cleaner is not None:
                    removed = run_stage("sandbox cleanup", cleaner.run_once, 0)
                    if removed:
                        logger.info("dọn sandbox: đã xóa %s container/file trên provider", removed)
                ended = run_stage("computer sweep", computer_sessions.sweep, 0)
                if ended:
                    logger.info("máy tính của agent: đã kết thúc %s phiên rảnh/quá tuổi", ended)
                # Spec 064: blob mồ côi (không dòng nào trỏ tới, cũ hơn thời gian chờ) — cùng nhịp với dọn sandbox.
                removed = run_stage("blob gc", blob_gc.run_once, 0)
                if removed:
                    logger.info("dọn kho file: đã xóa %s blob mồ côi", removed)
                run_stage("email purge", emails.purge_once, 0)
                run_stage("notification purge", notifier.purge_once, 0)
                # Spec 113 §2: bản xuất quá hạn tải → xóa archive.
                run_stage("expire org exports", lambda: expire_exports(engine, blob_store), 0)
                # Spec 113 §3.3: thu hồi token connector còn lỗi của tổ chức đã xóa (lùi dần).
                run_stage("retry connector forgets", lambda: retry_connector_forgets(engine), 0)
            if leading and time.monotonic() - last_memo_purge >= MEMO_PURGE_INTERVAL_SECONDS:
                last_memo_purge = time.monotonic()
                run_stage("purge tool memos", lambda: purge_finished_memos(engine), 0)
            # Mỗi bước độc lập: lỗi của một bước (hoặc một item — worker tự xử lý lỗi từng lượt,
            # B5) không chặn routine tick, request khác hay việc phát outbox.
            run_stage("routine tick", lambda: routines.tick(org_id=settings.org_id))
            run_stage("task result turns", lambda: result_turns.tick(org_id=settings.org_id), [])
            for reclaimed in run_stage("reclaim lease", worker.reclaim_expired, []):
                logger.warning("lease hết hạn: request %s -> %s", reclaimed.request_id, reclaimed.status)
            processed = run_stage("claim request", worker.poll_once)
            if processed is not None:
                logger.info("request %s -> run %s (%s)", processed.request_id, processed.run_id, processed.status)
            if leading:
                for expired in run_stage("expire approvals", worker.expire_approvals, []):
                    logger.warning("proposal hết hạn: run %s -> %s", expired.run_id, expired.status)
                for retired in run_stage("retire graph versions", worker.retire_graph_versions, []):
                    logger.warning("run %s pin phiên bản graph cũ -> %s", retired.run_id, retired.status)
            # C-1: lượt bị gián đoạn (lỗi/worker chết giữa chừng) resume cùng run từ checkpoint, trước các resume khác.
            for name, resume in (("resume interrupted", worker.resume_interrupted_runs),
                                 ("resume completed assignments", worker.resume_completed_assignments),
                                 ("resume decision", worker.resume_decided_runs),
                                 ("apply template change", worker.apply_template_changes),
                                 ("resume reply", worker.resume_replied_runs),
                                 ("resume paused", worker.resume_paused_runs),
                                 ("resume provider backoff", worker.resume_backoff_runs),
                                 ("stop waiting runs", worker.stop_waiting_runs),
                                 ("resume human task", worker.resume_human_results)):
                for resumed in run_stage(name, resume, []):
                    logger.info("resume run %s -> %s", resumed.run_id, resumed.status)
            # Phát outbox sau mutation của lượt này; event commit trước mà chưa gán seq
            # (worker chết giữa chừng) sẽ được gán ở lượt kế, không mất event.
            dispatched = run_stage("outbox dispatch",
                                   lambda: dispatcher.dispatch_once(batch_size=settings.outbox_batch_size), 0)
            if dispatched:
                logger.info("đã gán delivery_seq cho %s event", dispatched)
            emailed = run_stage("email dispatch", emails.dispatch_once, 0)
            if processed is None and not dispatched and not emailed:
                stop.wait(settings.poll_seconds)
    logger.info("worker dừng")
    leader.release()
    tracer.shutdown()
    shutdown_tracing()
    engine.dispose()


if __name__ == "__main__":
    main()
