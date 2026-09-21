# Runbook — dựng nguồn dữ liệu demo trên Google (Drive/Docs/Sheets)

> **CHƯA CHẠY THỬ.** Runbook này chưa được chạy trên bất kỳ Google Cloud project nào. Không có tài khoản Google nào được dùng để kiểm chứng các bước dưới đây. Mọi lệnh và tên nút bấm là suy ra từ tài liệu chính thức của Google (đã dẫn nguồn kèm ngày kiểm tra), không phải từ một lần chạy thành công.
>
> **Người chạy đầu tiên phải sửa lại chỗ sai trong file này** khi gặp khác biệt: tên menu, thứ tự bước, tên field, thông báo lỗi. Ghi rõ ngày sửa.

Ngữ cảnh: [ADR 008](../decisions/008-google-workspace-demo-source.md) (Proposed — chờ Project Lead duyệt). Runbook chỉ mô tả cách dựng môi trường; nó **không** là approval để viết code adapter.

Không tốn tiền, không cần pháp nhân, không cần Google Workspace. Tất cả làm bằng tài khoản Gmail miễn phí.

## 0. Chuẩn bị

| Cần có | Ghi chú |
| --- | --- |
| 4 tài khoản Gmail | 3 tài khoản người dùng demo + 1 tài khoản ingestion. Xem §3 |
| Trình duyệt | Để chạy luồng OAuth consent |
| `curl` hoặc PowerShell | Để kiểm chứng ở §9 |

Không dùng email thật của công ty, không dùng tài khoản cá nhân đang chứa dữ liệu thật — scope `drive.readonly` đọc được **toàn bộ** Drive của tài khoản ingestion (§7).

## 1. Tạo Google Cloud project

1. Mở https://console.cloud.google.com/ bằng tài khoản Gmail dùng làm chủ project.
2. Tạo project mới. Tên gợi ý: `cai-demo-week1`. Ghi lại **Project ID** (Google sinh ra, dạng `cai-demo-week1-123456`).
3. Không cần bật billing. Drive API và Sheets API dùng được ở mức free quota.

Không đưa Project ID thật vào repo. Nó thuộc `.env`, xem §8.

## 2. Bật Drive API và Sheets API

Trong Cloud Console → **APIs & Services** → **Library**, bật hai API:

| API | Vì sao cần |
| --- | --- |
| Google Drive API | Liệt kê file trong thư mục (`files.list`) và export nội dung Google Docs (`files.export`) |
| Google Sheets API | Đọc dữ liệu bảng (`spreadsheets.values.get`) |

Không bật Google Docs API: nội dung Docs lấy qua Drive `files.export` (§7), không qua Docs API.

Không bật Google Chat API: build Chat app **bắt buộc** tài khoản Google Workspace; tài khoản Gmail thường báo lỗi `Google Chat API is only available to Google Workspace users`. Nguồn: https://developers.google.com/workspace/chat/configure-chat-api (kiểm 21/09/2026). F23 đang PAUSE theo ADR 008.

## 3. Ba tài khoản Gmail và map sang principal cAI

| Tài khoản Gmail (placeholder) | Principal cAI | Có grant trong `configs/policies/org-cai-demo.json`? |
| --- | --- | --- |
| `<gmail-van-hanh>@gmail.com` | `user-van-hanh` | Có — dòng 5–67 (`agent.execute`, `source.read`, `knowledge.retrieve`, `task.create`, `notification.create`, `approval.read`, `approval.decide`, `handoff.read`) |
| `<gmail-nhan-luc>@gmail.com` | `user-nhan-luc` | Có — dòng 119–158 (`task.read` và 4 grant `source.read`) |
| `<gmail-khong-quyen>@gmail.com` | **chưa có principal** | **Không.** Cố ý |

Tài khoản thứ ba tồn tại để chứng minh đường từ chối: đăng nhập được bằng Google nhưng không đọc được số liệu/KB, vì cAI không có grant nào cho nó.

**Tài khoản thứ ba hiện CHƯA có trong `configs/policies/org-cai-demo.json`.** Thêm principal (kể cả principal không có grant nào) là **task riêng**, cần Project Lead duyệt — không làm trong lúc chạy runbook này. Hành vi từ chối cụ thể (principal không tồn tại vs. principal tồn tại nhưng không có grant) chưa được xác định trong repo; `ScopeGuard.permits` được truyền làm `access_check` vào adapter (`backend/harness/coordination/runner.py:100-101`) nhưng runbook này **chưa xác minh** hai trường hợp đó trả cùng kết quả.

Tài khoản thứ tư — tài khoản ingestion, ví dụ `<gmail-ingestion>@gmail.com` — không map sang principal nào. Nó chỉ là danh tính đọc dữ liệu từ Google (ADR 008 §4).

## 4. Cấu hình OAuth consent screen ở chế độ Testing

1. **APIs & Services** → **OAuth consent screen**.
2. User type: **External**. (Internal chỉ có với Google Workspace.)
3. App name, support email, developer contact: điền giá trị demo. Không dùng tên gợi ý đây là hệ thống của một công ty có thật.
4. Publishing status giữ nguyên **Testing**. **Không bấm "Publish app".**
5. Thêm test user: cả 4 tài khoản ở §3 (3 tài khoản demo + tài khoản ingestion). Tài khoản nào không nằm trong danh sách test user sẽ không hoàn tất được consent.

### Vì sao Testing, và giới hạn của nó

| Sự kiện | Nguồn (kiểm 21/09/2026) |
| --- | --- |
| Testing cho tối đa **100 test user**: "Projects configured with a publishing status of Testing are limited to up to 100 test users listed in the OAuth consent screen" | https://support.google.com/cloud/answer/15549945 |
| Testing **không phải** qua verification: "Apps in development/testing/staging mode are not subject to verification" | https://support.google.com/cloud/answer/13464323 |
| Nhưng app chịu "the unverified app screen and the 100-user cap" | https://support.google.com/cloud/answer/13464323 |
| Verification chỉ bắt buộc khi app lên production với restricted scope | https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification |

### Màn cảnh báo "unverified app" xuất hiện khi nào

| Trường hợp | Có cảnh báo? |
| --- | --- |
| Xin scope `openid email profile` (phần SSO Sign in with Google) | **Không.** Đây là scope không nhạy cảm |
| Xin `drive.readonly` (restricted) hoặc `spreadsheets.readonly` (sensitive) khi app chưa verified | **Có.** Test user thấy màn cảnh báo trước màn consent; phải bấm **Advanced** → **Go to \<app name\> (unsafe)** để đi tiếp |

Phân loại scope: `drive.readonly` và `drive.metadata.readonly` là **restricted**; `spreadsheets` và `spreadsheets.readonly` là **sensitive**; `drive.file` là **non-sensitive**. Nguồn: https://developers.google.com/workspace/drive/api/guides/api-specific-auth và https://developers.google.com/workspace/sheets/api/scopes (kiểm 21/09/2026).

### Hạn 7 ngày của refresh token — đọc trước khi lên lịch demo

> "A Google Cloud Platform project with an OAuth consent screen configured for an external user type and a publishing status of 'Testing' is issued a refresh token expiring in 7 days."
> — https://developers.google.com/identity/protocols/oauth2 (kiểm 21/09/2026)

Trang Audience ghi tương tự: authorization của test user hết hạn sau 7 ngày, và refresh token cũng hết hạn sau 7 ngày nếu app xin offline access (https://support.google.com/cloud/answer/15549945, kiểm 21/09/2026).

**Ngoại lệ:** không áp dụng nếu app chỉ xin `openid`, `userinfo.email`, `userinfo.profile`. Nghĩa là phần SSO Sign in with Google không dính hạn này; chỉ refresh token của **tài khoản ingestion** (xin `drive.readonly`) mới chết sau 7 ngày.

Hệ quả vận hành: nếu demo cách lần cấp token quá 7 ngày, phải chạy lại §8 để lấy refresh token mới. Kiểm tra lại token vào buổi sáng ngày demo.

## 5. Tạo thư mục Drive demo, 3 Google Docs và 1 Google Sheet

Đăng nhập Drive bằng một trong các tài khoản demo (ví dụ `<gmail-van-hanh>@gmail.com`) và tạo thư mục `cai-demo-week1`.

**Toàn bộ nội dung dưới đây là tài liệu tổng hợp phục vụ demo, KHÔNG phải dữ liệu công ty thật.** Nguồn gốc: `configs/fixtures/knowledge.json` và `configs/fixtures/metrics.json` trong repo. Mỗi tài liệu nên có một dòng đầu ghi rõ "TÀI LIỆU MÔ PHỎNG", giữ đúng tinh thần trường `note` của hai file fixture.

### 5.1 Ba Google Docs (nội dung lấy nguyên từ `configs/fixtures/knowledge.json`)

| Tên Doc | `document_id` tương ứng | `locator` |
| --- | --- | --- |
| Định nghĩa trạng thái tài xế | `fixture-dinh-nghia-trang-thai-tai-xe` | `muc-2` |
| Quy trình chuyển việc sang nhân sự | `fixture-quy-trinh-chuyen-nhan-su` | `muc-1` |
| Bản tin thời tiết khu vực | `fixture-ban-tin-thoi-tiet` | `ngay-17-18` |

Nội dung, copy nguyên văn (`configs/fixtures/knowledge.json:10`, `:16`, `:22`):

**Doc 1 — Định nghĩa trạng thái tài xế**
```
Tài liệu mô phỏng. Tài xế không hoạt động là tài xế không có chuyến nào trong ngày. Trạng thái này khác nghỉ làm có phép và khác nghỉ việc; nghỉ việc chỉ được xác định qua hồ sơ nhân sự. Không suy ra số nghỉ việc từ số không hoạt động.
```

**Doc 2 — Quy trình chuyển việc sang nhân sự**
```
Tài liệu mô phỏng. Khi số tài xế không hoạt động tăng bất thường kéo dài, bộ phận vận hành lập báo cáo có số liệu và nguồn, rồi chuyển cho trưởng phòng nhân lực xem xét. Báo cáo phải tách phần quan sát được và phần còn là giả thuyết.
```

**Doc 3 — Bản tin thời tiết khu vực**
```
Tài liệu mô phỏng. Ngày 17 và 18 tháng 9 có mưa lớn kéo dài tại khu vực A, nhiều tuyến đường ngập cục bộ. Bản tin này mô tả thời tiết, KHÔNG kết luận về nguyên nhân tài xế ngừng hoạt động.
```

Đặt mỗi đoạn dưới một heading trùng `locator` (ví dụ heading `muc-2`) để chunking theo heading có chỗ bám — heading-aware chunking là **đề xuất T06 chưa duyệt** (ADR 008 §6), không phải quy tắc đã chốt.

### 5.2 Một Google Sheet — đúng 7 dòng của `configs/fixtures/metrics.json`

Tên Sheet gợi ý: `bang-hoat-dong-tai-xe`. Tên tab gợi ý: `rows`.

Giữ **nguyên tên và thứ tự cột**: `row_id`, `date`, `region_id`, `metric_id`, `value`.

| row_id | date | region_id | metric_id | value |
| --- | --- | --- | --- | --- |
| r1 | 2026-09-14 | khu-vuc-a | tai_xe_khong_hoat_dong | 120 |
| r2 | 2026-09-15 | khu-vuc-a | tai_xe_khong_hoat_dong | 118 |
| r3 | 2026-09-16 | khu-vuc-a | tai_xe_khong_hoat_dong | 131 |
| r4 | 2026-09-17 | khu-vuc-a | tai_xe_khong_hoat_dong | 260 |
| r5 | 2026-09-18 | khu-vuc-a | tai_xe_khong_hoat_dong | 275 |
| r6 | 2026-09-14 | khu-vuc-b | tai_xe_khong_hoat_dong | 64 |
| r7 | 2026-09-17 | khu-vuc-b | tai_xe_khong_hoat_dong | 69 |

(Nguồn: `configs/fixtures/metrics.json:14-20`.)

Cột `date` nên để dạng text `YYYY-MM-DD` để tránh Sheets đổi sang serial number; adapter đọc bằng `valueRenderOption=UNFORMATTED_VALUE` (§7) nên giá trị ngày kiểu date sẽ trả về số serial.

Phần `definitions` của `metrics.json` (`tai_xe_khong_hoat_dong`: `unit` = `tài xế-ngày`, `formula_ref` = `fixture:tong-so-tai-xe-khong-hoat-dong-theo-ngay`, `baseline_value` = null) **không** đưa lên Sheet trong bước này. Nơi đặt `MetricDefinition` sau khi chuyển sang Google chưa được quyết định — ghi là **còn mở**, raise với Project Lead.

Ghi lại **Spreadsheet ID** (đoạn giữa trong URL `https://docs.google.com/spreadsheets/d/<SPREADSHEET_ID>/edit`) và **Folder ID** (đoạn cuối URL thư mục `https://drive.google.com/drive/folders/<FOLDER_ID>`).

## 6. Share thư mục cho tài khoản ingestion — read-only

1. Chuột phải thư mục `cai-demo-week1` → **Share**.
2. Thêm `<gmail-ingestion>@gmail.com` với vai trò **Viewer**.
3. Không bật "Anyone with the link". Link công khai làm mất ý nghĩa của bài kiểm chứng từ chối.
4. Nếu Google Sheet nằm trong thư mục thì nó kế thừa quyền; nếu tạo ở nơi khác, share riêng cho tài khoản ingestion ở vai trò Viewer.

### Cơ chế share này chính là thứ thay cho `Sites.Selected`

Bên Microsoft, `Sites.Selected` giới hạn app chỉ truy cập được những site được cấp riêng. Google không có tương đương ở tầng scope: `drive.readonly` cấp quyền đọc **mọi** file mà tài khoản ingestion nhìn thấy.

Ranh giới nguồn vì thế nằm ở *tài khoản* chứ không ở *scope*:

- Tài khoản ingestion phải là tài khoản trống, không được share gì khác, không lưu gì khác.
- Thư mục demo là thứ duy nhất được share cho nó.
- Gỡ share thư mục = thu hồi quyền đọc, không cần chạm vào scope hay client.

Đây là đánh đổi đã ghi trong [ADR 008](../decisions/008-google-workspace-demo-source.md) §"Đánh đổi", không phải giải pháp tương đương.

## 7. Scope và API cần dùng

Tất cả dẫn nguồn dưới đây kiểm ngày **21/09/2026**.

### 7.1 Chọn scope — có đánh đổi, chưa chốt

| Việc cần làm | Scope đủ dùng | Phân loại |
| --- | --- | --- |
| Liệt kê file trong thư mục (`files.list`) | `https://www.googleapis.com/auth/drive.readonly` hoặc `drive.metadata.readonly` | Cả hai **restricted** |
| Export nội dung Google Docs (`files.export`) | `https://www.googleapis.com/auth/drive.readonly` (hoặc `drive`, `drive.file`) | `drive.readonly` restricted |
| Đọc dữ liệu Sheet (`spreadsheets.values.get`) | `https://www.googleapis.com/auth/spreadsheets.readonly` (hoặc `drive.readonly`, `drive`, `drive.file`, `spreadsheets`) | `spreadsheets.readonly` **sensitive** |

Nguồn scope: [files.list](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/list), [files.export](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/export), [values.get](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/get). Phân loại: [Drive API scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth), [Sheets API scopes](https://developers.google.com/workspace/sheets/api/scopes).

**Đánh đổi:**

- **Tổ hợp rộng:** chỉ xin `drive.readonly`. Một scope cho cả ba việc. Đổi lại đây là restricted scope, và nó đọc được toàn bộ Drive của tài khoản ingestion.
- **Tổ hợp hẹp hơn:** `drive.metadata.readonly` + `spreadsheets.readonly`. Sheet đọc bằng scope chỉ ở mức sensitive. Nhưng `drive.metadata.readonly` **vẫn là restricted**, và **`files.export` không nhận `drive.metadata.readonly`** — trang files.export chỉ liệt kê `drive`, `drive.file`, `drive.meet.readonly`, `drive.readonly`. Vậy tổ hợp này **không** export được nội dung Google Docs.
- **`drive.file` (non-sensitive):** tài liệu mô tả là "Create new Drive files, or modify existing files, that you open with an app or that the user shares with an app while using the Google Picker API or the app's file picker". Luồng ingestion headless ở đây không dùng Google Picker. **Chưa xác minh** `drive.file` có phủ được thư mục share cho tài khoản ingestion mà không qua Picker hay không — không đoán; phải thử trước khi dựa vào.

Khuyến nghị cho tuần 1 (là **đề xuất**, Project Lead chốt theo ADR 008 §"Phạm vi còn mở"): xin `drive.readonly` + `spreadsheets.readonly`, và bù rủi ro bằng cách giữ tài khoản ingestion hoàn toàn trống.

Với phần SSO Sign in with Google, scope riêng: `openid email profile` — không nhạy cảm, không cảnh báo unverified, không dính hạn 7 ngày (§4).

### 7.2 Liệt kê file trong một thư mục

`GET https://www.googleapis.com/drive/v3/files` với query `q`. Cú pháp theo parent:

```
q = '<FOLDER_ID>' in parents and trashed = false
```

Lọc thêm theo loại file bằng `mimeType`:

| Loại | MIME type |
| --- | --- |
| Google Docs | `application/vnd.google-apps.document` |
| Google Sheets | `application/vnd.google-apps.spreadsheet` |
| Thư mục | `application/vnd.google-apps.folder` |

Nguồn: [search files](https://developers.google.com/workspace/drive/api/guides/search-files), [files.list](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/list), [MIME types](https://developers.google.com/workspace/drive/api/guides/mime-types).

`pageSize` tối đa 1000, mặc định 100 với shared drive ([files.list](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/list)). Corpus tuần 1 chỉ 4 file nên chưa cần phân trang, nhưng adapter vẫn phải xử lý `nextPageToken`.

### 7.3 Export nội dung Google Docs ra text/markdown

`GET https://www.googleapis.com/drive/v3/files/<FILE_ID>/export?mimeType=<MIME>`

| `mimeType` | Dùng cho |
| --- | --- |
| `text/markdown` | Lựa chọn chính — giữ heading để chunk theo mục |
| `text/plain` | Fallback |
| `text/html` | Không dùng |

Google Docs export được cả ba ([export formats](https://developers.google.com/workspace/drive/api/guides/ref-export-formats)).

**Giới hạn:** "The exported content is limited to 10 MB" ([files.export](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/export)). Ba tài liệu demo chỉ vài trăm byte nên không chạm ngưỡng, nhưng adapter phải báo lỗi rõ thay vì cắt cụt khi gặp file lớn.

`files.export` chỉ dùng được cho file Google Workspace (Docs/Sheets/Slides); file nhị phân thường dùng `files.get?alt=media`. Corpus demo toàn Google Docs nên chỉ cần `files.export`.

### 7.4 Đọc dữ liệu Sheet

`GET https://sheets.googleapis.com/v4/spreadsheets/<SPREADSHEET_ID>/values/<RANGE>`

| Tham số | Giá trị đề xuất |
| --- | --- |
| `<RANGE>` | `rows!A1:E8` (1 dòng header + 7 dòng dữ liệu), A1 notation |
| `majorDimension` | `ROWS` (mặc định) |
| `valueRenderOption` | `UNFORMATTED_VALUE` — lấy giá trị thô, không theo định dạng hiển thị |

Nguồn: [spreadsheets.values.get](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/get). Mặc định của `valueRenderOption` là `FORMATTED_VALUE`, trả giá trị "as they appear in the UI" — phụ thuộc locale, nên adapter phải đặt tường minh `UNFORMATTED_VALUE`.

**Chưa xác minh:** hành vi chính xác của cột `date` khi ô được Sheets nhận là kiểu date và đọc bằng `UNFORMATTED_VALUE` (tài liệu nói `dateTimeRenderOption` mặc định `SERIAL_NUMBER` khi `valueRenderOption` khác `FORMATTED_VALUE`, nhưng chưa thử). Khuyến nghị ở §5.2 là để cột `date` dạng text để tránh hẳn vấn đề này.

## 8. OAuth client và refresh token cho tài khoản ingestion

### 8.1 Loại OAuth client

**APIs & Services** → **Credentials** → **Create credentials** → **OAuth client ID** → application type **Desktop app**.

Vì sao Desktop app: luồng ở đây là một lần lấy refresh token thủ công trên máy người vận hành, không phải web app có domain và redirect URI công khai. Tài liệu Google hướng dẫn installed app dùng loại **Desktop app** với redirect loopback `http://127.0.0.1:<port>`; custom URI scheme "no longer supported due to the risk of app impersonation". Nguồn: https://developers.google.com/identity/protocols/oauth2/native-app (kiểm 21/09/2026).

Lưu `client_id` và `client_secret`. **Không commit.**

Phần SSO cho người dùng cuối (Sign in with Google) sẽ cần một client loại **Web application** riêng — nằm ngoài phạm vi runbook này, thuộc T05.

### 8.2 Luồng lấy refresh token

Đăng nhập bằng **tài khoản ingestion** (không phải tài khoản demo) khi chạy luồng này.

1. Mở URL authorization trên trình duyệt:

```
https://accounts.google.com/o/oauth2/v2/auth
  ?client_id=<CLIENT_ID>
  &redirect_uri=http://127.0.0.1:<PORT>
  &response_type=code
  &scope=https://www.googleapis.com/auth/drive.readonly%20https://www.googleapis.com/auth/spreadsheets.readonly
  &access_type=offline
  &prompt=consent
```

2. Chọn tài khoản ingestion. Gặp màn cảnh báo "unverified app" (§4) → **Advanced** → **Go to \<app name\> (unsafe)**.
3. Đồng ý consent. Trình duyệt được redirect về `http://127.0.0.1:<PORT>/?code=...`. Lấy giá trị `code` từ URL (trình duyệt sẽ báo không kết nối được nếu chưa có listener ở cổng đó — `code` trên thanh địa chỉ vẫn dùng được).
4. Đổi `code` lấy token:

```
POST https://oauth2.googleapis.com/token
  client_id=<CLIENT_ID>
  client_secret=<CLIENT_SECRET>
  code=<CODE>
  grant_type=authorization_code
  redirect_uri=http://127.0.0.1:<PORT>
```

5. Response chứa `access_token` và `refresh_token`. Lưu `refresh_token`.

Tham số của bước 4 theo https://developers.google.com/identity/protocols/oauth2/native-app (kiểm 21/09/2026); trang này ghi "refresh tokens are always returned for installed applications" và **không** liệt kê `access_type=offline` / `prompt=consent` trong bảng tham số authorization của installed app. Hai tham số đó lấy từ luồng OAuth chung. **Chưa xác minh** chúng có bắt buộc với client Desktop app hay không — giữ lại thì vô hại, `prompt=consent` còn giúp ép cấp refresh token mới khi cần gia hạn.

Khuyến nghị dùng PKCE (`code_challenge`/`code_verifier`) theo đúng tài liệu installed app. Bước trên viết dạng tối giản để đọc; adapter thật nên làm đủ PKCE.

**Refresh token này hết hạn sau 7 ngày** (§4). Lặp lại §8.2 để cấp lại.

### 8.3 Biến `.env` đề xuất

Tất cả là **placeholder**. `.env` đã được gitignore (`.gitignore:8-9`, với ngoại lệ `.env.example` ở dòng 10). Không commit giá trị thật; `.env.example` chỉ chứa tên biến và giá trị rỗng.

```
CAI_GOOGLE_CLIENT_ID=<client-id>.apps.googleusercontent.com
CAI_GOOGLE_CLIENT_SECRET=<client-secret>
CAI_GOOGLE_INGESTION_REFRESH_TOKEN=<refresh-token>
CAI_GOOGLE_DRIVE_FOLDER_ID=<folder-id>
CAI_GOOGLE_SHEET_ID=<spreadsheet-id>
CAI_GOOGLE_SHEET_RANGE=rows!A1:E8
```

Tên biến theo tiền tố `CAI_` đang dùng trong repo (`docs/development.md` dòng 135–138). Tên cuối cùng chốt cùng lúc với code adapter; đây là **đề xuất**.

Không đưa email thật của bất kỳ tài khoản nào vào repo. Mapping Gmail → principal ở §3 chỉ tồn tại ở `.env` hoặc ở tài liệu ngoài repo.

## 9. Kiểm chứng bằng lệnh

> Chưa chạy. Output dưới đây là *mong đợi* suy ra từ tài liệu API, không phải output thật.

### 9.0 Lấy access token từ refresh token

```bash
curl -s -X POST https://oauth2.googleapis.com/token \
  -d client_id="$CAI_GOOGLE_CLIENT_ID" \
  -d client_secret="$CAI_GOOGLE_CLIENT_SECRET" \
  -d refresh_token="$CAI_GOOGLE_INGESTION_REFRESH_TOKEN" \
  -d grant_type=refresh_token
```

Mong đợi: JSON có `access_token`, `expires_in` (khoảng 3599), `scope`, `token_type: "Bearer"`. Gán vào `$TOKEN` cho các bước sau.

### 9.1 Liệt kê file trong thư mục

```bash
curl -s -G https://www.googleapis.com/drive/v3/files \
  -H "Authorization: Bearer $TOKEN" \
  --data-urlencode "q='$CAI_GOOGLE_DRIVE_FOLDER_ID' in parents and trashed = false" \
  --data-urlencode "fields=files(id,name,mimeType,modifiedTime)"
```

Mong đợi: `files[]` có **4 phần tử** — 3 file `application/vnd.google-apps.document` và 1 file `application/vnd.google-apps.spreadsheet`.

PowerShell:

```powershell
$q = "'$env:CAI_GOOGLE_DRIVE_FOLDER_ID' in parents and trashed = false"
Invoke-RestMethod -Method Get -Uri "https://www.googleapis.com/drive/v3/files" `
  -Headers @{ Authorization = "Bearer $TOKEN" } `
  -Body @{ q = $q; fields = "files(id,name,mimeType,modifiedTime)" }
```

### 9.2 Export một Google Doc ra markdown

```bash
curl -s -G "https://www.googleapis.com/drive/v3/files/<FILE_ID>/export" \
  -H "Authorization: Bearer $TOKEN" \
  --data-urlencode "mimeType=text/markdown"
```

Mong đợi: body là markdown thuần, bắt đầu bằng heading (`muc-2`, `muc-1` hoặc `ngay-17-18`) rồi tới đoạn văn khớp nguyên văn `configs/fixtures/knowledge.json`.

### 9.3 Đọc Sheet

```bash
curl -s -G "https://sheets.googleapis.com/v4/spreadsheets/$CAI_GOOGLE_SHEET_ID/values/rows!A1:E8" \
  -H "Authorization: Bearer $TOKEN" \
  --data-urlencode "valueRenderOption=UNFORMATTED_VALUE"
```

Mong đợi: `values` có **8 mảng** — 1 dòng header `["row_id","date","region_id","metric_id","value"]` và 7 dòng `r1`–`r7` khớp bảng ở §5.2.

### 9.4 Bảng đọc lỗi thường gặp

| HTTP | Reason (nếu có) | Nghĩa | Xử lý |
| --- | --- | --- | --- |
| 401 | `authError` / "Invalid Credentials" | Access token hết hạn hoặc sai, hoặc thiếu scope bắt buộc | Chạy lại §9.0. Nếu vẫn 401 sau khi refresh, kiểm tra refresh token đã quá 7 ngày chưa (§4) |
| 403 | `insufficientFilePermissions` | Tài khoản ingestion không đủ quyền với file đó | Kiểm tra §6: file có nằm trong thư mục đã share không, vai trò có phải Viewer không |
| 403 | `appNotAuthorizedToFile` | App không nằm trong ACL của file | Xảy ra với scope per-file như `drive.file`; xem đánh đổi ở §7.1 |
| 403 | — (không reason như trên) | Scope xin lúc consent không phủ được API đang gọi, hoặc API chưa bật | Kiểm `scope` trả về ở §9.0; kiểm §2 đã bật đúng hai API |
| 404 | `notFound` | File không tồn tại **hoặc** tài khoản không có quyền đọc | Google trả 404 thay vì 403 khi giấu sự tồn tại của file. Kiểm §6 trước khi nghi sai ID |
| 400 | — | `q` sai cú pháp, hoặc `range` A1 notation sai tên tab | Kiểm tên tab (`rows`) và dấu nháy đơn quanh `<FOLDER_ID>` ở §7.2 |

Nguồn 401/403/404 và reason code: https://developers.google.com/workspace/drive/api/guides/handle-errors (kiểm 21/09/2026).

## 10. Bàn giao và phần còn mở

Sau khi chạy xong, người chạy đầu tiên bàn giao:

| Hạng mục | Nơi lưu |
| --- | --- |
| Project ID, Folder ID, Spreadsheet ID, client ID/secret, refresh token | `.env` trên máy vận hành. **Không** vào repo |
| Mapping Gmail → principal cAI | Ngoài repo |
| Các chỗ runbook sai so với thực tế | Sửa trực tiếp file này, ghi ngày |

Phần còn mở cần Project Lead quyết, đã liệt kê trong [ADR 008](../decisions/008-google-workspace-demo-source.md) §"Phạm vi còn mở". Liên quan trực tiếp tới runbook:

- Chốt tổ hợp scope (§7.1).
- Thêm principal thứ ba vào `configs/policies/org-cai-demo.json` (§3) — task riêng.
- Nơi đặt `MetricDefinition` sau khi chuyển sang Google (§5.2).
- Chấp nhận hay tìm cách khác cho hạn 7 ngày của refresh token (§4).
