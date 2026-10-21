# SPEC 130 — Chuẩn connector: tài khoản OAuth, sức khỏe, backoff, chống ghi trùng, test hợp đồng

- Trạng thái: **Approved** — quyết định theo ủy quyền thường trực của owner ngày 21/10/2026 ("Approve everything for me
  while executing the plan"; decided under the owner's standing approval of 21/10). Không có Q&A riêng: owner yêu cầu
  các thread tự quyết và ghi lại quyết định.
- Issue/PR: PR kit (`tools/connector_kit`, §1–§8, §10–§11); PR nền tảng (§9) theo sau
- Owner và nhóm phối hợp: BE (connector, effect, API), FE (màn Kết nối), DEVOPS (Secrets Manager, ECS, CDN)
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, ủy quyền 21/10/2026
- Quyết định nền: [ADR 024](../decisions/024-connector-standard.md); [ADR 011](../decisions/011-tool-platform-and-connector-framework.md)
  (connector = MCP server riêng); [ADR 017](../decisions/017-derived-effect-approval.md) (duyệt suy ra từ annotation);
  [Spec 016](016-google-workspace-mcp-and-connector-directory.md) (danh mục, màn Kết nối); [Spec 018](018-google-connector-org-oauth.md)
  (giao thức `/admin/oauth/*`); [Spec 022](022-mcp-write-tools-and-connector-limits.md) (tool ghi qua effect);
  [Spec 091](091-derived-effect-approval.md); [Spec 092](092-connector-reconnect-keeps-tools.md).
- Kế hoạch: `/mnt/project-files/plans/cai-production-plan.md` bước 6; luồng `/mnt/project-files/plans/streams/step-6-connectors.md`.

## Bối cảnh

Use case chính đổi sang đội agent marketing số cho doanh nghiệp nhỏ (owner 21/10/2026): agent cần Meta (Page, Instagram,
quảng cáo), TikTok (đăng bài, quảng cáo), Google Ads, GA4, YouTube, Search Console bên cạnh Google Workspace. Hiện cAI có
một connector OAuth (`tools/mcp_google`) và các giới hạn sau (đối chiếu `main` tại `5e0a2f1`):

1. Một tài khoản cho mỗi org (hoặc mỗi người): agency/doanh nghiệp thường có nhiều Page, nhiều ad account, nhiều kênh.
2. Token trong file Fernet trên đĩa máy chủ; state OAuth trong bộ nhớ process (hai replica là hỏng luồng kết nối).
3. Không có backoff theo giới hạn tốc độ của nhà cung cấp; lỗi 5xx/timeout sau khi gửi lệnh ghi thành `failed`
   (`backend/persistence/effect.py`), dù bài có thể đã đăng.
4. Không có trạng thái sức khỏe ngoài `connected`/`reauth_required`; không phát hiện thiếu scope, sắp hết hạn, bị giới hạn.
5. Route connector chỉ chạy ở môi trường demo (`demo_features_allowed()` trong `backend/api/connectors.py`).
6. Mỗi connector tự viết lại OAuth, kho token, giao thức quản trị: connector mới sẽ lặp lại toàn bộ.

Thực tiễn ngành (nguồn ở ADR 024): nền tảng tích hợp (Nango, Pipedream Connect, Composio, Merge) tách **kết nối**
(một tài khoản đã cấp quyền, nhiều kết nối mỗi khách hàng) khỏi **action**; lưu credential mã hóa ngoài DB ứng dụng;
làm mới token chủ động; đánh dấu kết nối hỏng khi làm mới thất bại và mời người dùng kết nối lại; retry có backoff +
jitter cho lỗi tạm thời; idempotency key cho lệnh ghi; test bằng bản ghi request/response.

## Mục tiêu

1. Một bộ kit dùng chung `tools/connector_kit`: connector mới chỉ viết adapter nhà cung cấp + tool; OAuth, kho token,
   nhiều tài khoản, sức khỏe, backoff, chống ghi trùng, giao thức quản trị, chế độ fake, test hợp đồng, smoke test có sẵn.
2. Nhiều tài khoản mỗi connector cho mỗi org (và mỗi người với connector cá nhân); một tài khoản mặc định; tool nhận đối
   số `account`.
3. Token trong AWS Secrets Manager ở môi trường thật (mỗi tài khoản một secret, KMS); file Fernet chỉ cho máy dev.
4. Sức khỏe tài khoản (`ok`, `expiring`, `reauth_required`, `missing_scopes`, `rate_limited`, `degraded`) kèm hành động
   gợi ý (`reconnect`, `grant_write`) qua API; màn Kết nối hiện và mời kết nối lại đúng tài khoản.
5. Lệnh ghi không bao giờ gửi hai lần: retry chỉ khi chắc chắn nhà cung cấp chưa nhận; kết quả không rõ thành
   `outcome_unknown` → effect `unconfirmed` (con người đối soát); idempotency key của effect chống trùng phía server.
6. Mọi tool ghi đi qua cổng duyệt effect (ADR 017) và có tool xem trước (`*_preview_write`) cho thẻ duyệt.
7. Test hợp đồng chạy không cần mạng: simulator cho chế độ fake + cassette ghi lại response thật; smoke test sống chỉ chạy
   khi có credential (check D5 của kế hoạch).
8. Scope hẹp nhất: mỗi product khai scope bắt buộc / scope ghi / scope tùy chọn; người dùng cấp quyền chỉ đọc vẫn dùng
   được tool đọc.
9. Chạy được nhiều replica sau ALB/CDN: state OAuth ký bằng khóa chung, callback theo đường riêng của từng server.

## Ngoài phạm vi

- Connector cụ thể (Google: Spec 131; Meta: Spec 132; TikTok: Spec 133; Google Ads/GA4/YouTube/Search Console: Spec 134),
  trần chi tiêu quảng cáo (Spec 135), bộ hồ sơ duyệt app (Spec 136).
- Webhook/realtime từ nhà cung cấp (bình luận mới, tin nhắn): làm khi có use case.
- Đổi connector thành dịch vụ trong backend: connector vẫn là MCP server riêng (ADR 011).
- Polish giao diện màn Kết nối (bước 8); spec này chỉ thêm sức khỏe, kết nối lại, nhiều tài khoản theo style hiện tại.
- Chạy sống với tài khoản thật: cần owner tạo app và tài khoản test (`/mnt/project-files/plans/owner-actions/step-6.md`).

## Phạm vi file/module

- Kit: `tools/connector_kit/` (`errors`, `vault`, `accounts`, `oauth2`, `http`, `ledger`, `app`, `simulator`,
  `cassette`, `smoke`).
- Test: `backend/tests/connector_support.py`, `backend/tests/unit/test_connector_kit.py`,
  `backend/tests/integration/test_connector_write_ledger.py`.
- Phụ thuộc: `backend/pyproject.toml` (`boto3`; dev: `moto[secretsmanager]`).
- PR nền tảng (§9): `backend/integrations/mcp_account.py`, `mcp_directory.py`, `mcp_client.py`, `mcp_gateway.py`,
  `backend/persistence/effect.py`, `backend/task_services/connectors.py`, `backend/api/connectors.py`,
  `backend/tests/route_authorization.py`, `contracts/openapi.json`, `apps/web/src/` (màn Kết nối).

## Thiết kế

```mermaid
flowchart LR
  subgraph cai[cAI]
    ui[Màn Kết nối] --> api[API connector]
    agent[Agent] --> gate[Cổng effect]
    gate --> mcpc[MCP client]
    api --> acct[Client quản trị]
  end
  subgraph server[MCP server connector]
    guard[Bearer + header] --> tools[Tool đọc / ghi]
    guard --> admin[Quản trị tài khoản]
    tools --> mgr[AccountManager]
    admin --> mgr
    tools --> ledger[Sổ chống trùng]
    mgr --> vault[(Kho token)]
    tools --> client[ProviderClient]
    mgr --> client
    cb[Callback OAuth] --> mgr
  end
  mcpc -- MCP + effect_key --> guard
  acct -- /admin/* --> guard
  client -- HTTPS, backoff --> provider[API nhà cung cấp]
  browser[Trình duyệt] -- đồng ý --> provider
  provider -- code + state --> cb
  vault -. aws .-> sm[(Secrets Manager + KMS)]
```

Ranh giới tin cậy: cAI và server connector tin nhau bằng bearer chia sẻ (biến `auth_ref` của mục danh mục) và header
`X-Cai-Org-Id` / `X-Cai-Subject-Id` / `X-Cai-Connector-Id`. Token nhà cung cấp chỉ nằm trong server connector và kho token;
cAI không bao giờ thấy token. Callback OAuth và `/healthz` là đường công khai duy nhất.

### §1 Product, tài khoản, mặc định

- Một server có thể phục vụ nhiều **product** (ví dụ `meta-pages`, `instagram`, `meta-ads`); mỗi product là một mục danh
  mục cAI, có `ProductConfig`: id, tên hiển thị, danh sách connector id, `required_scopes`, `write_scopes`,
  `optional_scopes`, `max_accounts` (mặc định 10), `expiring_days` (mặc định 7).
- Tài khoản lưu ở khóa `<product>/<org>/a/<account_id>` (connector cá nhân: `<product>/<org>/u/<subject>/a/<account_id>`);
  `account_id = sha256(product:provider_user_id)[:16]` — ổn định khi kết nối lại cùng danh tính, không lộ id nhà cung cấp.
- Khóa `.../default` giữ id tài khoản mặc định. Tài khoản đầu tiên thành mặc định; xóa tài khoản mặc định → tài khoản
  kết nối sớm nhất còn lại.
- Tool nhận đối số `account` (chuỗi ≤ 320 ký tự): id tài khoản, id phía nhà cung cấp hoặc nhãn (email/tên, không phân
  biệt hoa thường); bỏ trống = mặc định. Không khớp → `account_not_found` kèm danh sách tài khoản (id + nhãn) để agent
  hỏi lại. Mỗi product có tool `<product>_list_accounts`.
- Kết nối thêm tài khoản thứ `max_accounts + 1` → `too_many_accounts` (credential mới bị thu hồi ngay).

### §2 OAuth

- Authorization code + PKCE S256 (RFC 7636) khi nhà cung cấp hỗ trợ; `state` = Fernet(JSON phiên + hạn 10 phút + nonce)
  ký bằng `CAI_CONNECTOR_STATE_KEY` chung cho mọi replica; dùng một lần trong mỗi process (code của nhà cung cấp cũng
  dùng một lần, nên phát lại state ở replica khác không lấy được token).
- Callback ở `/oauth/<slug>/callback` (slug riêng mỗi server, CDN/ALB định tuyến `/oauth/<slug>/*`) và `/oauth/callback`
  (tương thích client Google hiện có). Nhận `code` hoặc `auth_code` (TikTok Marketing API); `error=access_denied` /
  `user_denied` → về màn Kết nối với `oauth=denied`.
- Kết nối lại đúng tài khoản: `start` nhận `account_id`; server gửi `login_hint` và từ chối danh tính khác
  (`account_mismatch`, credential mới bị thu hồi, tài khoản cũ giữ nguyên).
- Thiếu scope bắt buộc → `insufficient_scope`; thiếu scope ghi → tài khoản kết nối được, tool ghi trả `insufficient_scope`,
  sức khỏe gợi ý `grant_write`.
- Kết nối lại cùng danh tính thay credential; nhà cung cấp thu hồi theo token (Google, TikTok) → thu hồi credential cũ;
  nhà cung cấp thu hồi theo cặp người dùng–app (Meta) thì không (`revoke_on_replace = False`), vì thu hồi sẽ hủy luôn
  credential mới.
- Adapter dùng chung `StandardOAuth2Provider` (OAuth 2.0 + refresh token, khác biệt qua `OAuth2Config`); nhà cung cấp
  không theo chuẩn (Meta: token dài hạn 60 ngày, không refresh token) viết adapter riêng theo giao thức `OAuthProvider`.
- Access token chỉ cache trong bộ nhớ (hết hạn trừ 60 giây); credential làm mới được ghi lại khi nhà cung cấp xoay vòng.
  Làm mới bị từ chối (`invalid_grant` hoặc mã tương đương) → tài khoản `reauth_required`, lời gọi trả
  `account_reauth_required`.

### §3 Kho token

| `CAI_CONNECTOR_VAULT` | Dùng cho | Lưu |
| --- | --- | --- |
| `aws` | staging, production | AWS Secrets Manager: mỗi tài khoản một secret `<CAI_CONNECTOR_VAULT_PREFIX><namespace>/<khóa>`, KMS key tùy chọn (`CAI_CONNECTOR_VAULT_KMS_KEY_ID`), tag `cai:namespace`; cache đọc 30 giây |
| `file` (mặc định) | máy dev | một file Fernet (khóa riêng mỗi server), ghi nguyên tử, quyền 600 |
| `memory` | test | bộ nhớ process |

- Mỗi bản ghi ≤ 60 KB (giới hạn secret 64 KB). Xóa dùng `ForceDeleteWithoutRecovery` (xóa dữ liệu org phải xóa thật).
- `CAI_ENV=production` bắt buộc `aws`, khóa state chung và tắt chế độ fake (`check_runtime`); server từ chối khởi động nếu
  thiếu.
- Quyền IAM của task connector: `secretsmanager:GetSecretValue`, `PutSecretValue`, `CreateSecret`, `DeleteSecret`,
  `DescribeSecret`, `TagResource` trên `arn:aws:secretsmanager:<region>:<account>:secret:cai/<env>/connectors/*`;
  `secretsmanager:ListSecrets` trên `*`; `kms:Encrypt`, `Decrypt`, `GenerateDataKey` trên CMK nếu đặt.

### §4 Sức khỏe

`account_health(record, product, now)` tính từ bản ghi (không gọi mạng):

| Trạng thái | Khi nào | Hành động |
| --- | --- | --- |
| `reauth_required` | làm mới bị từ chối hoặc refresh token đã hết hạn | `reconnect` |
| `missing_scopes` | thiếu scope bắt buộc | `reconnect` |
| `rate_limited` | nhà cung cấp báo giới hạn, chưa hết thời gian chờ | — |
| `degraded` | lỗi nhà cung cấp sau lần thành công cuối | — |
| `expiring` | refresh token/token dài hạn hết hạn trong `expiring_days` | `reconnect` |
| `ok` | còn lại | `grant_write` nếu thiếu scope ghi |

Lời gọi thành công ghi `last_ok_at` (tối đa mỗi 10 phút một lần ghi kho, hoặc ngay khi hồi phục); lỗi nhà cung cấp ghi
`last_error_code`, `last_error_at`, `rate_limited_until`.

### §5 HTTP: retry, backoff, giới hạn tốc độ

`ProviderClient.send` (mọi request tới nhà cung cấp):

| Request | Lỗi mạng trước khi gửi | 429 / tín hiệu giới hạn | 5xx, timeout sau khi gửi |
| --- | --- | --- | --- |
| đọc | retry | retry theo `Retry-After` | retry |
| ghi | retry | retry (nhà cung cấp đã từ chối, chưa xử lý) | **không retry** → `outcome_unknown` |
| ghi `retry_safe` (thu hồi token, tạo có khóa idempotency phía nhà cung cấp) | retry | retry | retry |

- Tối đa 4 lần; chờ `Retry-After` nếu có, nếu không backoff lũy thừa (0,5 giây × 2ⁿ, trần 8 giây) với full jitter.
  Tổng chờ vượt 20 giây (hoặc `Retry-After` dài hơn) → `rate_limited` kèm `retry_after` để agent/effect chờ đúng.
- Mỗi connector khai hàm `rate_limited(response)` cho tín hiệu riêng (Meta: mã 4, 17, 32, 613, 80000–80014 trong body 200/400
  kèm `X-Business-Use-Case-Usage`; Google Ads: `RESOURCE_EXHAUSTED`; TikTok: mã 40100).
- Không theo redirect; response > 20 MB bị cắt và báo lỗi.

### §6 Lệnh ghi: duyệt, xem trước, chống trùng

- Tool ghi khai annotation MCP đúng (`PUBLISH`: ra ngoài, không hoàn tác; `UPDATE_LIVE`; `DELETE_LIVE`; `PRIVATE_WRITE`:
  bản nháp/riêng tư) → cổng duyệt suy ra người duyệt hay bộ duyệt tự động (ADR 017). Không tool ghi nào chạy ngoài cổng
  effect.
- Mỗi server có tool `<product>_preview_write(tool, args)` trả bản xem trước (trước/sau, nơi hiện, ai thấy, chi phí nếu là
  quảng cáo) cho thẻ duyệt; tool xem trước là tool đọc.
- cAI gửi `effect_key` trong `_meta["cai/idempotency_key"]`. Server ghi sổ (`ledger`) theo (namespace, tài khoản, key) và
  dấu vân tay (tool + đối số):

| Slot | Lời gọi mới cùng key |
| --- | --- |
| chưa có | chạy; ghi `running` trước khi gọi nhà cung cấp |
| `done`, cùng đối số | trả lại kết quả cũ (`replayed: true`), không gọi nhà cung cấp |
| khác đối số | `idempotency_conflict` |
| `running` | `write_in_progress` (dòng `running` quá 5 phút = tiến trình chết giữa chừng → `outcome_unknown`) |
| `unknown` | `outcome_unknown` |

- Thất bại chắc chắn (nhà cung cấp từ chối trước khi xử lý) xóa slot để chạy lại được. Sổ: bộ nhớ (một process) hoặc
  PostgreSQL (`CAI_CONNECTOR_LEDGER_DSN`, bảng `connector_write_ledger` do server tự tạo trong database riêng của connector,
  giữ 7 ngày).

### §7 Lỗi tool

Lỗi tool là kết quả `isError` với JSON `{"error": {"code", "message", "retry_after"?, "details"?}}`. Mã:
`account_not_connected`, `account_reauth_required`, `account_not_found`, `insufficient_scope`, `permission_denied`,
`not_found`, `invalid_argument`, `rate_limited`, `provider_unavailable`, `provider_error`, `outcome_unknown`,
`idempotency_conflict`, `write_in_progress`, `subject_missing`, `unsupported`. Thông điệp tiếng Việt, không chứa token
hay dữ liệu nhạy cảm.

### §8 Giao thức quản trị (v2, tương thích Spec 018)

Bearer + `X-Cai-Org-Id`; product chọn bằng `X-Cai-Connector-Id` (hoặc `connector` trong body/query; server một product
không cần).

| Request | Kết quả |
| --- | --- |
| `GET /admin/oauth/status[?subject=]` | như Spec 018 + `accounts` (số tài khoản), `health` (của tài khoản mặc định) |
| `GET /admin/accounts[?subject=]` | `{"accounts": [{account_id, label, default, status, health{state, problems, action}, scopes, missing_scopes, write_access, connected_at, last_ok_at, last_error_code, last_error_at, expires_at, rate_limited_until, assets_count}]}` |
| `POST /admin/oauth/start` `{return_hint, subject?, account_id?, expected_email?, return_path?}` | `{"authorization_url"}` |
| `POST /admin/oauth/disconnect` `{subject?, account_id?}` | `{had_account, removed, revoked, revoked_count}` |
| `POST /admin/accounts/default` `{subject?, account_id}` | đặt mặc định |
| `GET /admin/oauth/subjects` | người đã kết nối connector cá nhân |
| `GET /admin/assets?account_id=&kind=` | tài sản của tài khoản (Page, ad account kèm tiền tệ, kênh YouTube…) |
| `POST /admin/oauth/forget-org` | thu hồi + xóa mọi tài khoản của org ở mọi product (xóa dữ liệu org, bước 3) → `{removed, revoked}` |
| `GET /healthz` (công khai) | `{"status": "ok"}` |

Chuyển trình duyệt về màn Kết nối: `?connector=<hint>&oauth=connected|denied|error&reason=<mã>&account=<id>`.

### §9 Phía nền tảng (PR nền tảng)

1. `integrations.mcp_account`: `list_accounts`, `set_default_account`, `unlink(account_id=)`, `start_link(account_id=)`,
   `list_assets`, `forget_org(org_id, directory)` (mỗi origin có mục OAuth một lời gọi, không raise: trả `ForgetResult`
   từng origin với `removed`, `revoked`, `error_code` để bước xóa org ghi lại và thử lại), header `X-Cai-Connector-Id`.
   Server cũ không có `/admin/accounts` → dựng một tài khoản `legacy` (không có `account_id`) từ `/admin/oauth/status`;
   không có `/admin/oauth/forget-org` → ngắt tài khoản org và từng người đã liên kết bằng giao thức cũ.
2. API (quyền qua `PlatformServices.authorize`, có dòng trong `backend/tests/route_authorization.py`, ghi audit):
   `GET /api/v1/connectors/{id}/accounts`, `POST /api/v1/connectors/{id}/accounts/{account_id}/default`,
   `DELETE /api/v1/connectors/{id}/accounts/{account_id}`, `POST /api/v1/connectors/{id}/account-link` nhận
   `{account_id?}` (kết nối lại đúng tài khoản); bản `/my/...` cho connector cá nhân; `GET /api/v1/connectors/{id}/assets`.
   Danh sách connector kèm sức khỏe tổng (xấu nhất trong các tài khoản).
3. Ở production, danh sách connector, xem trước tool và mọi route tài khoản (org và `/my`) chạy được; quyền vẫn theo vai
   trò admin/thành viên. Bật/tắt connector (ghi Template version) vẫn sau `demo_features_allowed()`: bước 3 gỡ chặn này
   cho cả nền tảng (kế hoạch v2.2, quyết định theo ủy quyền thường trực của owner ngày 21/10/2026).
4. Effect: lỗi tool `outcome_unknown` / `write_in_progress` từ server → effect `unconfirmed` (không phải `failed`).
5. Kiểm drift schema tool: thêm thuộc tính tùy chọn (như `account`) không làm tool bị coi là đã đổi; đổi/xóa thuộc tính
   vẫn bị coi là drift.
6. Mã lỗi tài khoản (`account_not_connected`, `account_reauth_required`) vào nhóm "cần kết nối lại" để agent và thẻ báo
   lỗi gợi ý đúng.
7. Mục danh mục có `internal: true` được gọi endpoint trong mạng riêng (ECS Service Connect); mục khác vẫn bị chặn IP
   riêng ngoài local/test.
8. Màn Kết nối (`ConnectedAccounts.tsx`, north star AP-2, AP-3, AP-10): server nhiều tài khoản thì chi tiết connector
   (admin) và thẻ cá nhân liệt kê từng tài khoản với nhãn, dấu "Mặc định", trạng thái bằng chữ (Đã kết nối, Sắp hết hạn,
   Cần đăng nhập lại, Thiếu quyền, Đang bị giới hạn, Đang trục trặc) và một dòng việc cần làm; "Kết nối lại" đúng tài
   khoản (nút nổi bật khi sức khỏe gợi ý), "Cấp quyền ghi", "Đặt làm mặc định", "Ngắt" (xác nhận ngay trong dòng, nói
   rõ dữ liệu đã lấy về và tool của agent được giữ, tài khoản nào thành mặc định), "Thêm tài khoản"; nút ở chân hộp
   thoại thành "Ngắt mọi tài khoản". Thẻ connector có huy hiệu sức khỏe gộp và số tài khoản. Kết nối lại bằng danh tính
   khác → thông báo cAI không đổi gì. Connector cá nhân admin chưa bật → "Admin chưa bật cho tổ chức". Server cũ giữ
   giao diện một dòng. Chuỗi vi + en; component và token hiện có.

### §10 Test

- **Chế độ fake**: chạy đúng adapter + backend thật, chỉ transport đổi sang simulator (`SimulatedApi`) và màn đồng ý trỏ
  về `/oauth/fake-consent` của server (nhiều danh tính tổng hợp, có lựa chọn "chỉ quyền đọc"). Simulator tiêm được lỗi
  (`rate_limit`, `server_error`, `timeout_after_send`, `connection_refused`). Fake chỉ bật bằng cờ, bị chặn ở production.
- **Cassette** (`CassetteTransport`): JSON request → response; request khớp theo tập con (method, URL, query, form, JSON);
  token/secret bị thay bằng `<redacted>`. `RecordingTransport` ghi cassette từ API thật ở round 2 (sau khi owner có app),
  thay response tổng hợp bằng response thật đã lọc.
- **Test hợp đồng** mỗi connector: luồng tool qua MCP trên simulator + cassette cho từng endpoint dùng tới.
- **Smoke sống** (D5): mỗi connector khai `SmokePlan` (một bước đọc + một bước ghi an toàn trên tài sản test, idempotency
  key riêng mỗi lần); `npm run connectors:smoke -- --connector <id>` chạy khi có `CAI_SMOKE_URL_<ID>`,
  `CAI_SMOKE_TOKEN_<ID>`, `CAI_SMOKE_ORG`, nếu thiếu thì `skipped` (exit 0). Test đơn vị chạy cùng kế hoạch trên fake.

### §11 Biến môi trường

| Biến | Ý nghĩa |
| --- | --- |
| `CAI_ENV` | `production` bật kiểm `check_runtime` |
| `CAI_CONNECTOR_VAULT`, `CAI_CONNECTOR_VAULT_PREFIX`, `CAI_CONNECTOR_VAULT_KMS_KEY_ID`, `AWS_REGION` | kho token (§3) |
| `CAI_CONNECTOR_STATE_KEY` | khóa Fernet ký state OAuth, chung mọi replica |
| `CAI_CONNECTOR_LEDGER_DSN` | PostgreSQL cho sổ chống trùng dùng chung (tùy chọn) |
| `CAI_MCP_ALLOWED_HOSTS` | danh sách Host hợp lệ; đặt thì server được nghe ngoài loopback và bật chống DNS rebinding với đúng các host đó |

## Dependency và contract

- MCP Python SDK `mcp==2.2.0` (đã có); `boto3==1.43.116` (mới, cho kho `aws`); dev: `moto[secretsmanager]==5.2.4`.
- Contract với cAI giữ nguyên cho server cũ: `/admin/oauth/status|start|disconnect|subjects` như Spec 018; trường mới là
  trường thêm. Tool có thêm đối số tùy chọn `account` (§9.5 cho drift).
- Kết quả tool thành công luôn có `account: {account_id, label}` để agent biết đã dùng tài khoản nào.

## Acceptance criteria

1. Hai tài khoản cùng connector trong một org: cả hai liệt kê được, tài khoản đầu là mặc định, tool chọn được theo id,
   nhãn (không phân biệt hoa thường) hoặc mặc định; đổi mặc định có hiệu lực ngay; nhãn sai → `account_not_found` kèm
   danh sách.
2. Org khác không thấy tài khoản của org này; người dùng từ chối đồng ý → `oauth=denied`, không lưu gì; state giả hoặc
   dùng lại → 400.
3. Quá `max_accounts` → `too_many_accounts`, credential mới bị thu hồi.
4. Người dùng thu hồi quyền phía nhà cung cấp → lời gọi sau trả `account_reauth_required`, tài khoản `reauth_required` +
   `reconnect`; kết nối lại bằng danh tính khác bị từ chối, đúng danh tính thì `ok`.
5. Cấp quyền chỉ đọc: tool đọc chạy, tool ghi `insufficient_scope`, sức khỏe gợi ý `grant_write`.
6. Cùng `effect_key` + cùng đối số gửi hai lần → nhà cung cấp nhận một lần, lần hai `replayed: true`; khác đối số →
   `idempotency_conflict`.
7. Timeout sau khi gửi lệnh ghi → `outcome_unknown`, không gửi lại kể cả khi cAI gọi lại cùng key; tài khoản `degraded`.
8. Lệnh ghi bị 429 được retry và thành công; lệnh đọc retry qua 5xx; giới hạn tốc độ dài → `rate_limited` kèm
   `retry_after`, tài khoản `rate_limited`.
9. Quản trị không có bearer → 401; header sai định dạng → 400; connector không xác định → `unknown_connector`.
10. Ngắt một tài khoản giữ tài khoản kia (thành mặc định); `forget-org` xóa và thu hồi mọi tài khoản org và cá nhân.
11. Kho `aws` lưu mỗi tài khoản một secret có tag, liệt kê theo tiền tố không lẫn org có tên là tiền tố của org khác,
    xóa hai lần không lỗi; kho `file` không chứa token dạng rõ, sai khóa thì báo lỗi.
12. Sổ PostgreSQL: hai lời gọi đồng thời cùng key → nhà cung cấp nhận một lần, lời gọi kia `write_in_progress`; dòng
    `running` cũ → `outcome_unknown`.
13. `CAI_ENV=production` với fake/kho file/thiếu khóa state → server không khởi động; nghe ngoài loopback chỉ khi đặt
    `CAI_MCP_ALLOWED_HOSTS`, và khi đó Host lạ bị từ chối.
14. Smoke plan trên fake: `green`; org chưa kết nối: `red` với mã `account_not_connected`.
15. §9: các route mới có dòng phân quyền, audit, test API và DB; màn Kết nối qua browser pass có ảnh chụp.

## Verification

Đã chạy (cloud container, PostgreSQL 16 cục bộ cổng 5433):

- `uv run --directory backend pytest tests/unit/test_connector_kit.py` — 25 passed (tiêu chí 1–11, 13, 14).
- `CAI_TEST_DATABASE_URL=postgresql://cai:…@127.0.0.1:5433/cai_test uv run --directory backend pytest
  tests/integration/test_connector_write_ledger.py` — 2 passed (tiêu chí 12).
- Bộ đầy đủ trước khi merge: `npm run build`, `npm test`, `npm run test:api`, `npm run test:db` (kết quả ghi trong PR).

§9 (tiêu chí 15), PR nền tảng:

- `uv run --directory backend pytest tests/unit/test_connector_accounts_platform.py` — client v2 trên server kit đồ chơi
  (nhiều tài khoản, mặc định, kết nối lại đúng tài khoản, ngắt một, tài sản, sức khỏe `reauth_required`, tài khoản cá
  nhân, `forget_org` v2 và qua giao thức cũ trên server Google, cờ `internal`, độ chịu drift).
- `tests/unit/test_mcp_write_tools.py -k outcome_unknown` — `outcome_unknown` / `write_in_progress` → `unconfirmed`.
- `tests/integration/test_connector_accounts_api.py` (PostgreSQL) — route org và `/my`, phân quyền, audit
  `connector.account_default` / `connector.account_unlinked` (không có nhãn hay token), 404/422; cùng
  `test_connectors.py` (production cho xem và quản lý tài khoản, chặn bật/tắt).
- `apps/web` `ConnectionsView.test.tsx` — trạng thái, kết nối lại đúng tài khoản, thêm tài khoản, mặc định, ngắt một,
  ngắt mọi tài khoản, thông báo sai danh tính, thẻ cá nhân.
- Browser pass (Chromium, API + worker + web cục bộ, server kit đồ chơi chế độ fake): kết nối, thêm tài khoản thứ hai,
  đổi mặc định, kết nối lại bằng danh tính khác, ngắt một tài khoản, tài khoản cá nhân, khổ điện thoại 390 px, giao
  diện tối; ảnh chụp trong PR.

## Kết quả review

Kit: PR #243 (merged). Phía nền tảng: PR nền tảng. Giới hạn còn lại: chưa chạy với nhà cung cấp thật (cần app và tài khoản test của owner); cassette hiện là response
tổng hợp theo tài liệu, thay bằng bản ghi thật ở round 2.
