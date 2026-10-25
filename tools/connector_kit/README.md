# Connector kit

Bộ khung chung cho MCP server connector của cAI. Chuẩn và quyết định: [Spec 130](../../docs/specs/130-connector-standard.md),
[ADR 024](../../docs/decisions/024-connector-standard.md). Ví dụ đầy đủ chạy được: connector "Sổ ghi chú" trong
`backend/tests/notes_connector.py` (dùng bởi `test_connector_kit.py`, test phía nền tảng và API).

## Viết một connector

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # thư mục tools/

from mcp.server.mcpserver import Context

from connector_kit.accounts import AccountManager, ProductConfig
from connector_kit.app import (PUBLISH, READ_ONLY, AccountArg, ConnectorApp, check_bind_host, check_runtime,
                               required_env, sealer_from_env)
from connector_kit.http import HttpRequest, ProviderClient
from connector_kit.oauth2 import OAuth2Config, StandardOAuth2Provider
from connector_kit.vault import vault_from_env

PRODUCT = ProductConfig("acme", "Acme", ("acme",), required_scopes=("read",), write_scopes=("write",))

client = ProviderClient()                      # backoff + retry theo Spec 130 §5
provider = StandardOAuth2Provider(OAuth2Config(...), client, identify)
manager = AccountManager(PRODUCT, provider, vault_from_env("acme", ...), sealer_from_env())
connector = ConnectorApp(name="cai-acme", version="1.0.0", products={"acme": manager},
                         token=required_env("CAI_ACME_MCP_TOKEN", "..."), return_url="...")


@connector.server.tool(name="acme_list", description="...", annotations=READ_ONLY)
def acme_list(ctx: Context, account: AccountArg = ""):
    return connector.read(ctx, "acme", account, lambda session: {...})


@connector.server.tool(name="acme_publish", description="...", annotations=PUBLISH)
def acme_publish(ctx: Context, text: str, account: AccountArg = ""):
    def action(session):
        response = client.send(HttpRequest.json_body("POST", "...", {...}, write=True))
        ...
        return {"post": ...}

    return connector.write(ctx, "acme", account, "acme_publish", {"text": text}, action)


connector.register_list_accounts("acme_list_accounts", "acme")
connector.register_preview("acme_preview_write", {"acme_publish": ("acme", build_preview)})
```

Chạy: `check_runtime(fake=...)`, `check_bind_host(host)`, rồi `uvicorn.run(connector.asgi(), host=..., port=...)`.

## Quy tắc

- Mọi lời gọi tới nhà cung cấp đi qua `ProviderClient`; request ghi đặt `write=True` (chỉ `retry_safe=True` khi nhà
  cung cấp tự chống trùng).
- Lỗi trả bằng `ConnectorError(code, message)` với mã ở `errors`; không đưa token, secret hay dữ liệu người dùng vào
  thông điệp lỗi hoặc log.
- Tool ghi khai annotation đúng (quyết định người duyệt hay bộ duyệt tự động, ADR 017) và có bản xem trước trong
  `register_preview`.
- Chế độ fake: simulator kế thừa `simulator.SimulatedApi`, truyền `fake=SimConsent(api)` và `ProviderClient(api)`. Không
  bao giờ bật ở production (`check_runtime`).
- Test hợp đồng: `cassette.CassetteTransport` với response của tài liệu nhà cung cấp; round 2 ghi lại bằng
  `RecordingTransport` trên tài khoản test (secret thành `<redacted>`, khi phát lại chỉ đòi khóa có mặt). Ví dụ đầy đủ:
  `tools/mcp_google/cassettes/workspace.json` + `backend/tests/unit/test_mcp_google_contract.py`.
- Smoke sống: `smoke.SmokePlan` với một bước đọc và một bước ghi an toàn trên tài sản test, khai `PLANS` trong
  `smoke.py` của server và thêm thư mục server vào `SERVERS` của `tools/connectors_smoke.py`
  (`npm run connectors:smoke -- --connector <id>`).
- Nhà cung cấp trả 401 cho access token: gọi `AccountManager.forget_access(key)` để lần sau làm mới (refresh token bị
  thu hồi thì tài khoản thành `reauth_required`). Không phân biệt được "token hỏng" với "thiếu quyền trên tài sản" (Meta
  mã 190): `AccountManager.verify(key)` kiểm lại credential đã lưu, hỏng → `reauth_required` ngay, còn tốt → trả lỗi
  quyền.
- Cassette tự thay khóa bí mật (`SCRUB_KEYS`: token, code, secret, `appsecret_proof`, `input_token`, …) bằng
  `<redacted>`; khóa bí mật mới của nhà cung cấp thì thêm vào đó.
- Một server nhiều product (ví dụ Meta: Page và quảng cáo): mỗi product là một mục danh mục, khai `tool_prefixes` để
  mục chỉ bật và gọi được tool của họ mình. Connector có lệnh ghi ra công chúng, chi tiền hay nhắn khách khai thêm
  `human_approval: true` (luật B3: Template không hạ xuống bộ duyệt tự động). Bản xem trước của lệnh chi tiền trả khối
  `spend` (Spec 132 §4) để thẻ duyệt nêu khoản chi. Ví dụ: `tools/mcp_meta`.
- Trần chi tiêu (Spec 135, `spend.py`): kit tự áp, connector không viết gì thêm, miễn là tool ghi chi tiền có bản xem
  trước trong `register_preview` trả khối `spend` với `ad_account_id` trùng id tài sản (có `currency`) của lister, và
  `args` truyền cho `connector.write` cùng dạng với đối số của bản xem trước (kit dựng lại bản xem trước lúc ghi khi org
  có trần).
- Trang công khai riêng của connector ngoài đăng nhập (ví dụ trang chọn file Google Picker, Spec 131 §5): thêm đường vào
  `connector.public_paths` (không cần bearer, như callback OAuth). Luồng nhiều bước dùng state niêm phong của kit với
  `PendingLogin(purpose="<tên>")`: callback OAuth chỉ tiêu state `login`, state mục đích khác bị từ chối ở callback và
  màn đồng ý giả; trang của connector `peek` rồi `consume` state của chính mục đích mình, hạn là `sealer.ttl_seconds`.
  Ví dụ: `tools/mcp_google/google_picker.py`.
- Tài sản của tài khoản (Page, tài khoản quảng cáo, file đã chọn…): `ConnectorApp(assets={product: lister})`, lister
  nhận phiên tài khoản và `kind`. `/admin/assets` nhận `subject` cho tài khoản cá nhân; chỉ lần đọc không lọc `kind`
  mới cập nhật bản tài sản cache (`assets_count` trong `/admin/accounts`).
- Nhà cung cấp làm mới access token ngắn hạn bằng refresh token xoay vòng (TikTok: access 24 giờ): lỗi token giữa chừng
  thì `AccountManager.renew(session)` bỏ cache, đọc lại vault, làm mới bằng refresh token đã lưu và trả phiên mới để thử
  lại một lần; refresh thất bại → `reauth_required`. Ví dụ: `TikTokRuntime.guarded` trong `tools/mcp_tiktok/server.py`.
- Tải file từ URL người dùng đưa (video, ảnh để đăng): dùng `fetch.SafeFetcher`, không tự mở kết nối. Nó chỉ nhận https
  cổng 443, kiểm mọi địa chỉ DNS là công cộng (chặn loopback, mạng riêng, link-local/metadata, CGNAT, ULA,
  IPv4-mapped), kết nối thẳng địa chỉ đã kiểm (chống DNS rebinding), không theo redirect, có trần byte và thời gian, nhận
  loại file theo byte đầu; `with fetcher.fetch(url, allowed=VIDEO_TYPES) as file:` xóa file tạm khi xong. Test thay
  `resolver`/`connection` (không gọi mạng); fake mode thay cả fetcher. Ví dụ: `tools/mcp_tiktok`.

## Biến môi trường

| Biến | Ý nghĩa |
| --- | --- |
| `CAI_ENV` | `production` từ chối chế độ fake, kho file, thiếu khóa state |
| `CAI_CONNECTOR_VAULT` | `file` (mặc định, máy dev), `aws` (Secrets Manager), `memory` (test) |
| `CAI_CONNECTOR_VAULT_PREFIX` | tiền tố tên secret, mặc định `cai/local/connectors/` |
| `CAI_CONNECTOR_VAULT_KMS_KEY_ID` | KMS key cho secret (tùy chọn) |
| `CAI_CONNECTOR_STATE_KEY` | khóa Fernet ký state OAuth, chung mọi replica |
| `CAI_CONNECTOR_LEDGER_DSN` | PostgreSQL cho sổ chống ghi trùng dùng chung giữa replica (tùy chọn) |
| `CAI_MCP_ALLOWED_HOSTS` | danh sách `host:port` hợp lệ; cho phép nghe ngoài loopback và bật chống DNS rebinding |
