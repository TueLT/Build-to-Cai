# Hướng dẫn — kết nối Facebook Page, Instagram và quảng cáo Meta cho agent (Spec 132)

> **CHƯA CHẠY THỬ VỚI META THẬT.** Test tự động chạy trên Graph giả (`tools/mcp_meta/meta_sim.py`) và cassette theo
> tài liệu Meta (`tools/mcp_meta/cassettes/graph.json`). Các bước dưới đây suy ra từ tài liệu chính thức của Meta
> (Facebook Login for Business, Pages API, Instagram Platform, Marketing API), chưa được kiểm trên một app thật. Tên menu
> của Meta App Dashboard thay đổi theo thời gian. Người chạy đầu tiên sửa lại chỗ khác biệt, chạy smoke sống (mục E) và
> ghi lại cassette.

Ngữ cảnh: [Spec 132](../specs/132-meta-connector.md), [Spec 130](../specs/130-connector-standard.md) (chuẩn connector),
[platform core §18](../implementation/platform-core.md#server-meta-trên-connector-kit-spec-132). Agent gọi Meta **lúc chạy**
qua MCP server `tools/mcp_meta` (cổng 8770); token nằm phía server, không ở cAI. Một server phục vụ hai mục của trang
Kết nối:

| Mục | Dùng cho | Quyền |
| --- | --- | --- |
| `meta-pages` — Facebook Page và Instagram | đọc/đăng bài, bình luận, insight Page và Instagram chuyên nghiệp | `pages_show_list`, `pages_read_engagement`, `read_insights`, `instagram_basic`, `instagram_manage_insights`; ghi: `pages_manage_posts`, `pages_manage_engagement`, `instagram_content_publish`, `instagram_manage_comments` |
| `meta-ads` — Quảng cáo Meta | chiến dịch, nhóm quảng cáo, insight; tạo chiến dịch tạm dừng, bật/tắt, đổi ngân sách | `ads_read`; ghi: `ads_management` |

## Điều cần hiểu trước

- **Mọi lệnh ghi chờ người duyệt.** Hai mục khai `human_approval: true` trong danh mục: đăng bài, trả lời khách, ẩn/xóa,
  tạo/bật chiến dịch, đổi ngân sách luôn hiện thẻ duyệt (nội dung, ai nhìn thấy, khoản chi), kể cả khi Template khai
  `approval: auto`. Chiến dịch mới luôn ở trạng thái tạm dừng.
- **Trần chi tiêu (Spec 135).** Ở Kết nối › tài sản của tài khoản, admin đặt trần một tháng cho từng tài khoản quảng
  cáo: connector từ chối mọi thay đổi có khoản chi cam kết vượt trần (tạo, bật chiến dịch, đổi ngân sách), kể cả khi
  đã duyệt; thẻ duyệt hiện trần. Mỗi thay đổi kiểm riêng; giới hạn tài khoản của chính nền tảng vẫn chặn tổng.
- **Token hệ thống của doanh nghiệp (khuyên dùng).** Facebook Login for Business cấp token của *system user* của doanh
  nghiệp (BISU): không hết hạn, chỉ thấy Page/Instagram/tài khoản quảng cáo doanh nghiệp đã chọn lúc đăng nhập. Token
  người dùng (cấu hình loại "User access token") hết hạn sau khoảng 60 ngày, trang Kết nối báo "Sắp hết hạn" trước 7
  ngày và cần Kết nối lại.
- **Ngắt kết nối không thu hồi phía Meta** (quyền của app gắn với người dùng, dùng chung giữa các org). Muốn gỡ hẳn: trên
  Facebook › Cài đặt › Tích hợp doanh nghiệp, gỡ app.
- Agent thấy mọi tài sản tài khoản đã chọn thấy; quyền cAI (ai chạy được agent nào, agent nào có tool nào) là cổng
  duy nhất phía cAI.

## A. App Meta

### A1. Tạo app

1. Vào [Meta for Developers](https://developers.facebook.com/apps) › **Create app**. Chọn use case quản lý Page /
   Instagram và use case Marketing API (hoặc loại app **Business**), gắn với Business Portfolio của đơn vị vận hành cAI.
2. **App settings › Basic**: ghi lại **App ID** và **App secret**; điền Privacy Policy URL, Terms of Service URL (trang
   chính sách của bước 3), App domain, biểu tượng, danh mục.
3. **App settings › Advanced**: bật **Require App Secret** (server luôn gửi `appsecret_proof`).

### A2. Facebook Login for Business

1. Thêm product **Facebook Login for Business**. **Settings › Valid OAuth Redirect URIs**:
   - máy dev: `http://127.0.0.1:8770/oauth/meta/callback` (app ở chế độ Development cho phép localhost);
   - AWS: `https://<domain>/oauth/meta/callback`.
2. **Configurations › Create configuration** hai lần, mỗi product một cấu hình:
   - "cAI Page và Instagram": loại token **System-user access token** (khuyên dùng) hoặc **User access token**; tài sản
     Page và tài khoản Instagram; quyền ở dòng `meta-pages` của bảng trên.
   - "cAI Quảng cáo": tài sản là tài khoản quảng cáo; quyền ở dòng `meta-ads`.
3. Ghi lại **Configuration ID** của từng cấu hình: `CAI_META_LOGIN_CONFIG_ID` (Page) và `CAI_META_ADS_LOGIN_CONFIG_ID`
   (quảng cáo). Không có config id thì server gửi danh sách `scope` (chỉ hợp với app dev).

### A3. Người dùng thử và quyền nâng cao

- Ở chế độ Development, chỉ người có vai trò trong app (Admin, Developer, Tester) đăng nhập được. Thêm tài khoản thử ở
  **App roles**.
- Để khách hàng thật dùng: **Business Verification** của Business Portfolio, rồi **App Review** xin **Advanced Access**
  cho từng quyền ở bảng trên; bộ hồ sơ (lý do từng quyền, kịch bản quay màn hình, Template demo) ở Spec 136. Danh sách
  việc của owner: `/mnt/project-files/plans/owner-actions/step-6.md`.

## B. Chạy server trên máy dev

1. Token chia sẻ giữa cAI và server, đặt cùng giá trị ở `.env` của cAI:

   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   # .env của cAI
   CAI_META_MCP_SHARED_TOKEN=<giá trị trên>
   ```

2. Biến của server trong `.local/mcp_meta/server.env` (gitignored; server tự đọc, không đi qua `.env` của cAI):

   ```bash
   CAI_META_MCP_SHARED_TOKEN=<cùng giá trị>
   CAI_META_APP_ID=<App ID>
   CAI_META_APP_SECRET=<App secret>
   CAI_META_LOGIN_CONFIG_ID=<config id Page và Instagram>
   CAI_META_ADS_LOGIN_CONFIG_ID=<config id quảng cáo>
   CAI_META_MCP_STORE_KEY=<khóa Fernet: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())">
   # Tùy chọn:
   # CAI_META_MCP_REDIRECT_URI=http://127.0.0.1:8770/oauth/meta/callback
   # CAI_META_MCP_RETURN_URL=http://localhost:5173/connections
   # CAI_META_MCP_ACCOUNTS_FILE=.local/mcp_meta/accounts.enc
   # CAI_META_VIDEO_WAIT_SECONDS=90
   ```

3. `npm run mcp:meta` (hoặc `npm run dev:all`: chạy thêm server Meta khi có token chia sẻ và `CAI_META_APP_ID` hay
   `CAI_META_MCP_FAKE=1`; bỏ bằng `--no-meta`).

Trên AWS: Terraform chạy service `mcp-meta` (:8770), đặt token chia sẻ, redirect và trang trả về; owner điền
`CAI_META_APP_ID`, `CAI_META_APP_SECRET`, `CAI_META_LOGIN_CONFIG_ID`, `CAI_META_ADS_LOGIN_CONFIG_ID` vào secret
`cai-<env>/mcp/mcp-meta` ([bootstrap §7](../deployment/aws/bootstrap.md)).

## C. Kết nối trong Cài đặt › Kết nối

1. Admin org mở **Kết nối**, chọn **Facebook Page và Instagram** › **Kết nối**: trình duyệt sang màn đăng nhập của Meta,
   chọn doanh nghiệp và Page/Instagram, đồng ý, quay về trang Kết nối.
2. Dòng tài khoản hiện nhãn (tên doanh nghiệp với token hệ thống, tên người với token người dùng), sức khỏe và **Xem
   tài sản** (Page, Instagram). **Thêm tài khoản** để nối thêm doanh nghiệp khác; **Đặt làm mặc định** cho tài khoản agent
   dùng khi yêu cầu không nói rõ.
3. Làm lại với **Quảng cáo Meta** (tài sản: tài khoản quảng cáo kèm tiền tệ và trạng thái).
4. Bật tool cho Template ở hộp thoại chọn tool: tool ghi nằm trong nhóm "Cho phép thay đổi", ghi rõ "người duyệt".

## D. Chế độ fake (test, E2E, dev không có app Meta)

`CAI_META_MCP_FAKE=1 npm run mcp:meta` (hoặc `--fake`): Graph giả với doanh nghiệp "Hoa Mai Shop" (Page + Instagram),
người dùng "Trần Minh Anh" (tài khoản quảng cáo VND và USD), màn đồng ý giả (chọn danh tính, "chỉ quyền đọc", "Từ
chối"). Không gọi Meta; bị chặn khi `CAI_ENV=production`. Stack E2E (`npm run test:e2e`) chạy sẵn server này ở cổng
`CAI_E2E_META_PORT` (mặc định 8770).

## E. Smoke sống (D5)

Sau khi có app và tài sản canary (Page thử, tài khoản quảng cáo thử):

```bash
export CAI_SMOKE_ORG=<org id đã kết nối>
export CAI_SMOKE_URL_META_PAGES=http://127.0.0.1:8770/mcp CAI_SMOKE_TOKEN_META_PAGES=<token chia sẻ>
export CAI_SMOKE_URL_META_ADS=http://127.0.0.1:8770/mcp CAI_SMOKE_TOKEN_META_ADS=<token chia sẻ>
npm run connectors:smoke -- --connector meta-pages --report .local/smoke-meta-pages.json
npm run connectors:smoke -- --connector meta-ads --report .local/smoke-meta-ads.json
```

`meta-pages` đăng một bài **ẩn** (`published: false`) trên Page đầu tiên rồi xóa ngay; `meta-ads` kiểm hợp lệ một chiến
dịch tạm dừng bằng `validate_only` (Meta không tạo gì, không chi tiền). Thiếu biến thì báo `skipped`, exit 0.

## Kiểm tra nhanh khi lỗi

| Thấy | Nguyên nhân thường gặp | Làm |
| --- | --- | --- |
| Trang Kết nối báo máy chủ không truy cập được | server chưa chạy, sai token chia sẻ | `npm run mcp:meta`, so `CAI_META_MCP_SHARED_TOKEN` hai phía |
| Màn Meta báo URL chuyển hướng không hợp lệ | redirect chưa khai ở Login for Business | thêm đúng `.../oauth/meta/callback` (A2) |
| "Thiếu quyền" trên dòng tài khoản | cấu hình đăng nhập thiếu quyền ghi, hoặc người dùng bỏ chọn | sửa cấu hình (A2), Kết nối lại |
| "Cần đăng nhập lại" | token bị thu hồi, mật khẩu đổi, token người dùng hết hạn | Kết nối lại đúng tài khoản đó |
| Tool trả `permission_denied` khi đăng bài | tài khoản không có quyền trên Page/tài khoản quảng cáo đó | cấp quyền trong Business Settings, Kết nối lại |
| Tool trả `rate_limited` | giới hạn của Meta (Business Use Case) hoặc quota Instagram 100 bài/24 giờ | chờ `retry_after` |
| Reels trả `provider_unavailable` | Instagram xử lý video lâu hơn `CAI_META_VIDEO_WAIT_SECONDS` | đề xuất đăng lại sau ít phút; không có gì đã đăng |
