# SPEC 134 — Connector Google marketing: Google Ads, Google Analytics 4, YouTube và Search Console

- Trạng thái: **Approved** — quyết định theo ủy quyền thường trực của owner ngày 21/10/2026 ("Approve everything for me
  while executing the plan"; decided under the owner's standing approval of 21/10). Không có Q&A riêng: owner yêu cầu
  các thread tự quyết và ghi lại quyết định.
- Issue/PR: PR "Connector Google marketing" (bước 6)
- Owner và nhóm phối hợp: BE (MCP server Google marketing, connector kit, danh mục), FE (trang Kết nối, thẻ duyệt),
  bước 8 (giao diện Kết nối), Spec 135 (trần chi tiêu đọc khối `spend`), Spec 136 (hồ sơ xác minh OAuth của Google)
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, ủy quyền 21/10/2026
- Quyết định nền: [Spec 130](130-connector-standard.md) và [ADR 024](../decisions/024-connector-standard.md) (chuẩn
  connector); [Spec 131](131-google-connector-standard.md) (Google Workspace trên kit); [Spec 132](132-meta-connector.md)
  (`tool_prefixes`, `human_approval`, `visibility`, `spend`); [Spec 133](133-tiktok-connector.md) (một server nhiều
  product, `link` trên thẻ duyệt, `SafeFetcher`).
- Kế hoạch: `/mnt/project-files/plans/cai-production-plan.md` bước 6; luật B3 (không đăng bài, chi tiền hay nhắn khách
  hàng nào chạy khi chưa có người duyệt); north star AP-2, AP-3, AP-11 (J2).

## Bối cảnh

Đội agent marketing số (owner, 21/10) cần kênh Google ngoài Workspace: quảng cáo tìm kiếm (Google Ads), số liệu website
(GA4), video (YouTube) và từ khóa tự nhiên (Search Console). Tài liệu chính thức tại thời điểm viết:

- **Google Ads API** bản hiện hành v26, REST `https://googleads.googleapis.com/v26/customers/{id}/…`: đọc bằng GAQL qua
  `googleAds:search` (trang 10 000 dòng, `nextPageToken`), ghi bằng `…:mutate`; header `Authorization: Bearer`,
  `login-customer-id` khi đi qua tài khoản người quản lý; response có header `request-id`
  ([call structure](https://developers.google.com/google-ads/api/docs/concepts/call-structure),
  [REST examples](https://developers.google.com/google-ads/api/rest/examples)). Scope OAuth duy nhất `adwords`
  ([REST auth](https://developers.google.com/google-ads/api/rest/auth)). Lỗi REST là `GoogleAdsFailure` trong
  `error.details` (mỗi lỗi có `errorCode`, `message`, `location`) kèm `requestId`; chỉ thử lại lỗi tạm thời
  (`UNAVAILABLE`, `INTERNAL`, `DEADLINE_EXCEEDED`…), `RESOURCE_EXHAUSTED` cần chờ
  ([understand API errors](https://developers.google.com/google-ads/api/docs/best-practices/understand-api-errors)).
- **Developer token đã bị bỏ** ngày 9/9/2026: cấp truy cập (Test, Explorer, Basic, Standard) gắn với **Google Cloud
  project** của OAuth client. Bật Google Ads API là có Test (chỉ tài khoản test); Explorer xin ở trang Google Ads API
  của Cloud Console, duyệt tự động, 2 880 thao tác/ngày với tài khoản thật; Basic (15 000/ngày) cần xác minh thương hiệu
  (brand verification) của Cloud project; Standard có audit thủ công
  ([access levels](https://developers.google.com/google-ads/api/docs/api-policy/access-levels)). Header
  `developer-token` không còn cần, server Google bỏ qua giá trị và sẽ từ chối ở một bản lớn sau
  ([PPC Land, 12/9/2026](https://ppc.land/google-drops-developer-tokens-from-ads-api-access-decisions/)). Project chỉ
  có Test gọi tài khoản thật bị `CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION` (v25+).
- Tạo chiến dịch: ngân sách (`campaignBudgets`, `amountMicros`) rồi chiến dịch tham chiếu ngân sách; Google khuyên tạo ở
  `PAUSED` để quảng cáo không chạy ngay; Search cần `advertisingChannelType`, chiến lược giá thầu (vd. `manualCpc`,
  `targetSpend` = tối đa lượt nhấp), `networkSettings`
  ([create campaigns](https://developers.google.com/google-ads/api/docs/campaigns/create-campaigns)). Khai quảng cáo
  chính trị EU `containsEuPoliticalAdvertising`: bắt buộc trước v26, từ v26 chỉ bắt buộc khi nhắm EU
  ([EU political ads](https://developers.google.com/google-ads/api/docs/api-policy/eu-par)).
- Chi tiêu của Google Ads: một ngày có thể chi tới **2 lần** ngân sách trung bình ngày, cả tháng không quá **30,4 lần**
  ([overdelivery](https://support.google.com/google-ads/answer/1704443)).
- Server MCP chính thức của Google Ads chỉ đọc (`list_accessible_customers`, `search` GAQL, `get_resource_metadata`), chạy
  local hoặc Cloud Run ([Google Ads MCP server](https://developers.google.com/google-ads/api/docs/developer-toolkit/mcp-server)):
  không có lệnh ghi qua thẻ duyệt, không có tài khoản theo org, nên cAI không dùng lại mà làm trên connector kit.
- **GA4**: Admin API `GET https://analyticsadmin.googleapis.com/v1beta/accountSummaries` (tài khoản và property người dùng
  thấy, `pageSize` tới 200; scope `analytics.readonly`)
  ([accountSummaries.list](https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1beta/accountSummaries/list));
  Data API `POST https://analyticsdata.googleapis.com/v1beta/properties/{id}:runReport`, `:runRealtimeReport`,
  `GET …/metadata` ([Data API REST](https://developers.google.com/analytics/devguides/reporting/data/v1/rest)). Quota
  theo token: property chuẩn 200 000 token/ngày, 40 000/giờ, 14 000/giờ cho mỗi project, 10 request đồng thời;
  `returnPropertyQuota: true` trả phần đã dùng/còn lại
  ([quotas](https://developers.google.com/analytics/devguides/reporting/data/v1/quotas)).
- **YouTube Data API v3**: `videos.insert` cần một trong `youtube.upload`/`youtube`/`youtube.force-ssl`, file tới
  256 GB, `video/*`; `status.privacyStatus` (`public`/`unlisted`/`private`, mặc định `public`), `publishAt` (chỉ khi
  `private`), `selfDeclaredMadeForKids`, `containsSyntheticMedia`
  ([videos.insert](https://developers.google.com/youtube/v3/docs/videos/insert),
  [videos resource](https://developers.google.com/youtube/v3/docs/videos)). Tài liệu hiện nói video tải lên từ project
  chưa xác minh **không còn bị khóa ở private** (trước đây phải qua audit). Quota: 10 000 đơn vị/ngày, riêng
  `videos.insert` 100 lượt/ngày; `videos.update` 50 đơn vị
  ([quota cost](https://developers.google.com/youtube/v3/determine_quota_cost)).
- **Search Console API**: `GET https://www.googleapis.com/webmasters/v3/sites`,
  `POST …/sites/{siteUrl}/searchAnalytics/query` (`startDate`, `endDate`, `dimensions`, `searchType`, `rowLimit`,
  `startRow`, `dataState`; dòng có `keys`, `clicks`, `impressions`, `ctr`, `position`), `GET …/sitemaps`,
  `POST https://searchconsole.googleapis.com/v1/urlInspection/index:inspect`
  ([API reference](https://developers.google.com/webmasters/v1/api_reference_index),
  [searchanalytics.query](https://googleapis.github.io/google-api-python-client/docs/dyn/webmasters_v3.searchanalytics.html)).
- Scope nhạy cảm (sensitive) cần xác minh OAuth của Google: video demo cho từng scope, chính sách quyền riêng tư cùng
  domain, giải thích vì sao không dùng scope hẹp hơn; thường 3–5 ngày làm việc
  ([sensitive scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification)).

## Mục tiêu

1. Một MCP server `tools/mcp_google_marketing` (cổng 8772, `mcp-google-marketing` trên AWS) trên connector kit, bốn
   product = bốn mục danh mục: `google-ads`, `google-analytics`, `youtube`, `search-console`. Mỗi mục có tài khoản,
   tài sản và danh sách tool riêng (`tool_prefixes`), scope hẹp riêng.
2. Google Ads: đọc tài khoản quảng cáo, chiến dịch, báo cáo, GAQL chỉ đọc; tạo chiến dịch Search đầy đủ ở `PAUSED`,
   bật/tạm dừng, đổi ngân sách — mọi lệnh ghi qua thẻ duyệt, bản xem trước nêu khoản chi theo tiền tệ của tài khoản.
3. GA4 và Search Console: chỉ đọc (property, báo cáo, realtime; site, hiệu quả tìm kiếm, sitemap, kiểm tra URL).
4. YouTube: đọc kênh và video; tải video lên qua thẻ duyệt nêu ai xem được, khai nội dung cho trẻ em và nội dung tổng
   hợp/AI, lịch công khai.
5. Chạy được không có Google (chế độ fake, cassette contract test, smoke plan), và chạy thật khi owner điền OAuth client.

## Ngoài phạm vi

- Performance Max, Display, Video, Shopping (cần asset hình/video, feed); sửa từng nhóm quảng cáo, từ khóa hay mẫu
  quảng cáo sau khi tạo (round sau; giờ sửa trong Google Ads).
- Sửa video YouTube đã đăng, bình luận YouTube (cần scope `youtube`/`youtube.force-ssl` rộng hơn).
- Ghi GA4 (Admin API sửa property), gửi sitemap Search Console, Google Business Profile (cần xin quyền riêng).
- Tài khoản người quản lý (MCC) của agency gọi tài khoản khách hàng không liên kết với người đăng nhập.
- Trần chi tiêu theo tài khoản quảng cáo: Spec 135 (đọc khối `spend` ở đây).

## Phạm vi file/module

- `tools/mcp_google_marketing/server.py` (tool, bản xem trước, runtime, `main`), `google_marketing_api.py` (product,
  OAuth Google, client bốn API, lỗi), `google_marketing_sim.py` (Google giả), `smoke.py`, `cassettes/google-marketing.json`.
- `tools/connectors_smoke.py` (plan `google-ads`, `google-analytics`, `youtube`, `search-console`).
- `configs/environments/local|aws/mcp-directory.yaml`, `tools/e2e/start-backend.mjs`, `tools/dev/start-all.mjs`,
  `package.json` (`mcp:google-marketing`), `.env.example`, `docs/deployment/aws/bootstrap.md`.
- Web: logo bốn sản phẩm (`apps/web/src/components/common/`), nhãn loại tài sản (i18n vi/en).
- Test: `backend/tests/unit/test_mcp_google_marketing.py`, `test_mcp_google_marketing_contract.py`,
  `backend/tests/integration/test_connectors_google_marketing.py`, `tests/e2e/connections-google-marketing.spec.ts`
  (model scripted `connector-google-marketing.json`).
- Tài liệu: spec này, `docs/guides/google-marketing-connector-setup.md`, `docs/implementation/platform-core.md`.

## Thiết kế

```mermaid
flowchart LR
    subgraph cai["cAI (API + worker)"]
        gate["Cổng tool + thẻ duyệt"]
        dir["Danh mục: google-ads, google-analytics, youtube, search-console"]
    end
    subgraph srv["mcp-google-marketing (8772)"]
        kit["Connector kit: tài khoản, kho token, ledger ghi"]
        tools["Tool theo họ: google_ads_, google_analytics_, youtube_, search_console_"]
        prev["Bản xem trước: visibility, spend, link"]
    end
    ads["Google Ads API v26"]
    ga["GA4 Admin + Data API"]
    yt["YouTube Data API v3"]
    gsc["Search Console API"]
    oauth["Google OAuth (một client, bốn bộ scope)"]
    gate -->|"MCP + token chia sẻ"| tools
    dir --> gate
    tools --> kit
    prev --> kit
    kit -->|"refresh token theo product"| oauth
    tools --> ads
    tools --> ga
    tools --> yt
    tools --> gsc
```

### §1 Product và mục danh mục

| Mục danh mục | Product | Scope (ngoài `openid email`) | Ghi | Tài sản |
|---|---|---|---|---|
| `google-ads` | Google Ads | `adwords` | tạo chiến dịch Search, bật/tạm dừng, đổi ngân sách | `google_ads_customer`, `google_ads_manager` (tài khoản người quản lý): id, tên, tiền tệ, múi giờ, trạng thái |
| `google-analytics` | Google Analytics | `analytics.readonly` | không | `ga4_property`: id, tên, link GA4 |
| `youtube` | YouTube | `youtube.readonly`, `youtube.upload` | tải video lên | `youtube_channel`: id, tên, link kênh |
| `search-console` | Search Console | `webmasters.readonly` | không | `search_console_site`: siteUrl, quyền, link Search Console |

- Tài sản lưu lúc kết nối theo view chung của cAI (chỉ field chuỗi `id`, `name`, `kind`, `currency`, `timezone`,
  `status`, `url`), nên tài khoản người quản lý là một loại riêng thay vì cờ `manager`. Trạng thái theo từ vựng chung
  của trang Kết nối: tài khoản Google Ads `active`/`canceled`/`suspended`/`closed`/`unavailable`, quyền trên site
  `owner`/`full_user`/`restricted_user`/`unverified` (nhãn vi/en ở `connections.accounts.assets`).
- Một OAuth client riêng cho server (`CAI_GOOGLE_MARKETING_CLIENT_ID/SECRET`), **cùng Google Cloud project** với
  Workspace: cấp truy cập Google Ads gắn với project, màn đồng ý và hồ sơ xác minh dùng chung. Client riêng tách quyền
  khỏi Workspace: ngắt Google Ads không đụng tới Drive/Sheets.
- Danh tính tài khoản = email trong id_token (như Spec 131). Mỗi product đăng nhập riêng với bộ scope của mình (không
  `include_granted_scopes`), nên Analytics không xin `adwords` và ngược lại.
- Tài khoản Google Ads: `customers:listAccessibleCustomers` rồi GAQL `FROM customer` cho từng id; id là tài khoản người
  quản lý thì thêm các tài khoản con trực tiếp (`customer_client.level = 1`) với `login_customer_id` = người quản lý.
  Tool nhận `customer_id` (có hoặc không gạch); để trống khi tài khoản chỉ thấy đúng một tài khoản quảng cáo không phải
  người quản lý.

### §2 Đăng nhập, token và thu hồi

- Authorization code + PKCE, `access_type=offline`, `prompt=consent` (luôn có refresh token); access token 1 giờ trong
  bộ nhớ, refresh token trong kho của kit.
- **Thu hồi**: thu hồi một token ở Google gỡ cả quyền đã cấp của người dùng cho client (suy luận từ tài liệu Google,
  kiểm lại ở round 2 bằng API thật), trong khi bốn product dùng chung một client. Nên server chỉ gọi `/revoke` khi
  ngắt tài khoản Google **cuối cùng** của người đó trên server (mọi product, mọi org); ngắt sớm hơn thì chỉ xóa
  credential của cAI (cAI hết truy cập; quyền còn lại ở Google phục vụ product khác). Kết nối lại không thu hồi token cũ
  (`revoke_on_replace = False`).
- Developer token không gửi (đã bỏ). Biến `CAI_GOOGLE_ADS_DEVELOPER_TOKEN` cũ trong bootstrap bị gỡ.

### §3 Tool và bản xem trước

Google Ads (`google_ads_*`, ngân sách theo đơn vị chính của tiền tệ tài khoản; API dùng micros):

| Tool | Loại | Nội dung |
|---|---|---|
| `google_ads_list_customers` | đọc | tài khoản quảng cáo thấy được, tiền tệ, múi giờ, người quản lý, test |
| `google_ads_campaigns` | đọc | chiến dịch: trạng thái, loại kênh, ngân sách ngày, chiến lược giá thầu, số liệu 30 ngày |
| `google_ads_report` | đọc | số liệu theo cấp customer/campaign/ad_group trong khoảng ngày, tách theo ngày nếu cần |
| `google_ads_query` | đọc | GAQL chỉ `SELECT` (một câu, có `FROM`, tối đa 1 000 dòng) |
| `google_ads_create_search_campaign` | ghi (đăng) | chiến dịch Search chạy được ngay khi bật: ngân sách, chiến dịch `PAUSED`, vị trí + ngôn ngữ, một nhóm quảng cáo, từ khóa và một quảng cáo tìm kiếm thích ứng (RSA), trong một `googleAds:mutate` nguyên tử (tên tạm `-1`, `-2`, `-3`) |
| `google_ads_set_status` | ghi (sửa đang chạy) | `ENABLED`/`PAUSED` một chiến dịch |
| `google_ads_update_budget` | ghi (sửa đang chạy) | đổi ngân sách ngày của chiến dịch (ngân sách không chia sẻ) |

- Chiến lược giá thầu khi tạo: `maximize_clicks` (`targetSpend`, mặc định) hoặc `manual_cpc` (kèm giá thầu CPC của nhóm
  quảng cáo). Mạng: Google Search, không Display. Vị trí theo mã quốc gia (mặc định `VN`) và ngôn ngữ (mặc định `vi`),
  id tra bằng GAQL `geo_target_constant`/`language_constant` lúc tạo, không cứng trong code. RSA: 3–15 tiêu đề (≤ 30 ký
  tự), 2–4 mô tả (≤ 90 ký tự), `final_url` https, `path1`/`path2` ≤ 15 ký tự; từ khóa ≤ 80 ký tự, kiểu khớp
  `BROAD`/`PHRASE`/`EXACT` (mặc định `PHRASE`). Google duyệt quảng cáo sau khi tạo; trạng thái duyệt hiện ở
  `google_ads_campaigns`. Không gửi `containsEuPoliticalAdvertising` (v26 chỉ bắt buộc khi nhắm EU; khách hàng đầu ở Việt Nam). Chiến
  dịch nhắm EU là việc của round sau: thêm đối số khai báo khi cần, không phải sửa cấu trúc.
- Bản xem trước (`google_ads_preview_write`): tài khoản đích, `visibility` ("chưa chạy, chưa chi" khi tạo/tạm dừng),
  khối `spend` với `daily_budget`, `monthly_max` = 30,4 × ngân sách ngày và cảnh báo "một ngày có thể chi tới 2 lần";
  bật chiến dịch chưa có quảng cáo thì cảnh báo không có gì để chạy.

GA4 (`google_analytics_*`): `properties`, `report` (dimensions ≤ 9, metrics ≤ 10, ngày `YYYY-MM-DD` hoặc
`today`/`yesterday`/`NdaysAgo`, tối đa 10 000 dòng, kèm quota còn lại), `realtime`, `metadata`.

YouTube (`youtube_*`): `channel`, `videos` (video tải lên gần nhất kèm số liệu), `upload_video` (ghi, đăng): `video_url`
tải về bằng `SafeFetcher` rồi upload resumable theo đoạn bội số 256 KiB; `privacy_status` bắt buộc chọn,
`made_for_kids` bắt buộc khai (YouTube yêu cầu), `contains_synthetic_media` tùy chọn (mặc định không), `publish_at` chỉ
đi với `private`, tiêu đề ≤ 100 ký tự không có `<`/`>`, mô tả ≤ 5 000 byte. Bản xem trước (`youtube_preview_write`): kênh, `visibility`, `link` tới file,
cảnh báo quota 100 lượt tải/ngày.

Search Console (`search_console_*`): `sites`, `search_analytics` (dimensions query/page/country/device/date/
searchAppearance, `search_type`, tối đa 5 000 dòng), `sitemaps`, `inspect_url`.

Số tiền trong bảng thay đổi viết kiểu Việt Nam (`300.000 VND`, `1.234,50 USD`); khối `spend` do giao diện định dạng
theo locale.

### §4 Duyệt (luật B3)

`google-ads` và `youtube` khai `human_approval: true` trong danh mục: mọi tool ghi đi đường người duyệt, không có
"auto". `google-analytics` và `search-console` không có tool ghi (`allow_write: false`). Test tích hợp liệt kê đúng tập
tool ghi và kiểm `approval == "human"`.

Policy theo role (Spec 069): tool của bốn mục là bốn đơn vị dịch vụ Google `google:ads`, `google:analytics`,
`google:youtube`, `google:searchconsole` (cột "Google Ads", "Google Analytics", "YouTube", "Google Search Console" của
ma trận), kể cả mục không có chữ "google" trong id (`youtube`, `search-console`): `template/connector_units.py` gom tiền
tố nhiều đoạn (`google_ads_`, `google_analytics_`, `search_console_`) về một namespace. Inputs của tool nằm trong tập
con JSON Schema cAI nhận (không `exclusiveMinimum`: "> 0" kiểm trong server), không thì tool không bật được.

### §5 Lỗi và giới hạn tốc độ

| Google trả | Mã chung |
|---|---|
| HTTP 401, `UNAUTHENTICATED` | `reauth_required` (làm mới một lần rồi mới báo) |
| 403 `quotaExceeded`/`dailyLimitExceeded` (YouTube, GA4) | `rate_limited`, chờ 1 giờ |
| 403/429 `rateLimitExceeded`, `userRateLimitExceeded`, `RESOURCE_EXHAUSTED` | kit tự chờ và thử lại, rồi `rate_limited` |
| 403 `ACCESS_TOKEN_SCOPE_INSUFFICIENT`, `insufficientPermissions` | `insufficient_scope` |
| Ads `CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION`/`ACTION_NOT_PERMITTED` | `permission_denied`, nói rõ project mới có Test |
| Ads `USER_PERMISSION_DENIED`, 403 khác | `permission_denied` |
| 400 (GAQL sai, đối số) | `invalid_argument` kèm lỗi đầu tiên của Google |
| 404 | `not_found` |
| 5xx khi đọc / khi ghi | `provider_unavailable` / `outcome_unknown` |

Message của Google là dữ liệu không tin cậy: chỉ giữ 300 ký tự đầu; `request-id` của Google Ads đi kèm `details`.

### §6 Test

- Unit (`test_mcp_google_marketing.py`, server fake trong thread): đăng nhập bốn product, tài sản, GAQL chỉ đọc bị chặn
  khi có lệnh ghi, tạo chiến dịch nguyên tử ở `PAUSED`, bật/tạm dừng/đổi ngân sách và bản xem trước có `spend`, upload
  YouTube resumable nhiều đoạn, lỗi quota/scope/project chưa duyệt, thu hồi chỉ ở tài khoản cuối.
- Contract (`test_mcp_google_marketing_contract.py`): cassette theo hình dạng tài liệu Google (giá trị tổng hợp), qua
  `ProviderClient` của kit; round 2 ghi lại từ API thật.
- Smoke plan (`tools/mcp_google_marketing/smoke.py`, chạy bằng `npm run connectors:smoke -- --connector <mục>`):
  `google-ads` đọc tài khoản và giữ một chiến dịch tạm dừng ở trạng thái tạm dừng (chưa có thì tạo một chiến dịch "cAI
  smoke" tạm dừng, không bao giờ bật); `youtube` tải một video **riêng tư**; `google-analytics`, `search-console` chỉ
  đọc. Contract test chạy bốn plan trên server fake (xanh) và với org chưa kết nối (đỏ, `not_connected`).
- Tích hợp Postgres (`test_connectors_google_marketing.py`): bốn mục, tài khoản và tài sản riêng, họ tool tách, tập tool
  ghi đều `human`, bật tool khác họ bị 422.
- E2E (`connections-google-marketing.spec.ts`, `@goal:J2 @ns:AP-2 @ns:AP-3 @ns:AP-11`): admin kết nối Google Ads và
  YouTube, xem tài sản; thẻ duyệt tạo chiến dịch nêu khoản chi VND; thẻ duyệt tải video nêu ai xem được và khai báo.

### §7 Biến môi trường

| Biến | Nghĩa |
|---|---|
| `CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN` | token chia sẻ cAI ↔ server (auth_ref của bốn mục) |
| `CAI_GOOGLE_MARKETING_CLIENT_ID`, `CAI_GOOGLE_MARKETING_CLIENT_SECRET` | OAuth client (Web application) cùng Cloud project với Workspace |
| `CAI_GOOGLE_MARKETING_MCP_REDIRECT_URI` | mặc định `http://127.0.0.1:8772/oauth/google-marketing/callback` |
| `CAI_GOOGLE_MARKETING_MCP_RETURN_URL` | trang Kết nối của cAI |
| `CAI_GOOGLE_MARKETING_MCP_ACCOUNTS_FILE`, `CAI_GOOGLE_MARKETING_MCP_STORE_KEY` | kho token dạng file (dev); production dùng `CAI_CONNECTOR_VAULT` |
| `CAI_GOOGLE_MARKETING_MCP_FAKE` | `1` = Google giả (bị chặn ở production) |
| `CAI_YOUTUBE_MAX_VIDEO_MB` | trần file tải qua connector (mặc định 250) |

## Dependency và contract

- Không đổi API của cAI; dùng `tool_prefixes`, `human_approval`, `preview_tool`, khối `spend`/`visibility`/`link` có sẵn.
- Owner action G5–G7 (`/mnt/project-files/plans/owner-actions/step-6.md`): OAuth client và bật năm API (G5), cấp
  Explorer cho Google Ads (G6; Basic chỉ cần khi nhiều doanh nghiệp dùng), canary và smoke sống (G7). Xác minh scope
  nhạy cảm đi cùng G3, hoãn theo plan v3: app ở "In production, unverified", người dùng thấy cảnh báo của Google một
  lần, tối đa 100 người dùng.

## Acceptance criteria

1. Bốn mục danh mục chạy trên một server; mỗi mục chỉ liệt kê tool của họ mình; bật tool khác họ → 422.
2. Tài khoản Google Ads liệt kê tài khoản quảng cáo kèm tài khoản con của người quản lý; tool chọn đúng
   `login-customer-id`.
3. `google_ads_query` từ chối mọi câu không phải một `SELECT … FROM …`.
4. Tạo chiến dịch luôn `PAUSED`, mọi phần (ngân sách, chiến dịch, nhắm mục tiêu, nhóm, từ khóa, quảng cáo) tạo nguyên tử;
   thẻ duyệt nêu khoản chi ngày, trần tháng, tiền tệ, nội dung quảng cáo và từ khóa.
5. Upload YouTube bắt buộc chọn quyền riêng tư và khai nội dung cho trẻ em; `publish_at` chỉ với `private`.
6. Mọi tool ghi đi đường người duyệt; GA4 và Search Console không có tool ghi.
7. Ngắt một product không làm hỏng product khác của cùng người dùng.
8. Chế độ fake bị chặn ở production; không token hay secret nào vào log, message lỗi hay cassette.

## Verification

- `npm run build`, `npm test`, `npm run test:api`, `npm run test:db`, `npm run test:e2e` trên laptop của owner trước merge.
- Lượt trình duyệt `tests/e2e/connections-google-marketing.spec.ts`, ảnh ở
  `/mnt/project-files/reviews/spec-134-google-marketing/`.

## Kết quả review

Chạy trong container cloud (Node 22, PostgreSQL 16 local); suite đầy đủ trên laptop của owner chạy khi mở PR.

- Unit `test_mcp_google_marketing.py` 29 pass, contract 2 pass, tích hợp Postgres 3 pass, `test_role_connector_policy.py`
  pass (đơn vị `google:ads`…), web `connectorLogo.test.tsx` 4 pass.
- E2E `connections-google-marketing.spec.ts` 3/3 pass. Browser pass và ảnh:
  `/mnt/project-files/reviews/spec-134-google-marketing/README.md`.
- Sửa trong lượt này: `google_ads_create_search_campaign` và `google_ads_update_budget` không bật được (đối số ngân sách
  sinh `exclusiveMinimum`, ngoài tập con schema của cAI) → bỏ bound khỏi schema, kiểm trong server, unit test kiểm mọi
  schema tool với `schema_issues`; tool ngân sách TikTok cùng lỗi, sửa cùng cách. Đơn vị policy của tool Google
  marketing trước đó gộp thành `google:google`/`directory:youtube` → tách thành bốn dịch vụ Google.
- Còn lại cho round 2: smoke sống với tài khoản thật (G7), ghi lại cassette từ API thật, kiểm giả định thu hồi (§2).
