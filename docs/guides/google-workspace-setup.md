# Runbook — dựng nguồn Google (Drive/Docs/Sheets) cho corpus của Template

> **CHƯA CHẠY THỬ.** Runbook này chưa được chạy trên bất kỳ Google Cloud project nào. Không có tài khoản Google nào được dùng để kiểm chứng các bước dưới đây. Mọi lệnh và tên nút bấm là suy ra từ tài liệu chính thức của Google (đã dẫn nguồn kèm ngày kiểm tra), không phải từ một lần chạy thành công.
>
> **Người chạy đầu tiên phải sửa lại chỗ sai trong file này** khi gặp khác biệt: tên menu, thứ tự bước, tên field, thông báo lỗi. Ghi rõ ngày sửa.

Ngữ cảnh: [ADR 008](../decisions/008-google-workspace-demo-source.md), [ADR 010](../decisions/010-knowledge-retrieval-strategies.md) và [Spec 009 §7](../specs/009-platform-core.md). Adapter Google (`backend/integrations/google_*.py`) đã có; Template chỉ **binding** tới connector `google_drive`/`google_sheets` và tham chiếu thư mục/sheet bằng `env:NAME`. Runbook mô tả cách dựng môi trường Google cho một corpus hoặc bảng số liệu mà Template khai; nội dung tài liệu là của Template, không nằm trong runbook.

> Cập nhật 25/09/2026 (Spec 009 Phase F): bỏ bộ tài liệu/số liệu và tài khoản của kịch bản demo cũ; ingest theo từng corpus bằng `--org/--corpus`.

Không tốn tiền, không cần pháp nhân, không cần Google Workspace. Tất cả làm bằng tài khoản Gmail miễn phí.

## 0. Chuẩn bị

| Cần có | Ghi chú |
| --- | --- |
| Tài khoản Gmail | 1 tài khoản ingestion (bắt buộc) + tài khoản sở hữu thư mục; tùy chọn thêm tài khoản cho người demo. Xem §3 |
| Trình duyệt | Để chạy luồng OAuth consent |
| `curl` hoặc PowerShell | Để kiểm chứng ở §9 |

Không dùng email thật của công ty, không dùng tài khoản cá nhân đang chứa dữ liệu thật — scope `drive.readonly` đọc được **toàn bộ** Drive của tài khoản ingestion (§7).

## 1. Tạo Google Cloud project

1. Mở https://console.cloud.google.com/ bằng tài khoản Gmail dùng làm chủ project.
2. Tạo project mới. Tên gợi ý: `cai-demo`. Ghi lại **Project ID** (Google sinh ra, dạng `cai-demo-123456`).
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

## 3. Tài khoản Gmail và principal cAI

| Tài khoản Gmail (placeholder) | Vai trò |
| --- | --- |
| `<gmail-ingestion>@gmail.com` | **Tài khoản ingestion** — danh tính duy nhất đọc dữ liệu từ Google (ADR 008 §4). Không map sang principal cAI nào |
| `<gmail-owner>@gmail.com` | Sở hữu thư mục Drive/Sheet, share read-only cho tài khoản ingestion (§6) |
| (tùy chọn) tài khoản cho người demo | Chỉ cần khi thử Sign in with Google (T05). Người demo và role của họ nằm trong people file (`configs/environments/local/people-green-sm.yaml` hoặc file ngoài git qua `CAI_PEOPLE_FILE`), không nằm trong runbook |

Quyền đọc corpus/nguồn trong cAI **không** đến từ Google: policy sinh từ Template (`readers` của corpus, binding của agent) và từ người được gắn vào role (Spec 009 §4). Tài khoản Google chỉ quyết định tài khoản ingestion đọc được thư mục nào.

## 4. Cấu hình OAuth consent screen ở chế độ Testing

1. **APIs & Services** → **OAuth consent screen**.
2. User type: **External**. (Internal chỉ có với Google Workspace.)
3. App name, support email, developer contact: điền giá trị demo. Không dùng tên gợi ý đây là hệ thống của một công ty có thật.
4. Publishing status giữ nguyên **Testing**. **Không bấm "Publish app".**
5. Thêm test user: mọi tài khoản ở §3 sẽ chạy consent (tối thiểu tài khoản ingestion). Tài khoản nào không nằm trong danh sách test user sẽ không hoàn tất được consent.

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

## 5. Tạo thư mục Drive cho corpus và Google Sheet cho số liệu

**Chỉ dùng dữ liệu tổng hợp hoặc dữ liệu được phép dùng cho môi trường đó.** Không đưa dữ liệu công ty thật vào tài khoản Gmail cá nhân.

### 5.1 Thư mục Drive cho một corpus

1. Tạo một thư mục cho **mỗi corpus** Template khai `source: {connector: google_drive, params: {folder_ref: env:<TÊN_BIẾN>}}` trong `corpora.yaml`.
2. Đặt tài liệu Google Docs của corpus vào thư mục. Mỗi mục nội dung nên có heading: ingest chunk theo heading, thêm tiền tố tiêu đề + đường dẫn heading và sinh locator duy nhất (ADR 010 §4, Spec 009 §7).
3. Ghi **Folder ID** (đoạn cuối URL `https://drive.google.com/drive/folders/<FOLDER_ID>`) vào `.env` dưới đúng tên biến mà Template tham chiếu (§8.3).

Chiến lược của corpus do Template chọn: `indexed` cần ingest vào pgvector (§8.4); `full_context` nạp nguyên văn vào context đầu run, không cần ingest nhưng phải nằm trong `max_tokens` của corpus và trần `CAI_TEMPLATE_FULL_CONTEXT_MAX_TOKENS`.

### 5.2 Google Sheet cho bảng số liệu (`metrics_query`)

Khi Template bind tool `metrics_query` tới connector `google_sheets` (`tools.yaml`), header của tab phải đúng thứ tự:

```
row_id, date, <các cột chiều do Template khai>, metric_id, value
```

Tên cột chiều và file định nghĩa chỉ số (`unit`, `formula_ref`, `baseline_value`) nằm trong tham số connector của Template (`backend/template/connectors.py`), không nằm trên Sheet. Cột `date` nên để dạng text `YYYY-MM-DD` để tránh Sheets đổi sang serial number; adapter đọc bằng `valueRenderOption=UNFORMATTED_VALUE` (§7) và chấp nhận cả serial.

Ghi **Spreadsheet ID** (đoạn giữa URL `https://docs.google.com/spreadsheets/d/<SPREADSHEET_ID>/edit`) vào `.env` dưới tên biến Template tham chiếu.

## 6. Share thư mục cho tài khoản ingestion — read-only

1. Chuột phải thư mục của corpus → **Share**.
2. Thêm `<gmail-ingestion>@gmail.com` với vai trò **Viewer**.
3. Không bật "Anyone with the link". Link công khai làm mất ý nghĩa của bài kiểm chứng từ chối.
4. Nếu Google Sheet nằm trong thư mục thì nó kế thừa quyền; nếu tạo ở nơi khác, share riêng cho tài khoản ingestion ở vai trò Viewer.

### Cơ chế share này chính là thứ thay cho `Sites.Selected`

Bên Microsoft, `Sites.Selected` giới hạn app chỉ truy cập được những site được cấp riêng. Google không có tương đương ở tầng scope: `drive.readonly` cấp quyền đọc **mọi** file mà tài khoản ingestion nhìn thấy.

Ranh giới nguồn vì thế nằm ở *tài khoản* chứ không ở *scope*:

- Tài khoản ingestion phải là tài khoản trống, không được share gì khác, không lưu gì khác.
- Thư mục của corpus (và Sheet số liệu) là thứ duy nhất được share cho nó.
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

`pageSize` tối đa 1000, mặc định 100 với shared drive ([files.list](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/list)). Adapter phải xử lý `nextPageToken` khi corpus lớn.

### 7.3 Export nội dung Google Docs ra text/markdown

`GET https://www.googleapis.com/drive/v3/files/<FILE_ID>/export?mimeType=<MIME>`

| `mimeType` | Dùng cho |
| --- | --- |
| `text/markdown` | Lựa chọn chính — giữ heading để chunk theo mục |
| `text/plain` | Fallback |
| `text/html` | Không dùng |

Google Docs export được cả ba ([export formats](https://developers.google.com/workspace/drive/api/guides/ref-export-formats)).

**Giới hạn:** "The exported content is limited to 10 MB" ([files.export](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/export)). Adapter phải báo lỗi rõ thay vì cắt cụt khi gặp file lớn.

`files.export` chỉ dùng được cho file Google Workspace (Docs/Sheets/Slides); file nhị phân thường dùng `files.get?alt=media`. Corpus nên chỉ gồm Google Docs để dùng `files.export`.

### 7.4 Đọc dữ liệu Sheet

`GET https://sheets.googleapis.com/v4/spreadsheets/<SPREADSHEET_ID>/values/<RANGE>`

| Tham số | Giá trị đề xuất |
| --- | --- |
| `<RANGE>` | Tên tab hoặc A1 notation, ví dụ `rows` hoặc `rows!A1:F200` |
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

### 8.3 Biến `.env`

Tất cả là **placeholder**. `.env` đã được gitignore; `.env.example` chỉ chứa tên biến và giá trị rỗng. Không commit giá trị thật.

```
CAI_GOOGLE_CLIENT_ID=<client-id>.apps.googleusercontent.com
CAI_GOOGLE_CLIENT_SECRET=<client-secret>
CAI_GOOGLE_INGESTION_REFRESH_TOKEN=<refresh-token>
# Tên do Template đặt qua env:NAME, ví dụ corpora.yaml: folder_ref: env:SAMPLE_HANDBOOK_FOLDER
SAMPLE_HANDBOOK_FOLDER=<folder-id>
# tools.yaml: spreadsheet_ref: env:SAMPLE_METRICS_SHEET
SAMPLE_METRICS_SHEET=<spreadsheet-id>
```

Ba biến `CAI_GOOGLE_*` là credential của deployment (một bộ cho mỗi deployment, O2 trong Scope §7). Biến thư mục/sheet do Template khai; thiếu biến thì nguồn trả lỗi có cấu trúc (`status: error`), không fallback sang nguồn khác.

Không đưa email thật của bất kỳ tài khoản nào vào repo.

### 8.4 Ingest một corpus `indexed`

Sau khi seed Template (`npm run template:seed -- <dir> --org <org>`; Template fixture test: `npm run template:seed-fixtures`), ingest từng corpus:

```bash
npm run google:ingest -- --org <org_id> --corpus <corpus_id>
```

Lệnh đọc cấu hình corpus từ DB (bảng `corpora` của Template version hiện hành): nguồn (`fixture_file` trong Template hoặc thư mục Drive), `top_k`, `min_similarity`. Tài liệu được chunk theo heading, embed bằng model pin trong `configs/models.json`, rồi ghi generation mới cho `(org, corpus)` trong một transaction; ingest lỗi thì generation cũ giữ nguyên. Run mới dùng generation mới ngay, không cần restart worker. Corpus `full_context` không cần ingest.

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
  --data-urlencode "q='$SAMPLE_HANDBOOK_FOLDER' in parents and trashed = false" \
  --data-urlencode "fields=files(id,name,mimeType,modifiedTime)"
```

Mong đợi: `files[]` liệt kê đúng tài liệu của corpus (`application/vnd.google-apps.document`), không có file nào ngoài thư mục đã share.

PowerShell:

```powershell
$q = "'$env:SAMPLE_HANDBOOK_FOLDER' in parents and trashed = false"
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

Mong đợi: body là markdown thuần, giữ heading của tài liệu (ingest chunk theo heading).

### 9.3 Đọc Sheet

```bash
curl -s -G "https://sheets.googleapis.com/v4/spreadsheets/$SAMPLE_METRICS_SHEET/values/rows" \
  -H "Authorization: Bearer $TOKEN" \
  --data-urlencode "valueRenderOption=UNFORMATTED_VALUE"
```

Mong đợi: dòng đầu của `values` là header `["row_id","date",<các cột chiều>,"metric_id","value"]` đúng thứ tự Template khai (§5.2), các dòng sau là dữ liệu.

### 9.4 Bảng đọc lỗi thường gặp

| HTTP | Reason (nếu có) | Nghĩa | Xử lý |
| --- | --- | --- | --- |
| 401 | `authError` / "Invalid Credentials" | Access token hết hạn hoặc sai, hoặc thiếu scope bắt buộc | Chạy lại §9.0. Nếu vẫn 401 sau khi refresh, kiểm tra refresh token đã quá 7 ngày chưa (§4) |
| 403 | `insufficientFilePermissions` | Tài khoản ingestion không đủ quyền với file đó | Kiểm tra §6: file có nằm trong thư mục đã share không, vai trò có phải Viewer không |
| 403 | `appNotAuthorizedToFile` | App không nằm trong ACL của file | Xảy ra với scope per-file như `drive.file`; xem đánh đổi ở §7.1 |
| 403 | — (không reason như trên) | Scope xin lúc consent không phủ được API đang gọi, hoặc API chưa bật | Kiểm `scope` trả về ở §9.0; kiểm §2 đã bật đúng hai API |
| 404 | `notFound` | File không tồn tại **hoặc** tài khoản không có quyền đọc | Google trả 404 thay vì 403 khi giấu sự tồn tại của file. Kiểm §6 trước khi nghi sai ID |
| 400 | — | `q` sai cú pháp, hoặc `range` A1 notation sai tên tab | Kiểm tên tab và dấu nháy đơn quanh `<FOLDER_ID>` ở §7.2 |

Nguồn 401/403/404 và reason code: https://developers.google.com/workspace/drive/api/guides/handle-errors (kiểm 21/09/2026).

## 10. Bàn giao và phần còn mở

Sau khi chạy xong, người chạy đầu tiên bàn giao:

| Hạng mục | Nơi lưu |
| --- | --- |
| Project ID, client ID/secret, refresh token, Folder/Spreadsheet ID theo tên biến của Template | `.env` trên máy vận hành. **Không** vào repo |
| Mapping Gmail → người demo | Ngoài repo (people file môi trường thật cũng ngoài git) |
| Các chỗ runbook sai so với thực tế | Sửa trực tiếp file này, ghi ngày |

Phần còn mở cần Project Lead quyết, đã liệt kê trong [ADR 008](../decisions/008-google-workspace-demo-source.md) §"Phạm vi còn mở" và Scope §7 (O2). Liên quan trực tiếp tới runbook:

- Chốt tổ hợp scope (§7.1).
- Credential theo org thay vì một bộ `CAI_GOOGLE_*` cho mỗi deployment (O2).
- Chấp nhận hay tìm cách khác cho hạn 7 ngày của refresh token (§4).

## 11. Đăng nhập cAI bằng Google và lịch họp (Spec 057)

> Cập nhật 05/10/2026 (Spec 057). **Chưa chạy thử với Google thật**; người chạy đầu tiên sửa lại tên menu/bước nếu khác.
> Code đã kiểm bằng Google giả trong test (JWKS + token endpoint giả, MCP server Google chế độ fake).

Hai OAuth client tách nhau (Q4): **đăng nhập cAI** chỉ xin `openid email profile` qua OAuth client riêng của cAI;
**Google Calendar** của từng người kết nối qua client của MCP server Google (connector `google-personal`, Spec 032,
token ở MCP server). cAI không giữ token API Google.

**Sửa 06/10/2026 — cùng tài khoản, mời ngay khi đăng nhập:** đăng nhập Google xong, người chưa kết nối Calendar (hoặc
cần kết nối lại) được chuyển thẳng tới màn đồng ý Calendar của Google, đã chọn sẵn đúng tài khoản vừa đăng nhập. Chọn
tài khoản khác → MCP server từ chối, không lưu token, cAI báo "Bạn đã chọn tài khoản Google khác với tài khoản đăng
nhập". Bấm Hủy/Từ chối → vẫn vào cAI, có thông báo "Chưa kết nối Google Calendar…" kèm nút **Kết nối**; lần đăng nhập
sau lại được mời. Nút Kết nối ở Cài đặt › Kết nối cũng chỉ nhận đúng tài khoản Google đã liên kết của người đó.

### 11.1 Google Cloud (DEVOPS)

1. Mở project đang dùng cho MCP server Google (project của tài khoản Google của org) › **APIs & Services** ›
   **Credentials** › **Create credentials** › **OAuth client ID** › loại **Web application**, đặt tên ví dụ
   "cAI sign-in". Đây là client **thứ hai** (Q8): không dùng chung client/secret với MCP server.
2. **Authorized redirect URIs**: `http://localhost:5173/api/v1/auth/google/callback` (đi qua proxy Vite của web để cookie
   phiên cùng origin), thêm URL `https://<máy demo>/api/v1/auth/google/callback` nếu có máy demo.
3. **OAuth consent screen** (Google Auth Platform › Audience):
   - Còn **Testing**: thêm từng tài khoản demo vào **Test users** (gồm tài khoản Google của org và hai tài khoản demo
     mới). Đăng nhập (chỉ openid/email/profile) không bị hạn 7 ngày; nhưng kết nối Calendar/Drive (scope nhạy cảm) bị
     hạn refresh token 7 ngày khi còn Testing (§4).
   - Muốn bỏ hạn 7 ngày: chuyển **In production** (không xin verification; tối đa 100 người dùng; người dùng thấy màn
     "Google chưa xác minh ứng dụng" một lần → **Advanced** › **Go to … (unsafe)**).
4. **APIs & Services › Library**: bật **Google Calendar API** (Drive API, Sheets API đã bật từ trước).

### 11.2 Biến môi trường của API (`.env`, không commit)

| Biến | Giá trị |
| --- | --- |
| `CAI_GOOGLE_SIGNIN_CLIENT_ID` | Client ID của client "cAI sign-in" (bước 1) |
| `CAI_GOOGLE_SIGNIN_CLIENT_SECRET` | Client secret của client đó |
| `CAI_GOOGLE_SIGNIN_REDIRECT_URI` | Bỏ trống ở local (mặc định `http://localhost:5173/api/v1/auth/google/callback`); máy demo đặt URL https của bước 2 |
| `CAI_SESSION_SECRET` | Chuỗi ngẫu nhiên ≥ 32 ký tự (`python -c "import secrets; print(secrets.token_urlsafe(48))"`) |

Thiếu một trong ba biến client id / secret / session secret → nút Google ẩn, đăng nhập bằng người mẫu như cũ (local/test/
demo). Đặt đủ mà giá trị sai (redirect không phải URL http(s), `http` ở `demo`/`production`, secret ngắn) → API từ chối
khởi động. `server.env` của MCP server Google **không đổi**. Khởi động lại API sau khi sửa `.env`.

Bước kết nối Calendar nối tiếp đăng nhập quay về qua `<origin của CAI_GOOGLE_MCP_RETURN_URL>/api/v1/auth/google/
calendar-return`: origin đó (mặc định `http://localhost:5173`) phải chuyển `/api/` về API cAI (proxy Vite ở local đã
làm vậy; máy demo đặt `CAI_GOOGLE_MCP_RETURN_URL` cùng origin với web). Sau khi cập nhật code, **khởi động lại MCP
server Google** (`npm run mcp:google`, cần bản 1.6.0) — bản cũ bỏ qua `expected_email` nên không chặn được tài khoản
khác.

Tùy chọn (giờ làm việc khi tìm giờ họp, mặc định Asia/Ho_Chi_Minh 09:30–17:30 thứ Hai–thứ Sáu):
`CAI_MEETING_TIMEZONE`, `CAI_MEETING_WORKDAY_START`, `CAI_MEETING_WORKDAY_END`, `CAI_MEETING_WORKDAYS`.

### 11.3 Trong cAI

1. **DB:** `npm run db:migrate` (migration `0053`). Seed lại Template GSM để A01 có tool/effect lịch họp (GSM là định
   nghĩa của org gốc, chạy trong space "Ban Quản lý đội xe"; Spec 087 §11):
   `npm run template:seed -- templates/green_sm_fleet --org org-green-sm --definition-only`, rồi
   `npm run space:open -- configs/environments/local/spaces-green-sm.yaml --skip-existing --upgrade`
   (MCP server Google và fleet-db phải đang chạy; danh mục connector local đã có mục `google-personal`).
2. **Email Google của từng người:** đăng nhập người có `role.manage` (ví dụ Quản trị org), mở `/members`, cột
   "Tài khoản Google" › nhập email cho từng người (email do admin nhập lúc chạy, lưu trong DB; không ghi vào repo). Lần
   đầu người đó đăng nhập bằng Google, cAI lưu `sub` của Google và từ đó khớp theo `sub`. "Gỡ liên kết" thu hồi phiên
   Google đang mở của người đó.
3. **Calendar cá nhân:** Template GSM đã khai sẵn tool `personal_calendar_*` của connector `google-personal` (trang Kết
   nối hiện connector này là đã bật). Lần đăng nhập Google đầu tiên, cAI tự mời kết nối Calendar bằng đúng tài khoản
   vừa đăng nhập (cấp quyền đọc + tạo/sửa/xóa sự kiện). Bỏ qua bước đó thì kết nối sau ở **Cài đặt › Kết nối › Tài
   khoản Google của bạn** › **Kết nối** (hoặc nút Kết nối trên thông báo) — vẫn phải chọn đúng tài khoản đó. Ai đã kết
   nối nhầm tài khoản trước 06/10/2026: **Ngắt kết nối** rồi Kết nối lại. Công tắc "Cho đồng nghiệp xem lúc rảnh/bận"
   mặc định bật; tắt thì A01 không hỏi khối bận của người đó (vẫn mời được).
4. **Thử:** đăng nhập hai tài khoản demo, cả hai kết nối Calendar, một người nhờ @A01 đặt họp 30 phút
   với người kia → duyệt thẻ sự kiện → sự kiện có link Meet trên lịch người yêu cầu, Google gửi email mời.

Lỗi thường gặp:

| Hiện tượng | Nguyên nhân |
| --- | --- |
| `/login?error=google_not_linked` | Email Google chưa được admin nhập ở `/members`, email chưa xác minh, hoặc email đã gắn tài khoản Google khác |
| `/login?error=google_failed` | Phiên đăng nhập quá 10 phút, mở callback ở trình duyệt khác, client id/secret/redirect URI sai |
| `redirect_uri_mismatch` ở Google | Redirect URI trong `.env` khác URI đã khai ở client (bước 2) |
| `user_account_not_connected` khi đặt họp | Người yêu cầu chưa Kết nối Google Calendar ở Cài đặt › Kết nối |
| "Bạn đã chọn tài khoản Google khác với tài khoản đăng nhập" (`reason=account_mismatch`) | Ở màn Google đã đổi sang tài khoản khác; Kết nối lại và giữ đúng tài khoản đăng nhập (email admin đã nhập ở `/members`) |
| Đăng nhập xong không được mời kết nối Calendar | Đã kết nối rồi; org chưa bật `google-personal`; MCP server Google không chạy; hoặc `CAI_ENV=production` |
| Sau màn đồng ý Calendar trình duyệt báo 404 ở `/api/v1/auth/google/calendar-return` | Origin của `CAI_GOOGLE_MCP_RETURN_URL` không chuyển `/api/` về API cAI |
| `attendee_not_in_org` | Người được mời không phải người trong org có email Google đã nhập |
| `not_organizer` | Dời/hủy sự kiện do người khác tổ chức |
