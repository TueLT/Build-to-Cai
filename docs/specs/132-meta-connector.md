# SPEC 132 — Connector Meta: Facebook Page, Instagram và quảng cáo Meta

- Trạng thái: **Approved** — quyết định theo ủy quyền thường trực của owner ngày 21/10/2026 ("Approve everything for me
  while executing the plan"; decided under the owner's standing approval of 21/10). Không có Q&A riêng: owner yêu cầu
  các thread tự quyết và ghi lại quyết định.
- Issue/PR: PR "Connector Meta" (bước 6)
- Owner và nhóm phối hợp: BE (MCP server Meta, connector kit, danh mục, cổng duyệt), FE (trang Kết nối, thẻ duyệt),
  bước 8 (giao diện Kết nối), Spec 135 (trần chi tiêu đọc khối `spend`), Spec 136 (bộ hồ sơ review của Meta)
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, ủy quyền 21/10/2026
- Quyết định nền: [Spec 130](130-connector-standard.md) và [ADR 024](../decisions/024-connector-standard.md) (chuẩn
  connector); [Spec 022](022-mcp-write-tools-and-connector-limits.md) (tool ghi qua effect); [Spec 032](032-per-user-google-oauth.md) §3 (bản
  xem trước); [Spec 091](091-derived-effect-approval.md) và [ADR 017](../decisions/017-derived-effect-approval.md)
  (đường duyệt từ annotation); [Spec 137](137-connect-card-in-conversation.md) (thẻ Kết nối).
- Kế hoạch: `/mnt/project-files/plans/cai-production-plan.md` bước 6; luật B3 (không đăng bài, chi tiền hay nhắn khách
  hàng nào chạy khi chưa có người duyệt); north star AP-2, AP-3, AP-10, AP-11 (J2).

## Bối cảnh

Use case chính của cAI là đội agent marketing số cho doanh nghiệp nhỏ (owner, 21/10). Kênh đầu tiên là Meta: Page
Facebook, tài khoản Instagram chuyên nghiệp liên kết Page, và quảng cáo trên Facebook/Instagram. Agent cần đọc bài,
bình luận và số liệu, soạn và đăng bài, trả lời bình luận, tạo và điều chỉnh chiến dịch; mọi việc có tác động ra ngoài
(công khai, tốn tiền, nói với khách) phải có người duyệt.

Cách Meta cho app bên thứ ba truy cập (tài liệu chính thức):

- **Facebook Login for Business** là luồng đăng nhập khuyến nghị cho app doanh nghiệp: app khai *cấu hình đăng nhập*
  (`config_id`) gồm loại token và quyền, hộp thoại dùng `config_id` thay cho `scope`
  ([Login for Business](https://developers.facebook.com/docs/facebook-login/facebook-login-for-business)). Token hệ
  thống của doanh nghiệp (*business integration system user*, BISU) không hết hạn và chỉ thấy tài sản doanh nghiệp đã
  chọn; token người dùng ngắn hạn đổi được sang token dài hạn khoảng 60 ngày và không có refresh token
  ([token dài hạn](https://developers.facebook.com/docs/facebook-login/guides/access-tokens/get-long-lived)).
- `appsecret_proof` (HMAC-SHA256 của token bằng app secret) bắt buộc khi bật "Require App Secret"
  ([bảo mật Graph](https://developers.facebook.com/docs/graph-api/securing-requests)).
- Đăng bài Page cần Page token lấy từ token tài khoản (`/{page}?fields=access_token`)
  ([Pages API](https://developers.facebook.com/docs/pages-api/posts)). Đăng Instagram là hai bước: tạo container, chờ
  xử lý xong (video), rồi `media_publish`; mỗi tài khoản tối đa 100 bài đăng qua API trong 24 giờ
  ([content publishing](https://developers.facebook.com/docs/instagram-platform/content-publishing)).
- Marketing API: chiến dịch bắt buộc `special_ad_categories`; ngân sách theo đơn vị nhỏ nhất của tiền tệ tài khoản
  (VND không có đơn vị lẻ); số liệu `spend` của insight theo đơn vị chính
  ([campaign](https://developers.facebook.com/docs/marketing-api/reference/ad-campaign-group),
  [insights](https://developers.facebook.com/docs/marketing-api/insights)). Giới hạn tốc độ theo mã lỗi (4, 17, 32, 613,
  80000–80014) và header `x-business-use-case-usage` có `estimated_time_to_regain_access` (phút)
  ([rate limiting](https://developers.facebook.com/docs/graph-api/overview/rate-limiting)).

Sản phẩm cùng loại (Hootsuite, Buffer, Meta Business Suite, Grok/ChatGPT connectors) đều tách "Page và Instagram" khỏi
"quảng cáo": quyền khác nhau, người quản lý khác nhau, App Review khác nhau.

## Mục tiêu

1. Một MCP server Meta trên `tools/connector_kit` (cổng 8770), hai product và hai mục danh mục: `meta-pages` (Page +
   Instagram) và `meta-ads` (quảng cáo); mỗi mục có tài khoản, sức khỏe, tài sản, bản xem trước và danh sách tool riêng.
2. Đăng nhập Facebook Login for Business (BISU hoặc token người dùng dài hạn), nhiều tài khoản có nhãn mỗi org, phát
   hiện token bị thu hồi hay sắp hết hạn, không bao giờ lưu Page token.
3. Tool đọc/ghi đủ cho đội agent marketing: bài, bình luận, insight Page và Instagram; đăng Facebook/Instagram (ảnh,
   Reels, Story, carousel); chiến dịch, nhóm quảng cáo, insight; tạo chiến dịch (tạm dừng), bật/tắt, đổi ngân sách.
4. Mọi tool ghi đi qua người duyệt (B3) với bản xem trước nói rõ ai nhìn thấy và khoản chi cam kết.
5. Fake mode, test hợp đồng trên cassette theo tài liệu Meta, smoke sống (D5) chạy được ngay khi owner có app.

## Ngoài phạm vi

- Nhắn tin Messenger / Instagram Direct / WhatsApp (cần quyền `pages_messaging` và review riêng): spec sau.
- Tạo nhóm quảng cáo, mẫu quảng cáo (creative), đối tượng, Conversions API, Lead Ads: spec sau; agent tạo chiến dịch
  tạm dừng, người làm tiếp trong Ads Manager.
- Trần chi tiêu theo tháng: [Spec 135](135-ad-spend-caps.md) (connector server chặn theo khối `spend` của bản xem trước, §4).
- Đơn Business Verification và App Review, cấu hình Login for Business trên app thật: owner action (bước 6, round 2),
  bộ hồ sơ ở Spec 136.

## Phạm vi file/module

- `tools/mcp_meta/meta_graph.py`: product, `MetaOAuthProvider`, `Graph` (`appsecret_proof`), đổi lỗi, tín hiệu giới hạn
  tốc độ, tài sản.
- `tools/mcp_meta/server.py`: 27 tool, bản xem trước, `MetaRuntime` (cache Page token, chọn Page/Instagram/tài khoản
  quảng cáo), chế độ fake, `main`.
- `tools/mcp_meta/meta_sim.py`: Graph giả (simulator của kit); `tools/mcp_meta/cassettes/graph.json`;
  `tools/mcp_meta/smoke.py`.
- `tools/connector_kit`: `AccountManager.verify`, cassette lọc `input_token`.
- `backend/integrations/mcp_directory.py`: `tool_prefixes`, `human_approval`; `backend/integrations/mcp_client.py`:
  `check_tool_family`; `backend/template/discovery.py`, `backend/integrations/mcp_gateway.py`,
  `backend/task_services/connectors.py`, `backend/template/effects.py` (`human_only`).
- `backend/api/schemas/views.py` (`ToolWriteSpendView`, `visibility`), `backend/task_services/platform.py`.
- `apps/web`: logo Meta, tài sản của tài khoản (`ConnectedAccounts`), thẻ duyệt hiện ai nhìn thấy và khoản chi.
- Danh mục `configs/environments/{local,aws}/mcp-directory.yaml`, `tools/e2e/start-backend.mjs`, `tools/dev/start-all.mjs`,
  `npm run mcp:meta`, `.env.example`, `docs/deployment/aws/bootstrap.md` §7.

## Thiết kế

```mermaid
flowchart LR
  subgraph cai["cAI (API + worker)"]
    dir["Danh mục<br/>meta-pages, meta-ads"]
    gate["Cổng effect<br/>người duyệt"]
    gw["Gateway MCP<br/>kiểm họ tool"]
    adm["Client quản trị v2"]
  end
  subgraph srv["MCP server Meta"]
    tools["27 tool<br/>facebook, instagram, meta_ads"]
    prev["Xem trước<br/>visibility, spend"]
    mgr["AccountManager<br/>2 product"]
    vault[("Vault<br/>token tài khoản")]
    gapi["Graph<br/>appsecret_proof, backoff"]
  end
  meta["Meta Graph API"]
  browser["Trình duyệt admin"]
  dir --> gw
  gate -->|đã duyệt| gw -->|tool call| tools
  gate -->|lúc đề xuất| prev
  adm -->|/admin/*| mgr
  tools --> mgr --> vault
  tools --> gapi --> meta
  prev --> gapi
  browser -->|Login for Business| meta -->|code| mgr
```

### §1 Product và mục danh mục

- Hai product của kit: `meta-pages` (tên "Facebook Page và Instagram") và `meta-ads` ("Quảng cáo Meta"). Header
  `X-Cai-Connector-Id` của giao thức quản trị chọn product; tool chọn product theo tên (tiền tố).
- Mục danh mục khai `tool_prefixes` (mới, tối đa 10 tiền tố `^[a-z][a-z0-9_]{0,40}$`): `meta-pages` =
  `facebook_`, `instagram_`, `meta_pages_`; `meta-ads` = `meta_ads_`. Mục chỉ liệt kê (`GET /connectors/{id}/tools`) và
  bật được tool cùng họ (khác họ → 422 `connector_family_mismatch`); pin manifest khi seed/validate Template và mọi lời
  gọi (kể cả bản xem trước) kiểm lại bằng `check_tool_family` (`not_allowed`), nên tool quảng cáo không chạy qua mục
  Page dù Template khai sai `server_ref`.
- Kết nối Page không kết nối quảng cáo: tài khoản, mặc định, sức khỏe và tài sản theo từng product.

### §2 Đăng nhập và token

- Hộp thoại `https://www.facebook.com/v26.0/dialog/oauth` với `config_id` của product (`CAI_META_LOGIN_CONFIG_ID`,
  `CAI_META_ADS_LOGIN_CONFIG_ID`) và `override_default_response_type=true`; không có config id (app dev, fake) thì gửi
  `scope`. Callback `/oauth/meta/callback` (public path của ALB), state niêm phong của kit.
- Đổi code ở `/oauth/access_token`; `/debug_token` (app token) cho loại token, quyền, hạn. BISU (`SYSTEM_USER`): không
  hết hạn, nhãn là tên doanh nghiệp (`client_business_id` → tên). Token người dùng: đổi sang dài hạn
  (`fb_exchange_token`), nhãn là tên người; kit báo `expiring` trước 7 ngày.
- Kho chỉ lưu `{"token", "kind"}` của tài khoản. "Làm mới" mỗi giờ là kiểm lại bằng `/debug_token`: bị thu hồi hoặc hết
  hạn → `reauth_required`. Lỗi token (190) ở một lời gọi → bỏ cache, `AccountManager.verify` kiểm ngay: token hỏng →
  `reauth_required`; token còn tốt → `permission_denied` (cần Page token hoặc quyền trên tài sản), không bắt kết nối lại.
- Page token lấy khi cần (`/{page}?fields=access_token`), cache trong bộ nhớ 1 giờ theo tài khoản, không vào kho.
- Mọi lời gọi Graph mang `appsecret_proof`; token và proof bị lọc khỏi log và cassette.
- Ngắt tài khoản không thu hồi phía Meta: quyền của app gắn với cặp (người dùng, app), thu hồi sẽ cắt kết nối của cùng
  người dùng ở org khác; thẻ ngắt báo "nhà cung cấp chưa xác nhận thu hồi" và chỉ chỗ gỡ app ở Facebook.

### §3 Quyền

| Product | Đọc (bắt buộc) | Ghi (tùy chọn, thiếu thì `write_access: false`) |
| --- | --- | --- |
| `meta-pages` | `pages_show_list`, `pages_read_engagement`, `read_insights`, `instagram_basic`, `instagram_manage_insights` | `pages_manage_posts`, `pages_manage_engagement`, `instagram_content_publish`, `instagram_manage_comments` |
| `meta-ads` | `ads_read` | `ads_management` |

Màn đồng ý giả có "chỉ quyền đọc" để test đường thiếu quyền ghi. Lý do từng quyền và kịch bản quay màn hình cho App
Review nằm ở Spec 136.

### §4 Tool và bản xem trước

| Tool | Loại (annotation) | Việc |
| --- | --- | --- |
| `facebook_list_pages`, `facebook_list_posts`, `facebook_page_insights`, `facebook_post_insights`, `facebook_list_comments` | đọc | Page, bài, insight, bình luận |
| `facebook_publish_post` | PUBLISH | đăng bài (chữ, link hoặc ảnh), ẩn (`published: false`) hoặc lên lịch 10 phút – 30 ngày |
| `facebook_reply_comment` | PUBLISH | trả lời bình luận bằng danh nghĩa Page |
| `facebook_hide_comment` | UPDATE_LIVE | ẩn/hiện bình luận |
| `facebook_delete_post` | DELETE_LIVE | xóa bài |
| `instagram_list_media`, `instagram_account_insights`, `instagram_media_insights`, `instagram_list_comments` | đọc | media, insight, bình luận |
| `instagram_publish` | PUBLISH | ảnh, Reels, Story, carousel (2–10); kiểm quota 24 giờ trước khi đăng; chờ video tối đa `CAI_META_VIDEO_WAIT_SECONDS` (90) rồi `provider_unavailable`, chưa đăng gì |
| `instagram_reply_comment` | PUBLISH | trả lời bình luận |
| `instagram_hide_comment` | UPDATE_LIVE | ẩn/hiện bình luận |
| `meta_ads_list_ad_accounts`, `meta_ads_list_campaigns`, `meta_ads_list_ad_sets`, `meta_ads_insights` | đọc | tài khoản quảng cáo (tiền tệ, trần chi, đã chi theo đơn vị chính), chiến dịch, nhóm, insight |
| `meta_ads_create_campaign` | PUBLISH | tạo chiến dịch **luôn PAUSED**; `validate_only` = Meta chỉ kiểm hợp lệ, không tạo |
| `meta_ads_set_status` | UPDATE_LIVE | bật (bắt đầu chi tiền) / tạm dừng chiến dịch hoặc nhóm |
| `meta_ads_update_budget` | UPDATE_LIVE | đổi ngân sách ngày hoặc trọn đời |
| `meta_pages_list_accounts`, `meta_ads_list_accounts` | đọc | tài khoản đã kết nối (nhãn, mặc định, sức khỏe) |
| `meta_pages_preview_write`, `meta_ads_preview_write` | đọc | bản xem trước cho thẻ duyệt |

- Mọi tool nhận `account` (bỏ trống = mặc định); thiếu `page_id`/`ig_user_id`/`ad_account_id` khi tài khoản có nhiều
  tài sản → `invalid_argument` kèm danh sách để model hỏi lại. Số tiền ở tool theo đơn vị chính của tiền tệ tài khoản;
  server đổi sang đơn vị nhỏ nhất khi gửi Meta (VND offset 1, USD offset 100).
- Bản xem trước (Spec 032 §3) thêm hai field, platform giữ (`tool_write_preview`) và thẻ duyệt hiển thị:
  `visibility` (chuỗi: "Công khai ngay trên Page…", "Chỉ quản trị viên Page thấy", "Quảng cáo hiển thị với người xem
  theo nhắm mục tiêu") và `spend`, hợp đồng chung cho mọi connector quảng cáo (Meta, TikTok, Google Ads):

  | Field | Ý nghĩa |
  | --- | --- |
  | `ad_account_id` | id tài khoản quảng cáo ở nhà cung cấp |
  | `currency` | ISO 4217 của tài khoản |
  | `daily_budget` / `lifetime_budget` | ngân sách mới, đơn vị chính |
  | `monthly_max` | trần một tháng: ngân sách ngày × 30,4 hoặc ngân sách trọn đời |
  | `account_spend_cap`, `amount_spent` | trần chi và số đã chi của tài khoản |
  | `note` | câu giải thích (ví dụ "không chi cho tới khi bật") |

  Số âm, vô hạn, không phải số → bỏ field; tiền tệ sai dạng → `null`; không còn số nào → không có khối `spend`.

### §5 Duyệt (luật B3)

- Mục danh mục khai `human_approval: true` (mới, sàn của deployment): mọi effect gọi tool ghi của mục đi đường người
  duyệt; `approval: auto` của effect hay binding trong Template không hạ được; danh mục không đọc được → người duyệt
  (fail closed). Hai mục Meta khai cờ này ở mọi môi trường. Xem trước trên trang Kết nối hiện "người duyệt" cho từng tool
  ghi.
- Annotation vẫn đúng chuẩn kit (PUBLISH/UPDATE_LIVE/DELETE_LIVE đều `openWorldHint: true`), nên không có cờ trên thì
  đường suy ra cũng là người duyệt; cờ chặn Template nới xuống bộ duyệt tự động.
- Tạo chiến dịch không chi tiền (PAUSED); bật chiến dịch là lệnh riêng, xem trước nêu khoản chi.

### §6 Lỗi và giới hạn tốc độ

| Graph | Mã kit |
| --- | --- |
| 190, 102, HTTP 401 | `reauth_required` (hoặc `permission_denied` nếu token vẫn hợp lệ, §2) |
| 200–299 | `insufficient_scope` |
| 10, 368, HTTP 403 | `permission_denied` |
| 100 "does not exist", HTTP 404 | `not_found` |
| 100 khác, HTTP 400 | `invalid_argument` |
| 4, 17, 32, 613, 80000–80014 | `rate_limited`, `retry_after` từ `x-business-use-case-usage` (phút → giây) |
| quota Instagram 100/24 giờ | `rate_limited`, `retry_after` 3600 |
| còn lại | `provider_error` |

Lệnh đọc thử lại qua 5xx/timeout; lệnh ghi không gửi lại (kết quả không rõ → `outcome_unknown`) trừ container
Instagram (hết hạn sau 24 giờ, tạo lại an toàn), xóa và đặt trạng thái/ngân sách (giá trị tuyệt đối). Chờ quá
`max_wait` (20 giây) thì trả `rate_limited` ngay thay vì giữ lời gọi.

### §7 Test

- `backend/tests/unit/test_mcp_meta.py` (server thật trên Graph giả): tool, annotation, BISU và token người dùng, hai
  product, config id, quyền đọc, Page/bài/insight, đăng + replay + xung đột, lên lịch, bình luận, Instagram ảnh/Reels/
  carousel/quota/video, quảng cáo (tiền tệ, PAUSED, `validate_only`, spend), bị thu hồi, đổi lỗi, giới hạn tốc độ,
  `outcome_unknown`, `appsecret_proof`.
- `backend/tests/unit/test_mcp_meta_contract.py`: cassette `tools/mcp_meta/cassettes/graph.json` (hình dạng theo tài liệu
  Meta, giá trị tổng hợp) đi qua server, adapter và `ProviderClient` thật; smoke plan xanh trên fake, đỏ khi org chưa
  kết nối.
- `backend/tests/unit/test_connector_directory.py` (`tool_prefixes`, `check_tool_family`, pin),
  `test_mcp_write_tools.py` (`human_approval` thắng `approval: auto`, danh mục hỏng → người).
- `backend/tests/integration/test_connectors_meta.py` (PostgreSQL + HTTP): tài khoản và tài sản theo product, xem trước
  theo họ, bật khác họ → 422, mọi tool ghi của Meta có đường người duyệt.
- Web: `ApprovalPanel.test.tsx` (ai nhìn thấy, khoản chi theo tiền tệ, cột "Mục"), `ConnectionsView.test.tsx` (tài sản
  của tài khoản), `ConnectedAccounts.test.tsx` (tên tài khoản không có email), `connectorLogo.test.tsx`.
- E2E: `tests/e2e/connections-meta.spec.ts` (model scripted `meta-ads.json`): kết nối hai mục, tài khoản thứ hai, tài
  sản, thẻ duyệt tạo chiến dịch có khoản chi, duyệt rồi chạy đúng một lần.
- Smoke sống (D5): `npm run connectors:smoke -- --connector meta-pages` (bài ẩn rồi xóa) và `meta-ads` (`validate_only`).

### §8 Biến môi trường

| Biến | Ý nghĩa |
| --- | --- |
| `CAI_META_MCP_SHARED_TOKEN` | bearer chia sẻ giữa cAI và server (`auth_ref` của hai mục) |
| `CAI_META_APP_ID`, `CAI_META_APP_SECRET` | app Meta (Secrets Manager `cai-<env>/mcp/mcp-meta`) |
| `CAI_META_LOGIN_CONFIG_ID`, `CAI_META_ADS_LOGIN_CONFIG_ID` | cấu hình Login for Business của từng product |
| `CAI_META_MCP_REDIRECT_URI`, `CAI_META_MCP_RETURN_URL` | callback và trang Kết nối (Terraform đặt trên AWS) |
| `CAI_META_MCP_ACCOUNTS_FILE`, `CAI_META_MCP_STORE_KEY` | kho file trên máy dev (AWS dùng `CAI_CONNECTOR_VAULT=aws`) |
| `CAI_META_VIDEO_WAIT_SECONDS` | chờ Instagram xử lý video (mặc định 90) |
| `CAI_META_MCP_FAKE` | `1` = Graph giả, OAuth giả (bị chặn ở production) |

## Dependency và contract

- Kit (Spec 130): `ConnectorApp`, `AccountManager` (+ `verify`), `ProviderClient`, ledger, vault, cassette, smoke.
- Danh mục: `tool_prefixes` và `human_approval` là field tùy chọn, mục cũ không đổi hành vi.
- API: `ToolWritePreviewView.visibility`, `ToolWritePreviewView.spend` (`ToolWriteSpendView`) thêm vào, tùy chọn;
  `contracts/openapi.json` và `apps/web/src/api/schema.d.ts` sinh lại. Spec 135 đọc `spend`.
- Tài sản (`/admin/assets`): `{id, kind, name, currency?, timezone?, status?}`; `kind` = `facebook_page`,
  `instagram_account`, `ad_account`; `status` của ad account là chữ (`active`, `disabled`, …).

## Acceptance criteria

1. Kết nối Page bằng BISU và quảng cáo bằng token người dùng là hai tài khoản riêng, có nhãn, sức khỏe, tài sản.
2. Trang Kết nối của mỗi mục chỉ liệt kê tool của họ mình; bật tool khác họ bị từ chối; lời gọi khác họ bị từ chối.
3. Mỗi tool ghi của Meta đi đường người duyệt kể cả khi Template khai `approval: auto`.
4. Thẻ duyệt nêu ai nhìn thấy và khoản chi theo tiền tệ tài khoản; chiến dịch mới luôn tạm dừng.
5. Token bị thu hồi → `reauth_required` và thẻ Kết nối lại; giới hạn tốc độ → `rate_limited` có `retry_after`.
6. Không token, secret hay `appsecret_proof` nào trong log, cassette, vault (trừ token tài khoản đã mã hóa).
7. Fake mode, cassette và smoke plan xanh; smoke sống bỏ qua (exit 0) khi chưa có biến `CAI_SMOKE_*`.

## Verification

- `npm run build`, `npm test`, `npm run test:api`, `npm run test:db`.
- Browser pass (Playwright, stack E2E có server Meta fake): trang Kết nối hai mục Meta, kết nối, tài sản, chọn tool,
  thẻ duyệt có khoản chi. Ảnh ở `/mnt/project-files/reviews/spec-132-meta-connector/`.
- Round 2 (sau owner action): chạy smoke sống trên Page và tài khoản quảng cáo canary, ghi lại cassette bằng
  `RecordingTransport`.

## Kết quả review

- Suite: `npm run build`, `npm test` (web), `npm run test:api`, `npm run test:db` xanh, trừ
  `test_debate_flow.py::test_tree_budget_mid_debate_ends_with_limitation_and_frees_request`, đỏ cả trên main sạch
  (không liên quan).
- Browser pass (Playwright, stack E2E, server Meta fake, model scripted): `tests/e2e/connections-meta.spec.ts`
  (`@goal:J2 @ns:AP-2 @ns:AP-3 @ns:AP-11`): kết nối Page bằng token hệ thống, chỉ tool cùng họ, tool ghi "luôn chờ
  người duyệt", tài sản, thêm tài khoản thứ hai và đổi mặc định, kết nối quảng cáo riêng (tài khoản VND/USD), thẻ duyệt
  tạo chiến dịch có "Ai nhìn thấy" và "Khoản chi nếu duyệt" theo VND, duyệt xong chiến dịch tạm dừng, audit một lần
  ghi. Ảnh và ghi chú: `/mnt/project-files/reviews/spec-132-meta-connector/`.
- Sửa trong lượt này: dòng "Đã kết nối với …" dùng nhãn tài khoản mặc định khi không có email; helper E2E
  `openConnections` thử lại khi cú bấm menu bị nuốt lúc workspace còn tải, `approveFromConversation` theo nhãn hiện
  hành ("Mở yêu cầu duyệt").
- Chưa chạy: đăng nhập Meta thật, smoke sống, ghi lại cassette (chờ app Meta của owner).
