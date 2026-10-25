# Hướng dẫn — kết nối Google Ads, Google Analytics, YouTube và Search Console cho agent (Spec 134)

> **CHƯA CHẠY THỬ VỚI GOOGLE THẬT.** Test tự động chạy trên Google giả
> (`tools/mcp_google_marketing/google_marketing_sim.py`) và cassette theo tài liệu Google
> (`tools/mcp_google_marketing/cassettes/google-marketing.json`). Các bước dưới đây suy ra từ tài liệu chính thức (Google
> Ads API, GA4 Admin/Data API, YouTube Data API v3, Search Console API), chưa được kiểm trên một Cloud project thật. Tên
> menu của Cloud Console thay đổi theo thời gian. Người chạy đầu tiên sửa lại chỗ khác biệt, chạy smoke sống (mục E) và
> ghi lại cassette.

Ngữ cảnh: [Spec 134](../specs/134-google-marketing-connector.md), [Spec 130](../specs/130-connector-standard.md) (chuẩn
connector), [platform core §18](../implementation/platform-core.md#server-google-marketing-trên-connector-kit-spec-134).
Agent gọi Google **lúc chạy** qua MCP server `tools/mcp_google_marketing` (cổng 8772); token nằm phía server, không ở
cAI. Một server, một OAuth client, bốn mục của trang Kết nối:

| Mục | Dùng cho | Scope (ngoài `openid email`) | Ghi |
| --- | --- | --- | --- |
| `google-ads` — Google Ads | tài khoản quảng cáo, chiến dịch, báo cáo, GAQL chỉ đọc | `adwords` | tạo chiến dịch Search (tạm dừng), bật/tạm dừng, đổi ngân sách |
| `google-analytics` — Google Analytics | property GA4, báo cáo, realtime, metadata | `analytics.readonly` | không |
| `youtube` — YouTube | kênh, video gần đây | `youtube.readonly`; ghi thêm `youtube.upload` | tải video lên |
| `search-console` — Search Console | site, hiệu quả tìm kiếm, sitemap, kiểm tra URL | `webmasters.readonly` | không |

## Điều cần hiểu trước

- **Mọi lệnh ghi chờ người duyệt.** `google-ads` và `youtube` khai `human_approval: true`: tạo/bật chiến dịch, đổi ngân
  sách, tải video luôn hiện thẻ duyệt (tài khoản đích, ai nhìn thấy, khoản chi theo tiền tệ của tài khoản, nội dung
  quảng cáo, khai báo video), kể cả khi Template khai `approval: auto`. Chiến dịch mới luôn ở trạng thái **tạm dừng**;
  bật là một lần duyệt riêng.
- **Trần chi tiêu (Spec 135).** Ở Kết nối › tài sản của tài khoản, admin đặt trần một tháng cho từng tài khoản quảng
  cáo: connector từ chối mọi thay đổi có khoản chi cam kết vượt trần (tạo, bật chiến dịch, đổi ngân sách), kể cả khi
  đã duyệt; thẻ duyệt hiện trần. Mỗi thay đổi kiểm riêng; giới hạn tài khoản của chính nền tảng vẫn chặn tổng.
- **Không còn developer token.** Từ 9/9/2026, cấp truy cập Google Ads API gắn với **Google Cloud project** của OAuth
  client. Project mới chỉ có **Test** (chỉ tài khoản test; gọi tài khoản thật bị
  `CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION`). **Explorer** duyệt tự động, 2 880 thao tác/ngày với tài khoản thật, đủ
  cho một doanh nghiệp. Basic (15 000/ngày) cần xác minh thương hiệu của Cloud project.
- **App chưa xác minh.** Scope của bốn product là scope nhạy cảm. Khi chưa qua xác minh OAuth của Google (hoãn theo plan
  v3), app ở trạng thái "In production, unverified": người dùng thấy "Google hasn't verified this app" một lần lúc đăng
  nhập (bấm Advanced › tiếp tục), tối đa 100 người dùng.
- **Mỗi product đăng nhập riêng.** Kết nối Google Ads không cấp quyền Analytics và ngược lại; cùng một người Google có thể
  kết nối cả bốn mục.
- **Ngắt kết nối.** Bốn product dùng chung client, mà thu hồi một token ở Google gỡ cả quyền của người đó cho client. Nên
  server chỉ thu hồi phía Google khi ngắt tài khoản Google **cuối cùng** của người đó trên server; các lần ngắt khác chỉ
  xóa token ở cAI (cAI hết truy cập). Gỡ hẳn: myaccount.google.com › Bảo mật › Ứng dụng bên thứ ba.
- **YouTube.** Video từ URL https công khai: server tải về (không theo chuyển hướng, tối đa `CAI_YOUTUBE_MAX_VIDEO_MB`,
  mặc định 250 MB) rồi tải lên YouTube theo đoạn 8 MiB. Quota của app: khoảng 100 video mỗi ngày (chung cho mọi org);
  hết quota thì tool trả `rate_limited` và chờ 1 giờ.

## A. Google Cloud

Dùng cùng Cloud project với connector Google Workspace (`docs/guides/google-drive-mcp-setup.md`).

1. **APIs & Services › Library**: bật **Google Ads API**, **Google Analytics Admin API**, **Google Analytics Data API**,
   **YouTube Data API v3**, **Google Search Console API**.
2. **Google Auth Platform › Clients › Create client** › *Web application*. Authorized redirect URIs:
   - máy dev: `http://127.0.0.1:8772/oauth/google-marketing/callback`;
   - AWS: `https://<domain>/oauth/google-marketing/callback`.
   Ghi lại **Client ID** và **Client secret**.
3. **Google Auth Platform › Data Access**: thêm `.../auth/adwords`, `.../auth/analytics.readonly`,
   `.../auth/youtube.readonly`, `.../auth/youtube.upload`, `.../auth/webmasters.readonly`.
4. **APIs & Services › Google Ads API** › mục cấp truy cập (access level) › xin **Explorer**. Không cần developer token
   ở đâu trong cAI.

## B. Chạy server trên máy dev

1. Token chia sẻ giữa cAI và server, đặt cùng giá trị ở `.env` của cAI:

   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   # .env của cAI
   CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN=<giá trị trên>
   ```

2. Biến của server trong `.local/mcp_google_marketing/server.env` (gitignored; server tự đọc, không đi qua `.env` của
   cAI):

   ```bash
   CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN=<cùng giá trị>
   CAI_GOOGLE_MARKETING_CLIENT_ID=<Client ID>
   CAI_GOOGLE_MARKETING_CLIENT_SECRET=<Client secret>
   CAI_GOOGLE_MARKETING_MCP_STORE_KEY=<khóa Fernet: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())">
   # Tùy chọn:
   # CAI_GOOGLE_MARKETING_MCP_REDIRECT_URI=http://127.0.0.1:8772/oauth/google-marketing/callback
   # CAI_GOOGLE_MARKETING_MCP_RETURN_URL=http://localhost:5173/connections
   # CAI_GOOGLE_MARKETING_MCP_ACCOUNTS_FILE=.local/mcp_google_marketing/accounts.enc
   # CAI_YOUTUBE_MAX_VIDEO_MB=250
   ```

3. `npm run mcp:google-marketing` (hoặc `npm run dev:all`: chạy thêm server này khi có token chia sẻ và
   `CAI_GOOGLE_MARKETING_CLIENT_ID` hay `CAI_GOOGLE_MARKETING_MCP_FAKE=1`; bỏ bằng `--no-google-marketing`).

Trên AWS: Terraform chạy service `mcp-google-marketing` (:8772), đặt token chia sẻ, redirect và trang trả về; owner điền
`CAI_GOOGLE_MARKETING_CLIENT_ID`, `CAI_GOOGLE_MARKETING_CLIENT_SECRET` vào secret `cai-<env>/mcp/mcp-google-marketing`
([bootstrap §7](../deployment/aws/bootstrap.md)).

## C. Kết nối trong Cài đặt › Kết nối

1. Admin org mở **Kết nối**, chọn **Google Ads** › **Kết nối**: trình duyệt sang màn đồng ý của Google, chọn tài khoản,
   đồng ý, quay về trang Kết nối. Dòng tài khoản hiện email, sức khỏe và **Xem tài sản**: tài khoản Google Ads kèm tiền
   tệ và trạng thái; tài khoản người quản lý hiện riêng, kèm các tài khoản con trực tiếp.
2. Làm lại với **Google Analytics** (property GA4), **YouTube** (kênh) và **Search Console** (site và quyền của bạn).
3. Bật tool ở hộp thoại chọn tool: tool ghi nằm trong nhóm "Cho phép thay đổi", ghi rõ "luôn chờ người duyệt". Màn đồng ý của
   Google cho bỏ chọn từng quyền: muốn agent tải video thì giữ quyền tải video lên YouTube (`youtube.upload`); bỏ chọn
   thì tài khoản chỉ đọc và tool tải video báo `insufficient_scope`.
4. Trong ma trận quyền của role, bốn mục là bốn cột "Google Ads", "Google Analytics", "YouTube", "Google Search
   Console".

## D. Chế độ fake (test, E2E, dev không có Google)

`CAI_GOOGLE_MARKETING_MCP_FAKE=1 npm run mcp:google-marketing` (hoặc `--fake`): Google giả với hai danh tính:
`lan@hoamai.example` (tài khoản Google Ads "Hoa Mai Ads" VND có một chiến dịch tạm dừng, property GA4, kênh YouTube "Hoa
Mai Shop", hai site Search Console) và `minhanh@agency.example` (tài khoản người quản lý quản một tài khoản con USD).
Màn đồng ý giả cho chọn danh tính, "chỉ quyền đọc" hoặc "Từ chối". Video từ URL bất kỳ là file MP4 tổng hợp (thêm
`?size=<byte>` để thử tải lên nhiều đoạn). Không gọi Google; bị chặn khi `CAI_ENV=production`. Stack E2E
(`npm run test:e2e`) chạy sẵn server này ở cổng `CAI_E2E_GOOGLE_MARKETING_PORT` (mặc định 8772).

## E. Smoke sống

Sau khi có client, cấp Explorer và tài khoản canary (tài khoản Google Ads test hoặc thật không có phương thức thanh
toán, property GA4, kênh YouTube, site Search Console):

```bash
export CAI_SMOKE_ORG=<org id đã kết nối>
for c in GOOGLE_ADS GOOGLE_ANALYTICS YOUTUBE SEARCH_CONSOLE; do
  export CAI_SMOKE_URL_$c=http://127.0.0.1:8772/mcp CAI_SMOKE_TOKEN_$c=<token chia sẻ>
done
export CAI_SMOKE_YOUTUBE_VIDEO_URL=<link https tới một MP4 ngắn, nhỏ>
npm run connectors:smoke -- --connector google-ads --report .local/smoke-google-ads.json
npm run connectors:smoke -- --connector google-analytics
npm run connectors:smoke -- --connector youtube
npm run connectors:smoke -- --connector search-console
```

`google-ads` đọc tài khoản và chiến dịch, rồi đặt TẠM DỪNG một chiến dịch đang tạm dừng (không đổi gì), hoặc tạo một
chiến dịch "cAI smoke" tạm dừng khi chưa có (không bao giờ bật, không chi tiền). `youtube` tải một video **riêng tư** lên
kênh canary (tốn một lượt quota tải lên của ngày; xóa trong YouTube Studio). `google-analytics` và `search-console` chỉ
đọc. Thiếu biến thì báo `skipped`, exit 0.

## Kiểm tra nhanh khi lỗi

| Thấy | Nguyên nhân thường gặp | Làm |
| --- | --- | --- |
| Trang Kết nối báo máy chủ không truy cập được | server chưa chạy, sai token chia sẻ | `npm run mcp:google-marketing`, so `CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN` hai phía |
| Kết nối báo "chưa cấu hình OAuth client" | thiếu client ID/secret | điền `CAI_GOOGLE_MARKETING_CLIENT_ID`/`SECRET` (mục B) |
| Màn Google báo `redirect_uri_mismatch` | redirect chưa khai ở client | thêm đúng `.../oauth/google-marketing/callback` (A2) |
| "Google hasn't verified this app" | app chưa xác minh OAuth (hoãn) | bấm Advanced › tiếp tục; tối đa 100 người dùng |
| Tool Google Ads trả `permission_denied` nói project mới có quyền Test | Cloud project chưa có Explorer | xin Explorer (A4) |
| `permission_denied` với một tài khoản quảng cáo | người đăng nhập không có quyền trên tài khoản đó, hoặc tài khoản con không thuộc người quản lý đã kết nối | thêm quyền trong Google Ads, hoặc kết nối đúng tài khoản người quản lý |
| `insufficient_scope` khi tải video | đã kết nối YouTube "chỉ quyền đọc" | Kết nối lại YouTube và đồng ý quyền tải lên |
| `rate_limited` kèm 3600 giây | hết quota YouTube/GA4 của ngày | chờ; quota YouTube là của cả app |
| Thẻ duyệt báo không tìm thấy vị trí/ngôn ngữ | mã quốc gia/ngôn ngữ sai | dùng mã ISO như `VN`, `vi` |
| "Cần đăng nhập lại" | người dùng gỡ quyền ở Google, đổi mật khẩu, refresh token hết hạn | Kết nối lại đúng tài khoản đó |
