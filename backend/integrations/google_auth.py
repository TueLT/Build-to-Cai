"""Xác thực Google cho adapter nguồn demo (ADR 008 giai đoạn 1).

Nạp client credential + refresh token của **tài khoản ingestion** từ environment
(runbook `docs/guides/google-workspace-setup.md` §8), đổi lấy access token và dùng
lại đến khi gần hết hạn. Token không được log; khi Google từ chối refresh
(`invalid_grant`) báo kèm ngữ cảnh hạn 7 ngày của chế độ OAuth Testing để người
vận hành biết phải cấp lại token theo runbook §8.2.

Chỉ dùng stdlib: repo không thêm HTTP client mới, script và adapter hiện có gọi
API bằng `urllib` (xem `tools/demo/run_hero_flow.py`).
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

TOKEN_URL = "https://oauth2.googleapis.com/token"
# Làm mới sớm 2 phút để token không chết giữa một lượt gọi API.
_TOKEN_SKEW_SECONDS = 120
_HTTP_TIMEOUT_SECONDS = 30


class GoogleAuthError(RuntimeError):
    pass


class GoogleCredentials:
    """Hồ sơ OAuth client của tài khoản ingestion; giữ token trong bộ nhớ process."""

    def __init__(self, client_id: str, client_secret: str, refresh_token: str) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._access_token: str | None = None
        self._expires_at: float = 0.0

    @classmethod
    def from_env(cls) -> "GoogleCredentials":
        missing = [
            name
            for name in (
                "CAI_GOOGLE_CLIENT_ID",
                "CAI_GOOGLE_CLIENT_SECRET",
                "CAI_GOOGLE_INGESTION_REFRESH_TOKEN",
            )
            if not os.environ.get(name)
        ]
        if missing:
            raise GoogleAuthError(
                "Thiếu biến Google cho nguồn demo: " + ", ".join(missing)
                + " (xem .env.example và docs/guides/google-workspace-setup.md §8)"
            )
        return cls(
            client_id=os.environ["CAI_GOOGLE_CLIENT_ID"],
            client_secret=os.environ["CAI_GOOGLE_CLIENT_SECRET"],
            refresh_token=os.environ["CAI_GOOGLE_INGESTION_REFRESH_TOKEN"],
        )

    def access_token(self) -> str:
        if self._access_token is not None and time.monotonic() < self._expires_at:
            return self._access_token
        data = urllib.parse.urlencode(
            {
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "refresh_token": self._refresh_token,
                "grant_type": "refresh_token",
            }
        ).encode("utf-8")
        request = urllib.request.Request(TOKEN_URL, data=data, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=_HTTP_TIMEOUT_SECONDS) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            detail = ""
            try:
                detail = json.loads(error.read().decode("utf-8")).get("error", "")
            except Exception:  # body lỗi không đảm bảo là JSON; đừng che lỗi gốc
                detail = ""
            if error.code in (400, 401) and detail == "invalid_grant":
                raise GoogleAuthError(
                    "Google từ chối refresh token (invalid_grant). Token của app ở chế độ "
                    "OAuth Testing hết hạn sau 7 ngày — cấp lại theo "
                    "docs/guides/google-workspace-setup.md §8.2."
                ) from None
            raise GoogleAuthError(f"Google token endpoint trả HTTP {error.code} {detail}") from None
        except urllib.error.URLError as error:
            raise GoogleAuthError(f"Không gọi được Google token endpoint: {error.reason}") from None
        access_token = payload.get("access_token")
        if not access_token or "expires_in" not in payload:
            raise GoogleAuthError("Response token endpoint thiếu access_token/expires_in")
        self._access_token = str(access_token)
        self._expires_at = time.monotonic() + float(payload["expires_in"]) - _TOKEN_SKEW_SECONDS
        return self._access_token
