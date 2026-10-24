"""Backend AWS Bedrock AgentCore Browser (Spec 170 §3–§4). **Tắt** tới khi có AWS (`CAI_COMPUTER_BROWSER_BACKEND=agentcore`).

- Phiên: `StartBrowserSession` trên custom browser `CAI_AGENTCORE_BROWSER_ID` (bước 2 tạo, chế độ mạng VPC), viewport
  của cAI, `sessionTimeoutSeconds` = thời gian tối đa của phiên, `clientToken` = id phiên cAI (gọi lại không tạo trùng).
- Hồ sơ: một browser profile resource cho mỗi khóa phiên (`CreateBrowserProfile` lần đầu, `SaveBrowserSessionProfile`
  trước khi dừng). Cookie/đăng nhập nằm ở AWS, mã hoá bởi AWS; cAI chỉ giữ id.
- Mạng: `proxyConfiguration` trỏ proxy egress của cAI trong VPC (`CAI_COMPUTER_EGRESS_PROXY`, `python -m computer.egress`)
  — chặn mạng nội bộ và danh sách chặn của deployment; danh sách theo org được executor kiểm trước mỗi điều hướng và sau
  mỗi hành động (Spec 172 §4). Production bắt buộc có proxy (fail closed).
- CDP: websocket automation stream ký SigV4 (service `bedrock-agentcore`), header ký ngay trước khi nối.
- Không có `sessiond`: không có quan sát hộp thoại/tải xuống (giới hạn đã ghi ở Spec 170 §3), không có desktop.
"""

import hashlib
import os
from urllib.parse import urlsplit

from computer.backends import (
    BackendUnavailable,
    ComputerBackend,
    Handle,
    ProfileSnapshot,
    StartRequest,
)
from runtime_config import ConfigurationError, deployment_environment

SERVICE = "bedrock-agentcore"
_READY = "READY"


def profile_name(profile_key: str) -> str:
    """Tên browser profile hợp lệ của AgentCore (`[a-zA-Z][a-zA-Z0-9_]{0,47}`), ổn định theo khóa phiên."""
    return "cai_" + hashlib.sha256(profile_key.encode()).hexdigest()[:40]


def _client_token(key: str) -> str:
    """Token chống tạo trùng của AgentCore: 33–256 ký tự chữ/số/gạch."""
    return "cai-" + hashlib.sha256(key.encode()).hexdigest()


def _proxy(raw: str) -> tuple[str, int] | None:
    if not raw:
        return None
    host, _, port = raw.strip().rpartition(":")
    try:
        number = int(port)
    except ValueError:
        raise ConfigurationError("CAI_COMPUTER_EGRESS_PROXY phải có dạng host:port") from None
    if not host or not 0 < number < 65536:
        raise ConfigurationError("CAI_COMPUTER_EGRESS_PROXY phải có dạng host:port")
    return host, number


class AgentCoreBackend(ComputerBackend):
    name = "agentcore"
    kinds = frozenset({"browser"})
    has_sessiond = False

    def __init__(self, *, region: str, browser_id: str, egress_proxy: tuple[str, int] | None,
                 client=None, control_client=None, credentials=None) -> None:
        self.region = region
        self.browser_id = browser_id
        self.egress_proxy = egress_proxy
        self._client = client
        self._control = control_client
        self._credentials = credentials

    @classmethod
    def from_env(cls) -> "AgentCoreBackend":
        region = os.environ.get("CAI_AGENTCORE_REGION", "").strip()
        browser_id = os.environ.get("CAI_AGENTCORE_BROWSER_ID", "").strip()
        if not region or not browser_id:
            raise BackendUnavailable("Chưa cấu hình AgentCore (CAI_AGENTCORE_REGION, CAI_AGENTCORE_BROWSER_ID)")
        proxy = _proxy(os.environ.get("CAI_COMPUTER_EGRESS_PROXY", ""))
        if proxy is None and deployment_environment() == "production":
            raise BackendUnavailable("AgentCore cần CAI_COMPUTER_EGRESS_PROXY ở production")
        return cls(region=region, browser_id=browser_id, egress_proxy=proxy)

    # --- client AWS (lười: chỉ cần khi bật) ---

    def _session(self):
        import boto3
        return boto3.session.Session(region_name=self.region)

    def _data(self):
        if self._client is None:
            self._client = self._session().client("bedrock-agentcore")
        return self._client

    def _control_plane(self):
        if self._control is None:
            self._control = self._session().client("bedrock-agentcore-control")
        return self._control

    def _aws(self, call, **params):
        try:
            return call(**params)
        except Exception as exc:  # botocore ClientError/EndpointConnectionError…
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", type(exc).__name__)
            raise BackendUnavailable(f"AgentCore lỗi: {code}") from None

    # --- vòng đời ---

    def start(self, request: StartRequest) -> Handle:
        if request.kind != "browser":
            raise BackendUnavailable("AgentCore chỉ chạy phiên trình duyệt")
        profile_id = request.external_profile_id
        if not profile_id:
            created = self._aws(self._control_plane().create_browser_profile,
                                name=profile_name(request.profile_key or request.session_id),
                                description="cAI agent computer profile",
                                clientToken=_client_token(request.profile_key or request.session_id))
            profile_id = created["profileId"]
        params: dict = {
            "browserIdentifier": self.browser_id, "name": f"cai-{request.session_id}"[:100],
            "sessionTimeoutSeconds": request.max_seconds,
            "viewPort": {"width": request.viewport[0], "height": request.viewport[1]},
            "profileConfiguration": {"profileIdentifier": profile_id}, "clientToken": _client_token(request.session_id),
        }
        if self.egress_proxy:
            host, port = self.egress_proxy
            params["proxyConfiguration"] = {"proxies": [{"externalProxy": {"server": host, "port": port}}]}
        started = self._aws(self._data().start_browser_session, **params)
        endpoint = ((started.get("streams") or {}).get("automationStream") or {}).get("streamEndpoint")
        if not endpoint:
            self._aws(self._data().stop_browser_session, browserIdentifier=self.browser_id,
                      sessionId=started["sessionId"])
            raise BackendUnavailable("AgentCore không trả automation stream")
        return Handle(session_id=request.session_id, backend=self.name, kind="browser",
                      external_id=started["sessionId"], endpoint=endpoint, external_profile_id=profile_id)

    def alive(self, handle: Handle) -> bool:
        try:
            info = self._data().get_browser_session(browserIdentifier=self.browser_id, sessionId=handle.external_id)
        except Exception:
            return False
        return info.get("status") == _READY

    def snapshot_profile(self, handle: Handle, *, close: bool) -> ProfileSnapshot:
        if not handle.external_profile_id:
            return ProfileSnapshot()
        self._aws(self._data().save_browser_session_profile, profileIdentifier=handle.external_profile_id,
                  browserIdentifier=self.browser_id, sessionId=handle.external_id)
        return ProfileSnapshot(external_profile_id=handle.external_profile_id)

    def stop(self, handle: Handle) -> None:
        try:
            self._data().stop_browser_session(browserIdentifier=self.browser_id, sessionId=handle.external_id)
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
            if code != "ResourceNotFoundException":
                raise BackendUnavailable(f"AgentCore lỗi khi dừng: {code or type(exc).__name__}") from None

    def delete_profile(self, external_profile_id: str) -> None:
        """Xoá hồ sơ khi xoá agent/người hoặc admin đặt lại máy (Spec 170 §4, north star AD-10)."""
        try:
            self._control_plane().delete_browser_profile(profileId=external_profile_id)
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
            if code != "ResourceNotFoundException":
                raise BackendUnavailable(f"AgentCore lỗi khi xoá hồ sơ: {code or type(exc).__name__}") from None

    def cdp_endpoint(self, handle: Handle) -> tuple[str, dict[str, str]]:
        return handle.endpoint, self.signed_headers(handle.endpoint)

    def signed_headers(self, url: str) -> dict[str, str]:
        from botocore.auth import SigV4Auth
        from botocore.awsrequest import AWSRequest

        credentials = self._credentials or self._session().get_credentials()
        if credentials is None:
            raise BackendUnavailable("Không có thông tin đăng nhập AWS cho AgentCore")
        https_url = "https://" + url.split("://", 1)[1]
        request = AWSRequest(method="GET", url=https_url, headers={"host": urlsplit(https_url).netloc})
        SigV4Auth(credentials, SERVICE, self.region).add_auth(request)
        headers = {"Authorization": request.headers["Authorization"], "X-Amz-Date": request.headers["X-Amz-Date"]}
        if "X-Amz-Security-Token" in request.headers:
            headers["X-Amz-Security-Token"] = request.headers["X-Amz-Security-Token"]
        return headers
