"""Máy tính của chính người dùng trong PostgreSQL (Spec 173 §2, §5–§7).

- **Ghép**: người tạo mã một lần (8 ký tự Crockford base32, 10 phút, lưu sha256); helper đổi mã lấy token máy (`cdt_…`,
  chỉ trả một lần, lưu sha256). Tra mã và token chạy trước khi biết org (`system_scope`), việc còn lại trong org.
- **Trạng thái**: `active` / `revoked`. Đang nối = `connected_at` có và `last_seen_at` trong `ONLINE_SECONDS` (helper
  báo nhịp; API chết thì máy tự thành "tắt").
- **Site** cho phép luôn trên máy, **máy chọn cho hội thoại**, **hồ sơ chờ xoá** khi máy nối lại.

Service không kiểm quyền: route API kiểm trước khi gọi.
"""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Engine, delete, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from computer.netpolicy import PolicyError, normalize_host
from persistence.audit import append_audit
from persistence.schema import (
    COMPUTER_LIVE_STATUSES,
    computer_device_pairings,
    computer_device_sites,
    computer_device_uses,
    computer_devices,
    computer_sessions,
    principals,
)
from persistence.tenancy import bind_request_org, system_scope, tenant_scope

TOKEN_PREFIX = "cdt_"
CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: không I, L, O, U
CODE_LENGTH = 8
PAIRING_SECONDS = 600
ONLINE_SECONDS = 90
NAME_LIMIT = 80
MAX_SITES = 500

AUDIT_DEVICE_PAIRED = "computer.device_paired"
AUDIT_DEVICE_RENAMED = "computer.device_renamed"
AUDIT_DEVICE_REVOKED = "computer.device_revoked"
AUDIT_DEVICE_SITE_ADDED = "computer.device_site_added"
AUDIT_DEVICE_SITE_REMOVED = "computer.device_site_removed"
AUDIT_DEVICE_SELECTED = "computer.device_selected"


class DeviceError(Exception):
    """Lỗi có mã cho route (Spec 173 §9)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class DeviceInfo:
    device_id: str
    org_id: str
    principal_id: str
    name: str
    platform: str | None
    helper_version: str | None
    status: str
    online: bool
    relay_url: str | None
    connected_at: datetime | None
    last_seen_at: datetime | None
    created_at: datetime
    revoked_at: datetime | None

    def to_json(self) -> dict[str, Any]:
        iso = (lambda value: value.isoformat() if value else None)
        return {"device_id": self.device_id, "principal_id": self.principal_id, "name": self.name,
                "platform": self.platform, "helper_version": self.helper_version, "status": self.status,
                "online": self.online, "connected_at": iso(self.connected_at), "last_seen_at": iso(self.last_seen_at),
                "created_at": iso(self.created_at), "revoked_at": iso(self.revoked_at)}


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalize_code(code: str) -> str:
    """Bỏ gạch/khoảng trắng, chữ hoa; Crockford đọc `O`→0, `I`/`L`→1 để người gõ nhầm vẫn khớp."""
    value = "".join(ch for ch in str(code).upper() if ch not in "- ")
    return value.replace("O", "0").replace("I", "1").replace("L", "1")


def code_hash(code: str) -> str:
    return hashlib.sha256(("pair:" + normalize_code(code)).encode()).hexdigest()


def format_code(raw: str) -> str:
    return f"{raw[:4]}-{raw[4:]}"


def site_of(host: str) -> str:
    """Site của host (Spec 173 §6): chữ thường, punycode, bỏ `www.`; khớp cả subdomain."""
    value = normalize_host(host)
    return value[4:] if value.startswith("www.") and value.count(".") >= 2 else value


def site_allowed(host: str, sites: list[str] | tuple[str, ...]) -> bool:
    try:
        value = normalize_host(host)
    except PolicyError:
        return False
    return any(value == site or value.endswith("." + site) for site in sites)


def profile_id(profile_key: str) -> str:
    """Tên thư mục hồ sơ trên máy người: không lộ org/agent (Spec 173 §4)."""
    return hashlib.sha256(profile_key.encode()).hexdigest()[:32]


def _end_device_sessions(conn, org_id: str, device_id: str, *, actor_id: str) -> None:
    """Máy bị thu hồi: phiên sống trên máy kết thúc ngay (helper đã dừng trình duyệt; không còn gì để lưu hay dừng)."""
    from computer.service import AUDIT_SESSION_ENDED

    ended = conn.execute(update(computer_sessions).where(
        computer_sessions.c.org_id == org_id, computer_sessions.c.device_id == device_id,
        computer_sessions.c.status.in_(COMPUTER_LIVE_STATUSES)).values(
        status="ended", ended_at=func.now(), end_reason="device_revoked", token_sealed=None, endpoint=None,
        driver_run_id=None, driver_lease_until=None, hold_until=None, controller="agent", controller_principal_id=None,
        control_since=None).returning(computer_sessions.c.session_id, computer_sessions.c.agent_id)).all()
    for session in ended:
        append_audit(conn, org_id=org_id, actor_id=actor_id, event=AUDIT_SESSION_ENDED, resource_type="computer_session",
                     resource_id=session.session_id, decision="allow", agent_id=session.agent_id,
                     reason_code="device_revoked:not_started")


def _info(row, now: datetime) -> DeviceInfo:
    online = (row.status == "active" and row.connected_at is not None and row.last_seen_at is not None
              and row.last_seen_at >= now - timedelta(seconds=ONLINE_SECONDS))
    return DeviceInfo(device_id=row.device_id, org_id=row.org_id, principal_id=row.principal_id, name=row.name,
                      platform=row.platform, helper_version=row.helper_version, status=row.status, online=online,
                      relay_url=row.relay_url, connected_at=row.connected_at, last_seen_at=row.last_seen_at,
                      created_at=row.created_at, revoked_at=row.revoked_at)


def _now(conn) -> datetime:
    return conn.execute(select(func.now())).scalar_one()


def _clean_name(name: str | None) -> str:
    value = " ".join(str(name or "").split())[:NAME_LIMIT]
    return value or "Máy tính"


class ComputerDevices:
    def __init__(self, engine: Engine, *, max_devices_per_person: int = 5) -> None:
        self._engine = engine
        self.max_devices_per_person = max_devices_per_person

    # --- ghép (Spec 173 §2) ---

    def create_pairing(self, org_id: str, principal_id: str) -> tuple[str, datetime]:
        """Mã mới cho người; mã chưa dùng cũ của họ bị xoá. Trả (mã dạng `ABCD-EFGH`, hết hạn)."""
        raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        with self._engine.begin() as conn:
            active = conn.execute(select(func.count()).select_from(computer_devices).where(
                computer_devices.c.org_id == org_id, computer_devices.c.principal_id == principal_id,
                computer_devices.c.status == "active")).scalar_one()
            if active >= self.max_devices_per_person:
                raise DeviceError("device_limit", f"Mỗi người nối tối đa {self.max_devices_per_person} máy; ngắt bớt "
                                                  "máy cũ trước.")
            conn.execute(delete(computer_device_pairings).where(
                computer_device_pairings.c.org_id == org_id, computer_device_pairings.c.principal_id == principal_id,
                computer_device_pairings.c.used_at.is_(None)))
            expires = conn.execute(insert(computer_device_pairings).values(
                pairing_id=f"cp_{uuid.uuid4().hex}", org_id=org_id, principal_id=principal_id,
                code_hash=code_hash(raw), expires_at=func.now() + timedelta(seconds=PAIRING_SECONDS),
            ).returning(computer_device_pairings.c.expires_at)).scalar_one()
        return format_code(raw), expires

    def pair(self, code: str, *, name: str | None, platform: str | None, version: str | None,
             member_active) -> tuple[DeviceInfo, str]:
        """Đổi mã lấy máy mới và token máy (chỉ trả một lần). `member_active(conn, org, principal)`: người tạo mã còn
        là thành viên. Mã sai/đã dùng/hết hạn → `DeviceError("pairing_invalid")`."""
        invalid = DeviceError("pairing_invalid", "Mã ghép không đúng hoặc đã hết hạn; tạo mã mới trong Cài đặt.")
        if len(normalize_code(code)) != CODE_LENGTH:
            raise invalid
        digest = code_hash(code)
        with system_scope("computer device: tra mã ghép theo hash trước khi biết org"), \
                self._engine.connect() as conn:
            found = conn.execute(select(computer_device_pairings.c.org_id).where(
                computer_device_pairings.c.code_hash == digest)).first()
        if found is None:
            raise invalid
        bind_request_org(found.org_id)  # mã đúng = danh tính đã xác minh của request (Spec 110)
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        device_id = f"cd_{uuid.uuid4().hex}"
        with tenant_scope(found.org_id), self._engine.begin() as conn:
            pairing = conn.execute(select(computer_device_pairings).where(
                computer_device_pairings.c.org_id == found.org_id, computer_device_pairings.c.code_hash == digest,
            ).with_for_update()).first()
            if pairing is None or pairing.used_at is not None or pairing.expires_at <= _now(conn):
                raise invalid
            if not member_active(conn, pairing.org_id, pairing.principal_id):
                raise invalid
            active = conn.execute(select(func.count()).select_from(computer_devices).where(
                computer_devices.c.org_id == pairing.org_id, computer_devices.c.principal_id == pairing.principal_id,
                computer_devices.c.status == "active")).scalar_one()
            if active >= self.max_devices_per_person:
                raise DeviceError("device_limit", f"Mỗi người nối tối đa {self.max_devices_per_person} máy.")
            row = conn.execute(insert(computer_devices).values(
                device_id=device_id, org_id=pairing.org_id, principal_id=pairing.principal_id,
                name=_clean_name(name), platform=(platform or "")[:40] or None,
                helper_version=(version or "")[:40] or None, token_hash=token_hash(token),
            ).returning(computer_devices)).first()
            conn.execute(update(computer_device_pairings).where(
                computer_device_pairings.c.pairing_id == pairing.pairing_id).values(used_at=func.now(),
                                                                                    device_id=device_id))
            append_audit(conn, org_id=pairing.org_id, actor_id=pairing.principal_id, event=AUDIT_DEVICE_PAIRED,
                         resource_type="computer_device", resource_id=device_id, decision="allow",
                         reason_code=(platform or "")[:40] or None)
            info = _info(row, _now(conn))
        return info, token

    # --- token máy ---

    def authenticate(self, token: str) -> DeviceInfo | None:
        """Máy của token (đang hoạt động hoặc đã thu hồi, để helper biết mà xoá hồ sơ); None = token lạ."""
        if not token.startswith(TOKEN_PREFIX) or len(token) > 200:
            return None
        with system_scope("computer device: tra máy theo hash token trước khi biết org"), \
                self._engine.connect() as conn:
            row = conn.execute(select(computer_devices).where(
                computer_devices.c.token_hash == token_hash(token))).first()
            return _info(row, _now(conn)) if row is not None else None

    # --- danh sách và trạng thái ---

    def get(self, org_id: str, device_id: str) -> DeviceInfo | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(computer_devices).where(
                computer_devices.c.org_id == org_id, computer_devices.c.device_id == device_id)).first()
            return _info(row, _now(conn)) if row is not None else None

    def devices(self, org_id: str, *, principal_id: str | None = None, include_revoked: bool = False) -> list[DeviceInfo]:
        where = [computer_devices.c.org_id == org_id]
        if principal_id is not None:
            where.append(computer_devices.c.principal_id == principal_id)
        if not include_revoked:
            where.append(computer_devices.c.status == "active")
        with self._engine.connect() as conn:
            now = _now(conn)
            rows = conn.execute(select(computer_devices).where(*where)
                                .order_by(computer_devices.c.created_at.desc()).limit(200)).all()
        return [_info(row, now) for row in rows]

    def rename(self, org_id: str, device_id: str, name: str, *, actor_id: str) -> DeviceInfo | None:
        with self._engine.begin() as conn:
            row = conn.execute(update(computer_devices).where(
                computer_devices.c.org_id == org_id, computer_devices.c.device_id == device_id,
                computer_devices.c.status == "active").values(name=_clean_name(name))
                .returning(computer_devices)).first()
            if row is None:
                return None
            append_audit(conn, org_id=org_id, actor_id=actor_id, event=AUDIT_DEVICE_RENAMED,
                         resource_type="computer_device", resource_id=device_id, decision="allow")
            return _info(row, _now(conn))

    def revoke(self, org_id: str, device_id: str, *, actor_id: str, reason: str = "user") -> bool:
        """Thu hồi (helper bị đóng kết nối ở nhịp kế tiếp và xoá hồ sơ local). Đã thu hồi → False."""
        with self._engine.begin() as conn:
            row = conn.execute(update(computer_devices).where(
                computer_devices.c.org_id == org_id, computer_devices.c.device_id == device_id,
                computer_devices.c.status == "active").values(status="revoked", revoked_at=func.now(),
                                                              revoked_by=actor_id)
                .returning(computer_devices.c.principal_id)).first()
            if row is None:
                return False
            conn.execute(delete(computer_device_uses).where(computer_device_uses.c.org_id == org_id,
                                                            computer_device_uses.c.device_id == device_id))
            append_audit(conn, org_id=org_id, actor_id=actor_id, event=AUDIT_DEVICE_REVOKED,
                         resource_type="computer_device", resource_id=device_id, decision="allow",
                         subject_id=row.principal_id, reason_code=reason)
            _end_device_sessions(conn, org_id, device_id, actor_id=actor_id)
        return True

    def connected(self, org_id: str, device_id: str, *, relay_url: str, platform: str | None,
                  version: str | None) -> None:
        with self._engine.begin() as conn:
            conn.execute(update(computer_devices).where(
                computer_devices.c.org_id == org_id, computer_devices.c.device_id == device_id).values(
                connected_at=func.now(), last_seen_at=func.now(), relay_url=relay_url,
                platform=(platform or "")[:40] or None, helper_version=(version or "")[:40] or None))

    def heartbeat(self, org_id: str, device_id: str) -> tuple[str, list[str]]:
        """Nhịp của helper: ghi `last_seen_at`, trả (trạng thái, id hồ sơ phải xoá — lấy ra một lần)."""
        with self._engine.begin() as conn:
            row = conn.execute(select(computer_devices.c.status, computer_devices.c.pending_forget,
                                      principals.c.status.label("member_status")).select_from(
                computer_devices.outerjoin(principals, (principals.c.org_id == computer_devices.c.org_id)
                                           & (principals.c.principal_id == computer_devices.c.principal_id))).where(
                computer_devices.c.org_id == org_id, computer_devices.c.device_id == device_id)
                .with_for_update(of=computer_devices)).first()
            if row is None:
                return "revoked", []
            pending = [str(item) for item in (row.pending_forget or [])]
            conn.execute(update(computer_devices).where(
                computer_devices.c.org_id == org_id, computer_devices.c.device_id == device_id).values(
                last_seen_at=func.now(), pending_forget=text("'[]'::jsonb")))
        if row.status == "active" and row.member_status != "active":
            # Người rời org bằng đường nào (Admin › Thành viên, sửa Template, đồng bộ people file): máy của họ thu hồi.
            self.revoke(org_id, device_id, actor_id="platform", reason="member_removed")
            return "revoked", pending
        return row.status, pending

    def disconnected(self, org_id: str, device_id: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(update(computer_devices).where(
                computer_devices.c.org_id == org_id, computer_devices.c.device_id == device_id).values(
                connected_at=None))

    def forget_profiles(self, org_id: str, *, agent_id: str, principal_id: str | None, profile_keys) -> int:
        """Đặt lại máy của agent (Spec 173 §4): hồ sơ trên máy người bị xoá khi helper báo nhịp kế tiếp."""
        where = [computer_devices.c.org_id == org_id, computer_devices.c.status == "active"]
        if principal_id is not None:
            where.append(computer_devices.c.principal_id == principal_id)
        with self._engine.begin() as conn:
            rows = conn.execute(select(computer_devices.c.device_id, computer_devices.c.principal_id,
                                       computer_devices.c.pending_forget).where(*where).with_for_update()).all()
            for row in rows:
                ids = sorted({*(row.pending_forget or []), *(profile_id(key) for key in profile_keys(row.principal_id))})
                conn.execute(update(computer_devices).where(computer_devices.c.device_id == row.device_id)
                             .values(pending_forget=ids[-200:]))
        return len(rows)

    # --- site được phép (Spec 173 §6) ---

    def sites(self, org_id: str, device_id: str) -> list[dict[str, Any]]:
        with self._engine.connect() as conn:
            rows = conn.execute(select(computer_device_sites).where(
                computer_device_sites.c.org_id == org_id, computer_device_sites.c.device_id == device_id)
                .order_by(computer_device_sites.c.site)).all()
        return [{"site": row.site, "created_at": row.created_at.isoformat()} for row in rows]

    def site_list(self, org_id: str, device_id: str) -> list[str]:
        return [item["site"] for item in self.sites(org_id, device_id)]

    def add_site(self, org_id: str, device_id: str, host: str, *, actor_id: str) -> str:
        site = site_of(host)
        if "." not in site:
            raise PolicyError("site cần ít nhất một dấu chấm")
        with self._engine.begin() as conn:
            count = conn.execute(select(func.count()).select_from(computer_device_sites).where(
                computer_device_sites.c.org_id == org_id, computer_device_sites.c.device_id == device_id)).scalar_one()
            if count >= MAX_SITES:
                raise DeviceError("device_site_limit", f"Mỗi máy cho phép tối đa {MAX_SITES} site.")
            created = conn.execute(pg_insert(computer_device_sites).values(
                org_id=org_id, device_id=device_id, site=site, created_by=actor_id)
                .on_conflict_do_nothing().returning(computer_device_sites.c.site)).first()
            if created is not None:
                append_audit(conn, org_id=org_id, actor_id=actor_id, event=AUDIT_DEVICE_SITE_ADDED,
                             resource_type="computer_device", resource_id=device_id, decision="allow",
                             reason_code=site[:200])
        return site

    def remove_site(self, org_id: str, device_id: str, site: str, *, actor_id: str) -> bool:
        with self._engine.begin() as conn:
            removed = conn.execute(delete(computer_device_sites).where(
                computer_device_sites.c.org_id == org_id, computer_device_sites.c.device_id == device_id,
                computer_device_sites.c.site == site)).rowcount
            if removed:
                append_audit(conn, org_id=org_id, actor_id=actor_id, event=AUDIT_DEVICE_SITE_REMOVED,
                             resource_type="computer_device", resource_id=device_id, decision="allow",
                             reason_code=site[:200])
        return bool(removed)

    # --- máy cho hội thoại (Spec 173 §5) ---

    def conversation_device(self, org_id: str, conversation_id: str, principal_id: str) -> DeviceInfo | None:
        """Máy người đã chọn cho hội thoại (đang hoạt động; máy thu hồi coi như chưa chọn)."""
        with self._engine.connect() as conn:
            row = conn.execute(select(computer_devices).join(
                computer_device_uses, (computer_device_uses.c.org_id == computer_devices.c.org_id)
                & (computer_device_uses.c.device_id == computer_devices.c.device_id)).where(
                computer_device_uses.c.org_id == org_id, computer_device_uses.c.conversation_id == conversation_id,
                computer_device_uses.c.principal_id == principal_id, computer_devices.c.status == "active")).first()
            return _info(row, _now(conn)) if row is not None else None

    def select_for_conversation(self, org_id: str, conversation_id: str, principal_id: str, device_id: str | None,
                                *, actor_id: str) -> None:
        with self._engine.begin() as conn:
            if device_id is None:
                conn.execute(delete(computer_device_uses).where(
                    computer_device_uses.c.org_id == org_id, computer_device_uses.c.conversation_id == conversation_id,
                    computer_device_uses.c.principal_id == principal_id))
            else:
                conn.execute(pg_insert(computer_device_uses).values(
                    org_id=org_id, conversation_id=conversation_id, principal_id=principal_id, device_id=device_id)
                    .on_conflict_do_update(index_elements=["org_id", "conversation_id", "principal_id"],
                                           set_={"device_id": device_id, "updated_at": func.now()}))
            append_audit(conn, org_id=org_id, actor_id=actor_id, event=AUDIT_DEVICE_SELECTED,
                         resource_type="conversation", resource_id=conversation_id, decision="allow",
                         reason_code=device_id or "cloud")

    def live_sessions(self, org_id: str, device_id: str) -> int:
        with self._engine.connect() as conn:
            return conn.execute(select(func.count()).select_from(computer_sessions).where(
                computer_sessions.c.org_id == org_id, computer_sessions.c.device_id == device_id,
                computer_sessions.c.status.in_(COMPUTER_LIVE_STATUSES))).scalar_one()
