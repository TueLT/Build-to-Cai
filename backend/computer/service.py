"""Phiên máy tính trong PostgreSQL (Spec 170 §1–§4, Spec 171 §2–§4, Spec 172 §4, §7).

- **Khóa phiên** `(org, agent, người yêu cầu, loại)`; tối đa một phiên sống (`starting`/`ready`/`ending`, unique index).
- **Lease**: một run lái phiên tại một thời điểm (`driver_run_id`, hết hạn sau `lease_seconds` nếu không gia hạn). Run
  khác chờ tối đa `busy_wait_seconds` rồi nhận `computer_busy`; người đang tiếp quản cũng làm run chờ.
- **Mở lười**: lời gọi đầu tiên tạo dòng `starting` (trần phiên của deployment và của org kiểm dưới khóa advisory), mở
  backend ngoài transaction, khôi phục hồ sơ đã lưu, rồi `ready`. Mở lỗi → `failed`, model nhận `computer_unavailable`.
- **Kết thúc**: `ending` (phiên mới cùng khóa chờ, để không khôi phục hồ sơ cũ) → chụp hồ sơ, mã hoá (purpose
  `computer.profile`), cất kho blob của org → dừng backend → `ended`.
- **Bộ quét** (`sweep`): phiên rảnh quá `idle_seconds` không giữ, quá `max_seconds`, `starting`/`ending` kẹt; xoá trace
  quá hạn lưu (ảnh do GC blob dọn).

Service không kiểm quyền: route API và port của harness kiểm trước khi gọi.
"""

import json
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import (
    Engine,
    and_,
    delete,
    exists,
    func,
    insert,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from computer.backends import (
    BackendUnavailable,
    ComputerBackend,
    Handle,
    ProfileSnapshot,
    StartRequest,
    backend_for,
)
from computer.devices import ONLINE_SECONDS as DEVICE_ONLINE_SECONDS
from computer.devices import ComputerDevices
from computer.devices import profile_id as device_profile_id
from computer.netpolicy import DomainPolicy, NetworkRules, PolicyError
from computer.settings import ComputerSettings, computer_settings
from governance import crypto
from persistence.audit import append_audit
from persistence.blobs import BlobNotFound, BlobStore, default_blob_store
from persistence.schema import (
    COMPUTER_LIVE_STATUSES,
    computer_actions,
    computer_device_sites,
    computer_devices,
    computer_policies,
    computer_profiles,
    computer_saved_logins,
    computer_sessions,
    runs,
)
from persistence.tenancy import system_entry, tenant_scope

logger = logging.getLogger("cai.computer")

PROFILE_PURPOSE = "computer.profile"
LOGIN_PURPOSE = "computer.login"
TOKEN_PURPOSE = "computer.session"
# Phiên kẹt ở `starting`/`ending` quá lâu (worker chết giữa chừng) → bộ quét dọn.
STUCK_SECONDS = 300
# Tham chiếu ảnh trả model trong `ToolCallResult.images` (Spec 170 §7).
IMAGE_REF_PREFIX = "cimg:"
_CAPACITY_LOCK = 0x63616963  # "caic": một khóa advisory cho trần phiên
_POLL_SECONDS = 0.5
_TRACE_BATCH = 500

AUDIT_SESSION_ENDED = "computer.session_ended"
AUDIT_PROFILE_TOO_LARGE = "computer.profile_too_large"
AUDIT_POLICY_UPDATED = "computer.policy_updated"
AUDIT_TAKE_OVER = "computer.take_over"
AUDIT_RETURN_CONTROL = "computer.return_control"
AUDIT_SAVED_LOGIN_SAVED = "computer.saved_login_saved"
AUDIT_SAVED_LOGIN_USED = "computer.saved_login_used"
AUDIT_SAVED_LOGIN_DELETED = "computer.saved_login_deleted"
AUDIT_COMPUTER_RESET = "computer.reset"
AUDIT_SIGN_IN = "computer.sign_in"


EVIDENCE_MAX_CHARS = 50_000


class ComputerError(Exception):
    """Lỗi có mã cho model và UI (Spec 170 §10). `message` là câu cho model; UI dịch theo `code`."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


MESSAGES = {
    "computer_busy": "Máy tính của agent đang bận với việc khác. Thử lại sau hoặc làm phần việc khác trước.",
    "computer_user_control": "Người dùng đang điều khiển máy tính; đợi họ trả quyền rồi chụp màn hình để xem trạng thái.",
    "computer_capacity": "Hệ thống đang chạy tối đa số máy tính cho phép. Thử lại sau vài phút.",
    "computer_unavailable": "Máy tính của agent không mở được lúc này. Báo người dùng nếu việc cần máy tính.",
    "computer_session_lost": "Phiên trước đã kết thúc; trang đang mở không còn. Mở lại trang cần thiết.",
    "computer_starting": "Máy tính đang khởi động; thử lại sau vài giây.",
    "computer_device_offline": ("Máy tính của người dùng đang tắt hoặc chưa chạy cai-helper. Báo người dùng bật helper "
                                "trên máy của họ, hoặc chọn máy cloud trong hội thoại."),
}


def _error(code: str, detail: str | None = None) -> ComputerError:
    message = MESSAGES[code]
    return ComputerError(code, f"{message} ({detail})" if detail else message)


@dataclass(frozen=True)
class SessionKey:
    org_id: str
    agent_id: str
    principal_id: str
    kind: str  # browser | desktop
    device_id: str | None = None  # máy của chính người dùng (Spec 173 §4); None = máy cloud

    @property
    def profile_key(self) -> str:
        return f"{self.org_id}\x1f{self.agent_id}\x1f{self.principal_id}\x1f{self.kind}"


@dataclass
class Lease:
    """Quyền lái phiên của một run cho lời gọi hiện tại."""

    session_id: str
    key: SessionKey
    backend: ComputerBackend
    handle: Handle
    viewport: tuple[int, int]
    active_target_id: str | None = None
    notes: list[str] = field(default_factory=list)
    started: bool = False  # phiên vừa mở trong lời gọi này


@dataclass(frozen=True)
class SessionInfo:
    session_id: str
    org_id: str
    agent_id: str
    principal_id: str
    kind: str
    backend: str
    status: str
    controller: str
    controller_principal_id: str | None
    control_since: datetime | None
    current_url: str | None
    current_title: str | None
    viewport: tuple[int, int]
    blocked_hosts: dict[str, int]
    created_at: datetime
    last_active_at: datetime
    expires_at: datetime
    ended_at: datetime | None
    end_reason: str | None
    driver_run_id: str | None
    hold_until: datetime | None
    active_target_id: str | None = None
    device_id: str | None = None

    def to_json(self) -> dict[str, Any]:
        iso = (lambda value: value.isoformat() if value else None)
        return {"session_id": self.session_id, "agent_id": self.agent_id, "principal_id": self.principal_id,
                "kind": self.kind, "backend": self.backend, "status": self.status, "controller": self.controller,
                "control_since": iso(self.control_since), "current_url": self.current_url,
                "current_title": self.current_title, "viewport": list(self.viewport),
                "blocked_hosts": dict(self.blocked_hosts), "created_at": iso(self.created_at),
                "last_active_at": iso(self.last_active_at), "expires_at": iso(self.expires_at),
                "ended_at": iso(self.ended_at), "end_reason": self.end_reason,
                "waiting_for_user": self.hold_until is not None, "device_id": self.device_id}


@dataclass(frozen=True)
class SavedLogin:
    login_id: str
    agent_id: str
    origin: str
    username_hint: str
    created_at: datetime
    last_used_at: datetime | None

    def to_json(self) -> dict[str, Any]:
        return {"login_id": self.login_id, "agent_id": self.agent_id, "origin": self.origin,
                "username_hint": self.username_hint, "created_at": self.created_at.isoformat(),
                "last_used_at": self.last_used_at.isoformat() if self.last_used_at else None}


def mask_username(username: str) -> str:
    """`ng•••@example.com` / `ad•••`: đủ để người nhận ra tài khoản, không lộ tài khoản (Spec 171 §4)."""
    name, at, domain = username.strip().partition("@")
    return f"{name[:2]}•••{at}{domain}" if at else f"{username.strip()[:2]}•••"


def _info(row) -> SessionInfo:
    return SessionInfo(
        session_id=row.session_id, org_id=row.org_id, agent_id=row.agent_id, principal_id=row.principal_id,
        kind=row.kind, backend=row.backend, status=row.status, controller=row.controller,
        controller_principal_id=row.controller_principal_id, control_since=row.control_since,
        current_url=row.current_url, current_title=row.current_title,
        viewport=(row.viewport_width, row.viewport_height), blocked_hosts=dict(row.blocked_hosts or {}),
        created_at=row.created_at, last_active_at=row.last_active_at, expires_at=row.expires_at,
        ended_at=row.ended_at, end_reason=row.end_reason, driver_run_id=row.driver_run_id,
        hold_until=row.hold_until, active_target_id=row.active_target_id, device_id=row.device_id)


def _key(row) -> SessionKey:
    return SessionKey(row.org_id, row.agent_id, row.principal_id, row.kind, row.device_id)


def _key_filter(key: SessionKey):
    device = (computer_sessions.c.device_id.is_(None) if key.device_id is None
              else computer_sessions.c.device_id == key.device_id)
    return and_(computer_sessions.c.org_id == key.org_id, computer_sessions.c.agent_id == key.agent_id,
                computer_sessions.c.principal_id == key.principal_id, computer_sessions.c.kind == key.kind, device)


def _now(conn) -> datetime:
    return conn.execute(select(func.now())).scalar_one()


def _run_stopped(conn, org_id: str, run_id: str) -> bool:
    """Run giữ lease đã dừng (xong, lỗi, chờ người): lease của nó không còn ai lái, run khác nhận ngay thay vì chờ hết hạn."""
    status = conn.execute(select(runs.c.status).where(runs.c.org_id == org_id, runs.c.run_id == run_id)).scalar()
    return status is not None and status != "running"


def _run_waits_for_user(conn, org_id: str, run_id: str | None) -> bool:
    """Run lái phiên đang dừng ở thẻ duyệt/đăng nhập/giao bước của phiên (`hold`): agent thật sự đang chờ người."""
    if run_id is None:
        return False
    status = conn.execute(select(runs.c.status).where(runs.c.org_id == org_id, runs.c.run_id == run_id)).scalar()
    return status == "waiting_human"


class ComputerSessions:
    def __init__(self, engine: Engine, *, settings: ComputerSettings | None = None, blobs: BlobStore | None = None,
                 backends: Callable[[str], ComputerBackend] = backend_for,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._engine = engine
        self._settings = settings
        self._blobs = blobs
        self._backend_for = backends
        self._backends: dict[str, ComputerBackend] = {}
        self._sleep = sleep

    @property
    def settings(self) -> ComputerSettings:
        if self._settings is None:
            self._settings = computer_settings()
        return self._settings

    @property
    def blobs(self) -> BlobStore:
        if self._blobs is None:
            self._blobs = default_blob_store()
        return self._blobs

    def backend(self, name: str) -> ComputerBackend:
        if name not in self._backends:
            self._backends[name] = self._backend_for(name)
        return self._backends[name]

    def backend_name(self, kind: str, device_id: str | None = None) -> str:
        if device_id is not None:
            return "device"
        return self.settings.browser_backend if kind == "browser" else self.settings.desktop_backend

    # --- chính sách mạng (Spec 172 §4) ---

    def policy(self, org_id: str) -> tuple[DomainPolicy, int]:
        with self._engine.connect() as conn:
            row = conn.execute(select(computer_policies).where(computer_policies.c.org_id == org_id)).first()
        if row is None:
            return DomainPolicy(), 0
        return DomainPolicy.from_json({"mode": row.mode, "allow": row.allow, "deny": row.deny, "ask": row.ask}), \
            row.version

    def rules_for(self, org_id: str) -> NetworkRules:
        settings = self.settings
        return NetworkRules(policy=self.policy(org_id)[0], deployment_deny=settings.deny_domains,
                            allow_loopback=settings.allow_loopback, allowed_ports=settings.allowed_ports)

    def set_policy(self, org_id: str, data: object, *, actor_id: str, expected_version: int | None = None
                   ) -> tuple[DomainPolicy, int]:
        """Ghi chính sách (đã kiểm mẫu) và đẩy tới phiên đang sống của org. `expected_version` lệch → ValueError."""
        policy = DomainPolicy.from_json(data)
        values = {"mode": policy.mode, "allow": list(policy.allow), "deny": list(policy.deny), "ask": list(policy.ask),
                  "updated_by": actor_id}
        with self._engine.begin() as conn:
            current = conn.execute(select(computer_policies.c.version).where(computer_policies.c.org_id == org_id)
                                   .with_for_update()).scalar_one_or_none()
            if expected_version is not None and (current or 0) != expected_version:
                raise ValueError("version_conflict")
            if current is None:
                conn.execute(insert(computer_policies).values(org_id=org_id, version=1, **values))
                version = 1
            else:
                version = current + 1
                conn.execute(update(computer_policies).where(computer_policies.c.org_id == org_id)
                             .values(version=version, updated_at=func.now(), **values))
            append_audit(conn, org_id=org_id, actor_id=actor_id, event=AUDIT_POLICY_UPDATED,
                         resource_type="computer_policy", resource_id=org_id, decision="allow",
                         reason_code=policy.mode)
            live = conn.execute(select(computer_sessions).where(
                computer_sessions.c.org_id == org_id, computer_sessions.c.status == "ready")).all()
        rules = self.rules_for(org_id)
        for row in live:
            try:
                self.backend(row.backend).set_rules(self._handle(row), rules)
            except Exception:  # phiên chết/không tới được: phiên mới sẽ nhận chính sách mới khi mở
                logger.warning("computer: không đẩy được chính sách tới phiên %s", row.session_id, exc_info=True)
        return policy, version

    # --- mở và lái phiên ---

    def acquire(self, key: SessionKey, *, run_id: str, wait_seconds: float | None = None) -> Lease:
        """Lease của `run_id` trên phiên của khóa (mở mới khi chưa có). Raise `ComputerError`."""
        wait = self.settings.busy_wait_seconds if wait_seconds is None else wait_seconds
        deadline = time.monotonic() + wait
        busy_code = "computer_busy"
        while True:
            try:
                state, row = self._claim(key, run_id)
            except IntegrityError:
                continue  # phiên của khóa vừa được tạo ở process khác: đọc lại
            if state == "lease":
                return self._lease(row, notes=self._take_note(row.session_id))
            if state == "start":
                return self._start(key, row, run_id)
            if state == "expired":
                self.end(row.session_id, reason="max_age")
                continue
            busy_code = state
            if time.monotonic() >= deadline:
                raise _error(busy_code)
            self._sleep(_POLL_SECONDS)

    def _claim(self, key: SessionKey, run_id: str) -> tuple[str, Any]:
        settings = self.settings
        live = and_(_key_filter(key), computer_sessions.c.status.in_(COMPUTER_LIVE_STATUSES))
        with self._engine.begin() as conn:
            row = conn.execute(select(computer_sessions).where(live).with_for_update()).first()
            now = _now(conn)
            if row is not None:
                if row.status == "ending" or (row.status == "starting" and row.driver_run_id != run_id):
                    return "computer_busy", row
                if row.status == "starting":
                    # Lần mở trước của chính run này chết giữa chừng: bỏ dòng, mở lại.
                    conn.execute(update(computer_sessions).where(computer_sessions.c.session_id == row.session_id)
                                 .values(status="failed", ended_at=func.now(), end_reason="start_interrupted"))
                    row = None
                elif row.expires_at <= now:
                    return "expired", row
                elif row.controller == "user":
                    return "computer_user_control", row
                elif (row.driver_run_id not in (None, run_id) and row.driver_lease_until is not None
                      and row.driver_lease_until > now and not _run_stopped(conn, row.org_id, row.driver_run_id)):
                    return "computer_busy", row
                else:
                    conn.execute(update(computer_sessions).where(computer_sessions.c.session_id == row.session_id)
                                 .values(driver_run_id=run_id,
                                         driver_lease_until=func.now() + timedelta(seconds=settings.lease_seconds),
                                         last_active_at=func.now(), hold_until=None))
                    return "lease", row
            conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _CAPACITY_LOCK})
            if key.device_id is not None:
                # Máy người dùng (Spec 173 §4): không tính vào trần máy cloud; trần riêng mỗi máy.
                if self._device_relay(conn, key) is None:
                    raise _error("computer_device_offline")
                on_device = conn.execute(select(func.count()).where(
                    computer_sessions.c.org_id == key.org_id, computer_sessions.c.device_id == key.device_id,
                    computer_sessions.c.status.in_(COMPUTER_LIVE_STATUSES))).scalar_one()
                if on_device >= settings.max_sessions_per_device:
                    raise _error("computer_capacity", f"máy của người dùng đã mở {on_device} phiên")
            else:
                counts = conn.execute(select(
                    func.count(),
                    func.count().filter(computer_sessions.c.org_id == key.org_id),
                ).where(computer_sessions.c.status.in_(COMPUTER_LIVE_STATUSES),
                        computer_sessions.c.device_id.is_(None))).one()
                if counts[0] >= settings.max_sessions or counts[1] >= settings.max_sessions_per_org:
                    raise _error("computer_capacity")
            session_id = f"cs_{uuid.uuid4().hex}"
            width, height = settings.viewport
            created = conn.execute(insert(computer_sessions).values(
                session_id=session_id, org_id=key.org_id, agent_id=key.agent_id, principal_id=key.principal_id,
                kind=key.kind, backend=self.backend_name(key.kind, key.device_id), device_id=key.device_id,
                status="starting", driver_run_id=run_id,
                driver_lease_until=func.now() + timedelta(seconds=STUCK_SECONDS), viewport_width=width,
                viewport_height=height, expires_at=func.now() + timedelta(seconds=settings.max_seconds),
            ).returning(computer_sessions)).first()
            return "start", created

    def _start(self, key: SessionKey, row, run_id: str) -> Lease:
        settings = self.settings
        began = time.monotonic()
        try:
            crypto.default_envelope()  # hồ sơ, token và mật khẩu đã lưu đều cần khóa chủ: thiếu thì không mở phiên
            backend = self.backend(row.backend)
            if key.kind not in backend.kinds:
                raise BackendUnavailable(f"backend {row.backend} không chạy loại {key.kind}")
            device = None
            if key.device_id is not None:
                # Hồ sơ trên máy người ở lại máy đó (Spec 173 §4): không khôi phục từ kho của cAI.
                archive, external_profile = None, None
                with self._engine.connect() as conn:
                    relay_url = self._device_relay(conn, key)
                if relay_url is None:
                    raise BackendUnavailable("device_offline")
                device = (key.device_id, relay_url)
            else:
                archive, external_profile = self._load_profile(key, row.backend)
            handle = backend.start(StartRequest(
                session_id=row.session_id, org_id=key.org_id, kind=key.kind, rules=self.rules_for(key.org_id),
                viewport=(row.viewport_width, row.viewport_height), max_seconds=settings.max_seconds,
                max_download_bytes=settings.max_download_bytes, max_downloads=settings.max_downloads,
                profile_archive=archive, external_profile_id=external_profile, profile_key=key.profile_key,
                device=device, device_profile_id=device_profile_id(key.profile_key) if device else ""))
        except (BackendUnavailable, crypto.CryptoError, crypto.CryptoUnavailable, OSError) as exc:
            logger.warning("computer: không mở được phiên %s (%s) sau %.1f s: %s", row.session_id, row.backend,
                           time.monotonic() - began, exc)
            with self._engine.begin() as conn:
                conn.execute(update(computer_sessions).where(computer_sessions.c.session_id == row.session_id)
                             .values(status="failed", ended_at=func.now(), end_reason="start_failed",
                                     driver_run_id=None, driver_lease_until=None))
            if key.device_id is not None and str(exc) == "device_offline":
                raise _error("computer_device_offline") from None
            raise _error("computer_unavailable", str(exc)[:200]) from None
        logger.info("computer: phiên %s (%s) mở trong %.1f s", row.session_id, row.backend, time.monotonic() - began)
        sealed = crypto.seal_text(key.org_id, TOKEN_PURPOSE, handle.token) if handle.token else None
        with self._engine.begin() as conn:
            ready = conn.execute(update(computer_sessions).where(computer_sessions.c.session_id == row.session_id)
                                 .values(status="ready", endpoint=handle.endpoint, token_sealed=sealed,
                                         external_id=handle.external_id,
                                         external_profile_id=handle.external_profile_id,
                                         driver_lease_until=func.now() + timedelta(seconds=settings.lease_seconds),
                                         last_active_at=func.now())
                                 .returning(computer_sessions)).first()
            lost = conn.execute(select(computer_actions.c.session_id).where(
                computer_actions.c.org_id == key.org_id, computer_actions.c.run_id == run_id,
                computer_actions.c.session_id != row.session_id,
                computer_actions.c.session_id.in_(select(computer_sessions.c.session_id).where(_key_filter(key))),
            ).limit(1)).first()
        notes = [MESSAGES["computer_session_lost"]] if lost else []
        lease = self._lease(ready, notes=notes)
        lease.handle = handle
        lease.started = True
        return lease

    def _lease(self, row, *, notes: list[str]) -> Lease:
        return Lease(session_id=row.session_id, key=_key(row),
                     backend=self.backend(row.backend), handle=self._handle(row),
                     viewport=(row.viewport_width, row.viewport_height), active_target_id=row.active_target_id,
                     notes=notes)

    def _handle(self, row) -> Handle:
        token = crypto.open_text(row.org_id, TOKEN_PURPOSE, row.token_sealed) if row.token_sealed else ""
        return Handle(session_id=row.session_id, backend=row.backend, kind=row.kind, external_id=row.external_id or "",
                      endpoint=row.endpoint or "", token=token, external_profile_id=row.external_profile_id,
                      org_id=row.org_id)

    def _device_relay(self, conn, key: SessionKey) -> str | None:
        """Địa chỉ relay của máy người dùng khi máy đang hoạt động, đang nối và là máy của chính người của khóa."""
        row = conn.execute(select(computer_devices.c.relay_url, computer_devices.c.connected_at,
                                  computer_devices.c.last_seen_at, func.now().label("now")).where(
            computer_devices.c.org_id == key.org_id, computer_devices.c.device_id == key.device_id,
            computer_devices.c.principal_id == key.principal_id, computer_devices.c.status == "active")).first()
        if row is None or row.connected_at is None or not row.relay_url or row.last_seen_at is None:
            return None
        if row.last_seen_at < row.now - timedelta(seconds=DEVICE_ONLINE_SECONDS):
            return None
        return row.relay_url

    # --- site được phép trên máy người dùng (Spec 173 §6) ---

    def approved_sites(self, session_id: str) -> list[str]:
        """Site cho phép trong phiên trên máy người dùng: của phiên và của máy."""
        with self._engine.connect() as conn:
            row = conn.execute(select(computer_sessions.c.org_id, computer_sessions.c.device_id,
                                      computer_sessions.c.approved_sites).where(
                computer_sessions.c.session_id == session_id)).first()
            if row is None or row.device_id is None:
                return []
            device_sites = conn.execute(select(computer_device_sites.c.site).where(
                computer_device_sites.c.org_id == row.org_id,
                computer_device_sites.c.device_id == row.device_id)).scalars().all()
        return sorted({*(row.approved_sites or []), *device_sites})

    def approve_site(self, session_id: str, site: str) -> None:
        with self._engine.begin() as conn:
            row = conn.execute(select(computer_sessions.c.approved_sites).where(
                computer_sessions.c.session_id == session_id).with_for_update()).first()
            if row is None:
                return
            sites = sorted({*(row.approved_sites or []), site})[-200:]
            conn.execute(update(computer_sessions).where(computer_sessions.c.session_id == session_id)
                         .values(approved_sites=sites))

    def _take_note(self, session_id: str) -> list[str]:
        with self._engine.begin() as conn:
            note = conn.execute(select(computer_sessions.c.agent_note).where(
                computer_sessions.c.session_id == session_id).with_for_update()).scalar_one_or_none()
            if note:
                conn.execute(update(computer_sessions).where(computer_sessions.c.session_id == session_id)
                             .values(agent_note=None))
        return [note] if note else []

    def touch(self, lease: Lease, *, url: str | None = None, title: str | None = None,
              active_target_id: str | None = None, blocked: list[dict] | None = None) -> None:
        """Sau mỗi hành động: gia hạn lease, ghi trang hiện tại cho UI và số request bị chặn theo host."""
        values: dict[str, Any] = {"last_active_at": func.now(),
                                  "driver_lease_until": func.now() + timedelta(seconds=self.settings.lease_seconds)}
        if url is not None:
            values["current_url"] = url[:2000]
        if title is not None:
            values["current_title"] = title[:500]
        if active_target_id is not None:
            values["active_target_id"] = active_target_id
            lease.active_target_id = active_target_id
        if blocked is not None:
            counts: dict[str, int] = {}
            for item in blocked:
                host = str(item.get("host", ""))[:255]
                if host:
                    counts[host] = counts.get(host, 0) + int(item.get("count", 1) or 1)
            values["blocked_hosts"] = dict(sorted(counts.items(), key=lambda kv: -kv[1])[:50])
        with self._engine.begin() as conn:
            conn.execute(update(computer_sessions).where(computer_sessions.c.session_id == lease.session_id)
                         .values(**values))

    def hold(self, session_id: str) -> None:
        """Run dừng ở thẻ duyệt/đăng nhập/giao bước của phiên: giữ phiên tới `hold_seconds` (Spec 170 §2)."""
        with self._engine.begin() as conn:
            conn.execute(update(computer_sessions).where(
                computer_sessions.c.session_id == session_id, computer_sessions.c.status == "ready")
                .values(hold_until=func.now() + timedelta(seconds=self.settings.hold_seconds),
                        driver_lease_until=None))

    def release(self, session_id: str, run_id: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(update(computer_sessions).where(computer_sessions.c.session_id == session_id,
                                                         computer_sessions.c.driver_run_id == run_id)
                         .values(driver_lease_until=None))

    # --- đọc ---

    def session(self, session_id: str) -> SessionInfo | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(computer_sessions).where(computer_sessions.c.session_id == session_id)).first()
        return _info(row) if row is not None else None

    def live_session(self, key: SessionKey) -> SessionInfo | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(computer_sessions).where(
                _key_filter(key), computer_sessions.c.status.in_(COMPUTER_LIVE_STATUSES))).first()
        return _info(row) if row is not None else None

    def list_sessions(self, org_id: str, *, principal_id: str | None = None, live: bool = True,
                      limit: int = 50) -> list[SessionInfo]:
        query = select(computer_sessions).where(computer_sessions.c.org_id == org_id)
        if principal_id is not None:
            query = query.where(computer_sessions.c.principal_id == principal_id)
        if live:
            query = query.where(computer_sessions.c.status.in_(("starting", "ready", "ending")))
        query = query.order_by(computer_sessions.c.created_seq.desc()).limit(limit)
        with self._engine.connect() as conn:
            return [_info(row) for row in conn.execute(query)]

    def connect_info(self, session_id: str) -> tuple[ComputerBackend, Handle, SessionInfo]:
        """Backend + handle của phiên đang `ready` cho live view/đăng nhập (API)."""
        with self._engine.connect() as conn:
            row = conn.execute(select(computer_sessions).where(computer_sessions.c.session_id == session_id)).first()
        if row is not None and row.status == "starting":
            raise _error("computer_starting")  # người mở live view lúc agent vừa gọi máy: chờ, không phải phiên mất
        if row is None or row.status != "ready":
            raise _error("computer_session_lost")
        return self.backend(row.backend), self._handle(row), _info(row)

    # --- người điều khiển (Spec 171 §2) ---

    def take_control(self, session_id: str, *, principal_id: str) -> SessionInfo:
        with self._engine.begin() as conn:
            row = conn.execute(update(computer_sessions).where(
                computer_sessions.c.session_id == session_id, computer_sessions.c.status == "ready",
                computer_sessions.c.principal_id == principal_id)
                .values(controller="user", controller_principal_id=principal_id,
                        control_since=func.coalesce(computer_sessions.c.control_since, func.now()),
                        last_active_at=func.now(),
                        hold_until=func.greatest(func.coalesce(computer_sessions.c.hold_until, func.now()),
                                                 func.now() + timedelta(seconds=self.settings.hold_seconds)))
                .returning(computer_sessions)).first()
            if row is None:
                raise _error("computer_session_lost")
            append_audit(conn, org_id=row.org_id, actor_id=principal_id, event=AUDIT_TAKE_OVER,
                         resource_type="computer_session", resource_id=session_id, decision="allow",
                         agent_id=row.agent_id)
            self._control_row(conn, row, member="take_over", actor_id=principal_id)
        return _info(row)

    def return_control(self, session_id: str, *, principal_id: str) -> SessionInfo:
        with self._engine.begin() as conn:
            row = conn.execute(select(computer_sessions).where(
                computer_sessions.c.session_id == session_id, computer_sessions.c.principal_id == principal_id)
                .with_for_update()).first()
            if row is None or row.status not in COMPUTER_LIVE_STATUSES:
                raise _error("computer_session_lost")
            if row.controller != "user":
                return _info(row)
            now = _now(conn)
            since = row.control_since or now
            note = (f"Người dùng đã điều khiển máy tính từ {since.astimezone(UTC):%H:%M:%S} tới "
                    f"{now.astimezone(UTC):%H:%M:%S} UTC; trang có thể đã đổi. Chụp màn hình để xem trạng thái mới.")
            # Tiếp quản giữ phiên (`hold_until`) để phiên không tắt lúc người đang làm. Trả quyền mà không run nào đang chờ người
            # thì bỏ giữ: `waiting_for_user` không còn báo "Cần bạn" khi agent không chờ gì.
            hold = row.hold_until if _run_waits_for_user(conn, row.org_id, row.driver_run_id) else None
            row = conn.execute(update(computer_sessions).where(computer_sessions.c.session_id == session_id)
                               .values(controller="agent", controller_principal_id=None, control_since=None,
                                       agent_note=note, last_active_at=func.now(), hold_until=hold)
                               .returning(computer_sessions)).first()
            duration = int((now - since).total_seconds() * 1000)
            append_audit(conn, org_id=row.org_id, actor_id=principal_id, event=AUDIT_RETURN_CONTROL,
                         resource_type="computer_session", resource_id=session_id, decision="allow",
                         agent_id=row.agent_id, duration_ms=duration)
            self._control_row(conn, row, member="return_control", actor_id=principal_id, duration_ms=duration)
        return _info(row)

    def _control_row(self, conn, row, *, member: str, actor_id: str, duration_ms: int | None = None) -> None:
        conn.execute(insert(computer_actions).values(
            action_id=f"ca_{uuid.uuid4().hex}", org_id=row.org_id, session_id=row.session_id, run_id=None,
            agent_id=row.agent_id, principal_id=actor_id, member=member, args={}, classification="control",
            decision="allowed", actor="user", url=row.current_url, title=row.current_title, duration_ms=duration_ms))

    # --- trace (Spec 172 §7) ---

    def record_action(self, lease: Lease, *, run_id: str | None, call_id: str | None, member: str, args: dict,
                      classification: str, reason: str | None, decision: str, outcome: str | None,
                      url: str | None, title: str | None, screenshot: bytes | None, actor: str = "agent",
                      duration_ms: int | None = None) -> str:
        digest = self.blobs.put(lease.key.org_id, screenshot) if screenshot else None
        action_id = f"ca_{uuid.uuid4().hex}"
        with self._engine.begin() as conn:
            conn.execute(insert(computer_actions).values(
                action_id=action_id, org_id=lease.key.org_id, session_id=lease.session_id, run_id=run_id,
                agent_id=lease.key.agent_id, principal_id=lease.key.principal_id, call_id=call_id, member=member,
                args=args, classification=classification, reason=(reason or None) and reason[:500],
                decision=decision, outcome=(outcome or None) and outcome[:500], url=(url or None) and url[:2000],
                title=(title or None) and title[:500], screenshot_digest=digest, actor=actor,
                duration_ms=duration_ms))
        return action_id

    def pending_action(self, org_id: str, action_id: str, *, run_id: str, member: str) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(computer_actions).where(
                computer_actions.c.action_id == action_id, computer_actions.c.org_id == org_id,
                computer_actions.c.run_id == run_id, computer_actions.c.member == member,
                computer_actions.c.decision == "pending")).first()
        return _action_json(row) if row is not None else None

    def open_human_step(self, session_id: str, *, members: tuple[str, ...] = ("request_sign_in",)
                        ) -> dict[str, Any] | None:
        """Thẻ giao bước (đăng nhập, giao bước) đang mở của phiên — mới nhất; None khi không có (Spec 171 §3)."""
        with self._engine.connect() as conn:
            row = conn.execute(select(computer_actions).where(
                computer_actions.c.session_id == session_id, computer_actions.c.member.in_(members),
                computer_actions.c.decision == "pending").order_by(computer_actions.c.created_seq.desc())).first()
        return _action_json(row) if row is not None else None

    def record_sign_in(self, info: "SessionInfo", *, actor_id: str, how: str, origin: str, fields: int,
                       submitted: bool) -> None:
        """Audit + dòng trace của lần đăng nhập riêng; không có giá trị nào người dùng nhập (Spec 171 §3)."""
        with self._engine.begin() as conn:
            append_audit(conn, org_id=info.org_id, actor_id=actor_id, event=AUDIT_SIGN_IN,
                         resource_type="computer_session", resource_id=info.session_id, decision="allow",
                         agent_id=info.agent_id, target_origin=origin, reason_code=f"{how}:{fields}:{int(submitted)}")
            conn.execute(insert(computer_actions).values(
                action_id=f"ca_{uuid.uuid4().hex}", org_id=info.org_id, session_id=info.session_id, run_id=None,
                agent_id=info.agent_id, principal_id=actor_id, member="sign_in",
                args={"how": how, "fields": fields, "submitted": submitted}, classification="control",
                decision="allowed", actor="user", url=origin))

    def decide_action(self, action_id: str, *, decision: str, outcome: str | None, screenshot: bytes | None = None,
                      url: str | None = None, title: str | None = None, duration_ms: int | None = None,
                      org_id: str | None = None) -> bool:
        """Dòng `pending` → quyết định (duyệt rồi chạy / từ chối / trang đã đổi). Dòng đã quyết định thì giữ nguyên."""
        with self._engine.begin() as conn:
            row = conn.execute(select(computer_actions.c.org_id).where(
                computer_actions.c.action_id == action_id, computer_actions.c.decision == "pending",
                *([computer_actions.c.org_id == org_id] if org_id else [])).with_for_update()).first()
            if row is None:
                return False
            values: dict[str, Any] = {"decision": decision, "outcome": (outcome or None) and outcome[:500]}
            if screenshot:
                values["screenshot_digest"] = self.blobs.put(row.org_id, screenshot)
            if url:
                values["url"] = url[:2000]
            if title:
                values["title"] = title[:500]
            if duration_ms is not None:
                values["duration_ms"] = duration_ms
            conn.execute(update(computer_actions).where(computer_actions.c.action_id == action_id).values(**values))
        return True

    def actions_in_run(self, org_id: str, run_id: str) -> int:
        with self._engine.connect() as conn:
            return conn.execute(select(func.count()).select_from(computer_actions).where(
                computer_actions.c.org_id == org_id, computer_actions.c.run_id == run_id,
                computer_actions.c.actor == "agent")).scalar_one()

    def list_actions(self, org_id: str, session_id: str, *, after_seq: int | None = None,
                     limit: int = 100) -> list[dict[str, Any]]:
        query = select(computer_actions).where(computer_actions.c.org_id == org_id,
                                               computer_actions.c.session_id == session_id)
        if after_seq is not None:
            query = query.where(computer_actions.c.created_seq > after_seq)
        with self._engine.connect() as conn:
            rows = conn.execute(query.order_by(computer_actions.c.created_seq).limit(limit)).all()
        return [_action_json(row) for row in rows]

    def run_actions(self, org_id: str, run_id: str, *, limit: int = 300) -> list[dict[str, Any]]:
        with self._engine.connect() as conn:
            rows = conn.execute(select(computer_actions).where(
                computer_actions.c.org_id == org_id, computer_actions.c.run_id == run_id)
                .order_by(computer_actions.c.created_seq).limit(limit)).all()
        return [_action_json(row) for row in rows]

    def action(self, action_id: str) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(computer_actions).where(computer_actions.c.action_id == action_id)).first()
        return {**_action_json(row), "org_id": row.org_id, "principal_id": row.principal_id} if row else None

    def screenshot(self, org_id: str, digest: str) -> bytes:
        return self.blobs.get(org_id, digest)

    def attach_image(self, org_id: str, action_id: str, content: bytes) -> str:
        """Ảnh trả model của một hành động (Spec 170 §7) vào kho blob; tham chiếu `cimg:<action_id>` cho transcript."""
        digest = self.blobs.put(org_id, content)
        with self._engine.begin() as conn:
            conn.execute(update(computer_actions).where(computer_actions.c.org_id == org_id,
                                                        computer_actions.c.action_id == action_id)
                         .values(image_digest=digest))
        return f"{IMAGE_REF_PREFIX}{action_id}"

    def attach_evidence(self, org_id: str, action_id: str, text: str, content_hash: str) -> None:
        """Nội dung nguồn của lời gọi đọc (đã trả model) cho source viewer của citation; dọn cùng trace."""
        with self._engine.begin() as conn:
            conn.execute(update(computer_actions).where(computer_actions.c.org_id == org_id,
                                                        computer_actions.c.action_id == action_id)
                         .values(evidence_text=text[:EVIDENCE_MAX_CHARS], evidence_hash=content_hash))

    def evidence(self, org_id: str, action_id: str) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(computer_actions).where(computer_actions.c.org_id == org_id,
                                                              computer_actions.c.action_id == action_id)).first()
        if row is None or not row.evidence_hash:
            return None
        return {"text": row.evidence_text or "", "hash": row.evidence_hash, "url": row.url, "title": row.title,
                "session_id": row.session_id}

    def image(self, ref: str, *, org_id: str | None = None) -> bytes | None:
        """Byte ảnh của tham chiếu `cimg:<action_id>` (chỉ trong org khi truyền `org_id`); None khi trace đã bị dọn.
        Tham chiếu chỉ nằm trong transcript của chính run đã tạo ra nó (checkpoint), không do model hay người đặt."""
        if not ref.startswith(IMAGE_REF_PREFIX):
            return None
        with self._engine.connect() as conn:
            row = conn.execute(select(computer_actions.c.org_id, computer_actions.c.image_digest).where(
                computer_actions.c.action_id == ref[len(IMAGE_REF_PREFIX):],
                *([computer_actions.c.org_id == org_id] if org_id else []))).first()
        if row is None or not row.image_digest:
            return None
        try:
            return self.blobs.get(row.org_id, row.image_digest)
        except BlobNotFound:
            return None

    # --- kết thúc, bộ quét ---

    def end(self, session_id: str, *, reason: str, actor_id: str | None = None) -> bool:
        """Lưu hồ sơ rồi dừng. False khi phiên đã không còn sống (hoặc process khác đang kết thúc nó)."""
        with self._engine.begin() as conn:
            row = conn.execute(update(computer_sessions).where(
                computer_sessions.c.session_id == session_id, computer_sessions.c.status.in_(("starting", "ready")))
                .values(status="ending", driver_lease_until=func.now()).returning(computer_sessions)).first()
        if row is None:
            return False
        self._finish(row, reason=reason, actor_id=actor_id)
        return True

    def _finish(self, row, *, reason: str, actor_id: str | None) -> None:
        key = _key(row)
        saved = "not_started"
        if row.endpoint:
            try:
                backend = self.backend(row.backend)
                handle = self._handle(row)
                saved = "saved"
                try:
                    self._save_profile(key, row.backend, backend.snapshot_profile(handle, close=True),
                                       session_id=row.session_id)
                except Exception:
                    saved = "profile_not_saved"
                    logger.warning("computer: không lưu được hồ sơ của phiên %s", row.session_id, exc_info=True)
                backend.stop(handle)
            except Exception:
                logger.warning("computer: không dừng được phiên %s", row.session_id, exc_info=True)
        with self._engine.begin() as conn:
            conn.execute(update(computer_sessions).where(computer_sessions.c.session_id == row.session_id)
                         .values(status="ended", ended_at=func.now(), end_reason=reason[:100], token_sealed=None,
                                 endpoint=None, driver_run_id=None, driver_lease_until=None, hold_until=None,
                                 controller="agent", controller_principal_id=None, control_since=None))
            append_audit(conn, org_id=row.org_id, actor_id=actor_id or "platform", event=AUDIT_SESSION_ENDED,
                         resource_type="computer_session", resource_id=row.session_id, decision="allow",
                         agent_id=row.agent_id, reason_code=f"{reason[:60]}:{saved}")

    @system_entry("computer: phiên rảnh, quá tuổi hoặc kẹt của mọi org")
    def sweep(self) -> int:
        """Một lượt quét (worker leader). Trả số phiên đã kết thúc/dọn; lưu hồ sơ và dừng từng phiên trong tenant của nó."""
        settings = self.settings
        with self._engine.begin() as conn:
            rows = conn.execute(update(computer_sessions).where(
                computer_sessions.c.status == "ready",
                or_(computer_sessions.c.expires_at <= func.now(),
                    and_(computer_sessions.c.last_active_at <= func.now() - timedelta(seconds=settings.idle_seconds),
                         or_(computer_sessions.c.hold_until.is_(None), computer_sessions.c.hold_until <= func.now()),
                         or_(computer_sessions.c.driver_lease_until.is_(None),
                             computer_sessions.c.driver_lease_until <= func.now()),
                         computer_sessions.c.controller == "agent")))
                .values(status="ending", driver_lease_until=func.now())
                .returning(computer_sessions, (computer_sessions.c.expires_at <= func.now()).label("aged"))).all()
            stuck = conn.execute(update(computer_sessions).where(
                computer_sessions.c.status.in_(("starting", "ending")),
                computer_sessions.c.last_active_at <= func.now() - timedelta(seconds=STUCK_SECONDS),
                or_(computer_sessions.c.driver_lease_until.is_(None),
                    computer_sessions.c.driver_lease_until <= func.now() - timedelta(seconds=STUCK_SECONDS)))
                .values(status="ending", last_active_at=func.now(), driver_lease_until=func.now())
                .returning(computer_sessions)).all()
            # Run đã dừng (xong, lỗi, chờ người) không giữ lease: run khác của cùng người/agent dùng được ngay.
            conn.execute(update(computer_sessions).where(
                computer_sessions.c.status == "ready", computer_sessions.c.driver_lease_until > func.now(),
                exists(select(runs.c.run_id).where(runs.c.org_id == computer_sessions.c.org_id,
                                                   runs.c.run_id == computer_sessions.c.driver_run_id,
                                                   runs.c.status != "running")))
                .values(driver_lease_until=None))
        for row in rows:
            with tenant_scope(row.org_id):
                self._finish(row, reason="max_age" if row.aged else "idle", actor_id=None)
        for row in stuck:
            with tenant_scope(row.org_id):
                self._finish(row, reason="stuck", actor_id=None)
        self.sweep_trace()
        return len(rows) + len(stuck)

    @system_entry("computer: trace quá hạn giữ của mọi org")
    def sweep_trace(self) -> int:
        cutoff = func.now() - timedelta(days=self.settings.trace_retention_days)
        removed = 0
        while True:
            with self._engine.begin() as conn:
                ids = select(computer_actions.c.action_id).where(computer_actions.c.started_at < cutoff).limit(
                    _TRACE_BATCH).scalar_subquery()
                count = conn.execute(delete(computer_actions).where(computer_actions.c.action_id.in_(ids))).rowcount
            removed += count
            if count < _TRACE_BATCH:
                return removed

    # --- hồ sơ (Spec 170 §4) ---

    def _load_profile(self, key: SessionKey, backend_name: str) -> tuple[bytes | None, str | None]:
        with self._engine.connect() as conn:
            row = conn.execute(select(computer_profiles).where(
                computer_profiles.c.org_id == key.org_id, computer_profiles.c.agent_id == key.agent_id,
                computer_profiles.c.principal_id == key.principal_id, computer_profiles.c.kind == key.kind)).first()
        if row is None:
            return None, None
        if row.backend != backend_name:
            logger.info("computer: hồ sơ của %s lưu bởi backend %s, phiên dùng %s; mở hồ sơ trống", key.kind,
                        row.backend, backend_name)
            return None, None
        if row.external_profile_id:
            return None, row.external_profile_id
        if not row.digest:
            return None, None
        try:
            raw = self.blobs.get(key.org_id, row.digest)
        except BlobNotFound:
            logger.warning("computer: blob hồ sơ %s không còn; mở hồ sơ trống", row.digest[:12])
            return None, None
        return crypto.open_sealed(key.org_id, PROFILE_PURPOSE, crypto.Sealed.from_bytes(raw)), None

    def _save_profile(self, key: SessionKey, backend_name: str, snapshot: ProfileSnapshot, *, session_id: str) -> None:
        if snapshot.external_profile_id:
            values = {"backend": backend_name, "digest": None, "size_bytes": 0,
                      "external_profile_id": snapshot.external_profile_id}
        elif snapshot.archive:
            if len(snapshot.archive) > self.settings.max_profile_bytes:
                with self._engine.begin() as conn:
                    append_audit(conn, org_id=key.org_id, actor_id="platform", event=AUDIT_PROFILE_TOO_LARGE,
                                 resource_type="computer_session", resource_id=session_id, decision="deny",
                                 agent_id=key.agent_id, reason_code=str(len(snapshot.archive)))
                return
            sealed = crypto.seal(key.org_id, PROFILE_PURPOSE, snapshot.archive).to_bytes()
            values = {"backend": backend_name, "digest": self.blobs.put(key.org_id, sealed),
                      "size_bytes": len(sealed), "external_profile_id": None}
        else:
            return
        statement = pg_insert(computer_profiles).values(org_id=key.org_id, agent_id=key.agent_id,
                                                        principal_id=key.principal_id, kind=key.kind, **values)
        with self._engine.begin() as conn:
            conn.execute(statement.on_conflict_do_update(
                index_elements=["org_id", "agent_id", "principal_id", "kind"],
                set_={**values, "updated_at": func.now()}))

    def reset(self, org_id: str, *, agent_id: str, principal_id: str | None = None, actor_id: str,
              logins: bool = True) -> dict[str, int]:
        """Đặt lại máy của agent (Spec 171, north star PC-8/AD-10): kết thúc phiên, xoá hồ sơ đã lưu (và mật khẩu đã
        lưu khi `logins`). `principal_id` None = mọi người dùng agent đó trong org (admin)."""
        scope = [computer_sessions.c.org_id == org_id, computer_sessions.c.agent_id == agent_id]
        if principal_id is not None:
            scope.append(computer_sessions.c.principal_id == principal_id)
        with self._engine.connect() as conn:
            live = conn.execute(select(computer_sessions.c.session_id).where(
                *scope, computer_sessions.c.status.in_(("starting", "ready")))).scalars().all()
        for session_id in live:
            self.end(session_id, reason="reset", actor_id=actor_id)
        profile_scope = [computer_profiles.c.org_id == org_id, computer_profiles.c.agent_id == agent_id]
        login_scope = [computer_saved_logins.c.org_id == org_id, computer_saved_logins.c.agent_id == agent_id]
        if principal_id is not None:
            profile_scope.append(computer_profiles.c.principal_id == principal_id)
            login_scope.append(computer_saved_logins.c.principal_id == principal_id)
        with self._engine.begin() as conn:
            profiles = conn.execute(delete(computer_profiles).where(*profile_scope)
                                    .returning(computer_profiles.c.backend,
                                               computer_profiles.c.external_profile_id)).all()
            removed_logins = (conn.execute(delete(computer_saved_logins).where(*login_scope)).rowcount
                              if logins else 0)
            append_audit(conn, org_id=org_id, actor_id=actor_id, event=AUDIT_COMPUTER_RESET,
                         resource_type="agent_computer", resource_id=agent_id, decision="allow", agent_id=agent_id,
                         subject_id=principal_id, reason_code=f"profiles={len(profiles)},logins={removed_logins}")
        for backend_name, external in profiles:
            if external:
                try:
                    self.backend(backend_name).delete_profile(external)
                except Exception:
                    logger.warning("computer: không xoá được hồ sơ ngoài %s", external, exc_info=True)
        # Hồ sơ trên máy người dùng (Spec 173 §4): helper xoá ở nhịp kế tiếp, kể cả máy đang tắt khi nối lại.
        ComputerDevices(self._engine).forget_profiles(
            org_id, agent_id=agent_id, principal_id=principal_id,
            profile_keys=lambda owner: [SessionKey(org_id, agent_id, owner, kind).profile_key for kind in ("browser",)])
        return {"sessions": len(live), "profiles": len(profiles), "logins": removed_logins}

    # --- mật khẩu đã lưu (Spec 171 §4) ---

    def save_login(self, key: SessionKey, *, origin: str, username: str, password: str) -> SavedLogin:
        if not origin or not username or not password:
            raise ValueError("origin, username, password là bắt buộc")
        sealed = crypto.seal_text(key.org_id, LOGIN_PURPOSE, json.dumps({"username": username, "password": password}))
        hint = mask_username(username)
        statement = pg_insert(computer_saved_logins).values(
            login_id=f"cl_{uuid.uuid4().hex}", org_id=key.org_id, agent_id=key.agent_id, principal_id=key.principal_id,
            origin=origin, username_hint=hint, sealed=sealed)
        with self._engine.begin() as conn:
            row = conn.execute(statement.on_conflict_do_update(
                index_elements=["org_id", "agent_id", "principal_id", "origin"],
                set_={"username_hint": hint, "sealed": sealed, "created_at": func.now(), "last_used_at": None})
                .returning(computer_saved_logins)).first()
            append_audit(conn, org_id=key.org_id, actor_id=key.principal_id, event=AUDIT_SAVED_LOGIN_SAVED,
                         resource_type="computer_saved_login", resource_id=row.login_id, decision="allow",
                         agent_id=key.agent_id, target_origin=origin)
        return _login(row)

    def logins(self, org_id: str, principal_id: str, *, agent_id: str | None = None,
               origin: str | None = None) -> list[SavedLogin]:
        query = select(computer_saved_logins).where(computer_saved_logins.c.org_id == org_id,
                                                    computer_saved_logins.c.principal_id == principal_id)
        if agent_id is not None:
            query = query.where(computer_saved_logins.c.agent_id == agent_id)
        if origin is not None:
            query = query.where(computer_saved_logins.c.origin == origin)
        with self._engine.connect() as conn:
            rows = conn.execute(query.order_by(computer_saved_logins.c.origin)).all()
        return [_login(row) for row in rows]

    def use_login(self, key: SessionKey, *, login_id: str, origin: str) -> tuple[str, str]:
        """Giá trị của mật khẩu đã lưu — chỉ cùng (org, agent, người) và cùng origin với trang hiện tại."""
        with self._engine.begin() as conn:
            row = conn.execute(update(computer_saved_logins).where(
                computer_saved_logins.c.login_id == login_id, computer_saved_logins.c.org_id == key.org_id,
                computer_saved_logins.c.agent_id == key.agent_id,
                computer_saved_logins.c.principal_id == key.principal_id, computer_saved_logins.c.origin == origin)
                .values(last_used_at=func.now()).returning(computer_saved_logins)).first()
            if row is None:
                raise LookupError("saved_login_not_found")
            append_audit(conn, org_id=key.org_id, actor_id=key.principal_id, event=AUDIT_SAVED_LOGIN_USED,
                         resource_type="computer_saved_login", resource_id=login_id, decision="allow",
                         agent_id=key.agent_id, target_origin=origin)
        data = json.loads(crypto.open_text(key.org_id, LOGIN_PURPOSE, row.sealed))
        return str(data["username"]), str(data["password"])

    def delete_login(self, org_id: str, principal_id: str, login_id: str) -> bool:
        with self._engine.begin() as conn:
            row = conn.execute(delete(computer_saved_logins).where(
                computer_saved_logins.c.login_id == login_id, computer_saved_logins.c.org_id == org_id,
                computer_saved_logins.c.principal_id == principal_id).returning(
                computer_saved_logins.c.agent_id, computer_saved_logins.c.origin)).first()
            if row is None:
                return False
            append_audit(conn, org_id=org_id, actor_id=principal_id, event=AUDIT_SAVED_LOGIN_DELETED,
                         resource_type="computer_saved_login", resource_id=login_id, decision="allow",
                         agent_id=row.agent_id, target_origin=row.origin)
        return True


def _login(row) -> SavedLogin:
    return SavedLogin(login_id=row.login_id, agent_id=row.agent_id, origin=row.origin,
                      username_hint=row.username_hint, created_at=row.created_at, last_used_at=row.last_used_at)


def _action_json(row) -> dict[str, Any]:
    return {"action_id": row.action_id, "session_id": row.session_id, "run_id": row.run_id, "agent_id": row.agent_id,
            "call_id": row.call_id, "member": row.member, "args": row.args, "classification": row.classification,
            "reason": row.reason, "decision": row.decision, "outcome": row.outcome, "url": row.url,
            "title": row.title, "has_screenshot": bool(row.screenshot_digest),
            "screenshot_digest": row.screenshot_digest, "actor": row.actor,
            "started_at": row.started_at.isoformat(), "duration_ms": row.duration_ms, "seq": row.created_seq}


__all__ = [
    "MESSAGES",
    "ComputerError",
    "ComputerSessions",
    "Lease",
    "PolicyError",
    "SavedLogin",
    "SessionInfo",
    "SessionKey",
    "mask_username",
]
