"""Trạng thái và làm mới corpus của org trên màn quản trị (Spec 032 §1).

- Quyền: `connector.manage` trên `org:<org_id>` (như trang Kết nối — admin kết nối Google rồi làm mới corpus), qua
  `PlatformServices.authorize` (có audit) trước khi đọc Template.
- `listing`: mọi corpus của Template hiện hành kèm nguồn (connector, chiến lược) và — với corpus Drive qua kết nối của
  org (`workspace_drive`) — trạng thái `pending | ready`, snapshot hiện hành (số tài liệu, file bị bỏ qua, lúc làm mới),
  lỗi lần làm mới gần nhất + gợi ý. Corpus khác (`fixture_file`, `google_drive` cũ) là `static` / `legacy`.
- `refresh`: nạp lại corpus Drive qua MCP server Google → snapshot mới (run mới thấy bản mới, run cũ giữ bản đã ghim);
  corpus `indexed` còn ingest (embedder OpenAI khi có `OPENAI_API_KEY`). Lỗi nguồn (chưa kết nối Google, thiếu biến
  thư mục…) không phải lỗi HTTP: trả `ok: false` + mã, trạng thái giữ nguyên. Audit `corpus.refreshed`.
"""

import os
from collections.abc import Callable
from typing import Any

from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from knowledge.drive_corpus import (
    HINTS, WORKSPACE_DRIVE, CorpusSnapshotStore, WorkspaceDriveLoader, refresh_corpus,
)
from persistence.audit import append_audit
from task_services.platform import NotFound
from template.errors import TemplateNotConfigured
from template.repository import current_pin, load_template

EmbedderFactory = Callable[[], Any]


def embedder_from_env() -> EmbedderFactory | None:
    """Embedder cho corpus `indexed` (lazy, cùng cấu hình pin với ingest); không có `OPENAI_API_KEY` → None."""
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        return None

    def factory():
        from openai import OpenAI

        from knowledge.embedding import OpenAIEmbedder, load_embedding_config
        from task_services.agent_configuration import config_directory

        return OpenAIEmbedder(OpenAI(api_key=os.environ["OPENAI_API_KEY"]), load_embedding_config(config_directory()))

    return factory


class CorpusServices:
    def __init__(self, services, *, loader: WorkspaceDriveLoader | None = None,
                 embedder: EmbedderFactory | None = None) -> None:
        self.services = services
        self.engine = services.engine
        self._loader = loader or WorkspaceDriveLoader()
        self._embedder = embedder if embedder is not None else embedder_from_env()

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
        states = store.states(context.org_id)
        items = []
        for corpus in template.corpora:
            item: dict[str, Any] = {
                "corpus_id": corpus.corpus_id, "description": corpus.description, "strategy": corpus.strategy,
                "connector": corpus.source.connector, "refreshable": corpus.source.connector == WORKSPACE_DRIVE,
                "status": "static", "documents": None, "skipped": [], "refreshed_at": None, "snapshot_id": None,
                "last_error": None}
            if corpus.source.connector == "google_drive":
                item["status"] = "legacy"
            if corpus.source.connector == WORKSPACE_DRIVE:
                state = states.get(corpus.corpus_id) or {}
                current = store.current(template, corpus)
                item["status"] = "ready" if current is not None else "pending"
                if current is not None:
                    item |= {"snapshot_id": current.snapshot_id, "documents": len(current.documents),
                             "skipped": [entry for entry in current.skipped if entry.get("reason")][:20],
                             "refreshed_at": state.get("refreshed_at")}
                if state.get("last_error_code"):
                    code = state["last_error_code"]
                    item["last_error"] = {"code": code, "message": state.get("last_error_message") or "",
                                          "hint": HINTS.get(code), "at": state.get("last_attempt_at")}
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
