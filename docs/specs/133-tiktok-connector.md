# SPEC 133 — Connector TikTok: đăng video/ảnh, bản nháp, số liệu và quảng cáo TikTok

- Trạng thái: **Approved** — quyết định theo ủy quyền thường trực của owner ngày 21/10/2026 ("Approve everything for me
  while executing the plan"; decided under the owner's standing approval of 21/10). Không có Q&A riêng: owner yêu cầu
  các thread tự quyết và ghi lại quyết định.
- Issue/PR: PR "Connector TikTok" (bước 6)
- Owner và nhóm phối hợp: BE (MCP server TikTok, connector kit, danh mục), FE (trang Kết nối, thẻ duyệt), bước 8 (giao
  diện Kết nối), Spec 135 (trần chi tiêu đọc khối `spend`), Spec 136 (bộ hồ sơ audit của TikTok)
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, ủy quyền 21/10/2026
- Quyết định nền: [Spec 130](130-connector-standard.md) và [ADR 024](../decisions/024-connector-standard.md) (chuẩn
  connector); [Spec 132](132-meta-connector.md) (`tool_prefixes`, `human_approval`, `visibility`, `spend`);
  [Spec 032](032-per-user-google-oauth.md) §3 (bản xem trước); [Spec 091](091-derived-effect-approval.md) và
  [ADR 017](../decisions/017-derived-effect-approval.md) (đường duyệt từ annotation).
- Kế hoạch: `/mnt/project-files/plans/cai-production-plan.md` bước 6; luật B3 (không đăng bài, chi tiền hay nhắn khách
  hàng nào chạy khi chưa có người duyệt); north star AP-2, AP-3, AP-11 (J2).

## Bối cảnh

Kênh thứ hai của đội agent marketing số (owner, 21/10) là TikTok: đăng video và bài ảnh lên tài khoản TikTok của doanh
nghiệp, đọc số liệu video, và chạy quảng cáo TikTok. TikTok tách hai nền tảng developer với hai app, hai luồng đăng nhập
và hai bộ duyệt khác nhau (tài liệu chính thức):

- **TikTok for Developers** (tài khoản người tạo): Login Kit for Web gửi người dùng tới
  `https://www.tiktok.com/v2/auth/authorize/` với `client_key` (không phải `client_id`), scope cách nhau dấu phẩy,
  `state`; web app không dùng PKCE ([Login Kit for Web](https://developers.tiktok.com/doc/login-kit-web)). Access token
  sống 24 giờ, refresh token 365 ngày; refresh có thể trả refresh token mới, phải lưu lại; thu hồi bằng
  `/v2/oauth/revoke/` nhận access token
  ([quản lý token](https://developers.tiktok.com/doc/oauth-user-access-token-management)).
- Display API: hồ sơ (`/v2/user/info/`, field theo scope `user.info.basic`/`profile`/`stats`), video (`/v2/video/list/`
  tối đa 20, phân trang bằng `cursor`; `/v2/video/query/`)
  ([user info](https://developers.tiktok.com/doc/tiktok-api-v2-get-user-info),
  [video list](https://developers.tiktok.com/doc/tiktok-api-v2-video-list)). Giới hạn theo phút mỗi endpoint, vượt thì
  HTTP 429 `rate_limit_exceeded` ([rate limit](https://developers.tiktok.com/doc/tiktok-api-v2-rate-limit)).
- **Content Posting API**: gọi `creator_info/query` trước mỗi lần đăng (tên tài khoản, `privacy_level_options`, bình
  luận/duet/stitch có bị tắt, thời lượng tối đa); đăng video bằng `FILE_UPLOAD` (tải lên theo đoạn 5–64 MB, đoạn cuối
  tới 128 MB) hoặc `PULL_FROM_URL` (chỉ URL thuộc domain/tiền tố đã xác minh); bài ảnh chỉ `PULL_FROM_URL`; gửi bản nháp
  vào hộp thư người tạo (`inbox/video/init`, `MEDIA_UPLOAD`; tối đa 5 bản nháp chờ trong 24 giờ); theo dõi bằng
  `status/fetch` ([creator info](https://developers.tiktok.com/doc/content-posting-api-reference-query-creator-info),
  [direct post](https://developers.tiktok.com/doc/content-posting-api-reference-direct-post),
  [photo post](https://developers.tiktok.com/doc/content-posting-api-reference-photo-post),
  [upload](https://developers.tiktok.com/doc/content-posting-api-reference-upload-video),
  [media transfer](https://developers.tiktok.com/doc/content-posting-api-media-transfer-guide),
  [status](https://developers.tiktok.com/doc/content-posting-api-reference-get-video-status)).
- **Content Sharing Guidelines** là điều kiện audit: hiện tên tài khoản sẽ đăng; người dùng tự chọn quyền riêng tư (không
  có giá trị mặc định); bình luận/duet/stitch tắt sẵn; khai nội dung thương mại ("Your brand" → nhãn *Promotional
  content*, "Branded content" → *Paid partnership*, branded content không để riêng tư được); câu đồng ý Music Usage
  Confirmation (và Branded Content Policy); báo người dùng rằng video cần vài phút xử lý
  ([guidelines](https://developers.tiktok.com/doc/content-sharing-guidelines)). App chưa qua audit chỉ đăng được bài
  riêng tư (`SELF_ONLY`) lên tài khoản riêng tư; vượt là `unaudited_client_can_only_post_to_private_accounts`
  ([get started](https://developers.tiktok.com/doc/content-posting-api-get-started)).
- **TikTok API for Business** (quảng cáo): app riêng (`app_id`, `secret`), người quản lý nhà quảng cáo cấp quyền ở
  `https://business-api.tiktok.com/portal/auth`, callback mang `auth_code`; `oauth2/access_token/` đổi lấy token dài hạn
  không hết hạn kèm `advertiser_ids` (app mới hơn có thể nhận dạng access 24 giờ + refresh 1 năm); gọi API bằng header
  `Access-Token`, phản hồi luôn là `{code, message, request_id, data}` (`code` 0 là thành công, lỗi nằm trong body HTTP
  200); thu hồi ở `oauth2/revoke_token/`
  ([long-term token](https://business-api.tiktok.com/portal/docs/obtain-a-long-term-access-token/v1.3),
  [revoke](https://business-api.tiktok.com/portal/docs/revoke-a-long-term-access-token/v1.3),
  [SDK chính thức](https://github.com/tiktok/tiktok-business-api-sdk)). Ngân sách và `spend` theo đơn vị chính của tiền tệ
  nhà quảng cáo; chiến dịch nhận `operation_status` và `request_id` chống tạo trùng
  ([campaign create](https://github.com/tiktok/tiktok-business-api-sdk/blob/main/js_sdk/docs/CampaignCreateBody.md),
  [metrics](https://business-api.tiktok.com/portal/docs/basic-reports-supported-metrics/v1.3)).

Công cụ cùng loại (Buffer, Hootsuite, Later, TikTok Ads Manager) cũng tách "đăng bài TikTok" khỏi "quảng cáo TikTok",
và hiện đúng các ô của Content Sharing Guidelines trước khi đăng.

## Mục tiêu

1. Một MCP server TikTok trên `tools/connector_kit` (cổng 8771), hai product và hai mục danh mục: `tiktok-content` (đăng
   bài, bản nháp, số liệu) và `tiktok-ads` (quảng cáo); mỗi mục có tài khoản, sức khỏe, tài sản, bản xem trước và danh
   sách tool riêng.
2. Đăng nhập Login Kit (refresh token xoay vòng) và TikTok for Business (token dài hạn hoặc dạng refresh), nhiều tài
   khoản có nhãn mỗi org, phát hiện token bị thu hồi.
3. Đăng video từ URL bất kỳ an toàn (connector tải về với kiểm SSRF rồi tải lên theo đoạn) hoặc để TikTok tự kéo từ URL đã
   xác minh; bài ảnh; bản nháp; số liệu video; nhà quảng cáo, chiến dịch, nhóm quảng cáo, báo cáo; tạo chiến dịch (tắt),
   bật/tắt, đổi ngân sách.
4. Bản xem trước đúng Content Sharing Guidelines, chặn sớm lệnh TikTok sẽ từ chối; mọi tool ghi qua người duyệt (B3).
5. Fake mode, test hợp đồng trên cassette theo tài liệu TikTok, smoke sống (D5) chạy được ngay khi owner có app.

## Ngoài phạm vi

- Tin nhắn TikTok (Business Messaging), bình luận (API chưa mở cho app bên thứ ba), TikTok Shop: spec sau.
- Tạo nhóm quảng cáo, quảng cáo, creative, Spark Ads, đối tượng: spec sau; agent tạo chiến dịch tắt, người làm tiếp trong
  TikTok Ads Manager.
- Trần chi tiêu theo tháng: Spec 135 (đọc khối `spend`).
- Đăng ký app, audit nội dung, xác minh domain, quyền Marketing API trên app thật: owner action (T1–T5), bộ hồ sơ ở Spec
  136.

## Phạm vi file/module

- `tools/connector_kit/fetch.py` (mới): `SafeFetcher` tải media an toàn SSRF. `tools/connector_kit/accounts.py`:
  `AccountManager.renew` (làm mới ngay khi API báo token hỏng), nhãn `@username` không bị coi là email.
- `tools/mcp_tiktok/tiktok_api.py`: product, `TikTokLoginProvider`, `TikTokBusinessProvider`, `ContentApi`,
  `BusinessApi`, đổi lỗi, tín hiệu giới hạn tốc độ, tài sản.
- `tools/mcp_tiktok/server.py`: 19 tool, bản xem trước, `TikTokRuntime`, chia đoạn tải lên, chế độ fake, `main`.
- `tools/mcp_tiktok/tiktok_sim.py`: TikTok giả (Content, Display, Business API) và `FakeMediaFetcher`;
  `tools/mcp_tiktok/cassettes/tiktok.json`; `tools/mcp_tiktok/smoke.py`.
- `backend/task_services/connectors.py`: email của tài khoản chỉ khi nhãn đúng dạng email.
- `apps/web`: logo TikTok, nhãn tài sản `tiktok_account`/`tiktok_advertiser` và trạng thái nhà quảng cáo, thẻ duyệt
  hiện link mở nội dung (`link`, chỉ https); trang chọn file (Spec 131) không lỡ kết quả về sớm.
- Danh mục `configs/environments/{local,aws}/mcp-directory.yaml`, `tools/e2e/start-backend.mjs`,
  `tools/dev/start-all.mjs`, `npm run mcp:tiktok`, `tools/connectors_smoke.py`, `.env.example`,
  `docs/deployment/aws/bootstrap.md` §7, `docs/guides/tiktok-connector-setup.md`.

## Thiết kế

```mermaid
flowchart LR
  subgraph cai["cAI (API + worker)"]
    dir["Danh mục<br/>tiktok-content, tiktok-ads"]
    gate["Cổng effect<br/>người duyệt"]
    gw["Gateway MCP<br/>kiểm họ tool"]
    adm["Client quản trị v2"]
  end
  subgraph srv["MCP server TikTok"]
    tools["19 tool"]
    prev["Xem trước<br/>guidelines, spend"]
    mgr["AccountManager<br/>2 product"]
    vault[("Vault<br/>token tài khoản")]
    fetch["SafeFetcher<br/>chỉ https công khai"]
  end
  media["Host media<br/>của doanh nghiệp"]
  open["TikTok Open API<br/>Content, Display"]
  biz["TikTok API<br/>for Business"]
  browser["Trình duyệt admin"]
  dir --> gw
  gate -->|đã duyệt| gw -->|tool call| tools
  gate -->|lúc đề xuất| prev
  adm -->|/admin/*| mgr
  tools --> mgr --> vault
  tools -->|tải file| fetch --> media
  tools -->|tải lên theo đoạn| open
  tools --> biz
  prev --> open
  open -.->|PULL_FROM_URL| media
  browser -->|callback code / auth_code| mgr
```

### §1 Product và mục danh mục

- Hai product của kit: `tiktok-content` ("TikTok") và `tiktok-ads` ("Quảng cáo TikTok"), mỗi product một app TikTok
  (Login Kit `client_key` và Business `app_id`). Thiếu cặp secret của một product thì product đó báo `unsupported` khi
  kết nối, product kia vẫn chạy.
- `tool_prefixes` (Spec 132 §1): `tiktok-content` = `tiktok_content_`, `tiktok_profile`, `tiktok_videos_`,
  `tiktok_creator_`, `tiktok_publish_`, `tiktok_upload_`, `tiktok_post_`; `tiktok-ads` = `tiktok_ads_`. Bật tool khác họ
  → 422 `connector_family_mismatch`; lời gọi khác họ → `not_allowed`.
- Cùng callback `/oauth/tiktok/callback` cho hai product (state niêm phong của kit mang product); callback nhận `code`
  (Login Kit) hoặc `auth_code` (Business).
- `timeout_seconds`: 120 (`tiktok-content`, trần của nền tảng, đủ tải file 250 MB rồi chờ trạng thái), 60
  (`tiktok-ads`).

### §2 Đăng nhập và token

- Login Kit: scope bắt buộc `user.info.basic`, `user.info.profile`, `user.info.stats`, `video.list`; scope ghi
  `video.publish` (đăng thẳng) và `video.upload` (bản nháp), thiếu thì `write_access: false`. Nhãn là `@username`
  (thiếu thì tên hiển thị). Refresh token mới (nếu TikTok trả) ghi đè cái cũ trong vault; kit báo `expiring` trước 14
  ngày khi refresh token sắp hết 365 ngày.
- Lỗi token (`access_token_invalid`, HTTP 401) giữa chừng → `AccountManager.renew`: bỏ cache, đọc lại vault, làm mới bằng
  refresh token đã lưu và thử lại một lần; refresh thất bại → `reauth_required`.
- Business: token dài hạn không hết hạn (`expires_at` rỗng); dạng refresh thì làm mới khi còn dưới 10 phút. Mỗi giờ kiểm
  lại bằng `oauth2/advertiser/get/`: bị thu hồi → `reauth_required`. Nhãn là tên người trong `/user/info/`.
- Ngắt tài khoản thu hồi phía TikTok (Login Kit `/v2/oauth/revoke/` sau khi làm mới lấy access token; Business
  `oauth2/revoke_token/`). Kết nối lại cùng tài khoản không thu hồi token cũ (`revoke_on_replace` tắt: thu hồi có thể cắt
  token mới của cùng người dùng).
- Secret và token bị lọc khỏi log và cassette (`client_secret`, `secret`, `code`, `auth_code`, token).

### §3 Tool và bản xem trước

| Tool | Loại (annotation) | Việc |
| --- | --- | --- |
| `tiktok_profile`, `tiktok_videos_list`, `tiktok_videos_query`, `tiktok_creator_info`, `tiktok_post_status` | đọc | hồ sơ, video và số liệu, thông tin trước khi đăng, trạng thái lượt đăng |
| `tiktok_publish_video` | PUBLISH | đăng video; bắt buộc `privacy_level` và `ai_generated` (không có mặc định), tương tác tắt sẵn, khai nội dung quảng bá |
| `tiktok_publish_photos` | PUBLISH | bài 1–35 ảnh từ URL đã xác minh |
| `tiktok_upload_draft` | PRIVATE_WRITE | gửi video/ảnh vào hộp thư người tạo (không công khai) |
| `tiktok_ads_list_advertisers`, `tiktok_ads_list_campaigns`, `tiktok_ads_list_ad_groups`, `tiktok_ads_report` | đọc | nhà quảng cáo (tiền tệ, múi giờ, trạng thái, số dư), chiến dịch, nhóm, báo cáo BASIC |
| `tiktok_ads_create_campaign` | PUBLISH | tạo chiến dịch **luôn `DISABLE`**, `request_id` từ idempotency key |
| `tiktok_ads_set_status` | UPDATE_LIVE | bật (bắt đầu chi tiền) / tắt chiến dịch hoặc nhóm |
| `tiktok_ads_update_budget` | UPDATE_LIVE | đổi mức ngân sách ngày hoặc trọn đời |
| `tiktok_content_list_accounts`, `tiktok_ads_list_accounts` | đọc | tài khoản đã kết nối |
| `tiktok_content_preview_write`, `tiktok_ads_preview_write` | đọc | bản xem trước cho thẻ duyệt |

- Nguồn video: URL thuộc `CAI_TIKTOK_VERIFIED_URL_PREFIXES` → `PULL_FROM_URL` (TikTok tự kéo, không giới hạn kích
  thước phía cAI). URL khác → `SafeFetcher` tải về file tạm rồi `FILE_UPLOAD` theo đoạn 10 MB (file dưới 10 MB một đoạn;
  đoạn cuối gộp phần dư), `PUT` kèm `Content-Range` tới đúng host `*.tiktokapis.com` TikTok trả; trần
  `CAI_TIKTOK_MAX_VIDEO_MB` (250) và 45 giây tải để cả lời gọi nằm trong 120 giây.
- `SafeFetcher` (kit, dùng lại cho connector khác): chỉ `https`, cổng 443, không userinfo; mọi địa chỉ DNS trả về phải
  công cộng (chặn loopback, mạng riêng, link-local gồm metadata `169.254.169.254`, CGNAT, IPv6 ULA, IPv4-mapped); kết nối
  thẳng địa chỉ đã kiểm với SNI/Host là tên miền gốc (chống DNS rebinding); không theo redirect; trần byte; loại file nhận
  theo byte đầu (MP4/MOV/WebM, JPEG/WebP/PNG), không tin `Content-Type`.
- Sau khi gửi, tool chờ trạng thái tối đa `CAI_TIKTOK_PUBLISH_WAIT_SECONDS` (20) rồi trả `publish_id` và trạng thái hiện
  tại; `FAILED` → `provider_error` kèm `publish_id` và `fail_reason`.
- Bản xem trước bài đăng (Content Sharing Guidelines): `name` = `@username (tên hiển thị)` lấy từ `creator_info`,
  `visibility` = quyền riêng tư đã chọn bằng chữ, `link` = video/ảnh đầu, bảng thay đổi (tài khoản, chú thích, video/ảnh,
  quyền riêng tư, bình luận/duet/stitch, nội dung quảng bá, nhãn AI hoặc nhạc nền), `warnings` = nhãn TikTok sẽ gắn, câu
  đồng ý Music Usage Confirmation (+ Branded Content Policy), thời lượng tối đa, "TikTok cần vài phút xử lý". `blocked`
  khi TikTok chắc chắn từ chối: quyền riêng tư không có trong lựa chọn, branded content để riêng tư, bật tương tác mà tài
  khoản đã tắt, app chưa audit mà không `SELF_ONLY`, ảnh ngoài URL đã xác minh, tài khoản đang bị chặn đăng/chạm trần.
- Bản xem trước quảng cáo: `spend` theo hợp đồng Spec 132 §4 (`ad_account_id` = advertiser id, đơn vị chính của tiền tệ
  nhà quảng cáo); tạo chiến dịch ghi rõ "không chi cho tới khi bật"; bật ghi khoản chi theo ngân sách hiện tại.
- Thẻ duyệt hiện `link` của bản xem trước thành link "Mở nội dung (tab mới)" (chỉ https; dùng chung cho mọi connector).

### §4 Duyệt (luật B3)

- Hai mục TikTok khai `human_approval: true` ở mọi môi trường: mọi tool ghi (đăng, gửi bản nháp, tạo/bật chiến dịch, đổi
  ngân sách) đi đường người duyệt, Template không hạ xuống bộ duyệt tự động được.
- Bản nháp là `PRIVATE_WRITE` nhưng vẫn qua người duyệt (cờ của mục): bản nháp nằm trong hộp thư người tạo và tính vào trần
  5 bản nháp mỗi 24 giờ.

### §5 Lỗi và giới hạn tốc độ

| TikTok | Mã kit |
| --- | --- |
| Content: `access_token_invalid`, HTTP 401 | `reauth_required` (sau một lần `renew`) |
| Content: `scope_not_authorized`, `scope_permission_missed` (kể cả kèm HTTP 401) | `insufficient_scope` |
| Content: `rate_limit_exceeded`, HTTP 429 | `rate_limited`, `retry_after` từ header |
| Content: `spam_risk_too_many_posts`, `spam_risk_too_many_pending_share` | `rate_limited`, `retry_after` 3600 |
| Content: `spam_risk*`, `reached_active_user_cap` | `permission_denied` |
| Content: `unaudited_client_*`, `url_ownership_unverified`, `privacy_level_option_mismatch`, `invalid_*`, `*_pull_failed` | `invalid_argument` |
| Business: 40102, 40104, 40105, HTTP 401 | `reauth_required` |
| Business: 40100, 40133 | `rate_limited` (thử lại trong `max_wait`, rồi `retry_after` 60) |
| Business: 40001, HTTP 403 | `permission_denied` |
| Business: 40002 | `invalid_argument` |
| Business: ≥ 50000 | đọc: `provider_unavailable`; ghi: `outcome_unknown` |

Lệnh đọc thử lại qua 5xx/timeout; lệnh ghi không gửi lại trừ đoạn tải lên (cùng byte, cùng `Content-Range`) và
bật/tắt/đổi ngân sách (giá trị tuyệt đối). Tạo chiến dịch gửi `request_id` nên TikTok bỏ bản trùng.

### §6 Test

- `backend/tests/unit/test_mcp_tiktok.py` (server thật trên TikTok giả): tool và annotation, tham số Login Kit, refresh
  xoay vòng, `renew`, bị thu hồi, quyền đọc, ngắt thu hồi, tải lên theo đoạn + replay + xung đột, kéo từ URL, bản xem trước
  theo guidelines, tài khoản riêng tư, app chưa audit, bị chặn/chạm trần, xử lý chậm/thất bại, kiểm URL, ảnh, bản nháp,
  giới hạn tốc độ, đăng nhập Business và tài sản, đọc/báo cáo, quyền + 40100, chiến dịch có `spend`, bật/đổi ngân sách,
  token Business bị thu hồi, dạng refresh, product chưa cấu hình, đổi lỗi, chia đoạn, host tải lên.
- `backend/tests/unit/test_connector_fetch.py`: `SafeFetcher` (địa chỉ nội bộ, metadata, DNS trộn, redirect, trần,
  nhận diện loại file, không để file tạm).
- `backend/tests/unit/test_mcp_tiktok_contract.py`: cassette `tools/mcp_tiktok/cassettes/tiktok.json` (hình dạng theo
  tài liệu TikTok, giá trị tổng hợp) qua server, adapter và `ProviderClient` thật; smoke plan xanh trên fake (dùng lại
  chiến dịch tắt hoặc tạo một chiến dịch smoke tắt), đỏ khi org chưa kết nối.
- `backend/tests/integration/test_connectors_tiktok.py` (PostgreSQL + HTTP): tài khoản và tài sản theo product, nhãn
  `@username` không thành email, xem trước theo họ, bật khác họ → 422, mọi tool ghi có đường người duyệt.
- Web: `ApprovalPanel.test.tsx` (link chỉ https, cảnh báo, lý do chặn), `connectorLogo.test.tsx`,
  `ConnectionsView.test.tsx` (trang chọn file không lỡ kết quả).
- E2E: `tests/e2e/connections-tiktok.spec.ts` (model scripted `connector-tiktok.json`: tên xếp trước `sample-b.json` vì luật khớp đầu tiên theo thứ tự tên file thắng, `@goal:J2 @ns:AP-2 @ns:AP-3 @ns:AP-11`).
- Smoke sống (D5): `npm run connectors:smoke -- --connector tiktok-content` (bản nháp vào hộp thư tài khoản canary) và
  `tiktok-ads` (đặt TẮT một chiến dịch đang tắt, hoặc tạo một chiến dịch smoke tắt).

### §7 Biến môi trường

| Biến | Ý nghĩa |
| --- | --- |
| `CAI_TIKTOK_MCP_SHARED_TOKEN` | bearer chia sẻ giữa cAI và server (`auth_ref` của hai mục) |
| `CAI_TIKTOK_CLIENT_KEY`, `CAI_TIKTOK_CLIENT_SECRET` | app TikTok for Developers (Secrets Manager `cai-<env>/mcp/mcp-tiktok`) |
| `CAI_TIKTOK_ADS_APP_ID`, `CAI_TIKTOK_ADS_SECRET` | app TikTok API for Business (cùng bundle) |
| `CAI_TIKTOK_VERIFIED_URL_PREFIXES` | tiền tố URL đã xác minh trong app (TikTok tự kéo file; bắt buộc cho bài ảnh) |
| `CAI_TIKTOK_APP_AUDITED` | `1` khi app đã qua audit (chưa thì chỉ cho `SELF_ONLY`) |
| `CAI_TIKTOK_MCP_REDIRECT_URI`, `CAI_TIKTOK_MCP_RETURN_URL` | callback và trang Kết nối (Terraform đặt trên AWS) |
| `CAI_TIKTOK_MCP_ACCOUNTS_FILE`, `CAI_TIKTOK_MCP_STORE_KEY` | kho file trên máy dev (AWS dùng `CAI_CONNECTOR_VAULT=aws`) |
| `CAI_TIKTOK_PUBLISH_WAIT_SECONDS`, `CAI_TIKTOK_MAX_VIDEO_MB` | chờ trạng thái (20), trần video tải qua connector (250) |
| `CAI_TIKTOK_MCP_FAKE` | `1` = TikTok giả, OAuth giả (bị chặn ở production) |
| `CAI_SMOKE_TIKTOK_VIDEO_URL` | MP4 nhỏ, https công khai, cho smoke sống bản nháp |

## Dependency và contract

- Kit (Spec 130): thêm `SafeFetcher` (`connector_kit.fetch`) và `AccountManager.renew`; không đổi giao thức quản trị.
- Danh mục: hai mục mới, dùng `tool_prefixes` và `human_approval` của Spec 132.
- API: không đổi schema (`link` của bản xem trước đã có); `connections.accounts.email` chỉ khi nhãn là email.
- Tài sản: `kind` = `tiktok_account` (`{id: open_id, name: @username}`) và `tiktok_advertiser` (`currency`, `timezone`,
  `status` = `active`, `disabled`, `limited`, `pending_review`, `pending_verification`, `rejected`).
- Terraform (bước 2): `mcp-tiktok` cổng 8771 trong `var.connectors`, bundle secret `cai-<env>/mcp/mcp-tiktok`.

## Acceptance criteria

1. Kết nối TikTok bằng Login Kit và quảng cáo bằng TikTok for Business là hai tài khoản riêng, có nhãn, sức khỏe, tài sản.
2. Mỗi mục chỉ liệt kê và bật được tool của họ mình; lời gọi khác họ bị từ chối.
3. Mọi tool ghi của TikTok đi đường người duyệt kể cả khi Template khai `approval: auto`.
4. Thẻ duyệt bài đăng có tên tài khoản, quyền riêng tư, link nội dung, nhãn quảng bá, câu đồng ý nhạc; lệnh TikTok sẽ từ
   chối bị chặn ngay ở thẻ.
5. Thẻ duyệt quảng cáo nêu khoản chi theo tiền tệ nhà quảng cáo; chiến dịch mới luôn tắt.
6. URL media nội bộ (loopback, mạng riêng, metadata) không bao giờ được tải.
7. Token bị thu hồi → `reauth_required`; giới hạn tốc độ → `rate_limited` có `retry_after`.
8. Fake mode, cassette và smoke plan xanh; smoke sống bỏ qua (exit 0) khi chưa có biến `CAI_SMOKE_*`.

## Verification

- `npm run build`, `npm test`, `npm run test:api`, `npm run test:db`.
- Browser pass (Playwright, stack E2E có server TikTok fake): kết nối hai mục, tài sản, chọn tool, thẻ duyệt đăng video và
  tạo chiến dịch, duyệt rồi chạy đúng một lần. Ảnh ở `/mnt/project-files/reviews/spec-133-tiktok-connector/`.
- Round 2 (sau owner action T1–T5): smoke sống trên tài khoản và nhà quảng cáo canary, ghi lại cassette bằng
  `RecordingTransport`.

## Kết quả review

Chạy trong container cloud (Node 22, PostgreSQL 16 local); suite đầy đủ trên laptop của owner chạy khi mở PR.

- `test_mcp_tiktok.py`, `test_mcp_tiktok_contract.py`, `test_connector_fetch.py`, `test_connectors_tiktok.py` (Postgres):
  58 pass. Suite unit, DB và web trong container xanh.
- E2E `connections-tiktok.spec.ts` 3/3 pass. Browser pass và ảnh:
  `/mnt/project-files/reviews/spec-133-tiktok-connector/README.md`.
- Sửa sau browser pass: "Đích" của thẻ đăng bài lặp username → id ổn định + tên như Meta; chip "Chờ duyệt" ở đầu thẻ
  duyệt không đổi sau quyết định → thẻ đọc lại yêu cầu duyệt (mọi connector, có unit test); `tiktok_ads_update_budget`
  không bật được (đối số `budget` sinh `exclusiveMinimum`, ngoài tập con schema của cAI) → kiểm "> 0" trong server, unit
  test kiểm mọi schema tool bằng `schema_issues`. `FakeMediaFetcher` chuyển vào `connector_kit/fetch.py` để connector
  khác (Google marketing) dùng chung.
- Còn lại cho round 2: smoke sống với app và tài khoản thật (owner action T1–T5), ghi lại cassette từ API thật, audit
  Content Posting (T2) rồi bật `CAI_TIKTOK_APP_AUDITED`.
