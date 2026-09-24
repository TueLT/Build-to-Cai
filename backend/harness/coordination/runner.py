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
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from openai import OpenAI
from sqlalchemy import select
from governance.auth.actions import Action, ResourceType
from persistence.schema import runs, principals

from runtime_config import positive_number

from agents.registry import FileAgentRegistry
from agents.effective import effective_registry
from agents.catalog import effective_tools
from agents.snapshot import RuntimeSnapshot, SnapshotAgentRegistry
from persistence.run_configs import PgPinnedRunStore, load_snapshot, MissingRunConfiguration
from harness.coordination.graphs import LEGACY_EVIDENCE_GATES, build_coordinator_graph, build_specialist_graph
from harness.coordination.orchestrator import Coordinator, InvalidRunState
from harness.coordination.worker import Worker
from harness.runtime.context_access import AuthorizedContextModel
from harness.runtime.member_context import MemberContextModel
from harness.runtime.openai_model import OpenAIModelPort
from integrations.fixtures import FixtureKnowledgePort, FixtureMetricsPort
from integrations.headlines import RoutineHeadlineModel
from persistence.approvals import PgApprovalStore, PgProposalRecorder
from persistence.checkpoint import postgres_checkpointer
from persistence.db import create_engine_from_env, database_url
from persistence.effect import PgEffectPort
from persistence.effect_gates import PolicyEffectGates
from persistence.harness_stores import PgAssignmentStore, PgRunStore
from persistence.outbox import OutboxDispatcher
from persistence.tasks import PgInvestigationTaskSink
from task_services.platform import PlatformServices, Denied
from task_services.routines import RoutineServices
from template.effects import PgEffectCatalog, evidence_gates_for, template_version
from template.repository import policy_repository

logger = logging.getLogger("cai.worker")
REPO_ROOT = Path(__file__).resolve().parents[3]


class MissingSetting(RuntimeError):
    pass


def _required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise MissingSetting(f"Chưa đặt {name} (xem .env.example)")
    return value


@dataclass(frozen=True)
class RunnerSettings:
    config_dir: Path
    policy_dir: Path
    org_id: str | None
    poll_seconds: float
    model_timeout_seconds: float
    max_output_tokens: int
    approval_ttl: timedelta
    outbox_batch_size: int
    source_provider: str = "fixture"

    @classmethod
    def from_env(cls) -> "RunnerSettings":
        config_dir = Path(os.environ.get("CAI_CONFIG_DIR", REPO_ROOT / "configs"))
        source_provider = os.environ.get("CAI_SOURCE_PROVIDER", "fixture")
        if source_provider not in ("fixture", "google"):
            raise MissingSetting("CAI_SOURCE_PROVIDER chỉ nhận 'fixture' hoặc 'google'")
        return cls(
            config_dir=config_dir,
            policy_dir=Path(os.environ.get("CAI_POLICY_DIR", config_dir / "policies")),
            org_id=os.environ.get("CAI_ORG_ID") or None,
            poll_seconds=positive_number("CAI_WORKER_POLL_SECONDS"),
            model_timeout_seconds=positive_number("CAI_MODEL_TIMEOUT_SECONDS"),
            max_output_tokens=positive_number("CAI_MODEL_MAX_OUTPUT_TOKENS", integer=True),
            approval_ttl=timedelta(hours=positive_number("CAI_APPROVAL_TTL_HOURS")),
            outbox_batch_size=positive_number("CAI_OUTBOX_DISPATCH_BATCH", integer=True),
            source_provider=source_provider,
        )


class ChildScopes:
    """ChildScopeFactory: scope con do Coordination dẫn xuất, không lấy theo lời model."""

    def __init__(self, services: PlatformServices) -> None:
        self._services = services

    def narrow(self, parent, *, target_agent_id: str) -> str:
        return self._services.narrow_child_scope(parent, target_agent_id=target_agent_id)



class CurrentToolAccess:
    """Fixture adapter vẫn kiểm requester, agent và scope hiện hành trước trả dữ liệu."""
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


def build_source_ports(settings: RunnerSettings, engine, client, fixtures: Path, guard) -> tuple:
    """Chọn adapter nguồn theo CAI_SOURCE_PROVIDER (ADR 008 giai đoạn 1).

    'fixture' (mặc định) giữ hành vi cũ cho mọi test và demo cơ chế. 'google' đọc
    số liệu từ Google Sheets và KB từ Google Drive; cần CAI_GOOGLE_* trong .env và
    corpus đã ingest (`npm run google:ingest`) — thiếu sẽ dừng khởi động hoặc trả
    kết quả lỗi có cấu trúc, không fallback ngầm sang fixture.
    """
    if settings.source_provider == "fixture":
        return (
            FixtureMetricsPort(fixtures / "metrics.json", guard.permits),
            FixtureKnowledgePort(fixtures / "knowledge.json", guard.permits),
        )
    from integrations.google_auth import GoogleCredentials
    from integrations.google_drive import GoogleDriveKnowledgePort, _load_embed_config
    from integrations.google_sheets import GoogleSheetsMetricsPort

    credentials = GoogleCredentials.from_env()
    embed_config = _load_embed_config(settings.config_dir)
    metrics = GoogleSheetsMetricsPort(
        credentials,
        sheet_id=_required("CAI_GOOGLE_SHEET_ID"),
        range_name=os.environ.get("CAI_GOOGLE_SHEET_RANGE", "Sheet1"),
        definitions_path=fixtures / "metrics.json",
        access_check=guard.permits,
    )
    knowledge = GoogleDriveKnowledgePort(
        credentials,
        folder_id=_required("CAI_GOOGLE_DRIVE_FOLDER_ID"),
        engine=engine,
        embed_client=client,
        config_dir=settings.config_dir,
        access_check=guard.permits,
        min_similarity=float(_required("CAI_GOOGLE_RAG_MIN_SIMILARITY")),
    )
    return metrics, knowledge


def build_worker(engine, checkpointer, settings: RunnerSettings) -> Worker:
    # Org có Template: policy sinh từ Template version hiện hành; org khác: file policy (Spec 009).
    policies = policy_repository(engine, settings.policy_dir)
    services = PlatformServices(engine, policies=policies)
    client = OpenAI(api_key=_required("OPENAI_API_KEY"))
    fixtures = settings.config_dir / "fixtures"
    guard = CurrentToolAccess(services)
    metrics, knowledge = build_source_ports(settings, engine, client, fixtures, guard)
    effect = PgEffectPort(engine, gates=PolicyEffectGates(engine, policies=policies))
    effect_catalog = PgEffectCatalog(engine)
    approvals = PgApprovalStore(engine)

    def family(snapshot: RuntimeSnapshot):
        # Graph code/adapter hiện hành; prompt, model, budget và topology lấy từ run bundle.
        registry = SnapshotAgentRegistry(snapshot)
        model = OpenAIModelPort(client, registry, max_output_tokens=snapshot.max_output_tokens,
            request_timeout_seconds=snapshot.model_timeout_seconds)
        model = RoutineHeadlineModel(model, services, fixtures / "headline.json", {"agent-headline"})
        evidence_gates = LEGACY_EVIDENCE_GATES
        if snapshot.template is not None:
            model = MemberContextModel(model, engine, registry, effect_catalog=effect_catalog)
            with engine.connect() as conn:
                template = template_version(conn, snapshot.template.org_id, snapshot.template.version)
            evidence_gates = evidence_gates_for(template)
        model = AuthorizedContextModel(model, services)
        run_store = PgPinnedRunStore(engine, snapshot)
        specialists = {
            config.agent_id: build_specialist_graph(
                model=model, checkpointer=checkpointer,
                metrics=metrics if "read_metrics" in effective_tools(config) else None,
                knowledge=knowledge if "retrieve_evidence" in effective_tools(config) else None)
            for config in registry.agents().values()
            if config.delegation_role == "specialist" and config.supervisor_agent_id is None
        }
        coordinator_graph = build_coordinator_graph(model=model, effect=effect, checkpointer=checkpointer,
            effect_catalog=effect_catalog, evidence_gates=evidence_gates)
        coordinators = {}
        for config in registry.agents().values():
            if config.delegation_role != "coordinator" and config.supervisor_agent_id is None:
                continue
            graph = (build_coordinator_graph(model=model, effect=effect, checkpointer=checkpointer,
                         relay_child_result=True, effect_catalog=effect_catalog, evidence_gates=evidence_gates)
                     if config.supervisor_agent_id else coordinator_graph)
            coordinators[config.agent_id] = Coordinator(
                coordinator_agent_id=config.agent_id, coordinator_graph=graph,
                specialist_graphs=specialists, runs=run_store,
                assignments=PgAssignmentStore(engine),
                proposals=PgProposalRecorder(approvals, approval_ttl=settings.approval_ttl),
                child_scopes=ChildScopes(services), nested_coordinators=coordinators,
                allowed_delegate_agent_ids=tuple(config.delegate_agent_ids),
                task_sink=PgInvestigationTaskSink(engine))
        # Leaf specialist cũng có thể được chat trực tiếp, dùng cùng tool graph đã giới hạn.
        roots = {key: Coordinator(coordinator_agent_id=key, coordinator_graph=graph,
            specialist_graphs={}, runs=run_store, assignments=PgAssignmentStore(engine),
            allowed_delegate_agent_ids=()) for key, graph in specialists.items()}
        return {**roots, **coordinators}

    def coordinator_for_agent(agent_id: str) -> Coordinator:
        # New request có thể dùng config mới; không tái sử dụng FileAgentRegistry cache cũ.
        with engine.connect() as conn:
            org = conn.execute(select(principals.c.org_id).where(
                principals.c.principal_id == agent_id, principals.c.kind == "agent",
                principals.c.status == "active")).scalar_one()
        registry = effective_registry(engine, settings.config_dir, org)
        snapshot = RuntimeSnapshot.capture(registry, max_output_tokens=settings.max_output_tokens,
            model_timeout_seconds=settings.model_timeout_seconds)
        coordinators = family(snapshot)
        if agent_id not in coordinators:
            raise MissingSetting(f"agent {agent_id} không phải coordinator trong configs/agents")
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
        org_id=settings.org_id)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = RunnerSettings.from_env()
    stopping = False

    def request_stop(*_: object) -> None:
        nonlocal stopping
        stopping = True
        logger.info("nhận tín hiệu dừng, kết thúc sau lượt hiện tại")

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)

    engine = create_engine_from_env()
    dispatcher = OutboxDispatcher(engine)
    routines = RoutineServices(PlatformServices(engine, policies=policy_repository(engine, settings.policy_dir)))
    with postgres_checkpointer(database_url()) as checkpointer:
        worker = build_worker(engine, checkpointer, settings)
        logger.info("worker sẵn sàng (org=%s, poll=%ss)", settings.org_id or "tất cả", settings.poll_seconds)
        while not stopping:
            try:
                routines.tick(org_id=settings.org_id)
                processed = worker.poll_once()
                if processed is not None:
                    logger.info("request %s -> run %s (%s)", processed.request_id, processed.run_id, processed.status)
                for resumed in [*worker.resume_decided_runs(), *worker.resume_replied_runs()]:
                    logger.info("resume run %s -> %s", resumed.run_id, resumed.status)
                # Phát outbox sau mutation của lượt này; event commit trước mà chưa gán seq
                # (worker chết giữa chừng) sẽ được gán ở lượt kế, không mất event.
                dispatched = dispatcher.dispatch_once(batch_size=settings.outbox_batch_size)
                if dispatched:
                    logger.info("đã gán delivery_seq cho %s event", dispatched)
                if processed is None and not dispatched:
                    time.sleep(settings.poll_seconds)
            except Exception:  # một request lỗi không được làm chết worker
                logger.exception("lỗi khi xử lý; thử lại ở lượt sau")
                time.sleep(settings.poll_seconds)
    engine.dispose()


if __name__ == "__main__":
    main()
