"""Dựng harness thật từ cấu hình và chạy worker: `python -m harness.coordination.runner`.

Worker cũng là nơi chạy outbox dispatcher: mỗi lượt gán delivery_seq cho event đã commit để
SSE replay có thứ tự bền (Spec 003 §6).

Mọi thông số vận hành (budget, timeout, nhịp poll, hạn approval, lô outbox) đọc từ biến môi trường và
giá trị khởi điểm tại .env.example; thiếu/sai config thì dừng khởi động.
"""

import logging
import os
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from openai import OpenAI
from sqlalchemy import select
from governance.auth.actions import Action, ResourceType
from persistence.schema import runs, principals

from runtime_config import ConfigurationError, apply_tracing_policy, deployment_environment, positive_number

from agents.effective import effective_registry
from agents.catalog import effective_tools
from agents.snapshot import RuntimeSnapshot, SnapshotAgentRegistry
from persistence.run_configs import PgPinnedRunStore, load_snapshot, MissingRunConfiguration
from harness.coordination.graphs import build_coordinator_graph, build_specialist_graph, recursion_limit_for
from harness.coordination.orchestrator import Coordinator, InvalidRunState
from harness.coordination.worker import DEFAULT_MAX_ATTEMPTS, DEFAULT_RETRY_BACKOFF_SECONDS, Worker
from harness.runtime.context_access import AuthorizedContextModel
from harness.runtime.corpus_context import CorpusContextModel
from harness.runtime.member_context import MemberContextModel
from harness.runtime.openai_model import OpenAIModelPort
from harness.runtime.scripted_model import ScriptError, ScriptedModelPort, load_model_script
from harness.runtime.tool_context import ToolContextModel
from integrations.google_drive import drive_loader_from_env
from integrations.mcp_gateway import McpToolGateway
from integrations.source_registry import TemplateSources
from knowledge.embedding import OpenAIEmbedder, load_embedding_config
from persistence.approvals import PgApprovalStore, PgProposalRecorder
from persistence.audit import PgToolCallAudit
from persistence.checkpoint import postgres_checkpointer
from persistence.db import create_engine_from_env, database_url
from persistence.effect import PgEffectPort
from persistence.effect_gates import PolicyEffectGates
from persistence.harness_stores import PgAssignmentStore, PgRunStore
from persistence.outbox import OutboxDispatcher
from persistence.tasks import PgInvestigationTaskSink
from task_services.human_tasks import PgHumanAssignmentPort
from task_services.platform import PlatformServices, Denied
from task_services.routines import RoutineServices
from template.effects import PgEffectCatalog, evidence_rules_for, template_version
from template.repository import policy_repository

logger = logging.getLogger("cai.worker")
REPO_ROOT = Path(__file__).resolve().parents[3]


class MissingSetting(RuntimeError):
    pass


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
    org_id: str | None
    poll_seconds: float
    model_timeout_seconds: float
    max_output_tokens: int
    approval_ttl: timedelta
    outbox_batch_size: int
    # Spec 009 §6: dispatch song song (CAI_DISPATCH_MAX_CONCURRENCY) và loop budget B4
    # (CAI_RUN_MAX_MODEL_STEPS: số lượt model/tool tối đa mỗi run).
    dispatch_max_concurrency: int = 4
    max_model_steps: int = 16
    # B3/B5: lease của lượt xử lý (heartbeat 1/3 lease) và số lượt tối đa trước dead letter.
    lease_seconds: float = 600
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    # Phase H: backoff giữa các lượt thử của một request (giây).
    retry_backoff_seconds: tuple[float, ...] = DEFAULT_RETRY_BACKOFF_SECONDS
    # Spec 011 §5: `scripted` = model giả lập đọc kịch bản `model_script` (chỉ CAI_ENV=test).
    model_provider: str = "openai"
    model_script: Path | None = None

    @classmethod
    def from_env(cls) -> "RunnerSettings":
        # CAI_ENV bắt buộc như API: thiếu/sai thì worker không khởi động (không mặc định local).
        deployment_environment()
        lease_seconds, max_attempts = worker_lease_from_env()
        poll_seconds = positive_number("CAI_WORKER_POLL_SECONDS")
        if lease_seconds <= poll_seconds:
            raise ConfigurationError("CAI_WORKER_LEASE_SECONDS phải lớn hơn CAI_WORKER_POLL_SECONDS")
        model_provider, model_script = model_provider_from_env()
        return cls(
            config_dir=Path(os.environ.get("CAI_CONFIG_DIR", REPO_ROOT / "configs")),
            org_id=os.environ.get("CAI_ORG_ID") or None,
            poll_seconds=poll_seconds,
            model_timeout_seconds=positive_number("CAI_MODEL_TIMEOUT_SECONDS"),
            max_output_tokens=positive_number("CAI_MODEL_MAX_OUTPUT_TOKENS", integer=True),
            approval_ttl=timedelta(hours=positive_number("CAI_APPROVAL_TTL_HOURS")),
            outbox_batch_size=positive_number("CAI_OUTBOX_DISPATCH_BATCH", integer=True),
            dispatch_max_concurrency=dispatch_concurrency_from_env(),
            max_model_steps=positive_number("CAI_RUN_MAX_MODEL_STEPS", integer=True, default="16"),
            lease_seconds=lease_seconds,
            max_attempts=max_attempts,
            retry_backoff_seconds=worker_retry_backoff_from_env(),
            model_provider=model_provider,
            model_script=model_script,
        )


class ChildScopes:
    """ChildScopeFactory: scope con do Coordination dẫn xuất, không lấy theo lời model."""

    def __init__(self, services: PlatformServices) -> None:
        self._services = services

    def narrow(self, parent, *, target_agent_id: str) -> str:
        return self._services.narrow_child_scope(parent, target_agent_id=target_agent_id)



class CurrentToolAccess:
    """Adapter nguồn kiểm requester, agent và scope hiện hành trước khi trả dữ liệu."""
    def __init__(self, services):
        self.services = services

    def permits(self, scope_ref, action, resource_type, resource_id):
        with self.services.engine.connect() as conn:
            row = conn.execute(select(runs.c.org_id, runs.c.run_id).where(
                runs.c.execution_scope_ref == scope_ref)).first()
        if row is None:
            return False
        context = self.services.resolver.resolve_run_context(row.org_id, row.run_id)
        if context is None:
            return False
        try:
            self.services.viewer(context.initiator_user_id)
            self.services.authorize(context, Action(action), ResourceType(resource_type), resource_id)
            return True
        except Denied:
            return False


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


def template_sources(engine, template, guard, embedder) -> TemplateSources:
    return TemplateSources(template, engine=engine, access_check=guard.permits, embedder=embedder,
                           drive_loader=drive_loader_from_env())


def tool_gateway(engine, template, guard) -> McpToolGateway:
    """Gate `tool.execute` cho tool connector của Template version run đã pin (Spec 012 §4)."""
    return McpToolGateway(template, permits=guard.permits, audit=PgToolCallAudit(engine))


def build_worker(engine, checkpointer, settings: RunnerSettings) -> Worker:
    # Policy sinh từ Template version hiện hành; org chưa có Template fail closed (Spec 009 §9).
    policies = policy_repository(engine)
    services = PlatformServices(engine, policies=policies)
    guard = CurrentToolAccess(services)
    if settings.model_provider == "scripted":
        # Model giả lập của E2E: kiểm lại môi trường ở đây vì build_worker có thể được gọi trực tiếp.
        if deployment_environment() != "test" or settings.model_script is None:
            raise ConfigurationError("model scripted chỉ dùng được khi CAI_ENV=test và có CAI_MODEL_SCRIPT")
        script = load_model_script(settings.model_script)
        client = None
        embedder = unavailable_embedder
    else:
        script = None
        client = OpenAI(api_key=_required("OPENAI_API_KEY"))
        embedder = make_embedder(settings, client)
    effect = PgEffectPort(engine, gates=PolicyEffectGates(engine, policies=policies))
    effect_catalog = PgEffectCatalog(engine)
    approvals = PgApprovalStore(engine)
    human_tasks = PgHumanAssignmentPort(services)
    steps = settings.max_model_steps
    recursion_limit = recursion_limit_for(steps)

    def family(snapshot: RuntimeSnapshot):
        # Graph code/adapter hiện hành; prompt, model, budget và topology lấy từ run bundle.
        # Nguồn từ binding của Template version đã pin, corpus full_context nạp đầu run, evidence
        # rule của Template. Snapshot không pin Template (run cũ) không chạy tiếp được.
        if snapshot.template is None:
            raise MissingRunConfiguration("snapshot không pin Template version; cần tạo request mới")
        registry = SnapshotAgentRegistry(snapshot)
        if script is not None:
            model = ScriptedModelPort(script, registry)
        else:
            model = OpenAIModelPort(client, registry, max_output_tokens=snapshot.max_output_tokens,
                request_timeout_seconds=snapshot.model_timeout_seconds)
        model = MemberContextModel(model, engine, registry, effect_catalog=effect_catalog)
        with engine.connect() as conn:
            template = template_version(conn, snapshot.template.org_id, snapshot.template.version)
        sources = template_sources(engine, template, guard, embedder)
        model = CorpusContextModel(model, sources.corpus_options)
        tools = tool_gateway(engine, template, guard)
        model = ToolContextModel(model, tools.tool_options)
        evidence_rules = evidence_rules_for(template)
        context_loader = sources.context_loader()
        investigate_gate = template.rules.investigate_gate
        model = AuthorizedContextModel(model, services)
        run_store = PgPinnedRunStore(engine, snapshot)

        def specialist_graph(config):
            # Router corpus vừa là KnowledgePort vừa mang luật duyệt truy xuất của Template (Phase H).
            knowledge = (sources.knowledge_port(config.agent_id)
                         if "retrieve_evidence" in effective_tools(config) else None)
            return build_specialist_graph(
                model=model, checkpointer=checkpointer,
                metrics=sources.metrics_port() if "read_metrics" in effective_tools(config) else None,
                knowledge=knowledge, retrieval_approvals=knowledge,
                tools=tools if tools.bound_tools(config.agent_id) else None,
                context_loader=context_loader, max_model_steps=steps)

        specialists = {
            config.agent_id: specialist_graph(config)
            for config in registry.agents().values()
            if config.delegation_role == "specialist" and config.supervisor_agent_id is None
        }
        coordinator_graph = build_coordinator_graph(model=model, effect=effect, checkpointer=checkpointer,
            effect_catalog=effect_catalog, evidence_rules=evidence_rules, context_loader=context_loader,
            max_model_steps=steps)
        coordinators = {}
        for config in registry.agents().values():
            if config.delegation_role != "coordinator" and config.supervisor_agent_id is None:
                continue
            graph = (build_coordinator_graph(model=model, effect=effect, checkpointer=checkpointer,
                         relay_child_result=True, effect_catalog=effect_catalog, evidence_rules=evidence_rules,
                         max_model_steps=steps)
                     if config.supervisor_agent_id else coordinator_graph)
            coordinators[config.agent_id] = Coordinator(
                coordinator_agent_id=config.agent_id, coordinator_graph=graph,
                specialist_graphs=specialists, runs=run_store,
                assignments=PgAssignmentStore(engine),
                proposals=PgProposalRecorder(approvals, approval_ttl=settings.approval_ttl),
                child_scopes=ChildScopes(services), nested_coordinators=coordinators,
                allowed_delegate_agent_ids=tuple(config.delegate_agent_ids),
                task_sink=PgInvestigationTaskSink(engine), human_tasks=human_tasks,
                dispatch_concurrency=settings.dispatch_max_concurrency, recursion_limit=recursion_limit,
                investigate_gate=investigate_gate)
        # Leaf specialist cũng có thể được chat trực tiếp, dùng cùng tool graph đã giới hạn. Có proposal
        # recorder vì specialist có thể dừng chờ duyệt một bước (Phase H).
        roots = {key: Coordinator(coordinator_agent_id=key, coordinator_graph=graph,
            specialist_graphs={}, runs=run_store, assignments=PgAssignmentStore(engine),
            proposals=PgProposalRecorder(approvals, approval_ttl=settings.approval_ttl),
            allowed_delegate_agent_ids=(), recursion_limit=recursion_limit) for key, graph in specialists.items()}
        return {**roots, **coordinators}

    def coordinator_for_agent(agent_id: str) -> Coordinator:
        # Request mới dùng Template version hiện hành; org chưa có Template → TemplateNotConfigured.
        with engine.connect() as conn:
            org = conn.execute(select(principals.c.org_id).where(
                principals.c.principal_id == agent_id, principals.c.kind == "agent",
                principals.c.status == "active")).scalar_one()
        registry = effective_registry(engine, settings.config_dir, org)
        snapshot = RuntimeSnapshot.capture(registry, max_output_tokens=settings.max_output_tokens,
            model_timeout_seconds=settings.model_timeout_seconds)
        coordinators = family(snapshot)
        if agent_id not in coordinators:
            raise MissingSetting(f"agent {agent_id} không có trong Template hiện hành của org")
        return coordinators[agent_id]

    def coordinator_for_run(run_id: str) -> Coordinator:
        with engine.connect() as conn:
            snapshot = load_snapshot(conn, run_id)
            agent_id = conn.execute(select(runs.c.agent_id).where(runs.c.run_id == run_id)).scalar_one()
        coordinators = family(snapshot)
        if agent_id not in coordinators:
            raise MissingRunConfiguration(f"Run {run_id} thiếu coordinator trong snapshot")
        return coordinators[agent_id]

    return Worker(engine, services=services, policies=policies,
        coordinator_for_agent=coordinator_for_agent, coordinator_for_run=coordinator_for_run,
        org_id=settings.org_id, lease_seconds=settings.lease_seconds, max_attempts=settings.max_attempts,
        retry_backoff_seconds=settings.retry_backoff_seconds)


def run_stage(name: str, step: Callable[[], Any], default: Any = None) -> Any:
    """Một bước của vòng worker; lỗi chỉ log để bước khác (routine tick, request khác) vẫn chạy."""
    try:
        return step()
    except Exception:
        logger.exception("bước %s lỗi; thử lại ở lượt sau", name)
        return default


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = RunnerSettings.from_env()
    # Spec 013 §4: tracing tắt mặc định; worker không gửi trace ra ngoài (kể cả tracing tự động của LangSmith).
    apply_tracing_policy()
    stopping = False

    def request_stop(*_: object) -> None:
        nonlocal stopping
        stopping = True
        logger.info("nhận tín hiệu dừng, kết thúc sau lượt hiện tại")

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)

    engine = create_engine_from_env()
    dispatcher = OutboxDispatcher(engine)
    routines = RoutineServices(PlatformServices(engine, policies=policy_repository(engine)))
    with postgres_checkpointer(database_url()) as checkpointer:
        worker = build_worker(engine, checkpointer, settings)
        logger.info("worker sẵn sàng (org=%s, poll=%ss)", settings.org_id or "tất cả", settings.poll_seconds)
        while not stopping:
            # Mỗi bước độc lập: lỗi của một bước (hoặc một item — worker tự xử lý lỗi từng lượt,
            # B5) không chặn routine tick, request khác hay việc phát outbox.
            run_stage("routine tick", lambda: routines.tick(org_id=settings.org_id))
            for reclaimed in run_stage("reclaim lease", worker.reclaim_expired, []):
                logger.warning("lease hết hạn: request %s -> %s", reclaimed.request_id, reclaimed.status)
            processed = run_stage("claim request", worker.poll_once)
            if processed is not None:
                logger.info("request %s -> run %s (%s)", processed.request_id, processed.run_id, processed.status)
            for expired in run_stage("expire approvals", worker.expire_approvals, []):
                logger.warning("proposal hết hạn: run %s -> %s", expired.run_id, expired.status)
            for name, resume in (("resume decision", worker.resume_decided_runs),
                                 ("resume reply", worker.resume_replied_runs),
                                 ("resume human task", worker.resume_human_results)):
                for resumed in run_stage(name, resume, []):
                    logger.info("resume run %s -> %s", resumed.run_id, resumed.status)
            # Phát outbox sau mutation của lượt này; event commit trước mà chưa gán seq
            # (worker chết giữa chừng) sẽ được gán ở lượt kế, không mất event.
            dispatched = run_stage("outbox dispatch",
                                   lambda: dispatcher.dispatch_once(batch_size=settings.outbox_batch_size), 0)
            if dispatched:
                logger.info("đã gán delivery_seq cho %s event", dispatched)
            if processed is None and not dispatched:
                time.sleep(settings.poll_seconds)
    engine.dispose()


if __name__ == "__main__":
    main()
