# Hướng dẫn — kết nối Google Drive/Sheets cho agent qua MCP server Google (Spec 016, Spec 018)

> **CHƯA CHẠY THỬ VỚI GOOGLE THẬT.** Test tự động chỉ chạy chế độ fake (dữ liệu tổng hợp, OAuth giả). Các bước dưới đây suy ra từ tài liệu chính thức của Google (OAuth 2.0 cho web server app, Google Auth Platform, Drive API v3, Sheets API v4), chưa được kiểm trên một project thật. Tên menu của Google Cloud Console thay đổi theo thời gian. Người chạy đầu tiên sửa lại chỗ khác biệt và ghi kết quả thử thủ công theo acceptance 10 của [Spec 018](../specs/018-google-connector-org-oauth.md) (OAuth) hoặc [Spec 016](../specs/016-google-workspace-mcp-and-connector-directory.md) (service account).

Ngữ cảnh: [Spec 016](../specs/016-google-workspace-mcp-and-connector-directory.md), [Spec 018](../specs/018-google-connector-org-oauth.md), [platform core §18](../implementation/platform-core.md#18-google-drivesheets-qua-mcp-và-danh-mục-connector-spec-016). Khác với [runbook Google cho corpus](google-workspace-setup.md) (refresh token của tài khoản ingestion trong `.env` của cAI, ingest vào corpus `indexed`): ở đây agent đọc Drive/Sheets **lúc chạy** qua MCP server `tools/mcp_google`, bằng **một tài khoản Google cho cả org**, và token nằm phía MCP server, không ở cAI.

Hai cách xác thực với Google:

| Cách | Khi dùng | Admin làm gì |
| --- | --- | --- |
| **OAuth của org** (mặc định, Spec 018) | Không có Google Workspace, muốn kết nối kiểu "Đăng nhập Google → Cho phép" | Người vận hành tạo OAuth client một lần; admin org bấm **Kết nối** trên trang Kết nối |
| Service account (Spec 016) | Cần kết nối không hết hạn, chấp nhận tạo và giữ file key | Người vận hành tạo service account + key, share folder cho email service account |

## Điều cần hiểu trước

- **Một tài khoản Google cho cả org.** Agent thấy mọi thứ tài khoản đó thấy, và mọi người dùng được agent có tool Google cũng thấy như vậy. ACL Drive không được kiểm theo từng người; quyền cAI (ai chạy được agent nào, agent nào được gắn tool nào) là cổng duy nhất.
- **Dùng tài khoản Google riêng cho agent** (Q3), ví dụ một tài khoản Gmail mới chỉ để chạy agent. Không kết nối tài khoản cá nhân. Chỉ share cho tài khoản đó các folder/sheet **dành cho agent**, tách theo audience. Trong thử nghiệm chỉ dùng tài liệu **tổng hợp**.
- Chỉ đọc: scope `drive.readonly`, `spreadsheets.readonly` (kèm `openid`, `email` để hiện email đã kết nối); server không có tool ghi.
- Secret nằm **phía MCP server**: OAuth client secret, khóa mã hóa file token, refresh token (trong file mã hóa `.local/mcp_google/tokens.enc`, gitignored), hoặc key service account. Không commit, không gửi qua chat, không đặt vào `.env` của cAI. cAI chỉ biết trạng thái và email.
- **App ở chế độ Testing** (Q4): refresh token **hết hạn sau 7 ngày** và chỉ tài khoản có trong danh sách test user đăng nhập được. Hết hạn → tool trả `google_reauth_required`, run không chết, trang Kết nối hiện **Cần kết nối lại**; admin bấm **Kết nối lại**.

## A. OAuth của org (cách chính)

### A1. Tạo project và bật API

1. Mở Google Cloud Console bằng tài khoản làm chủ project (có thể khác tài khoản agent).
2. Tạo project cho demo. Không đưa Project ID thật vào repo.
3. **APIs & Services → Library**: bật **Google Drive API** và **Google Sheets API**.

### A2. Màn đồng ý OAuth (External, Testing)

Trong **Google Auth Platform** (tên cũ: *OAuth consent screen*):

1. **Branding**: tên app (ví dụ `cAI agent (demo)`), email hỗ trợ, email liên hệ developer. Không cần logo hay domain khi ở Testing.
2. **Audience**: User type **External**; Publishing status để **Testing** (không bấm *Publish app*).
3. **Audience → Test users → Add users**: thêm email **tài khoản Google của agent**. Chỉ test user mới đăng nhập được.
4. **Data Access → Add or remove scopes**: thêm `openid`, `.../auth/userinfo.email`, `.../auth/drive.readonly`, `.../auth/spreadsheets.readonly`. `drive.readonly` là scope hạn chế: ở Testing với test user thì không cần Google xác minh app, nhưng màn đăng nhập sẽ báo *Google hasn't verified this app* — bấm **Continue** (tiếp tục) là bình thường cho app thử nghiệm.

### A3. OAuth client (Web application)

1. **Google Auth Platform → Clients → Create client**, Application type **Web application**, tên ví dụ `cai-mcp-google-local`.
2. **Authorized redirect URIs**: thêm đúng `http://127.0.0.1:8766/oauth/callback` (callback của MCP server local; Google cho phép `http` với địa chỉ loopback). Không cần *Authorized JavaScript origins*.
3. Tạo xong, lấy **Client ID** và **Client secret**. Client secret là secret: chỉ đặt ở env của MCP server.

### A4. Cấu hình và chạy MCP server

Tạo khóa mã hóa file token (một lần) và token chia sẻ cAI ↔ server:

```shell
uv run --directory backend python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
uv run --directory backend python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Tạo file env riêng của server `.local/mcp_google/server.env` (thư mục `.local/` đã gitignore; server tự đọc file này, biến trong shell được ưu tiên):

```dotenv
CAI_GOOGLE_MCP_AUTH=oauth
CAI_GOOGLE_MCP_CLIENT_ID=<client id>
CAI_GOOGLE_MCP_CLIENT_SECRET=<client secret>
CAI_GOOGLE_MCP_STORE_KEY=<khóa Fernet vừa tạo>
CAI_GOOGLE_MCP_SHARED_TOKEN=<token chia sẻ vừa tạo>
# Tùy chọn (giá trị mặc định):
# CAI_GOOGLE_MCP_REDIRECT_URI=http://127.0.0.1:8766/oauth/callback
# CAI_GOOGLE_MCP_RETURN_URL=http://localhost:5173/connections
# CAI_GOOGLE_MCP_STORE_FILE=.local/mcp_google/tokens.enc
```

Trong `.env` của cAI đặt **cùng** `CAI_GOOGLE_MCP_SHARED_TOKEN=<token chia sẻ>` (API/worker gửi bearer này tới server; danh mục local khai `auth_ref: env:CAI_GOOGLE_MCP_SHARED_TOKEN`).

| Biến (server) | Ý nghĩa |
| --- | --- |
| `CAI_GOOGLE_MCP_AUTH` | `oauth` (mặc định) \| `service_account` \| `fake` |
| `CAI_GOOGLE_MCP_SHARED_TOKEN` | Bearer bắt buộc cho mọi request tới server (trừ callback OAuth); cùng giá trị với `.env` của cAI |
| `CAI_GOOGLE_MCP_CLIENT_ID`, `CAI_GOOGLE_MCP_CLIENT_SECRET` | OAuth client loại Web application |
| `CAI_GOOGLE_MCP_STORE_KEY` | Khóa Fernet mã hóa file token; mất khóa = phải kết nối lại mọi org |
| `CAI_GOOGLE_MCP_STORE_FILE` | File token mã hóa (mặc định `.local/mcp_google/tokens.enc`) |
| `CAI_GOOGLE_MCP_REDIRECT_URI` | Phải trùng redirect URI đã khai ở A3 |
| `CAI_GOOGLE_MCP_RETURN_URL` | Trang Kết nối của cAI mà server đưa trình duyệt về sau khi đăng nhập. Mặc định `http://localhost:5173/connections`; phải cùng origin với địa chỉ bạn mở web (localhost khác 127.0.0.1: persona đăng nhập tạm lưu theo origin) |
| `CAI_GOOGLE_MCP_ENV_FILE` | Đổi đường dẫn file env riêng của server (hoặc `--env-file`) |

Chạy:

```shell
npm run mcp:google     # http://127.0.0.1:8766/mcp, chỉ lắng nghe loopback
npm run dev:all        # hoặc chạy cả platform; tự chạy mcp:google khi có token chia sẻ + CAI_GOOGLE_MCP_CLIENT_ID
```

### A5. Kết nối trên trang Kết nối

1. Đăng nhập cAI bằng người có `connector.manage` (Template mẫu: `org-admin`, ví dụ `user-b-admin`) → **Kết nối** → thẻ **Google Drive và Sheets** hiện *Chưa kết nối tài khoản*.
2. **Kết nối** → đọc cảnh báo tài khoản dùng chung → **Tiếp tục đăng nhập**. Trình duyệt sang màn đăng nhập Google: chọn **tài khoản agent** (test user) → *Continue* qua cảnh báo app chưa xác minh → tick đủ các quyền (Drive, Sheets chỉ đọc) → **Allow**. Bỏ tick quyền Drive/Sheets thì server từ chối lưu (`insufficient_scope`).
3. Google chuyển về callback của server; server lưu refresh token (mã hóa) cho org rồi đưa trình duyệt về trang Kết nối: thông báo *Đã kết nối tài khoản*, thẻ hiện *Đã kết nối với <email>*, hộp thoại chọn tool mở sẵn → **Xác nhận kết nối**. Template có version mới chứa binding; audit `connector.enabled` và `connector.account_linked` (email, không token).
4. Người giám sát agent mở **Tác tử** → chọn agent → tick `drive_search` / `drive_read` / `sheets_read` → **Lưu và áp dụng**.
5. Share folder/sheet dành cho agent cho **email tài khoản agent** (quyền Viewer), hoặc tạo tài liệu tổng hợp bằng chính tài khoản đó.

Ngắt: **Kết nối** → **Ngắt kết nối** → xác nhận. Version mới gỡ binding và tool khỏi mọi agent; server thu hồi token với Google và xóa token của org. Server không truy cập được lúc ngắt: binding vẫn được gỡ, trang báo chưa thu hồi được tài khoản — bấm **Ngắt kết nối** lần nữa khi server chạy lại.

Hết hạn 7 ngày (Testing) hoặc bị thu hồi ở <https://myaccount.google.com/permissions>: thẻ hiện **Cần kết nối lại** → **Kết nối lại** (binding giữ nguyên).

## B. Service account (cách phụ, Spec 016)

1. Bật API như A1.
2. **IAM & Admin → Service Accounts → Create service account** (ví dụ `cai-agent-reader`), không cần role IAM. **Keys → Add key → JSON**; chuyển file key ra **ngoài repo**, giới hạn quyền đọc. Tổ chức chặn tạo key (`iam.disableServiceAccountKeyCreation`) thì dùng cách A.
3. Share folder/sheet dành cho agent cho email service account (Viewer).
4. Env của server: `CAI_GOOGLE_SA_KEY_FILE=<đường dẫn key>` (chỉ đặt biến này mà không đặt `CAI_GOOGLE_MCP_AUTH` thì server tự chọn service account, như Spec 016; hoặc `CAI_GOOGLE_MCP_AUTH=service_account`) và `CAI_GOOGLE_MCP_SHARED_TOKEN`. Server in email service account khi khởi động.
5. Trang Kết nối hiện *Đã kết nối với <email service account>* ngay (không có bước đăng nhập); **Kết nối** mở thẳng hộp thoại chọn tool. Ngắt kết nối chỉ gỡ binding (không có token để thu hồi).

## C. Chế độ fake (test, E2E, dev không có Google)

`npm run mcp:google -- --fake` (hoặc `CAI_GOOGLE_MCP_FAKE=1`), vẫn cần `CAI_GOOGLE_MCP_SHARED_TOKEN`. Dữ liệu tổng hợp `tools/mcp_google/fixtures/drive.json`; luồng OAuth giả: **Kết nối** đưa trình duyệt tới trang "Google (giả lập)" của chính server với nút **Cho phép** / **Từ chối**, tài khoản giả `tac-tu-demo@example.test`. Không gọi Google, token giả chỉ nằm trong bộ nhớ server.

## Tool

Chỉ đọc: `drive_search(query, max_results)`, `drive_read(file_id)`, `sheets_read(spreadsheet_id, range)`. Kết quả JSON có `source_id` ổn định (`gdrive:<file_id>@<modified_time>`, Sheets thêm `#<range>`), cắt ở 6000 ký tự / 500 ô / 25 file và báo `truncated: true`.

## Kiểm tra nhanh khi lỗi

| Triệu chứng | Kiểm |
| --- | --- |
| Trang Kết nối báo "Không truy cập được" | Server có chạy ở cổng 8766 không; URL trong danh mục đúng không (kết quả kiểm tra cache 30 giây) |
| "Cấu hình thiếu" | `.env` của cAI thiếu `CAI_GOOGLE_MCP_SHARED_TOKEN`, hoặc khác giá trị của server (server trả 401) |
| "Bị chặn" | Origin không nằm trong danh mục, hoặc `http://` ngoài `CAI_ENV=local|test` |
| Google báo `redirect_uri_mismatch` | Redirect URI ở A3 khác `CAI_GOOGLE_MCP_REDIRECT_URI` (kể cả `localhost` so với `127.0.0.1`, cổng, dấu `/` cuối) |
| Google báo `access_denied` / "app is being tested" | Tài khoản đăng nhập chưa có trong Test users (A2 bước 3) |
| Quay về trang Kết nối với lỗi `insufficient_scope` | Đã bỏ tick quyền Drive/Sheets ở màn đồng ý; kết nối lại và tick đủ |
| Quay về đúng trang nhưng mất phiên đăng nhập cAI | `CAI_GOOGLE_MCP_RETURN_URL` khác origin đang mở web (localhost ↔ 127.0.0.1) |
| "Phiên kết nối không hợp lệ" ở callback | State dùng một lần, hết hạn sau 10 phút; bấm Kết nối lại từ trang Kết nối |
| Tool trả `google_reauth_required`, thẻ "Cần kết nối lại" | Refresh token hết hạn (7 ngày ở Testing) hoặc bị thu hồi: **Kết nối lại** |
| Tool trả `google_not_connected` | Org chưa kết nối tài khoản (hoặc đã ngắt) |
| Tool trả `not_found` | File chưa được share cho tài khoản agent / service account, hoặc `file_id` sai |
| Server không khởi động: "không giải mã được tokens.enc" | `CAI_GOOGLE_MCP_STORE_KEY` đổi so với lúc ghi file; khôi phục khóa cũ, hoặc xóa file token rồi kết nối lại |
| Tool trả `unsupported_file_type` | File không phải Docs/Sheets/text |
