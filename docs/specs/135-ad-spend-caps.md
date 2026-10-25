# SPEC 135 — Trần chi tiêu quảng cáo theo tài khoản quảng cáo

- Trạng thái: **Approved** — quyết định theo ủy quyền thường trực của owner ngày 21/10/2026 ("Approve everything for me
  while executing the plan"; decided under the owner's standing approval of 21/10). Bản tối thiểu theo plan v3 (owner
  22/10: "focus on a viable product first"): một trần tháng cho mỗi tài khoản quảng cáo, connector server tự chặn.
- Issue/PR: PR "Trần chi tiêu quảng cáo" (bước 6)
- Owner và nhóm phối hợp: BE (connector kit, giao thức quản trị, gateway MCP), FE (trang Kết nối, thẻ duyệt), bước 8
  (giao diện Kết nối)
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, ủy quyền 21/10/2026
- Quyết định nền: [Spec 130](130-connector-standard.md) và [ADR 024](../decisions/024-connector-standard.md) (chuẩn
  connector, sổ chống trùng, mã lỗi); [Spec 132](132-meta-connector.md) §4 (khối `spend` của bản xem trước, chung cho
  Meta, TikTok, Google Ads); [Spec 133](133-tiktok-connector.md), [Spec 134](134-google-marketing-connector.md).
- Kế hoạch: `/mnt/project-files/plans/cai-production-plan.md` bước 6 ("spend caps per ad account"); luật B3 (không chi
  tiền khi chưa có người duyệt).

## Bối cảnh

Mọi lệnh chi tiền của agent (tạo chiến dịch, bật chiến dịch, đổi ngân sách) đã phải qua người duyệt (B3) và thẻ duyệt
nêu khoản chi theo tiền tệ của tài khoản (Spec 132 §4). Người duyệt vẫn có thể bấm nhầm một ngân sách thừa ba số 0, hoặc
không phải người giữ ngân sách của công ty. Chủ doanh nghiệp cần một con số: "agent không được cam kết quá X một tháng
trên tài khoản quảng cáo này", đặt một lần, áp cho mọi đề xuất.

Nền tảng quảng cáo đã có giới hạn của riêng mình, đều tính **tổng** đã chi và **dừng quảng cáo khi chạm** (không chặn lúc
đặt ngân sách):

- **Meta**: *account spending limit* là trần trọn đời trên tổng chi của mọi chiến dịch trong tài khoản quảng cáo; chạm
  trần thì mọi chiến dịch ngừng chi; sửa, bỏ hoặc đặt lại số đã chi được. *Campaign spending limit* là trần tổng của một
  chiến dịch, không theo tháng ([Jon Loomer](https://www.jonloomer.com/campaign-spending-limits-account-spending-limits-daily-spending-limits/)).
  Connector Meta đã đọc trần này (`account_spend_cap`) và số đã chi (`amount_spent`) vào bản xem trước.
- **TikTok**: Budget Manager đặt trần một lần, theo tháng hoặc theo ngày cho từng tài khoản quảng cáo; chi chạm trần thì
  quảng cáo của tài khoản tạm dừng; ad credit không tính vào trần
  ([TikTok Ads help](https://ads.tiktok.com/help/article/how-to-use-budget-manager)).
- **Google Ads**: không có trần tài khoản kiểu trên; một ngày có thể chi tới 2 lần ngân sách trung bình ngày, cả tháng
  không quá 30,4 lần ([overdelivery](https://support.google.com/google-ads/answer/1704443)). Account budget (hóa đơn
  hàng tháng) chỉ có với tài khoản thanh toán bằng hóa đơn.

Các giới hạn này nằm ngoài cAI, mỗi nền tảng một kiểu, và chỉ dừng sau khi đã chi. Trần của cAI chặn **trước khi gửi**,
cùng một kiểu cho cả ba nền tảng, dựa trên con số người duyệt nhìn thấy.

## Mục tiêu

1. Admin của org đặt trần chi tiêu một tháng cho từng tài khoản quảng cáo (ad account Meta, nhà quảng cáo TikTok, tài
   khoản Google Ads) ngay trên dòng tài sản ở trang Kết nối; bỏ trần được; mỗi lần đặt có audit.
2. Lệnh ghi có khoản chi cam kết vượt trần bị connector server từ chối trước khi gọi nền tảng (`spend_cap_exceeded`),
   kể cả khi người duyệt đã duyệt.
3. Thẻ duyệt hiện trần cạnh khoản chi; đề xuất vượt trần có câu giải thích ("duyệt sẽ không chạy được") thay vì mã kỹ
   thuật. Effect bị từ chối thất bại với đúng lý do đó.
4. Agent nhận mã và lời giải thích có số tiền để tự giảm ngân sách hoặc báo người dùng nhờ admin nâng trần.

## Ngoài phạm vi

- Cộng dồn mọi chiến dịch của tài khoản (trần tổng theo tháng): cần đọc mọi ngân sách đang chạy mỗi lần ghi, mỗi nền
  tảng một cách; giới hạn của chính nền tảng vẫn chặn tổng. Ghi ở Hướng mở rộng.
- Quy đổi tiền tệ: trần theo tiền tệ của tài khoản quảng cáo, không đổi tỷ giá.
- Trần theo agent, theo người duyệt, theo chiến dịch; trần ở mức org cho nhiều tài khoản.
- Đặt giới hạn của chính nền tảng qua API (Meta `spend_cap`, TikTok Budget Manager): không có quyền ghi tài khoản thanh
  toán, và là thao tác của chủ tài khoản.
- Lưu trần trong DB của cAI (migration): không cần cho bản này (§1).

## Phạm vi file/module

| File | Thay đổi |
| --- | --- |
| `tools/connector_kit/spend.py` | mới: kho trần, khoản cam kết, kiểm vượt, gắn trần vào bản xem trước |
| `tools/connector_kit/app.py` | `previews` dùng chung; kiểm trần lúc ghi (trong sổ chống trùng); `GET/POST /admin/spend-caps`; `monthly_cap` ở `/admin/assets` |
| `tools/connector_kit/errors.py` | mã `spend_cap_exceeded` |
| `backend/integrations/mcp_account.py` | `set_spend_cap`; giữ `monthly_cap` của tài sản |
| `backend/integrations/mcp_gateway.py`, `backend/harness/runtime/types.py` | mã `spend_cap_exceeded` đi thẳng thành lỗi tool (thất bại chắc chắn, không `unconfirmed`) |
| `backend/task_services/connectors.py`, `backend/api/connectors.py`, `backend/api/schemas/connectors.py` | `PUT /api/v1/connectors/{id}/spend-caps/{ad_account_id}`, audit `connector.spend_cap_set` |
| `backend/api/schemas/views.py`, `backend/task_services/platform.py` | `ToolWriteSpendView.cai_monthly_cap` |
| `apps/web/src/components/workspace/ConnectedAccounts.tsx` | ô trần trên dòng tài khoản quảng cáo |
| `apps/web/src/components/workspace/ApprovalPanel.tsx` | dòng trần trong khối khoản chi, câu "vượt trần", lý do thất bại |
| `apps/web/src/i18n/locales/{vi,en}.ts` | chữ của hai màn |

## Thiết kế

```mermaid
flowchart LR
  admin["Admin<br/>trang Kết nối"] -->|"PUT spend-caps"| api["cAI API<br/>connector.manage + audit"]
  api -->|"POST /admin/spend-caps"| kit["Connector server<br/>(connector kit)"]
  kit --> vault[("Kho token<br/>product/org/spend-caps")]
  agent["Agent đề xuất<br/>lệnh chi tiền"] --> prev["preview_write"]
  prev --> kit
  kit -->|"spend + cai_monthly_cap + blocked"| card["Thẻ duyệt"]
  card -->|"người duyệt duyệt"| gw["Gateway MCP<br/>effect"]
  gw -->|"tools/call"| kit
  kit -->|"vượt trần: spend_cap_exceeded<br/>không gọi nền tảng"| gw
  kit -->|"trong trần"| platform["Meta / TikTok / Google Ads"]
```

### §1 Trần nằm ở connector server

Trần lưu trong kho token của server (`<product>/<org>/spend-caps`, một bản ghi `{"caps": {ad_account_id: {monthly_cap,
currency, updated_at}}}`), cạnh tài khoản của org:

- Server là nơi duy nhất thấy đối số thật lúc ghi và gọi nền tảng, nên chặn ở đây đúng cả khi effect đến từ đường khác
  (replay, worker khác). cAI không giữ bản sao để khỏi lệch.
- Cùng vòng đời với dữ liệu của org ở server: `forget-org` (Spec 113) xóa cả trần.
- Không migration; khi cần trần tổng hoặc báo cáo chi theo org, chuyển bản ghi sang DB của cAI mà không đổi giao thức.
- Trần theo **tài sản** (id tài khoản quảng cáo phía nền tảng), không theo tài khoản đăng nhập: ngắt rồi kết nối lại,
  hay hai người cùng quản lý một tài khoản quảng cáo, vẫn một trần.
- `SecretsManagerVault` cache đọc 30 giây: replica khác thấy trần mới chậm tối đa chừng đó.

### §2 Đặt trần

`POST /admin/spend-caps` `{ad_account_id, monthly_cap}` (bearer + `X-Cai-Org-Id` + `X-Cai-Connector-Id`):

- `ad_account_id` phải là tài sản có tiền tệ trong bản tài sản đã lưu của một tài khoản org của product (lúc kết nối và
  mỗi lần mở danh sách tài sản); tiền tệ của trần lấy từ tài sản, không tin body. Không thấy → 404 `asset_not_found`.
- `monthly_cap`: số > 0, ≤ 10^12, đơn vị chính của tiền tệ (như `spend`); `null` hoặc 0 = bỏ trần. Sai → 400
  `invalid_cap`. Tối đa 200 trần mỗi connector của org.
- `GET /admin/spend-caps` liệt kê; `/admin/assets` gắn `monthly_cap` vào tài sản có trần.

cAI: `PUT /api/v1/connectors/{connector_id}/spend-caps/{ad_account_id}` `{"monthly_cap": number | null}`, quyền
`connector.manage` như các thao tác tài khoản khác, audit `connector.spend_cap_set` (resource `connector_asset`, digest
có số tiền). Trả `{connector_id, ad_account_id, monthly_cap, currency}`.

### §3 Khoản cam kết và kiểm trần

Khoản cam kết một tháng đọc từ khối `spend` của bản xem trước (Spec 132 §4), đúng số người duyệt thấy:
`monthly_max` (connector đã tính: ngân sách ngày × 30,4 hoặc ngân sách trọn đời), không có thì `lifetime_budget`, không
có thì `daily_budget` × 30,4. Không có số nào (vd. Meta bật chiến dịch có ngân sách ở nhóm quảng cáo) → không kiểm.

- Vượt khi khoản cam kết > trần. Tiền tệ của khối khác tiền tệ của trần → cũng chặn (không quy đổi).
- Áp cho **mỗi thay đổi**: tạo chiến dịch (ngân sách mới), bật chiến dịch (ngân sách hiện tại), đổi ngân sách (mức mới).
  Tạm dừng không có khoản chi nên không bị chặn.
- **Lúc xem trước:** bản xem trước có `spend` của tài khoản có trần thì thêm `spend.cai_monthly_cap`; vượt thì thêm
  `blocked: {code: spend_cap_exceeded, message}` (không ghi đè `blocked` sẵn có).
- **Lúc ghi:** org có trần cho product → kit dựng lại bản xem trước của tool (đọc trạng thái hiện tại ở nền tảng) và từ
  chối khi vượt, trước khi gọi nền tảng. Org không có trần: không đọc thêm gì. Kiểm nằm **trong** sổ chống trùng: lệnh
  đã chạy xong rồi gửi lại cùng key vẫn trả kết quả cũ dù trần đã hạ; lệnh bị từ chối giải phóng slot nên admin nâng
  trần xong, cùng effect chạy được. Dựng lại bản xem trước lỗi bất ngờ → `provider_error` (chưa gửi gì, slot giải
  phóng, không thành `outcome_unknown`).
- Lỗi: `spend_cap_exceeded`, message có khoản cam kết và trần theo kiểu Việt Nam (`9.120.000 VND`), `details`
  `{ad_account_id, monthly_cap, currency, commitment}`.

### §4 Thẻ duyệt và effect

- Khối "Khoản chi nếu duyệt" thêm dòng "Trần chi tiêu admin đặt: 5.000.000 ₫ một tháng".
- `blocked.code = spend_cap_exceeded`: câu đỏ "Vượt trần chi tiêu admin đặt (…): duyệt sẽ không chạy được. Giảm ngân
  sách, hoặc nhờ admin nâng trần ở Kết nối." Nút duyệt vẫn bấm được: admin có thể nâng trần trước khi duyệt, và server
  mới là nơi chặn.
- Gateway giữ mã `spend_cap_exceeded` (không gộp thành `tool_error`), coi là thất bại chắc chắn (không `unconfirmed`);
  lời giải thích của server đi trong `limitations` cho model. Effect `failed` với `failure_code = spend_cap_exceeded`;
  thẻ duyệt nói "Máy chủ connector từ chối vì khoản chi vượt trần…; không có gì được gửi tới nền tảng quảng cáo".

### §5 Trang Kết nối

Dòng tài sản có tiền tệ (tài khoản quảng cáo; trừ tài khoản người quản lý Google Ads, không chạy chiến dịch) của tài
khoản org có dòng "Chưa đặt trần chi tiêu" / "Trần chi tiêu: 5.000.000 ₫ một tháng" và nút "Đặt trần chi tiêu" / "Đổi".
Sửa ngay trong dòng: ô số (nhận `5.000.000`, `5,000,000`, `5 000 000`, `25,50`), dòng xem lại số đã hiểu theo tiền tệ,
giải thích một câu (mỗi thay đổi kiểm riêng; giới hạn của nền tảng vẫn chặn tổng), Lưu / Bỏ trần / Hủy, lỗi hiện ngay
dưới ô. Hẹp như điện thoại thì xuống dòng, không tràn ngang.

### §6 Test

- `backend/tests/unit/test_connector_spend_caps.py`: quy tắc khoản cam kết, tiền tệ khác, trần sai; server thật trên
  Google Ads giả (đặt trần chỉ cho tài sản đã tải, tiền tệ theo tài sản, org/product khác không thấy, xem trước có trần
  và `blocked`, lệnh vượt bị từ chối không gọi Google, slot giải phóng, gửi lại sau khi hạ trần vẫn replay, bật/đổi ngân
  sách theo trần, tạm dừng không bị chặn, bản xem trước lỗi lúc ghi không khóa slot, `forget-org` xóa trần), Meta (bật,
  đổi ngân sách) và TikTok (tạo chiến dịch);
  bộ chuẩn hóa bản xem trước giữ `cai_monthly_cap`.
- `test_mcp_write_tools.py`: gateway giữ mã `spend_cap_exceeded`, không `unconfirmed`, lời server trong limitations.
- `test_connectors_google_marketing.py` (PostgreSQL + HTTP): `PUT …/spend-caps/…`, tài sản có `monthly_cap`, 422 khi
  sai, 404 khi không phải tài sản, 403 với member, audit.
- Web: `ConnectionsView.test.tsx` (đặt, đổi, bỏ trần; Page không có ô trần), `ConnectedAccounts.test.tsx`
  (`parseAmount`), `ApprovalPanel.test.tsx` (dòng trần, câu vượt trần không có mã kỹ thuật).
- E2E `connections-google-marketing.spec.ts`: admin đặt trần trên dòng tài sản, tải lại vẫn thấy, điện thoại tối;
  chiến dịch vượt trần → thẻ duyệt hiện trần và câu vượt trần → duyệt → "Gọi tool thất bại" với lý do trần, không có lần
  ghi thành công mới.

## Dependency và contract

- Giao thức quản trị v2 thêm `GET/POST /admin/spend-caps` và `monthly_cap` (số) trong tài sản. Server cũ không có route:
  cAI trả 404 "chưa hỗ trợ trần chi tiêu".
- API: `PUT /api/v1/connectors/{connector_id}/spend-caps/{ad_account_id}`, `SpendCapCommand`, `ConnectorSpendCapView`,
  `ConnectorAssetView.monthly_cap`, `ToolWriteSpendView.cai_monthly_cap`; `contracts/openapi.json` và
  `apps/web/src/api/schema.d.ts` sinh lại.
- Mã lỗi: `spend_cap_exceeded` (kit, `ToolCallError.code`, `failure_code` của effect).
- Không migration.

## Acceptance criteria

1. Admin đặt, đổi, bỏ trần cho một tài khoản quảng cáo trên trang Kết nối; trần còn sau khi tải lại; có audit.
2. Đặt trần cho id không phải tài sản đã tải của org bị từ chối; member thường không đặt được.
3. Bản xem trước của lệnh chi tiền trên tài khoản có trần có `cai_monthly_cap`; vượt thì có `blocked`
   `spend_cap_exceeded`; thẻ duyệt hiện câu giải thích.
4. Lệnh vượt trần bị từ chối trước khi gọi nền tảng, kể cả sau khi duyệt; effect `failed` với lý do trần.
5. Lệnh trong trần, tạm dừng, và org không có trần chạy như trước (không đọc thêm).

## Verification

`uv run pytest tests/unit/test_connector_spend_caps.py tests/unit/test_mcp_write_tools.py`,
`tests/integration/test_connectors_google_marketing.py` (cần PostgreSQL), web Vitest, E2E
`npx playwright test tests/e2e/connections-google-marketing.spec.ts`. Browser pass:
`/mnt/project-files/reviews/spec-135-spend-caps/`.

## Hướng mở rộng

- Trần tổng theo tháng của tài khoản: cộng ngân sách đang chạy (đọc từ nền tảng, hoặc sổ chi do cAI ghi) cộng thay đổi
  mới; cần định nghĩa rõ "tháng" theo múi giờ tài khoản và cách tính ngân sách trọn đời trải nhiều tháng.
- Trần theo agent hoặc theo Template; cảnh báo khi gần trần.
- Đưa trần vào DB của cAI nếu cần báo cáo chi theo org.

## Kết quả review

Chạy local trên main `dde42e3` (sau #298), không dùng GitHub Actions:

- Container (Linux, PostgreSQL 16): `npm run build` ok; `npm run test:api` 3504 passed; `npm run test:db` 1912 passed;
  `npm test` (web) 1178 passed; E2E connector `tests/e2e/connect*.spec.ts` 13/13.
- `tests/e2e/connections-google-marketing.spec.ts` viết chữ giao diện qua `t()`/`tKey()`/`tPattern()`; chạy 5/5 ở cả
  bốn project hành trình (vi/en × desktop/điện thoại).
- Lượt trình duyệt (Chromium, server Google marketing fake): admin đặt trần 5.000.000 ₫ một tháng cho tài khoản Google
  Ads, sửa lại (ô điền sẵn theo nhóm nghìn của ngôn ngữ), điện thoại + giao diện tối; thẻ duyệt đổi ngân sách vượt trần
  hiện cảnh báo, duyệt xong server từ chối `spend_cap_exceeded` và tác vụ kết thúc `failed`. Ảnh:
  `/mnt/project-files/reviews/spec-135-spend-caps/`.
- Full suite trên laptop của owner: ghi ở comment của PR.
