# Hướng dẫn — kết nối Google Drive/Sheets cho agent qua MCP server Google (Spec 016, Spec 018, Spec 023, Spec 131)

> **CHƯA CHẠY THỬ VỚI GOOGLE THẬT.** Test tự động chỉ chạy chế độ fake (dữ liệu tổng hợp, OAuth giả). Các bước dưới đây suy ra từ tài liệu chính thức của Google (OAuth 2.0 cho web server app, Google Auth Platform, Drive API v3, Sheets API v4), chưa được kiểm trên một project thật. Tên menu của Google Cloud Console thay đổi theo thời gian. Người chạy đầu tiên sửa lại chỗ khác biệt và ghi kết quả thử thủ công theo acceptance 10 của [Spec 018](../specs/018-google-connector-org-oauth.md) (OAuth) hoặc [Spec 016](../specs/016-google-workspace-mcp-and-connector-directory.md) (service account). Tool ghi ([Spec 023](../specs/023-google-workspace-write-tools.md)) cũng chỉ được kiểm với fake và HTTP giả.

Ngữ cảnh: [Spec 016](../specs/016-google-workspace-mcp-and-connector-directory.md), [Spec 018](../specs/018-google-connector-org-oauth.md), [Spec 131](../specs/131-google-connector-standard.md) (server trên connector kit: nhiều tài khoản, kho token, sức khỏe, mã lỗi chung), [ADR 025](../decisions/025-google-drive-scope.md) (scope Drive), [platform core §18](../implementation/platform-core.md#18-google-drivesheets-qua-mcp-và-danh-mục-connector-spec-016). Khác với [runbook Google cho corpus](google-workspace-setup.md) (refresh token của tài khoản ingestion trong `.env` của cAI, ingest vào corpus `indexed`): ở đây agent đọc Drive/Sheets **lúc chạy** qua MCP server `tools/mcp_google`, bằng **một tài khoản Google cho cả org**, và token nằm phía MCP server, không ở cAI.

Hai cách xác thực với Google:

| Cách | Khi dùng | Admin làm gì |
| --- | --- | --- |
| **OAuth của org** (mặc định, Spec 018) | Không có Google Workspace, muốn kết nối kiểu "Đăng nhập Google → Cho phép" | Người vận hành tạo OAuth client một lần; admin org bấm **Kết nối** trên trang Kết nối |
| Service account (Spec 016) | Cần kết nối không hết hạn, chấp nhận tạo và giữ file key | Người vận hành tạo service account + key, share folder cho email service account |

## Điều cần hiểu trước

- **Một tài khoản Google cho cả org.** Agent thấy mọi thứ tài khoản đó thấy, và mọi người dùng được agent có tool Google cũng thấy như vậy. ACL Drive không được kiểm theo từng người; quyền cAI (ai chạy được agent nào, agent nào được gắn tool nào) là cổng duy nhất.
- **Dùng tài khoản Google riêng cho agent** (Q3), ví dụ một tài khoản Gmail mới chỉ để chạy agent. Không kết nối tài khoản cá nhân. Chỉ share cho tài khoản đó các folder/sheet **dành cho agent**, tách theo audience. Trong thử nghiệm chỉ dùng tài liệu **tổng hợp**.
- Scope (OAuth), theo hồ sơ `CAI_GOOGLE_DRIVE_SCOPE` ([ADR 025](../decisions/025-google-drive-scope.md)):
  - `full` (mặc định khi chưa cấu hình Google Picker): đọc `drive.readonly`, `spreadsheets.readonly`, `calendar.readonly` (bắt buộc, kèm `openid`, `email` để hiện email đã kết nối); ghi `spreadsheets` (sửa Sheets mà tài khoản có quyền Editor), `drive.file` (tạo file mới) và `calendar.events` — Spec 023/057. `drive.readonly` là scope *restricted*: app public cần đánh giá CASA hằng năm.
  - `picked`: đọc `drive.file` thay cho `drive.readonly` (chỉ file người dùng chọn cho cAI hoặc do cAI tạo), không cần CASA. Là mặc định khi server có đủ hai khóa Google Picker ([A6](#a6-chọn-file-cho-cai-bằng-google-picker-spec-131-5)); đặt `CAI_GOOGLE_DRIVE_SCOPE` thì giá trị đặt luôn thắng.
  - Kết nối cá nhân (chế độ Của từng người, [Spec 175](../specs/175-personal-or-shared-connectors.md) §7) luôn xin `full` dù server có khóa Picker, để bản đồ tài liệu đọc được thư mục công ty người đó có quyền; chỉ `CAI_GOOGLE_DRIVE_SCOPE=picked` ép `picked` cho mọi kết nối. Vì vậy màn đồng ý OAuth phải có `drive.readonly` (bước 4 bên dưới).
  - Tool ghi chỉ chạy qua effect đã được con người duyệt (xem [Tool ghi](#tool-ghi-spec-023)).
- Secret nằm **phía MCP server**: OAuth client secret, khóa mã hóa, khóa state OAuth, refresh token (kho token của connector kit: file mã hóa `.local/mcp_google/accounts.enc`, gitignored, hoặc AWS Secrets Manager khi `CAI_CONNECTOR_VAULT=aws`), hoặc key service account. Không commit, không gửi qua chat, không đặt vào `.env` của cAI. cAI chỉ biết trạng thái, nhãn (email) và sức khỏe của từng tài khoản.
- **Nâng cấp từ server cũ:** file token cũ `.local/mcp_google/tokens.enc` (`CAI_GOOGLE_MCP_STORE_FILE`) được chép sang kho mới một lần khi server khởi động (cùng khóa `CAI_GOOGLE_MCP_STORE_KEY`) rồi đổi tên thành `tokens.enc.imported`; org không phải kết nối lại.
- **App ở chế độ Testing** (Q4): refresh token **hết hạn sau 7 ngày** và chỉ tài khoản có trong danh sách test user đăng nhập được. Hết hạn → tool trả `account_reauth_required`, run không chết, trang Kết nối hiện **Cần kết nối lại**; admin bấm **Kết nối lại**.

## A. OAuth của org (cách chính)

### A1. Tạo project và bật API

1. Mở Google Cloud Console bằng tài khoản làm chủ project (có thể khác tài khoản agent).
2. Tạo project cho demo. Không đưa Project ID thật vào repo.
3. **APIs & Services → Library**: bật **Google Drive API** và **Google Sheets API** (thêm **Google Picker API** nếu dùng trang chọn file, [A6](#a6-chọn-file-cho-cai-bằng-google-picker-spec-131-5)).

### A2. Màn đồng ý OAuth (External, Testing)

Trong **Google Auth Platform** (tên cũ: *OAuth consent screen*):

1. **Branding**: tên app (ví dụ `cAI agent (demo)`), email hỗ trợ, email liên hệ developer. Không cần logo hay domain khi ở Testing.
2. **Audience**: User type **External**; Publishing status để **Testing** (không bấm *Publish app*).
3. **Audience → Test users → Add users**: thêm email **tài khoản Google của agent**. Chỉ test user mới đăng nhập được.
4. **Data Access → Add or remove scopes**: thêm `openid`, `.../auth/userinfo.email`, `.../auth/drive.readonly`, `.../auth/spreadsheets.readonly`, và cho tool ghi (Spec 023) `.../auth/spreadsheets`, `.../auth/drive.file`. Theo bảng scope của Google: `drive.readonly` là scope *restricted*, `spreadsheets`/`spreadsheets.readonly` là *sensitive*, `drive.file` là *non-sensitive*. Ở Testing với test user thì không cần Google xác minh app, nhưng màn đăng nhập sẽ báo *Google hasn't verified this app* — bấm **Continue** (tiếp tục) là bình thường cho app thử nghiệm.

### A3. OAuth client (Web application)

1. **Google Auth Platform → Clients → Create client**, Application type **Web application**, tên ví dụ `cai-mcp-google-local`.
2. **Authorized redirect URIs**: thêm đúng `http://127.0.0.1:8766/oauth/callback` (callback của MCP server local; Google cho phép `http` với địa chỉ loopback; server cũng nhận `/oauth/google/callback`). Dùng trang chọn file (A6) thì thêm origin của server vào *Authorized JavaScript origins* (local: `http://127.0.0.1:8766`).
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
# CAI_CONNECTOR_STATE_KEY=<khóa Fernet thứ hai; bắt buộc khi CAI_ENV=production, chung mọi replica>
# CAI_GOOGLE_MCP_REDIRECT_URI=http://127.0.0.1:8766/oauth/callback
# CAI_GOOGLE_MCP_RETURN_URL=http://localhost:5173/connections
# CAI_GOOGLE_MCP_ACCOUNTS_FILE=.local/mcp_google/accounts.enc
# CAI_GOOGLE_DRIVE_SCOPE=full   (để trống: picked khi có hai khóa Picker bên dưới, full khi không; kết nối cá nhân luôn full trừ khi đặt picked)
# CAI_GOOGLE_PICKER_API_KEY=<API key của Picker, A6>
# CAI_GOOGLE_PICKER_APP_ID=<số project Google Cloud, A6>
```

Trong `.env` của cAI đặt **cùng** `CAI_GOOGLE_MCP_SHARED_TOKEN=<token chia sẻ>` (API/worker gửi bearer này tới server; danh mục local khai `auth_ref: env:CAI_GOOGLE_MCP_SHARED_TOKEN`).

| Biến (server) | Ý nghĩa |
| --- | --- |
| `CAI_GOOGLE_MCP_AUTH` | `oauth` (mặc định) \| `service_account` \| `fake` |
| `CAI_GOOGLE_MCP_SHARED_TOKEN` | Bearer bắt buộc cho mọi request tới server (trừ callback OAuth); cùng giá trị với `.env` của cAI |
| `CAI_GOOGLE_MCP_CLIENT_ID`, `CAI_GOOGLE_MCP_CLIENT_SECRET` | OAuth client loại Web application |
| `CAI_GOOGLE_MCP_STORE_KEY` | Khóa Fernet mã hóa kho token dạng file; mất khóa = phải kết nối lại mọi org |
| `CAI_GOOGLE_MCP_ACCOUNTS_FILE` | Kho token dạng file của connector kit (mặc định `.local/mcp_google/accounts.enc`) |
| `CAI_CONNECTOR_VAULT` | `file` (mặc định) \| `aws` (Secrets Manager, mỗi tài khoản một secret; bắt buộc khi `CAI_ENV=production`) \| `memory` |
| `CAI_CONNECTOR_STATE_KEY` | Khóa Fernet niêm phong state OAuth (để trống ở máy dev: khóa ngẫu nhiên mỗi lần chạy) |
| `CAI_CONNECTOR_LEDGER_DSN` | PostgreSQL cho sổ chống trùng lệnh ghi dùng chung giữa replica (trống: trong bộ nhớ) |
| `CAI_GOOGLE_DRIVE_SCOPE` | `full` \| `picked`, xem ADR 025. Để trống: kết nối của tổ chức `picked` khi có đủ hai khóa Picker, `full` khi không; kết nối cá nhân `full` (Spec 175 §7). `picked` ép mọi kết nối |
| `CAI_GOOGLE_PICKER_API_KEY`, `CAI_GOOGLE_PICKER_APP_ID` | API key của Google Picker và số project Google Cloud (A6). Phải có cả hai hoặc không có cái nào; chỉ một, hoặc sai dạng, thì server dừng khởi động |
| `CAI_GOOGLE_MCP_STORE_FILE` | File token của server cũ, chỉ để nhập một lần (mặc định `.local/mcp_google/tokens.enc`) |
| `CAI_GOOGLE_MCP_REDIRECT_URI` | Phải trùng redirect URI đã khai ở A3 |
| `CAI_GOOGLE_MCP_RETURN_URL` | Trang Kết nối của cAI mà server đưa trình duyệt về sau khi đăng nhập. Mặc định `http://localhost:5173/connections` (web tự chuyển sang Cài đặt → Kết nối, giữ tham số kết quả); phải cùng origin với địa chỉ bạn mở web (localhost khác 127.0.0.1: persona đăng nhập tạm lưu theo origin) |
| `CAI_GOOGLE_MCP_ENV_FILE` | Đổi đường dẫn file env riêng của server (hoặc `--env-file`) |

Chạy:

```shell
npm run mcp:google     # http://127.0.0.1:8766/mcp, chỉ lắng nghe loopback
npm run dev:all        # hoặc chạy cả platform; tự chạy mcp:google khi có token chia sẻ + CAI_GOOGLE_MCP_CLIENT_ID
```

### A5. Kết nối trong Cài đặt → Kết nối

1. Đăng nhập cAI bằng người có `connector.manage` (Template mẫu: `org-admin`, ví dụ `user-b-admin`) → **Cài đặt** → **Kết nối** → tab **Khám phá** → bấm thẻ **Google Drive và Sheets**, chi tiết hiện *Chưa kết nối tài khoản*.
2. **Kết nối** (nút ＋ trên thẻ hoặc nút trong chi tiết) → đọc cảnh báo tài khoản dùng chung → **Tiếp tục đăng nhập**. Trình duyệt sang màn đăng nhập Google: chọn **tài khoản agent** (test user) → *Continue* qua cảnh báo app chưa xác minh → tick đủ các quyền (xem Drive, xem/sửa Sheets, tạo file Drive) → **Allow**. Bỏ tick quyền **đọc** Drive/Sheets thì server từ chối lưu (`insufficient_scope`); bỏ tick quyền **ghi** thì vẫn kết nối (đọc được) nhưng tool ghi bị từ chối và thẻ báo cần kết nối lại để cấp quyền ghi.
3. Google chuyển về callback của server; server lưu refresh token (mã hóa) cho org rồi đưa trình duyệt về trang Kết nối: thông báo *Đã kết nối tài khoản*, chi tiết connector liệt kê tài khoản (nhãn, mặc định, sức khỏe), hộp thoại chọn tool mở sẵn → **Xác nhận kết nối**. Template có version mới chứa binding; audit `connector.enabled` và `connector.account_linked` (email, không token).
4. Người giám sát agent mở **Thành viên** → chọn agent → tab **Cấu hình** → tick `drive_search` / `drive_read` / `sheets_read` → **Lưu và áp dụng**.
5. Share folder/sheet dành cho agent cho **email tài khoản agent** (quyền Viewer; **Editor** cho sheet mà tool ghi được sửa), hoặc tạo tài liệu tổng hợp bằng chính tài khoản đó.

Nhiều tài khoản (Spec 130/131): **Thêm tài khoản** trong chi tiết connector nối thêm một tài khoản Google; tài khoản đầu là mặc định (**Đặt làm mặc định** để đổi). Agent dùng tài khoản mặc định, hoặc tài khoản do model chọn bằng đối số `account` sau khi xem `google_list_accounts`.

Ngắt: **Kết nối** → **Ngắt kết nối** → xác nhận. Server thu hồi token với Google và xóa token. Connector đang được dùng (Template có binding) thì agent giữ tool, chỉ tài khoản bị ngắt (Spec 092); kết nối lại là dùng được ngay. Server không truy cập được lúc ngắt: binding vẫn được gỡ, trang báo chưa thu hồi được tài khoản — bấm **Ngắt kết nối** lần nữa khi server chạy lại.

Hết hạn 7 ngày (Testing) hoặc bị thu hồi ở <https://myaccount.google.com/permissions>: thẻ hiện **Cần kết nối lại** → **Kết nối lại** (binding giữ nguyên).

### A6. Chọn file cho cAI bằng Google Picker (Spec 131 §5)

Hồ sơ `picked` chỉ xin `drive.file`: cAI đọc được file và thư mục người dùng chọn cho cAI, cùng file cAI tạo. Trang chọn file là trang của chính server Google (`/oauth/google/picker`); trình duyệt tự lấy token `drive.file` bằng Google Identity Services, token của server không xuống trình duyệt.

1. **APIs & Services → Library**: bật **Google Picker API**.
2. **APIs & Services → Credentials → Create credentials → API key**. **Edit API key**: *Application restrictions* = **Websites**, thêm origin của server Google (local `http://127.0.0.1:8766/*`); *API restrictions* = **Restrict key** → chỉ **Google Picker API**. API key nằm trong trang của trình duyệt (Google thiết kế như vậy), nên giới hạn referrer và API là bắt buộc; không dùng key này cho việc khác.
3. Lấy **Project number** (số, ở **IAM & Admin → Settings** hoặc trang chủ project): đây là *app id* của Picker. Không phải Project ID dạng chữ.
4. OAuth client ở A3: thêm origin của server vào **Authorized JavaScript origins** (local `http://127.0.0.1:8766`).
5. Env của server: `CAI_GOOGLE_PICKER_API_KEY=<API key>`, `CAI_GOOGLE_PICKER_APP_ID=<project number>`. Khởi động lại server; log ghi *hồ sơ scope Drive picked; Google Picker có*.
6. Danh mục connector khai `picker: true` cho `google-workspace` (danh mục local, Railway và AWS đã khai). Trang Kết nối hiện nút **Chọn file cho cAI** trên dòng tài khoản (chi tiết connector của admin, thẻ **Tài khoản của bạn**). Bấm → cửa sổ mới → đăng nhập Google nếu cần → chọn file và thư mục (chọn nhiều được, kể cả Drive dùng chung) → **Select**. Cửa sổ tự đóng, trang báo số mục đã thêm và mở sẵn danh sách mục đã chọn.

Ghi chú:

- Server kiểm từng mục bằng token của chính nó: chọn bằng một tài khoản Google khác với tài khoản đã kết nối thì mục bị bỏ qua và trang báo số mục bỏ qua.
- Thư mục: server thử liệt kê con. Thấy con thì danh sách ghi *cAI đọc cả thư mục*; không thấy thì ghi *Chỉ thư mục: chọn từng file bên trong*. Hành vi thật của Google với file có sẵn trong thư mục đã chọn chưa được kiểm (ADR 025, owner action).
- Server có hai khóa nhưng danh mục chưa khai `picker: true`: không có nút. Danh mục khai mà server thiếu khóa: bấm nút báo *Máy chủ connector chưa được cấu hình trang chọn file* (`connector_picker_not_configured`).
- Chế độ fake: trang chọn file giả liệt kê file của fixture (ô đánh dấu, nút **Chọn**), không gọi Google.

## B. Service account (cách phụ, Spec 016)

1. Bật API như A1.
2. **IAM & Admin → Service Accounts → Create service account** (ví dụ `cai-agent-reader`), không cần role IAM. **Keys → Add key → JSON**; chuyển file key ra **ngoài repo**, giới hạn quyền đọc. Tổ chức chặn tạo key (`iam.disableServiceAccountKeyCreation`) thì dùng cách A.
3. Share folder/sheet dành cho agent cho email service account (Viewer; **Editor** cho sheet/thư mục mà tool ghi được sửa hoặc tạo file vào). Token service account xin scope `drive` + `spreadsheets` (Spec 023): service account chỉ thấy những gì được share cho nó, nên phạm vi ghi thực tế = những gì share quyền Editor.
4. Env của server: `CAI_GOOGLE_SA_KEY_FILE=<đường dẫn key>` (chỉ đặt biến này mà không đặt `CAI_GOOGLE_MCP_AUTH` thì server tự chọn service account, như Spec 016; hoặc `CAI_GOOGLE_MCP_AUTH=service_account`) và `CAI_GOOGLE_MCP_SHARED_TOKEN`. Server in email service account khi khởi động.
5. Trang Kết nối hiện *Đã kết nối với <email service account>* ngay (không có bước đăng nhập); **Kết nối** mở thẳng hộp thoại chọn tool. Ngắt kết nối chỉ gỡ binding (không có token để thu hồi).

## C. Chế độ fake (test, E2E, dev không có Google)

`npm run mcp:google -- --fake` (hoặc `CAI_GOOGLE_MCP_FAKE=1`), vẫn cần `CAI_GOOGLE_MCP_SHARED_TOKEN`; bị chặn khi `CAI_ENV=production`. Dữ liệu tổng hợp `tools/mcp_google/fixtures/drive.json`; luồng OAuth giả: **Kết nối** đưa trình duyệt tới màn đồng ý giả của chính server (connector kit), mỗi tài khoản giả một dòng **Cho phép bằng <email>** (tài khoản chính `tac-tu-demo@example.test`), một dòng **chỉ quyền đọc**, và **Từ chối**. Adapter OAuth, kho token và sức khỏe là code thật; không gọi Google, token giả chỉ nằm trong bộ nhớ server.

## Tool

Đọc: `drive_search(query, max_results)`, `drive_read(file_id)`, `sheets_read(spreadsheet_id, range)`; liệt kê tài khoản đã kết nối: `google_list_accounts` (chế độ của tổ chức chọn tài khoản cá nhân hay của tổ chức, Spec 175; `personal_google_list_accounts` chỉ còn là bí danh cho Template cũ). Mọi tool nhận đối số tùy chọn `account` (account_id hoặc email; trống = mặc định), và kết quả có `account: {account_id, label}`. Kết quả JSON có `source_id` ổn định (`gdrive:<file_id>@<modified_time>`, Sheets thêm `#<range>`), cắt ở 6000 ký tự / 500 ô / 25 file và báo `truncated: true`. Trang Kết nối chỉ bật được ba tool đọc này.

## Tool ghi (Spec 023)

| Tool | Tier nên bind | Làm gì | Trần |
| --- | --- | --- | --- |
| `sheets_append_rows(spreadsheet_id, range, values)` | `W` | Thêm dòng vào cuối bảng | 100 dòng, 1000 ô |
| `sheets_update_cells(spreadsheet_id, range, values)` | `X` (server khai `destructiveHint`) | Ghi đè ô trong range có ô cụ thể (`Sheet1!B2:D5` hoặc ô neo `Sheet1!B2`); kết quả có `previous_values` (giá trị/công thức cũ của cả range) để khôi phục | 200 ô |
| `drive_create_file(name, folder_id, content, kind)` | `W` | Tạo Google Docs (`document`, content là text), Google Sheets (`spreadsheet`, content là JSON mảng hai chiều) hoặc file text (`text`); `folder_id` rỗng = My Drive | 20000 ký tự |

- `values` là **chuỗi JSON** mảng hai chiều, ví dụ `[["TCK-1002", "dong_ticket"]]` (cAI chỉ nhận đối số scalar); ô là string/number/boolean/null, tối đa 1000 ký tự. Giá trị ghi `RAW`: chuỗi bắt đầu bằng `=` không thành công thức.
- **Không bật trên trang Kết nối.** Template khai binding tier `W`/`X` + effect `kind: tool` ([hướng dẫn Template](template-guide.md)); danh mục phải `allow_write: true` (local đã bật). Agent đề xuất, con người duyệt đúng payload, platform gọi đúng một lần và lưu receipt (Spec 022).
- **Chống trùng:** server nhớ `cai/idempotency_key` (effect_key) trong `_meta` theo org: cùng khóa + cùng đối số → trả lại kết quả cũ (`replayed: true`), cùng khóa khác đối số → `idempotency_conflict`. Sổ khóa là ledger của connector kit: PostgreSQL khi đặt `CAI_CONNECTOR_LEDGER_DSN` (dùng chung giữa replica), nếu không thì trong bộ nhớ (mất khi server khởi động lại). Lỗi chắc chắn không ghi (4xx) không vào sổ, nên duyệt lại và gọi lại được.
- **Org kết nối trước Spec 023** (chỉ scope đọc): đọc vẫn chạy; tool ghi trả `insufficient_scope`; thẻ Google trên trang Kết nối báo *Tài khoản chưa cấp quyền ghi* với nút **Kết nối lại để cấp quyền ghi** (binding giữ nguyên).
- **`drive.file` và thư mục có sẵn:** theo tài liệu Google, `drive.file` chỉ cho truy cập file app tạo hoặc người dùng mở/chia sẻ với app qua Google Picker. Thư mục người dùng tạo sẵn ngoài app phải được chọn cho cAI ở trang chọn file ([A6](#a6-chọn-file-cho-cai-bằng-google-picker-spec-131-5)) thì mới dùng được làm `folder_id` ở chế độ OAuth (không thì Google trả 404 → `folder_not_accessible`); hoặc để trống `folder_id` (My Drive), hoặc dùng service account (share thư mục quyền Editor). Scope `drive` (đầy đủ, *restricted*) sẽ gỡ giới hạn này nhưng cho agent sửa/xóa mọi file của tài khoản — không chọn. Lý do chi tiết: [Spec 023](../specs/023-google-workspace-write-tools.md).

## Kiểm tra nhanh khi lỗi

| Triệu chứng | Kiểm |
| --- | --- |
| Trang Kết nối báo "Không truy cập được" | Server có chạy ở cổng 8766 không; URL trong danh mục đúng không (kết quả kiểm tra cache 30 giây) |
| "Cấu hình thiếu" | `.env` của cAI thiếu `CAI_GOOGLE_MCP_SHARED_TOKEN`, hoặc khác giá trị của server (server trả 401) |
| Đã so token khớp (hash hai file giống nhau) mà vẫn 401 | Env chỉ đọc lúc khởi động: restart cả API (`npm run dev:api`) lẫn server (`npm run mcp:google`) sau khi đổi `.env` hoặc `.local/mcp_google/server.env` |
| 401 lặp lại, audit không có dòng `authorization:connector.manage` mới khi bấm Kết nối | Request không chạm tới backend này: trình duyệt đang gọi một stack khác (thường do stack dev cục bộ chiếm cổng forwarded 5173/8000/8766 khi dùng port forwarding). Kiểm process đang nghe cổng trên máy mở trình duyệt (`ss -ltnp`, `lsof -iTCP -sTCP:LISTEN`, `netstat -ano`) |
| "Bị chặn" | Origin không nằm trong danh mục, hoặc `http://` ngoài `CAI_ENV=local|test` |
| Google báo `redirect_uri_mismatch` | Redirect URI ở A3 khác `CAI_GOOGLE_MCP_REDIRECT_URI` (kể cả `localhost` so với `127.0.0.1`, cổng, dấu `/` cuối) |
| Google báo `access_denied` / "app is being tested" | Tài khoản đăng nhập chưa có trong Test users (A2 bước 3) |
| Quay về trang Kết nối với lỗi `insufficient_scope` | Đã bỏ tick quyền Drive/Sheets ở màn đồng ý; kết nối lại và tick đủ |
| Quay về đúng trang nhưng mất phiên đăng nhập cAI | `CAI_GOOGLE_MCP_RETURN_URL` khác origin đang mở web (localhost ↔ 127.0.0.1) |
| "Phiên kết nối không hợp lệ" ở callback | State dùng một lần, hết hạn sau 10 phút; bấm Kết nối lại từ trang Kết nối |
| Tool trả `account_reauth_required`, thẻ "Cần kết nối lại" | Refresh token hết hạn (7 ngày ở Testing) hoặc bị thu hồi: **Kết nối lại** đúng tài khoản đó |
| Tool trả `account_not_connected` | Org (chế độ Dùng chung) hoặc người hỏi (chế độ Của từng người) chưa kết nối tài khoản, hoặc đã ngắt |
| Tool trả `account_not_found` | Đối số `account` không khớp tài khoản nào; chi tiết lỗi liệt kê tài khoản đã kết nối |
| Tool trả `provider_unavailable` / `provider_error` | Google không phản hồi hoặc trả 5xx sau các lần thử lại; thử lại sau, sức khỏe tài khoản hiện *degraded* |
| Tool trả `not_found` | File chưa được share cho tài khoản agent / service account, hoặc `file_id` sai |
| Server không khởi động: không giải mã được `accounts.enc` / `tokens.enc` | `CAI_GOOGLE_MCP_STORE_KEY` đổi so với lúc ghi file; khôi phục khóa cũ, hoặc xóa file token rồi kết nối lại |
| Tool trả `unsupported_file_type` | File không phải Docs/Sheets/text |
| Tool ghi trả `insufficient_scope`, thẻ báo chưa cấp quyền ghi | Org kết nối trước Spec 023 hoặc đã bỏ tick quyền ghi: **Kết nối lại để cấp quyền ghi**, tick đủ quyền |
| Tool ghi trả `permission_denied` | Tài khoản agent / service account chỉ có quyền Viewer trên file: share quyền **Editor** |
| `drive_create_file` trả `folder_not_accessible` | Thư mục không do app tạo và chưa được chọn cho cAI (giới hạn `drive.file`) hoặc sai `folder_id`: chọn thư mục ở A6, để trống `folder_id`, hoặc dùng service account |
| `drive_search` không thấy file có trong Drive | Hồ sơ `picked`: file chưa được chọn cho cAI; bấm **Chọn file cho cAI** (A6) |
| Trang chọn file báo Google từ chối hoặc cửa sổ đăng nhập bị chặn | Origin của server chưa có trong *Authorized JavaScript origins* (A6 bước 4) hoặc referrer của API key (A6 bước 2); trình duyệt chặn cửa sổ bật lên |
| Bấm **Chọn file cho cAI** báo chưa cấu hình trang chọn file | Server thiếu `CAI_GOOGLE_PICKER_API_KEY` / `CAI_GOOGLE_PICKER_APP_ID` |
| Tool ghi trả `idempotency_conflict` | Cùng effect_key đã dùng cho đối số khác (không nên xảy ra với cAI); kiểm effect trên phiếu duyệt |
