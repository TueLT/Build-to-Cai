"""Trạng thái và làm mới corpus của org trên màn quản trị (Spec 032 §1).

- Quyền: `connector.manage` trên `org:<org_id>` (như trang Kết nối — admin kết nối Google rồi làm mới corpus), qua
  `PlatformServices.authorize` (có audit) trước khi đọc Template.
- `listing`: mọi corpus của Template hiện hành kèm nguồn (connector, chiến lược) và — với corpus Drive qua kết nối của
  org (`workspace_drive`) — trạng thái `pending | ready`, snapshot hiện hành (số tài liệu, file bị bỏ qua, lúc làm mới),
  lỗi lần làm mới gần nhất + gợi ý. Corpus khác (`fixture_file`, `google_drive` cũ) là `static` / `legacy`.
- `drive_statuses` / `status_view` (Spec 093 §1): trạng thái corpus Drive của một org theo version hiện hành, dùng
  chung cho `listing`, tab Spaces và mục "Cần chú ý" của Tổng quan. Chỉ cấu hình, số đếm và lỗi (mã + gợi ý).
- `refresh`: nạp lại corpus Drive qua MCP server Google → snapshot mới (run mới thấy bản mới, run cũ giữ bản đã ghim);
  corpus `indexed` còn ingest (embedder OpenAI khi có `OPENAI_API_KEY`). Lỗi nguồn (chưa kết nối Google, thiếu biến
  thư mục…) không phải lỗi HTTP: trả `ok: false` + mã, trạng thái giữ nguyên. Audit `corpus.refreshed`.
"""

from collections.abc import Callable
from typing import Any

from sqlalchemy import select

from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from knowledge.drive_corpus import (
    HINTS, WORKSPACE_DRIVE, CorpusSnapshotStore, DriveCorpusStatus, WorkspaceDriveLoader, refresh_corpus,
)
from persistence.audit import append_audit
from persistence.schema import template_current, template_versions
from task_services.platform import NotFound
from template.errors import TemplateNotConfigured
from template.model import Template
from template.repository import current_pin, load_template

EmbedderFactory = Callable[[], Any]


def embedder_from_env(engine=None) -> EmbedderFactory | None:
    """Embedder cho corpus `indexed` theo endpoint pin trong catalog; thiếu khóa endpoint → None.

    Có `engine` thì lời gọi embedding ghi vào sổ usage (Spec 122; org do `ingest_documents` đặt).
    """
    from knowledge.embedding import embedding_api_key, embedding_client, load_embedding_config
    from task_services.agent_configuration import config_directory

    config = load_embedding_config(config_directory())
    if embedding_api_key(config) is None:
        return None

    def factory():
        from knowledge.embedding import OpenAIEmbedder

        client = embedding_client(config)
        if engine is not None:
            from harness.runtime.metering import MeteredClient
            from harness.runtime.pricing import load_prices
            from persistence.usage_ledger import UsageLedger

            ledger = UsageLedger(engine, load_prices(str(config_directory())))
            client = MeteredClient(client, ledger, provider=config.provider, purpose="embedding")
        return OpenAIEmbedder(client, config)

    return factory


def version_created_at(conn, org_id: str):
    """Lúc tạo version Template hiện hành của org (None = chưa có Template)."""
    return conn.execute(select(template_versions.c.created_at).join(template_current, (
        template_current.c.org_id == template_versions.c.org_id)
        & (template_current.c.version == template_versions.c.version))
        .where(template_current.c.org_id == org_id)).scalar_one_or_none()


def drive_statuses(engine, template: Template, conn=None) -> list[DriveCorpusStatus]:
    """Trạng thái corpus Drive của Template hiện hành của org (`attempted` tính từ lúc có version này)."""
    if conn is None:
        with engine.connect() as own:
            since = version_created_at(own, template.org_id)
    else:
        since = version_created_at(conn, template.org_id)
    return CorpusSnapshotStore(engine).statuses(template, since=since)


def last_error(statuses: list[DriveCorpusStatus]) -> DriveCorpusStatus | None:
    """Corpus chưa sẵn sàng có lỗi gần nhất (theo lần thử), để màn quản trị hiện một gợi ý."""
    failed = [item for item in statuses if not item.ready and item.error_code and item.last_attempt_at is not None]
    return max(failed, key=lambda item: item.last_attempt_at, default=None)


def status_view(item: DriveCorpusStatus) -> dict[str, Any]:
    """Một corpus Drive cho admin org gốc (SpaceView.corpora): không tên file, không nội dung (Spec 087 §6)."""
    error = None
    if item.error_code and not item.ready:
        error = {"code": item.error_code, "hint": HINTS.get(item.error_code), "at": item.last_attempt_at}
    return {"corpus_id": item.corpus.corpus_id, "description": item.corpus.description,
            "status": "ready" if item.ready else "pending", "documents": item.documents, "last_error": error,
            "attempted": item.attempted}


class CorpusServices:
    def __init__(self, services, *, loader: WorkspaceDriveLoader | None = None,
                 embedder: EmbedderFactory | None = None) -> None:
        self.services = services
        self.engine = services.engine
        self._loader = loader or WorkspaceDriveLoader()
        self._embedder = embedder if embedder is not None else embedder_from_env(services.engine)

    def _manage(self, caller: str, operation: str, corpus_id: str):
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.CONNECTOR_MANAGE, ResourceType.CONNECTOR, context.org_id,
                                payload_digest=content_digest({"operation": operation, "corpus_id": corpus_id}))
        return context

    def _template(self, org_id: str):
        with self.engine.connect() as conn:
            pin = current_pin(conn, org_id)
            if pin is None:
                raise TemplateNotConfigured(org_id)
            return pin.version, load_template(conn, org_id, pin.version)

    def listing(self, caller: str) -> dict[str, Any]:
        context = self._manage(caller, "corpus.list", "*")
        version, template = self._template(context.org_id)
        store = CorpusSnapshotStore(self.engine)
        statuses = {item.corpus.corpus_id: item for item in drive_statuses(self.engine, template)}
        items = []
        for corpus in template.corpora:
            item: dict[str, Any] = {
                "corpus_id": corpus.corpus_id, "description": corpus.description, "strategy": corpus.strategy,
                "connector": corpus.source.connector, "refreshable": corpus.source.connector == WORKSPACE_DRIVE,
                "status": "static", "documents": None, "skipped": [], "refreshed_at": None, "snapshot_id": None,
                "last_error": None}
            if corpus.source.connector == "google_drive":
                item["status"] = "legacy"
            status = statuses.get(corpus.corpus_id)
            if status is not None:
                item["status"] = "ready" if status.ready else "pending"
                if status.ready:
                    current = store.snapshot(template.org_id, corpus.corpus_id, status.snapshot_id)
                    skipped = current.skipped if current is not None else []
                    item |= {"snapshot_id": status.snapshot_id, "documents": status.documents,
                             "skipped": [entry for entry in skipped if entry.get("reason")][:20],
                             "refreshed_at": status.refreshed_at}
                if status.error_code:
                    item["last_error"] = {"code": status.error_code, "message": status.error_message or "",
                                          "hint": HINTS.get(status.error_code), "at": status.last_attempt_at}
            items.append(item)
        return {"template_version": version, "corpora": items}

    def refresh(self, caller: str, corpus_id: str) -> dict[str, Any]:
        context = self._manage(caller, "corpus.refresh", corpus_id)
        _, template = self._template(context.org_id)
        corpus = next((item for item in template.corpora if item.corpus_id == corpus_id), None)
        if corpus is None:
            raise NotFound(corpus_id)
        if corpus.source.connector != WORKSPACE_DRIVE:
            from api.errors import ApiError

            raise ApiError(422, "corpus_not_refreshable",
                           f"Corpus {corpus_id} không lấy từ Drive qua kết nối của org (connector "
                           f"{corpus.source.connector}); không có gì để làm mới.")
        summary = refresh_corpus(self.engine, template, corpus, actor=context.initiator_user_id, loader=self._loader,
                                 embedder=self._embedder)
        with self.engine.begin() as conn:
            append_audit(conn, org_id=context.org_id, actor_id=context.initiator_user_id, event="corpus.refreshed",
                         resource_type="corpus", resource_id=corpus_id, decision="allow" if summary["ok"] else "deny",
                         reason_code=summary.get("error_code") or ("created" if summary.get("created") else "unchanged"))
        hint = HINTS.get(summary.get("error_code") or "")
        return {"corpus_id": corpus_id, "ok": summary["ok"], "snapshot_id": summary.get("snapshot_id"),
                "created": bool(summary.get("created")), "documents": summary.get("documents"),
                "error_code": summary.get("error_code"), "message": summary.get("message"), "hint": hint}
