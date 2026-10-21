"""Tự nạp corpus Drive chưa sẵn sàng trong worker (Spec 093 §3).

- **Nhịp:** chỉ worker leader chạy, mỗi `CAI_CORPUS_AUTOLOAD_SECONDS` giây (mặc định 60, `0` = tắt), trong thread nền;
  mỗi lúc tối đa một lượt (`CorpusAutoloadLoop`). Lượt đầu chạy ngay khi worker thành leader.
- **Chọn corpus:** mỗi lượt xét mọi org active có Template hiện hành (worker giới hạn một org — `org_id` của runner —
  thì chỉ org đó và space của nó), mọi corpus Drive chưa có snapshot hiện hành (khớp
  nguồn):
  - chưa thử từ lúc có version Template hiện hành (corpus mới khi mở/nâng space, nguồn đổi ở version mới) → nạp;
  - lỗi gần nhất `google_not_connected` / `google_reauth_required` → nạp khi tài khoản Google của org kết nối (org gốc,
    Spec 087 §8) đang `connected` (hỏi server một lần mỗi lượt cho mỗi org kết nối) và lần thử trước cách ≥ 60 giây;
  - lỗi khác → nạp lại khi lần thử trước cách ≥ 15 phút.
  Corpus đã sẵn sàng không đồng bộ lại (bản sửa trên Drive vẫn cần "Làm mới corpus").
- **Nạp:** `refresh_corpus` (cùng loader, embedder với nút làm mới), actor `system:corpus-autoload`; lỗi chỉ ghi vào
  `corpus_states` và log, không chặn vòng worker.
"""

import logging
import math
import os
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, or_, select

from integrations.mcp_account import account_status
from integrations.mcp_directory import DirectoryError, load_directory
from knowledge.drive_corpus import (
    CorpusSnapshotStore, DriveCorpusStatus, EmbedderFactory, WorkspaceDriveLoader, drive_corpora, refresh_corpus,
)
from persistence.orgs import root_org
from persistence.schema import orgs, template_current, template_versions
from persistence.tenancy import system_entry, tenant_scope
from runtime_config import ConfigurationError
from template.connectors import WorkspaceDriveParams
from template.model import Template
from template.repository import load_template

logger = logging.getLogger("cai.corpus_autoload")
AUTOLOAD_ACTOR = "system:corpus-autoload"
INTERVAL_ENV = "CAI_CORPUS_AUTOLOAD_SECONDS"
DEFAULT_INTERVAL_SECONDS = "60"
# Lỗi vì tài khoản Google của org: thử lại ngay khi tài khoản kết nối lại (cách lần trước ít nhất ACCOUNT_RETRY).
ACCOUNT_ERRORS = frozenset({"google_not_connected", "google_reauth_required"})
ACCOUNT_RETRY = timedelta(seconds=60)
ERROR_RETRY = timedelta(minutes=15)
# Lỗi không đến từ nguồn (tham số hỏng, lỗi DB…): ghi mã này để lượt sau áp nhịp ERROR_RETRY thay vì thử lại mỗi lượt.
UNEXPECTED_ERROR = "autoload_error"

AccountCheck = Callable[[str, str], bool]


def autoload_interval_from_env() -> float:
    """Giây giữa hai lượt tự nạp; `0` = tắt. Sai giá trị → dừng khởi động worker (không echo giá trị)."""
    raw = os.environ.get(INTERVAL_ENV, DEFAULT_INTERVAL_SECONDS)
    try:
        value = float(raw)
        if not math.isfinite(value) or value < 0:
            raise ValueError
    except (ValueError, TypeError, OverflowError):
        raise ConfigurationError(f"{INTERVAL_ENV} phải là số giây không âm (0 = tắt)") from None
    return value


def account_connected(connection_org: str, directory_id: str) -> bool:
    """Tài khoản của org kết nối trên mục danh mục `directory_id` đang `connected` (server lỗi → không)."""
    try:
        entry = load_directory().get(directory_id)
    except DirectoryError:
        return False
    if entry is None:
        return False
    if not entry.org_oauth:
        return True  # server không có luồng tài khoản của org: không có gì để chờ kết nối lại
    return account_status(entry, connection_org).status == "connected"


class CorpusAutoloader:
    def __init__(self, engine: Engine, *, loader: WorkspaceDriveLoader | None = None,
                 embedder: EmbedderFactory | None = None, account: AccountCheck | None = None,
                 now: Callable[[], datetime] | None = None, org_id: str | None = None) -> None:
        self._engine = engine
        self._org_id = org_id
        self._loader = loader or WorkspaceDriveLoader()
        self._embedder = embedder
        self._account = account or account_connected
        self._now = now or (lambda: datetime.now(UTC))
        self._templates: dict[tuple[str, int], Template] = {}

    @system_entry("corpus autoload: corpus Drive chưa nạp của mọi org")
    def run_once(self) -> list[dict[str, Any]]:
        """Một lượt: nạp các corpus đến hạn; trả tóm tắt từng lần nạp (không có nội dung tài liệu)."""
        now = self._now()
        query = (select(template_current.c.org_id, template_versions.c.version, template_versions.c.created_at)
                 .join(template_versions, (template_versions.c.org_id == template_current.c.org_id)
                       & (template_versions.c.version == template_current.c.version))
                 .outerjoin(orgs, orgs.c.org_id == template_current.c.org_id)
                 .where(or_(orgs.c.status.is_(None), orgs.c.status == "active"))
                 .order_by(template_current.c.org_id))
        if self._org_id is not None:
            query = query.where(or_(template_current.c.org_id == self._org_id, orgs.c.parent_org_id == self._org_id))
        with self._engine.connect() as conn:
            rows = conn.execute(query).all()
        store = CorpusSnapshotStore(self._engine)
        accounts: dict[tuple[str, str], bool] = {}
        summaries = []
        for row in rows:
            template = self._template(row.org_id, row.version)
            if not drive_corpora(template):
                continue
            # Nạp của một corpus chạy trong cây tenant của org đó (Spec 110); chỉ bước quét ở trên đi qua mọi org.
            with tenant_scope(row.org_id):
                for status in store.statuses(template, since=row.created_at):
                    if self._due(status, now, lambda status=status: self._connected(template, status, accounts)):
                        summaries.append(self._load(store, template, status))
        return summaries

    @staticmethod
    def _due(status: DriveCorpusStatus, now: datetime, connected: Callable[[], bool]) -> bool:
        if status.ready:
            return False
        if not status.attempted or status.last_attempt_at is None:
            return True
        waited = now - status.last_attempt_at
        if status.error_code in ACCOUNT_ERRORS:
            return waited >= ACCOUNT_RETRY and connected()
        return waited >= ERROR_RETRY

    def _connected(self, template: Template, status: DriveCorpusStatus, accounts: dict[tuple[str, str], bool]) -> bool:
        try:
            directory_id = WorkspaceDriveParams.model_validate(status.corpus.source.params).directory_id
        except ValueError:
            return True  # tham số hỏng: để lần nạp ghi lỗi như nút làm mới
        with self._engine.connect() as conn:
            connection = root_org(conn, template.org_id)
        key = (connection, directory_id)
        if key not in accounts:
            accounts[key] = self._account(connection, directory_id)
        return accounts[key]

    def _template(self, org_id: str, version: int) -> Template:
        key = (org_id, version)
        if key not in self._templates:
            with self._engine.connect() as conn:
                self._templates[key] = load_template(conn, org_id, version)
        return self._templates[key]

    def _load(self, store: CorpusSnapshotStore, template: Template, status: DriveCorpusStatus) -> dict[str, Any]:
        corpus_id = status.corpus.corpus_id
        try:
            summary = refresh_corpus(self._engine, template, status.corpus, actor=AUTOLOAD_ACTOR, loader=self._loader,
                                     embedder=self._embedder)
        except Exception as error:  # noqa: BLE001 — một corpus lỗi không chặn corpus khác hay vòng worker
            logger.exception("tự nạp corpus %s/%s lỗi", template.org_id, corpus_id)
            message = f"{type(error).__name__}: {error}"
            store.record_failure(template.org_id, corpus_id, UNEXPECTED_ERROR, message)
            return {"org_id": template.org_id, "corpus_id": corpus_id, "ok": False, "error_code": UNEXPECTED_ERROR,
                    "message": message}
        if summary["ok"]:
            logger.info("tự nạp corpus %s/%s: %s tài liệu", template.org_id, corpus_id, summary.get("documents"))
        else:
            logger.warning("tự nạp corpus %s/%s chưa được: %s", template.org_id, corpus_id, summary.get("error_code"))
        return {"org_id": template.org_id, **summary}


class CorpusAutoloadLoop:
    """Gọi `tick` từ vòng worker (leader): đến nhịp thì chạy một lượt ở thread nền, mỗi lúc tối đa một lượt."""

    def __init__(self, autoloader: CorpusAutoloader, interval: float, *,
                 spawn: Callable[[Callable[[], None]], None] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._autoloader = autoloader
        self._interval = interval
        self._spawn = spawn or (lambda work: threading.Thread(target=work, name="cai-corpus-autoload",
                                                              daemon=True).start())
        self._clock = clock
        self._running = threading.Lock()
        self._last: float | None = None

    def tick(self) -> bool:
        """True = vừa khởi động một lượt."""
        if self._interval <= 0:
            return False
        if self._last is not None and self._clock() - self._last < self._interval:
            return False
        if not self._running.acquire(blocking=False):
            return False  # lượt trước chưa xong
        self._last = self._clock()
        try:
            self._spawn(self._run)
        except Exception:
            self._running.release()
            raise
        return True

    def _run(self) -> None:
        try:
            self._autoloader.run_once()
        except Exception:  # noqa: BLE001 — lỗi một lượt chỉ log, lượt sau thử lại
            logger.exception("lượt tự nạp corpus lỗi; thử lại ở lượt sau")
        finally:
            self._running.release()
