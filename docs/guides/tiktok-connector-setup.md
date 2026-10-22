# Hướng dẫn — kết nối TikTok và quảng cáo TikTok cho agent (Spec 133)

> **CHƯA CHẠY THỬ VỚI TIKTOK THẬT.** Test tự động chạy trên TikTok giả (`tools/mcp_tiktok/tiktok_sim.py`) và cassette
> theo tài liệu TikTok (`tools/mcp_tiktok/cassettes/tiktok.json`). Các bước dưới đây suy ra từ tài liệu chính thức (Login
> Kit, Content Posting API, Display API, TikTok API for Business), chưa được kiểm trên một app thật. Tên menu của hai
> cổng developer thay đổi theo thời gian. Người chạy đầu tiên sửa lại chỗ khác biệt, chạy smoke sống (mục E) và ghi lại
> cassette.

Ngữ cảnh: [Spec 133](../specs/133-tiktok-connector.md), [Spec 130](../specs/130-connector-standard.md) (chuẩn connector),
[platform core §18](../implementation/platform-core.md#server-tiktok-trên-connector-kit-spec-133). Agent gọi TikTok **lúc
chạy** qua MCP server `tools/mcp_tiktok` (cổng 8771); token nằm phía server, không ở cAI. Một server phục vụ hai mục của
trang Kết nối, mỗi mục một app TikTok riêng:

| Mục | App | Dùng cho | Quyền |
| --- | --- | --- | --- |
| `tiktok-content` — TikTok | TikTok for Developers (Login Kit + Content Posting API) | hồ sơ, video và số liệu; đăng video, bài ảnh; gửi bản nháp | `user.info.basic`, `user.info.profile`, `user.info.stats`, `video.list`; ghi: `video.publish`, `video.upload` |
| `tiktok-ads` — Quảng cáo TikTok | TikTok API for Business (Marketing API) | nhà quảng cáo, chiến dịch, nhóm quảng cáo, báo cáo; tạo chiến dịch tắt, bật/tắt, đổi ngân sách | quyền Ad Account Management, Campaign Management, Reporting của app |

## Điều cần hiểu trước

- **Mọi lệnh ghi chờ người duyệt.** Hai mục khai `human_approval: true`: đăng bài, gửi bản nháp, tạo/bật chiến dịch, đổi
  ngân sách luôn hiện thẻ duyệt (tài khoản sẽ đăng, quyền riêng tư, link nội dung, nhãn quảng bá, khoản chi), kể cả khi
  Template khai `approval: auto`. Chiến dịch mới luôn ở trạng thái tắt.
- **Trần chi tiêu (Spec 135).** Ở Kết nối › tài sản của tài khoản, admin đặt trần một tháng cho từng tài khoản quảng
  cáo: connector từ chối mọi thay đổi có khoản chi cam kết vượt trần (tạo, bật chiến dịch, đổi ngân sách), kể cả khi
  đã duyệt; thẻ duyệt hiện trần. Mỗi thay đổi kiểm riêng; giới hạn tài khoản của chính nền tảng vẫn chặn tổng.
- **App chưa qua audit chỉ đăng được bài riêng tư.** TikTok giới hạn app mới: mọi bài đăng qua API là `SELF_ONLY` (chỉ
  mình tôi) và chỉ lên tài khoản đặt riêng tư, số người dùng đăng bài mỗi ngày có trần thấp. Thẻ duyệt chặn sẵn lệnh
  công khai khi `CAI_TIKTOK_APP_AUDITED` chưa bật. Gửi bản nháp vào hộp thư không cần audit.
- **Video từ URL bất kỳ hoặc URL đã xác minh.** Với URL thường, server tải video về (chỉ https công khai, không theo
  chuyển hướng, tối đa `CAI_TIKTOK_MAX_VIDEO_MB`, mặc định 250 MB) rồi đẩy lên TikTok theo đoạn. Với URL thuộc tiền tố đã
  xác minh trong app (`CAI_TIKTOK_VERIFIED_URL_PREFIXES`), TikTok tự kéo file, không giới hạn kích thước phía cAI. Bài
  ảnh bắt buộc URL đã xác minh.
- **Token.** Login Kit: access token 24 giờ, server tự làm mới bằng refresh token 365 ngày; trang Kết nối báo "Sắp hết
  hạn" trước 14 ngày. TikTok for Business: token dài hạn không hết hạn cho tới khi bị thu hồi.
- **Ngắt kết nối thu hồi phía TikTok** cho cả hai mục.

## A. App TikTok

### A1. TikTok for Developers (mục `tiktok-content`)

1. Vào [TikTok for Developers](https://developers.tiktok.com/apps) › **Manage apps › Connect an app** bằng tài khoản
   developer của đơn vị vận hành cAI. Điền tên, biểu tượng, danh mục, mô tả, Terms of Service URL, Privacy Policy URL
   (trang chính sách của bước 3), nền tảng **Web** và website URL.
2. Thêm product **Login Kit**: Redirect URI
   - máy dev: `http://127.0.0.1:8771/oauth/tiktok/callback` (nếu cổng không nhận http/localhost, dùng một domain https
     trỏ về máy dev);
   - AWS: `https://<domain>/oauth/tiktok/callback`.
3. Thêm product **Content Posting API**, bật **Direct Post**. Ở **Scopes**, thêm `user.info.basic`, `user.info.profile`,
   `user.info.stats`, `video.list`, `video.publish`, `video.upload`.
4. Tùy chọn (khuyên dùng): **URL properties** › xác minh domain hoặc tiền tố URL nơi doanh nghiệp để video/ảnh (ví dụ
   `https://media.<domain>/tiktok/`), rồi đặt `CAI_TIKTOK_VERIFIED_URL_PREFIXES` đúng các tiền tố đó.
5. Ghi lại **Client key** và **Client secret**, gửi app đi review. Trong lúc chờ, thêm tài khoản thử ở **Sandbox** (Target
   users) để đăng nhập.
6. Khi app đã được duyệt, xin **audit** của Content Posting API (form trong trang app; cần video quay luồng đăng bài đúng
   Content Sharing Guidelines — bộ hồ sơ ở Spec 136). Audit xong: `CAI_TIKTOK_APP_AUDITED=1`.

### A2. TikTok API for Business (mục `tiktok-ads`)

1. Vào [TikTok API for Business](https://business-api.tiktok.com/portal) › đăng ký developer (cần tài khoản TikTok for
   Business), **My Apps › Create new**.
2. Điền mô tả use case (quản lý quảng cáo cho doanh nghiệp nhỏ qua agent, mọi lệnh có người duyệt), **Advertiser redirect
   URL**: `https://<domain>/oauth/tiktok/callback` (máy dev: `http://127.0.0.1:8771/oauth/tiktok/callback`).
3. Chọn quyền: **Ad Account Management**, **Ads Management** (chiến dịch, nhóm quảng cáo), **Reporting**.
4. Gửi duyệt. Khi app được duyệt, ghi lại **App ID** và **Secret**.

## B. Chạy server trên máy dev

1. Token chia sẻ giữa cAI và server, đặt cùng giá trị ở `.env` của cAI:

   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   # .env của cAI
   CAI_TIKTOK_MCP_SHARED_TOKEN=<giá trị trên>
   ```

2. Biến của server trong `.local/mcp_tiktok/server.env` (gitignored; server tự đọc, không đi qua `.env` của cAI). Có một
   cặp là đủ chạy mục đó:

   ```bash
   CAI_TIKTOK_MCP_SHARED_TOKEN=<cùng giá trị>
   CAI_TIKTOK_CLIENT_KEY=<Client key>
   CAI_TIKTOK_CLIENT_SECRET=<Client secret>
   CAI_TIKTOK_ADS_APP_ID=<App ID>
   CAI_TIKTOK_ADS_SECRET=<Secret>
   CAI_TIKTOK_MCP_STORE_KEY=<khóa Fernet: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())">
   # Tùy chọn:
   # CAI_TIKTOK_VERIFIED_URL_PREFIXES=https://media.example.com/tiktok/
   # CAI_TIKTOK_APP_AUDITED=1
   # CAI_TIKTOK_MCP_REDIRECT_URI=http://127.0.0.1:8771/oauth/tiktok/callback
   # CAI_TIKTOK_MCP_RETURN_URL=http://localhost:5173/connections
   # CAI_TIKTOK_MCP_ACCOUNTS_FILE=.local/mcp_tiktok/accounts.enc
   # CAI_TIKTOK_PUBLISH_WAIT_SECONDS=20
   # CAI_TIKTOK_MAX_VIDEO_MB=250
   ```

3. `npm run mcp:tiktok` (hoặc `npm run dev:all`: chạy thêm server TikTok khi có token chia sẻ và `CAI_TIKTOK_CLIENT_KEY`,
   `CAI_TIKTOK_ADS_APP_ID` hay `CAI_TIKTOK_MCP_FAKE=1`; bỏ bằng `--no-tiktok`).

Trên AWS: Terraform chạy service `mcp-tiktok` (:8771), đặt token chia sẻ, redirect và trang trả về; owner điền
`CAI_TIKTOK_CLIENT_KEY`, `CAI_TIKTOK_CLIENT_SECRET`, `CAI_TIKTOK_ADS_APP_ID`, `CAI_TIKTOK_ADS_SECRET` (và tùy chọn
`CAI_TIKTOK_VERIFIED_URL_PREFIXES`, `CAI_TIKTOK_APP_AUDITED`) vào secret `cai-<env>/mcp/mcp-tiktok`
([bootstrap §7](../deployment/aws/bootstrap.md)).

## C. Kết nối trong Cài đặt › Kết nối

1. Admin org mở **Kết nối**, chọn **TikTok** › **Kết nối**: trình duyệt sang màn đăng nhập TikTok, đồng ý các quyền, quay
   về trang Kết nối. Dòng tài khoản hiện `@username`, sức khỏe và **Xem tài sản** (tài khoản TikTok).
2. Làm lại với **Quảng cáo TikTok**: đăng nhập TikTok for Business, chọn nhà quảng cáo cho cAI. Tài sản là nhà quảng cáo
   kèm tiền tệ, múi giờ và trạng thái.
3. **Thêm tài khoản** để nối thêm tài khoản TikTok hay người quản lý quảng cáo khác; **Đặt làm mặc định** cho tài khoản
   agent dùng khi yêu cầu không nói rõ.
4. Bật tool cho Template ở hộp thoại chọn tool: tool ghi nằm trong nhóm "Cho phép thay đổi", ghi rõ "người duyệt".

## D. Chế độ fake (test, E2E, dev không có app TikTok)

`CAI_TIKTOK_MCP_FAKE=1 npm run mcp:tiktok` (hoặc `--fake`): TikTok giả với tài khoản `@hoamai.shop` và `@minhanh.bakery`,
người quản lý quảng cáo "Hoa Mai Shop" và "Trần Minh Anh" (nhà quảng cáo VND và USD), màn đồng ý giả (chọn danh tính,
"chỉ quyền đọc", "Từ chối"). Video từ URL bất kỳ là file MP4 tổng hợp (thêm `?size=<byte>` để thử tải lên nhiều đoạn).
Không gọi TikTok; bị chặn khi `CAI_ENV=production`. Stack E2E (`npm run test:e2e`) chạy sẵn server này ở cổng
`CAI_E2E_TIKTOK_PORT` (mặc định 8771).

## E. Smoke sống (D5)

Sau khi có app và tài khoản canary (tài khoản TikTok thử, nhà quảng cáo thử không có phương thức thanh toán):

```bash
export CAI_SMOKE_ORG=<org id đã kết nối>
export CAI_SMOKE_URL_TIKTOK_CONTENT=http://127.0.0.1:8771/mcp CAI_SMOKE_TOKEN_TIKTOK_CONTENT=<token chia sẻ>
export CAI_SMOKE_URL_TIKTOK_ADS=http://127.0.0.1:8771/mcp CAI_SMOKE_TOKEN_TIKTOK_ADS=<token chia sẻ>
export CAI_SMOKE_TIKTOK_VIDEO_URL=<link https tới một MP4 ngắn, nhỏ>
npm run connectors:smoke -- --connector tiktok-content --report .local/smoke-tiktok-content.json
npm run connectors:smoke -- --connector tiktok-ads --report .local/smoke-tiktok-ads.json
```

`tiktok-content` đọc hồ sơ, rồi gửi video vào **hộp thư** của tài khoản canary dưới dạng bản nháp (không công khai; bỏ
trong ứng dụng TikTok). `tiktok-ads` đặt TẮT một chiến dịch đang tắt, hoặc tạo một chiến dịch "cAI smoke" tắt khi chưa
có (không chi tiền). Thiếu biến thì báo `skipped`, exit 0.

## Kiểm tra nhanh khi lỗi

| Thấy | Nguyên nhân thường gặp | Làm |
| --- | --- | --- |
| Trang Kết nối báo máy chủ không truy cập được | server chưa chạy, sai token chia sẻ | `npm run mcp:tiktok`, so `CAI_TIKTOK_MCP_SHARED_TOKEN` hai phía |
| Kết nối báo "chưa cấu hình app" | thiếu cặp secret của mục đó | điền `CAI_TIKTOK_CLIENT_KEY`/`SECRET` hoặc `CAI_TIKTOK_ADS_APP_ID`/`SECRET` |
| Màn TikTok báo redirect URI không khớp | redirect chưa khai ở Login Kit hoặc app Business | thêm đúng `.../oauth/tiktok/callback` (A1, A2) |
| Thẻ duyệt: "app chưa qua kiểm duyệt nội dung" | app chưa audit | chọn "Chỉ mình tôi", hoặc gửi bản nháp; audit xong đặt `CAI_TIKTOK_APP_AUDITED=1` |
| Thẻ duyệt: "TikTok chỉ nhận ảnh từ domain/tiền tố URL đã xác minh" | ảnh ở URL chưa xác minh | xác minh URL (A1 bước 4) và khai `CAI_TIKTOK_VERIFIED_URL_PREFIXES` |
| Tool trả `rate_limited` kèm 3600 giây | tài khoản đã đăng tối đa số bài/ngày hoặc đã có 5 bản nháp chờ | chờ, hoặc xử lý bản nháp trong ứng dụng TikTok |
| `provider_error` kèm `fail_reason` | TikTok từ chối video sau khi xử lý (định dạng, độ dài, nội dung) | xem `fail_reason`, sửa video, đăng lại |
| "Cần đăng nhập lại" | token bị thu hồi, refresh token hết 365 ngày, người dùng gỡ app | Kết nối lại đúng tài khoản đó |
