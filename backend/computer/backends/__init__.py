"""Backend chạy phiên máy tính (Spec 170 §3).

| Backend | Loại | Endpoint |
| --- | --- | --- |
| `local` | browser, desktop | `sessiond` spawn trên cùng máy (`backends.local`) |
| `agentcore` | browser | AWS Bedrock AgentCore Browser, automation stream ký SigV4 (`backends.agentcore`) |
| `ecs` | desktop | task Fargate chạy `sessiond` (`backends.ecs`) |
| `device` | browser | `sessiond` trên máy của chính người dùng, qua relay của API (`backends.device`, Spec 173) |

Backend chỉ lo vòng đời và địa chỉ; driver (`computer.browser`, `computer.desktop`) nói CDP/RPC giống nhau trên mọi
backend. `Handle` được lưu trong `computer_sessions` (token mã hoá) để process khác (worker khác, API live view) nối lại.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from computer.client import SessiondClient
from computer.netpolicy import NetworkRules


class BackendUnavailable(RuntimeError):
    """Backend không chạy được (chưa cấu hình, thiếu sandbox, AWS lỗi). Báo model `computer_unavailable`."""


@dataclass(frozen=True)
class StartRequest:
    session_id: str
    org_id: str
    kind: str  # browser | desktop
    rules: NetworkRules
    viewport: tuple[int, int]
    max_seconds: int
    max_download_bytes: int
    max_downloads: int
    profile_archive: bytes | None = None  # local/ecs: tar.gz đã giải mã
    external_profile_id: str | None = None  # agentcore: browser profile resource
    profile_key: str = ""  # khóa phiên ổn định (org, agent, người, loại) để đặt tên hồ sơ ở backend ngoài
    device: tuple[str, str] | None = None  # device: (device_id, relay_url của instance API giữ kết nối helper)
    device_profile_id: str = ""  # device: tên thư mục hồ sơ trên máy người (Spec 173 §4)


@dataclass
class Handle:
    session_id: str
    backend: str
    kind: str
    external_id: str  # pid (local), session id (agentcore), task ARN (ecs)
    endpoint: str  # http://host:port của sessiond, hoặc wss:// automation stream
    token: str = ""  # bearer token của sessiond; agentcore dùng SigV4
    external_profile_id: str | None = None
    org_id: str = ""  # device: org của phiên (vé relay mã hoá theo org)


@dataclass(frozen=True)
class ProfileSnapshot:
    archive: bytes | None = None
    external_profile_id: str | None = None


class ComputerBackend(ABC):
    name: str
    kinds: frozenset[str]
    # Có `sessiond` (RPC file/tải xuống/màn hình, quan sát hộp thoại); agentcore thì không.
    has_sessiond: bool = True

    @abstractmethod
    def start(self, request: StartRequest) -> Handle: ...

    @abstractmethod
    def stop(self, handle: Handle) -> None: ...

    @abstractmethod
    def alive(self, handle: Handle) -> bool: ...

    @abstractmethod
    def snapshot_profile(self, handle: Handle, *, close: bool) -> ProfileSnapshot: ...

    @abstractmethod
    def cdp_endpoint(self, handle: Handle) -> tuple[str, dict[str, str]]:
        """URL websocket CDP và header xác thực (gọi ngay trước khi nối: header SigV4 hết hạn sau 5 phút)."""

    def frames_endpoint(self, handle: Handle) -> tuple[str, dict[str, str]]:
        """Websocket `/frames` của `sessiond` (desktop: khung hình và input khi tiếp quản, Spec 171 §2)."""
        if not self.has_sessiond:
            raise BackendUnavailable(f"backend {self.name} không có sessiond")
        url = handle.endpoint.replace("http://", "ws://", 1).replace("https://", "wss://", 1)
        return url + "/frames", {"Authorization": f"Bearer {handle.token}"}

    def rpc(self, handle: Handle) -> SessiondClient:
        if not self.has_sessiond:
            raise BackendUnavailable(f"backend {self.name} không có sessiond")
        return SessiondClient(handle.endpoint, handle.token)

    def delete_profile(self, external_profile_id: str) -> None:
        """Hồ sơ giữ ở backend ngoài (agentcore); local/ecs giữ hồ sơ trong kho blob của cAI."""

    def set_rules(self, handle: Handle, rules: NetworkRules) -> None:
        if not self.has_sessiond:
            return
        with self.rpc(handle) as client:
            client.call("set_rules", {"rules": rules.to_json()}, timeout=10)


def backend_for(name: str) -> ComputerBackend:
    if name == "local":
        from computer.backends.local import LocalBackend
        return LocalBackend()
    if name == "agentcore":
        from computer.backends.agentcore import AgentCoreBackend
        return AgentCoreBackend.from_env()
    if name == "ecs":
        from computer.backends.ecs import EcsBackend
        return EcsBackend.from_env()
    if name == "device":
        from computer.backends.device import DeviceBackend
        return DeviceBackend()
    raise BackendUnavailable(f"backend không hỗ trợ: {name}")
