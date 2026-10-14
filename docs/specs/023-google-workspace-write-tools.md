# SPEC 023 — Tool ghi Google Workspace (Sheets, Drive) qua effect

> Tên tool đổi theo [Spec 063](063-tools-skills-naming-and-capabilities.md): `sheets_update_values` → `sheets_update_cells`, `sheets_append_values` → `sheets_append_rows`, `sheets_format_range` → `sheets_format_cells`.

- Trạng thái: **Approved (thiết kế)** — Project Lead yêu cầu 29/09/2026. Văn bản chờ Project Lead review khi mở PR.
- Nhánh: chưa tạo
- Thực hiện: đã code trong worktree (chưa commit, chờ review), xây trên phần Spec 022 chưa commit cùng worktree; chi tiết [platform core §23](../implementation/platform-core.md#23-tool-ghi-google-workspace-spec-023). Không có migration, route hay node graph mới.
- Quyết định nền: [Spec 022](022-mcp-write-tools-and-connector-limits.md) (tool ghi chỉ qua effect `kind: tool`, `allow_write`, idempotency key trong `_meta`), [Spec 016](016-google-workspace-mcp-and-connector-directory.md), [Spec 018](018-google-connector-org-oauth.md) (OAuth của org), [ADR 011](../decisions/011-tool-platform-and-connector-framework.md) D5.
- Bối cảnh: Spec 022 để tool ghi của Google ngoài phạm vi. Template cần ghi kết quả xử lý vào Google Sheets và tạo tài liệu mới trên Drive, vẫn theo quy tắc con người duyệt đúng payload trước mỗi lần ghi.

## Mục tiêu

1. MCP server Google (`tools/mcp_google`) có tool ghi: thêm dòng Sheets, ghi đè ô Sheets, tạo file Drive.
2. Template bind được các tool đó như tool W/X của Spec 022 (chỉ qua effect đã duyệt, gọi đúng một lần, receipt).
3. Scope OAuth tối thiểu cho ghi; org đã kết nối bằng scope cũ vẫn đọc được và được nhắc kết nối lại để ghi.

## Ngoài phạm vi

- Xóa file, đổi quyền chia sẻ, sửa nội dung Google Docs có sẵn, tạo thư mục.
- Google Picker (chọn file/thư mục để cấp quyền `drive.file`).
- OAuth theo từng người dùng (vẫn một tài khoản Google cho cả org, Spec 018).
- Sổ khóa chống trùng bền qua khởi động lại server (hiện trong bộ nhớ).
- Chạy thử với Google thật (chỉ fake + HTTP giả trong test).

## 1. Tool

| Tool | Tier nên bind | Annotation server | Việc làm |
| --- | --- | --- | --- |
| `sheets_append_values(spreadsheet_id, range, values)` | `W` | `readOnlyHint: false` | `values.append` (`INSERT_ROWS`) |
| `sheets_update_values(spreadsheet_id, range, values)` | `X` | `readOnlyHint: false`, `destructiveHint: true` | `values.update` trên range có ô cụ thể; trả `previous_values` |
| `drive_create_file(name, folder_id, content, kind)` | `W` | `readOnlyHint: false` | `files.create` (multipart); `kind`: `document` (Docs từ text), `spreadsheet` (Sheets từ CSV sinh ra từ JSON), `text` |

- **Đối số scalar.** `inputSchema` của cAI chỉ nhận object phẳng gồm scalar và không có `default` (`domain/payload_schema.py`), payload effect cũng vậy (`EffectFieldValue`). Vì vậy `values` (và `content` của `spreadsheet`) là **chuỗi JSON** mảng hai chiều; `folder_id` là chuỗi bắt buộc, rỗng = My Drive (không dùng tham số tùy chọn vì sinh `default`).
- **Giới hạn** (hằng số của server, đề xuất khởi điểm chưa chốt): chuỗi `values` ≤ 20000 ký tự; append ≤ 100 dòng, ≤ 1000 ô; update ≤ 200 ô của range; ô ≤ 1000 ký tự; `content` ≤ 20000 ký tự; tên ≤ 200 ký tự. Vượt trần hoặc sai dạng → `invalid_argument`, không ghi.
- **Ghi `RAW`**: chuỗi bắt đầu bằng `=` không thành công thức (chặn công thức do model sinh, ví dụ `IMPORTXML` gửi dữ liệu ra ngoài).
- **Ghi đè có giới hạn và khôi phục được:** range phải có ô cụ thể (`Sheet1!B2:D5`) hoặc một ô neo (`Sheet1!B2`, mở rộng theo kích thước `values`); `values` phải nằm trong range. Ngay trước khi ghi, server đọc range với `valueRenderOption=FORMULA` và trả `previous_values` (đủ kích thước range, ô trống là `""`) cùng `restore_hint`: con người khôi phục bằng một effect `sheets_update_values` khác. Kết quả chỉ vào receipt dưới dạng digest (Spec 022), nội dung đầy đủ nằm trong kết quả tool agent nhận.
- **Lỗi có cấu trúc** (`isError`, `{"error": {"code", "message"}}`, không kèm nội dung lỗi của Google hay token):

| Mã | Khi nào |
| --- | --- |
| `google_not_connected` / `google_reauth_required` | Như Spec 018 (chưa kết nối, refresh token hết hạn/thu hồi, Google trả 401) |
| `insufficient_scope` | Tài khoản của org chưa cấp scope ghi (kết nối trước Spec 023, bỏ chọn quyền ghi) hoặc Google trả 403 `ACCESS_TOKEN_SCOPE_INSUFFICIENT` |
| `permission_denied` | 403 khác: tài khoản chỉ có quyền xem file / thư mục (cần Editor) |
| `folder_not_accessible` | Tạo file với `folder_id` mà Google trả 404 (không tồn tại hoặc `drive.file` không thấy) |
| `not_found`, `unsupported_file_type`, `invalid_argument`, `rate_limited`, `google_error` | File không có / không phải Sheets / đối số sai hoặc Google 400 / 429 / lỗi khác |
| `idempotency_conflict` | Cùng idempotency key đã dùng với đối số khác |

## 2. Chống trùng

- Server đọc `cai/idempotency_key` trong `_meta` của `tools/call` (effect_key, Spec 022). Sổ khóa theo (org, khóa) giữ kết quả **thành công** kèm dấu vân tay (tool + đối số): cùng khóa + cùng đối số → trả lại kết quả cũ kèm `replayed: true`, không gọi Google; cùng khóa khác đối số → `idempotency_conflict`; lỗi không được nhớ (không ghi gì nên lần sau được thử lại). Lời gọi cùng khóa chạy tuần tự (khóa theo key).
- Sổ khóa trong bộ nhớ process, tối đa 1000 mục, giữ 24 giờ (hằng số đề xuất). Server khởi động lại thì mất: cAI vẫn không tự gọi lại (Spec 022), nên rủi ro chỉ còn khi con người chủ động tạo đề xuất mới.

## 3. Scope và kết nối

- OAuth xin thêm `https://www.googleapis.com/auth/spreadsheets` và `https://www.googleapis.com/auth/drive.file` cạnh `drive.readonly` + `spreadsheets.readonly` (+ `openid`, `email`). Scope đọc vẫn bắt buộc; scope ghi tùy người dùng cho phép. Server lưu tập scope Google đã cấp theo org (file token mã hóa); bản ghi không có tập scope (kết nối trước Spec 023) coi là chỉ đọc.
- **Phát hiện chính về `drive.file`** (tài liệu chính thức của Google, [Choose Google Drive API scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth), [Sheets API scopes](https://developers.google.com/workspace/sheets/api/scopes)): `drive.file` là scope *non-sensitive*, cho "create new Drive files, or modify existing files, that you open with an app or that the user shares with an app while using the Google Picker API or the app's file picker". Tài liệu không nói thư mục có sẵn dùng được làm parent; các báo lỗi cộng đồng (không phải tài liệu chính thức) cho thấy Google trả 404 khi `parents` là thư mục app không được mở/tạo. Kết luận: với `drive.file`, **không** tạo được file vào thư mục người dùng tạo sẵn ngoài app (cAI không có Picker); chưa kiểm với Google thật.
- **Chọn scope ít quyền nhất vẫn đủ dùng:**
  - Sheets có sẵn: `drive.file` không sửa được Sheets app không tạo, nên cần `spreadsheets` (*sensitive*, mọi Sheets tài khoản sửa được). Chỉ ghi được file tài khoản có quyền Editor.
  - Tạo file: `drive.file` đủ để tạo ở My Drive; thư mục có sẵn thì không. Scope `drive` (*restricted*, xem/sửa/xóa mọi file) gỡ giới hạn nhưng quá rộng cho agent — **không chọn**. Thay vào đó: `folder_id` rỗng (tạo ở My Drive rồi di chuyển tay), hoặc chế độ service account.
  - **Service account** không có màn đồng ý và chỉ thấy file/thư mục được chia sẻ cho chính nó, nên token xin `drive` + `spreadsheets`: phạm vi ghi thực tế = những gì được chia sẻ quyền Editor (kể cả tạo file trong thư mục chia sẻ). Đổi so với Spec 016 (trước chỉ `drive.readonly` + `spreadsheets.readonly`); deployment chỉ đọc vẫn nên chia sẻ quyền Viewer.
- `GET /admin/oauth/status` trả thêm `write_access` (bool): `connected` + đủ scope ghi (service account luôn `true`). cAI (`integrations/mcp_account.py`) đọc trường tùy chọn này; `ConnectorAccountView.write_access` (`bool | null`). Trang Kết nối: mục `allow_write` mà tài khoản `connected` với `write_access: false` → ghi chú "Tài khoản chưa cấp quyền ghi…" + nút **Kết nối lại để cấp quyền ghi** (đi lại luồng đăng nhập; binding giữ nguyên). Tool đọc không bị ảnh hưởng.

## 4. Danh mục, Template, trang Kết nối

- Danh mục local (`configs/environments/local/mcp-directory.yaml`), danh mục test (`tests/mcp_support.GOOGLE_ENTRY`) và E2E (`tools/e2e/start-backend.mjs`): `google-workspace` có `allow_write: true`. Tier của mục vẫn `RX` (tool đọc bật từ trang Kết nối).
- Template khai binding W/X (`server_ref: directory:google-workspace`, `auth_ref` của mục) + effect `kind: tool` như Spec 022; tool W/X không vào `tools` của agent. Ví dụ trong [hướng dẫn Template](../guides/template-guide.md) §4.8.
- **Trang Kết nối không biến tool ghi thành tool gọi trực tiếp:** xem trước/bật trả lý do `write_tool` cho tool server khai `readOnlyHint: false` (thêm vào `UnbindableReason`; `destructiveHint: true` vẫn là `destructive_hint`). FE khóa checkbox và hiện "tool ghi: chỉ dùng qua effect khai trong Template…"; body bật chỉ gửi tool đọc.
- Ví dụ tổng hợp: test tích hợp ghép vào bản sao `_sample_b` binding `sheet_log_append` (W, `sheets_append_values`) + effect `log_ticket_action` cho kb-researcher. `_sample_b` trong repo **không đổi** (thêm binding Google vào mẫu sẽ khiến seed mẫu cần server Google và coi connector Google là "đã bật" cho org-sample-b, làm lệch flow Spec 016/018 hiện có).
- Fixture fake (`fixtures/drive.json`): thêm Sheets ghi được `fake-sheet-nhat-ky-xu-ly`, thư mục `fake-folder-bao-cao-agent` (app truy cập được), `fake-folder-phong-ban` (`app_access: false`, giả lập giới hạn `drive.file`); `fake-sheet-ticket-tuan` khai `access: reader` (giả lập tài khoản chỉ có quyền xem). Ghi chạy trên bản sao trong bộ nhớ (`FakeBackend.reset()`, `writes`).

## Phạm vi file/module

`tools/mcp_google/` (server, google_backend, oauth, fixtures), `backend/integrations/mcp_account.py`, `backend/task_services/connectors.py`, `backend/api/schemas/connectors.py`, `contracts/openapi.json` + `apps/web/src/api/schema.d.ts` (sinh lại), `apps/web/` (trang Kết nối, i18n), `configs/environments/local/mcp-directory.yaml`, `tools/e2e/start-backend.mjs`, `backend/tests/`, `tests/e2e/connections.spec.ts`, `docs/` (spec, platform-core §23, hướng dẫn Google, hướng dẫn Template).

## Acceptance criteria

1. Server liệt kê 3 tool đọc + 3 tool ghi với annotation đúng; `inputSchema` nằm trong tập con cAI nhận.
2. Append/update/create trên fake: kết quả đúng, `previous_values` khôi phục được; đối số sai/vượt trần → `invalid_argument`, không ghi; file chỉ quyền xem → `permission_denied`; thư mục `drive.file` không thấy → `folder_not_accessible`.
3. Cùng idempotency key → một lần ghi, lần sau `replayed: true`; khác đối số → `idempotency_conflict`; khóa theo org.
4. Kết nối chỉ scope đọc (hoặc bản ghi Spec 018) → tool ghi `insufficient_scope`, tool đọc vẫn chạy, `write_access: false`, trang Kết nối nhắc kết nối lại; kết nối lại đủ scope → ghi được.
5. Backend Google thật (HTTP giả): append/update `RAW`, create multipart có `parents`, map lỗi 401/403 scope/403 quyền/404 thư mục/400/429.
6. Luồng effect đầy đủ với fake: đề xuất → người duyệt thấy connector `google-workspace`, tool, tier, đối số → gọi đúng một lần → receipt → agent nhận kết quả; gọi lại cùng effect_key không ghi thêm.
7. Trang Kết nối: tool ghi không chọn được (`write_tool` / `destructive_hint`), `allow_write` của Google `true`.
8. Unit, integration, web, build, E2E xanh; tài liệu cập nhật.

## Verification

Đã chạy tuần tự trên DB riêng của worktree, không gọi Google hay OpenAI (MCP server Google chế độ fake + HTTP giả + model scripted):

- `npm run test:api`: 956 passed, 3 skipped (gồm `test_mcp_google_write.py` mới và hai sửa test của Spec 022).
- `npm run test:db`: 384 passed (gồm `test_google_write_effect.py`: 2 test).
- `npm test`: 22 file, 108 test passed. Lần chạy đầu (chạy song song với `test:api`) báo lỗi; chạy lại riêng thì xanh, chưa tìm nguyên nhân lần lỗi đó.
- `npm run build`: thành công (sau khi sửa một lỗi kiểu trong test mới).
- `npm run test:e2e` (cổng thay thế 8130/5230/8835/8836): 15 passed, gồm `connections.spec.ts` có kiểm tool ghi bị khóa.
- Cập nhật 14/10/2026 — kiểm lần đầu với Google thật (OAuth của org, tài khoản đã cấp đủ scope ghi, `write_access: true`): chạy MCP server bằng `npm run mcp:google` và gọi qua client production của cAI (`integrations.mcp_client.call_tool`, gửi đúng `_meta.cai/idempotency_key`). Đã chạy thật trên sheet demo `demo-sheet-rows`: `sheets_describe` + `sheets_read` (đọc đúng cấu trúc), `sheets_append_rows` (ghi thành công `A164:E164`, đọc lại từ Google đúng nội dung), gọi lại cùng idempotency key → `replayed: true`, không ghi thêm dòng; `sheets_delete_rows` xóa đúng dòng test (kiểm tra nội dung dòng trước khi xóa), trả `deleted_rows` + `undo`, đọc lại sạch. Sau test, sheet hoàn tác về trạng thái gốc.
- Vẫn chưa kiểm với Google thật: `sheets_update_cells`, `sheets_insert_rows`, `sheets_format_cells`, `sheets_set_note`; hành vi `drive.file` với thư mục có sẵn; định dạng lỗi 403 thật (phiên trên chỉ đi happy-path); luồng effect đầy đủ của cAI (đề xuất → duyệt → receipt) với Google thật (bản ghi trên gọi thẳng tool với idempotency key).

## Kết quả review

Chưa có.
