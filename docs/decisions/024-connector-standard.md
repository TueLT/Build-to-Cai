# ADR 024 — Chuẩn connector: kit dùng chung, nhiều tài khoản, token trong Secrets Manager, không gửi lại lệnh ghi

- Trạng thái: Accepted — quyết định theo ủy quyền thường trực của owner ngày 21/10/2026 ("Approve everything for me
  while executing the plan"; decided under the owner's standing approval of 21/10)
- Ngày soạn: 21/10/2026
- Decision owner: Project Lead
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, ủy quyền 21/10/2026
- Spec liên quan: [Spec 130](../specs/130-connector-standard.md); [Spec 018](../specs/018-google-connector-org-oauth.md);
  [Spec 022](../specs/022-mcp-write-tools-and-connector-limits.md); [ADR 011](011-tool-platform-and-connector-framework.md);
  [ADR 017](017-derived-effect-approval.md)

## Bối cảnh

- Owner (21/10/2026): use case chính là đội agent marketing số cho doanh nghiệp nhỏ (B2B), kênh Meta + TikTok + Google;
  hạ tầng mới trên AWS; mọi phần không cần owner thao tác phải đạt chất lượng production.
- cAI có một connector OAuth (`tools/mcp_google`): một tài khoản mỗi org/người, token trong file Fernet, state OAuth trong
  bộ nhớ, không backoff, lỗi sau khi gửi lệnh ghi thành `failed`. Bước 6 thêm ít nhất bốn server mới (Meta, TikTok,
  Google marketing, cùng Google hiện có); không có chuẩn chung thì mỗi server lặp lại phần khó nhất.
- Ràng buộc: connector là MCP server riêng (ADR 011); mọi lệnh ghi đi qua cổng effect (ADR 017); token nhà cung cấp không
  vào DB của cAI; không gửi gì tới nhà cung cấp thật trong round 1 (chưa có app).

## Phương án

Nguồn tham khảo:

- Nền tảng tích hợp: Nango (connection theo end user, làm mới token, webhook) <https://docs.nango.dev/>; Pipedream Connect
  (nhiều account mỗi external user) <https://pipedream.com/docs/connect>; Composio (connected accounts, nhiều tài khoản
  mỗi user) <https://docs.composio.dev/>.
- OAuth: RFC 9700 (OAuth 2.0 Security BCP: PKCE, state chống CSRF, redirect URI chính xác)
  <https://datatracker.ietf.org/doc/html/rfc9700>; RFC 7636 (PKCE); RFC 7009 (thu hồi token); Google OAuth best practices
  (lưu token an toàn, xử lý token bị thu hồi, xin scope tăng dần)
  <https://developers.google.com/identity/protocols/oauth2/resources/best-practices>.
- Lưu secret: AWS Secrets Manager (64 KB mỗi secret; 0,40 USD/secret/tháng + 0,05 USD/10.000 lời gọi)
  <https://docs.aws.amazon.com/secretsmanager/latest/userguide/reference_limits.html>,
  <https://aws.amazon.com/secrets-manager/pricing/>; mã hóa phong bì KMS
  <https://docs.aws.amazon.com/kms/latest/developerguide/kms-cryptography.html>.
- Retry: AWS Architecture Blog, "Exponential Backoff And Jitter"
  <https://aws.amazon.com/blogs/architecture/exponential-backoff-and-jitter/>; giới hạn tốc độ Meta
  <https://developers.facebook.com/docs/graph-api/overview/rate-limiting/>; quota Google Ads
  <https://developers.google.com/google-ads/api/docs/best-practices/quotas>; giới hạn TikTok
  <https://developers.tiktok.com/doc/tiktok-api-v2-rate-limit>.
- Idempotency: Stripe <https://docs.stripe.com/api/idempotent_requests>; IETF draft `Idempotency-Key`
  <https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/>.
- Test bằng bản ghi: VCR.py <https://vcrpy.readthedocs.io/>; contract test Pact <https://docs.pact.io/>.

| Câu hỏi | Phương án | Kết quả |
| --- | --- | --- |
| Ai giữ OAuth và token | Dịch vụ ngoài (Nango Cloud, Composio, Pipedream) | Bác bỏ: token khách hàng nằm ở bên thứ ba, thêm hợp đồng xử lý dữ liệu, không gắn được với cổng duyệt effect và sổ chống trùng của ta; phí theo số connection |
| | Nango tự host | Bác bỏ cho round 1: thêm một hệ thống chạy riêng (DB, worker) cho bốn nhà cung cấp; vẫn phải tự viết action |
| | **Kit trong repo, mỗi server dùng chung** | Chọn |
| Lưu token ở production | File Fernet trên EFS | Bác bỏ: một task mỗi lúc, không audit theo bản ghi, xoay khóa thủ công |
| | Bảng DB mã hóa phong bì KMS | Giữ làm đường mở rộng (chi phí gần như bằng 0 khi có hàng nghìn tài khoản) |
| | **Secrets Manager, mỗi tài khoản một secret** | Chọn: đúng kế hoạch; IAM theo tiền tố, CloudTrail mỗi lần đọc, KMS, xóa thật khi xóa org |
| | Secrets Manager, một secret mỗi org | Bác bỏ: ghi đồng thời hai tài khoản cùng org đè nhau |
| State OAuth | Lưu phía server (Redis/DB) | Bác bỏ: thêm phụ thuộc cho dữ liệu sống 10 phút |
| | **State tự mang (Fernet, khóa chung, hạn 10 phút)** | Chọn |
| Lệnh ghi lỗi sau khi gửi | Retry với idempotency key của nhà cung cấp | Chỉ dùng khi nhà cung cấp hỗ trợ (`retry_safe`); Meta/TikTok/YouTube không hỗ trợ cho đăng bài |
| | **Không gửi lại; `outcome_unknown` → effect `unconfirmed`** | Chọn |
| Test | Gọi sandbox thật trong CI | Bác bỏ: cần app đã duyệt, chậm, không tất định |
| | **Simulator (fake) + cassette + smoke sống chỉ khi có credential** | Chọn |

## Quyết định

- **D1 — Kit dùng chung** `tools/connector_kit`: mỗi connector là MCP server riêng dựng bằng `ConnectorApp`; adapter nhà
  cung cấp theo giao thức `OAuthProvider`; HTTP qua `ProviderClient`. Kit không phải package phát hành; server import
  trực tiếp từ `tools/`.
- **D2 — Mô hình tài khoản**: nhiều tài khoản cho mỗi (product, org[, người]); tối đa 10 mặc định; một tài khoản mặc
  định; `account_id` = 16 ký tự hex của sha256(product:id nhà cung cấp); tool nhận đối số `account`.
- **D3 — Kho token**: Secrets Manager mỗi tài khoản một secret ở staging/production (`CAI_ENV=production` bắt buộc);
  file Fernet chỉ cho máy dev; giao thức `TokenVault` để thay backend. Khi số tài khoản làm chi phí đáng kể (khoảng
  2.000 secret ≈ 800 USD/tháng), chuyển sang bảng DB mã hóa phong bì KMS bằng một backend `TokenVault` mới, không đổi
  connector.
- **D4 — State OAuth tự mang**, ký bằng `CAI_CONNECTOR_STATE_KEY` chung mọi replica; callback theo đường
  `/oauth/<slug>/callback` của từng server.
- **D5 — Không bao giờ gửi lại lệnh ghi đã gửi**: retry lệnh ghi chỉ khi chắc chắn chưa tới nhà cung cấp (lỗi kết nối,
  429, tín hiệu giới hạn) hoặc khi lệnh `retry_safe`; còn lại `outcome_unknown`, cAI đặt effect `unconfirmed`. Sổ chống
  trùng phía server theo `effect_key` là lớp thứ hai (bộ nhớ hoặc PostgreSQL riêng của connector).
- **D6 — Sức khỏe tính từ tín hiệu đã ghi** (kết quả làm mới, lỗi, giới hạn, hạn token, scope), không có job thăm dò nền;
  hành động gợi ý `reconnect` / `grant_write`.
- **D7 — Test**: simulator chạy đúng code adapter; cassette lọc secret; smoke sống (D5 của kế hoạch) chỉ chạy khi có
  biến credential và luôn dùng thao tác ghi an toàn.
- **D8 — Mạng**: server chỉ nghe loopback trừ khi đặt `CAI_MCP_ALLOWED_HOSTS` (khi đó bật chống DNS rebinding đúng các
  host đó); cAI gọi endpoint mạng riêng chỉ với mục danh mục `internal: true`.

ADR này không quyết định connector cụ thể (Spec 131–134), trần chi tiêu (Spec 135) hay giao diện cuối của màn Kết nối
(bước 8).

## Lý do và hệ quả

- Tự giữ token và cổng ghi: dữ liệu khách hàng B2B nằm trong tài khoản AWS của ta; mọi lệnh ghi đi cùng một cổng duyệt,
  sổ chống trùng và audit. Đổi lại, ta tự bảo trì adapter cho từng phiên bản API (Meta và Google Ads đổi phiên bản theo
  lịch; phiên bản là biến cấu hình).
- Secrets Manager mỗi tài khoản: IAM hẹp theo tiền tố `cai/<env>/connectors/`, CloudTrail theo bản ghi, xóa thật khi
  xóa org; cache 30 giây giữ số lời gọi thấp. Chi phí tăng tuyến tính theo số tài khoản (D3 ghi đường mở rộng).
- Không gửi lại lệnh ghi: một bài đăng trùng hay một chiến dịch tạo hai lần là lỗi khách hàng thấy ngay và có thể tốn
  tiền; `unconfirmed` bắt con người đối soát, đổi lấy một ít thao tác tay khi mạng chập chờn.
- Retry đọc có trần 20 giây: agent không treo lâu; giới hạn dài trả `rate_limited` kèm `retry_after`.
- Kiểm chứng: test đơn vị kit (simulator, moto cho Secrets Manager), test PostgreSQL cho sổ chống trùng; mỗi connector
  có test hợp đồng riêng; smoke sống ở round 2.
- Phân tích để review (không phải yêu cầu của owner): giới hạn 10 tài khoản mỗi product; ngưỡng 20 giây; hạn state 10
  phút; giữ sổ 7 ngày.

## Quan hệ với quyết định khác

- Bổ sung ADR 011 (connector = MCP server riêng, danh mục) và Spec 018 (giao thức `/admin/oauth/*`, giữ tương thích).
- Dựa trên ADR 017: annotation MCP của tool quyết định đường duyệt; kit cung cấp hằng annotation chuẩn.
- Spec 131 (Google) áp dụng ADR này cho `tools/mcp_google`.
