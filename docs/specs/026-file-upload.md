# SPEC 026 — Tải file lên hội thoại

> Tên tool đổi theo [Spec 063](063-tools-skills-naming-and-capabilities.md): `read_file` → `files_read`.

- Trạng thái: **Approved (thiết kế)** — 29/09/2026. Project Lead chọn: lưu nội dung trong Postgres; nhận CSV, XLSX, TXT, MD, JSON, PNG, JPG; tối đa 20 MB/file; file thuộc hội thoại, giữ lâu dài, dùng lại trong cùng hội thoại, không chia sẻ sang hội thoại khác.
- Nhánh: chưa tạo. Làm **sau Spec 024** (dùng `run_files`/sandbox) và **sau Spec 025** (cùng sửa khung chat trên web).
- Quyết định nền: [Spec 024](024-agent-code-sandbox.md) (sandbox, file của run), [Spec 015](015-unified-agent-graph.md) (giao việc, `input_refs`), ADR 007 (config), quy tắc quyền run = requester ∩ agent ∩ task.
- Bổ sung 08/10/2026 ([Spec 031 §1](031-self-hosted-sandbox-and-browser.md)): bảng `conversation_files` còn chứa file **agent chủ động lưu** (`origin = agent`, ghi agent, run và mọi nguồn đã dùng); agent bind `conversation_files` lấy được file hội thoại từ tin nhắn trước vào yêu cầu hiện tại. Ai dùng được file (Q20, 08/10/2026): hội thoại riêng → người tạo; phòng → thành viên phòng (kể cả run của thành viên dùng file tải lên); file agent tạo còn theo câu trả lời đã sinh ra nó — chưa chia sẻ với nhóm thì chỉ requester. Mục "File do agent tự tạo" ở Ngoài phạm vi dưới đây được thay bằng Spec 031 §1.
- Bổ sung 21/10/2026 ([Spec 169](169-pdf-docx-attachments.md)): nhận thêm PDF và DOCX; chữ được rút lúc tải lên (process con
  có trần), lưu thành blob riêng, agent đọc như file văn bản; tải về vẫn là file gốc.

## Mục tiêu

1. Người dùng đính kèm file vào tin nhắn (nút ghim, kéo thả); agent nhận tin dùng được file: bảng → sandbox, văn bản → đọc, ảnh → model nhìn thấy.
2. File thuộc hội thoại: tin nhắn sau trong cùng hội thoại dùng lại được; người đọc được hội thoại mới xem/tải được file.
3. Agent chỉ giao file cho agent con khi chủ động truyền (không tự lan sang cả cây).

## Ngoài phạm vi

- PDF, DOCX và loại khác (không nhận). Quét virus. Xem trước file trong trình duyệt ngoài ảnh.
- Thư viện file dùng chung cả org, chia sẻ file giữa hội thoại.
- Lưu trữ object storage (S3/GCS): để sau, cùng interface.
- File do agent tự tạo (đã có ở Spec 024 dưới dạng file của run).

## 1. Lưu trữ và API

- Bảng `conversation_files`: `file_id`, `org_id`, `conversation_id`, `uploader_ref`, `name` (đã làm sạch), `mime`, `size_bytes`, `sha256`, `content` (bytea), `table_meta` (số dòng/cột, tên cột, tên sheet với bảng), `created_at`, `deleted_at`. Interface lưu trữ tách riêng để sau đổi sang object storage.
- Route (mỗi route có `PlatformServices.authorize` + dòng trong `route_authorization.py`):
  - `POST /conversations/{id}/files` (multipart) — người gửi tin được trong hội thoại.
  - `GET /conversations/{id}/files` — danh sách (metadata).
  - `GET /files/{file_id}/content` — tải về, `Content-Disposition: attachment` (ảnh: cho phép inline để hiện thumbnail).
  - `DELETE /files/{file_id}` — người tải lên hoặc admin org; xóa mềm, tin nhắn cũ hiện "file đã xóa".
- Tin nhắn/reply mang `attachment_refs` (đã có trong schema, hiện bị bỏ trống) trỏ tới file của **chính hội thoại đó**; file khác hội thoại → từ chối.
- Kiểm tra lúc tải lên: đuôi + nội dung thật (magic bytes; XLSX là zip có `xl/workbook.xml`; CSV/TXT/MD/JSON là UTF-8 hợp lệ; JSON parse được), kích thước ≤ `CAI_UPLOAD_MAX_BYTES` (mặc định 20 MB, trần cứng theo ADR 007), số file mỗi tin ≤ `CAI_UPLOAD_MAX_FILES_PER_MESSAGE`. Audit `file.uploaded` / `file.deleted` (tên, kích thước, sha256; không nội dung).

## 2. Agent dùng file như thế nào

- Context của agent nhận tin có **danh sách file đính kèm** (tên, loại, kích thước, số dòng/cột + tên cột với bảng); nội dung không tự vào context.
- **Bảng (CSV, XLSX):** đưa vào container sandbox (Spec 024) nếu agent có `code_sandbox`; không có sandbox → model chỉ thấy metadata và vài dòng đầu (`CAI_UPLOAD_TABLE_PREVIEW_ROWS`).
- **Văn bản (TXT, MD, JSON):** tool built-in `read_file(file_id, offset?, limit?)` trả nội dung theo đoạn (trần ký tự mỗi lượt như output tool); cũng vào sandbox nếu agent có.
- **Ảnh (PNG, JPG):** gửi kèm làm input ảnh cho model của agent nhận tin ở lượt xử lý tin đó (model phải hỗ trợ ảnh; không hỗ trợ → chỉ metadata và báo hạn chế); cũng vào sandbox nếu agent có.
- **Giao việc:** agent cha truyền file cho con qua `input_refs` của assignment (đã có trong schema); con chỉ thấy file được truyền. Quyền: requester phải đọc được hội thoại chứa file.
- File là **nguồn** cite được (`file:<file_id>`), dùng được trong evidence như tài liệu người dùng cung cấp.

## 3. Web

- Khung soạn tin: nút ghim + kéo thả; chip file (tên, kích thước, tiến độ tải, xóa trước khi gửi); lỗi rõ (sai loại, quá lớn).
- Tin nhắn hiện file đính kèm (ảnh: thumbnail; khác: biểu tượng + tên, bấm tải về).
- Danh sách file của hội thoại (panel nhỏ) để đính kèm lại file cũ.
- i18n vi/en.

## Phạm vi file/module (dự kiến)

`backend/persistence/` + migration (`conversation_files`), `backend/task_services/` (upload, list, delete, gắn vào tin), `backend/api/` (route multipart, schema), `backend/tests/route_authorization.py`, `backend/harness/runtime/` (context file, `read_file`, ảnh vào request model, đưa bảng vào sandbox), `backend/template/` (built-in `read_file` bind được như tool khác), `contracts/openapi.json`, `apps/web/` (composer, tin nhắn, panel file), `.env.example`, `docs/` (platform-core, template-guide). Thêm dependency `python-multipart` nếu backend chưa có.

## Acceptance criteria

1. Tải lên đúng loại ≤ 20 MB thành công; sai loại, giả đuôi, quá lớn, quá số file → từ chối có mã lỗi rõ.
2. Người không đọc được hội thoại không liệt kê/tải/đính kèm được file; `attachment_refs` trỏ file hội thoại khác → từ chối.
3. Agent có sandbox tính được trên CSV/XLSX đính kèm; agent không có sandbox thấy metadata + preview; `read_file` đọc TXT/MD/JSON theo đoạn; ảnh đến được model.
4. Tin nhắn sau trong cùng hội thoại dùng lại file cũ; con chỉ thấy file cha truyền qua `input_refs`.
5. Xóa file: tải về trả 404/410, tin cũ hiện "file đã xóa", audit có bản ghi.
6. Unit, integration, web, E2E (tải CSV → hỏi agent scripted), route coverage xanh.

## Ghi chú thực hiện (29/09/2026)

Cài đặt chi tiết: [platform core §26](../implementation/platform-core.md#26-tải-file-lên-hội-thoại-spec-026). Các điểm spec để ngỏ hoặc phải chọn khi làm:

- **Quyền đọc nguồn `file:<file_id>` không qua grant Template.** `PlatformServices.authorize` có nhánh riêng: file chưa xóa, requester là thành viên hội thoại chứa file + `conversation.read` (có audit), và với run: file phải được đưa cho run đó hoặc run con của nó. Nhờ vậy mọi chỗ đang kiểm `source.read` (Context Builder mỗi lượt, file vào sandbox, source viewer, lịch sử tin nhắn) dùng chung một luật.
- **"Quản trị org" = `admin.view` trên org** (quyền dashboard quản trị, Spec 013); chưa có action riêng cho xóa file.
- **File agent thấy:** run gốc thấy file đính kèm tin nhắn tạo request của nó; mọi run thấy file đính kèm reply gửi cho chính nó; run con chỉ thấy file cha truyền trong `input_refs` (`file:<file_id>`) mà cha cũng thấy. "Dùng lại trong cùng hội thoại" = người dùng đính kèm lại file cũ (panel file của hội thoại); agent không tự thấy file của tin nhắn trước.
- **Cite được ngay:** mỗi file được đưa cho run là một kết quả `tool_id = attachment` (evidence `file:<file_id>` chỉ có mô tả file) gộp vào `tool_results` của run, nên model cite được file cả khi chỉ thấy metadata/ảnh, và kết quả trả cha như tool khác. `read_file` là built-in đi qua `tool_request` (như `read_metrics`), trần ký tự mỗi lượt dùng lại `CAI_MCP_MAX_OUTPUT_CHARS`.
- **Ảnh:** gửi kèm mọi lượt model của run được đưa ảnh (không chỉ lượt đầu), tổng ≤ 20 MB ảnh mỗi lượt. Model không nhận ảnh khai `"image_input": false` trong `configs/models.json` (không khai = nhận).
- **Sandbox dùng lại `run_files`:** file được đưa cho run được chép thành `run_files` `origin = attachment` (nguồn `file:<file_id>`) rồi vào container như file run khác; không áp `CAI_SANDBOX_MAX_FILE_BYTES` (đã qua trần upload) và không tính vào `CAI_SANDBOX_MAX_FILES_PER_RUN`. Mọi loại file (kể cả văn bản, ảnh) vào sandbox nếu agent có `code_sandbox`.
- **Tải lên:** một file mỗi request multipart; kiểm quyền đọc hội thoại **trước khi đọc body**, trần theo `Content-Length` rồi theo byte thật. Idempotent theo Idempotency-Key. XLSX đọc bằng `zipfile` + ElementTree (không thêm thư viện), có trần giải nén và từ chối DOCTYPE/ENTITY. `python-multipart` thêm thành dependency trực tiếp (trước chỉ có qua `mcp`).
- **Audit** `file.uploaded`/`file.deleted` là dòng `audit_events` (`resource_id = file_id`, `payload_digest = sha256:<hex>`, loại file); tên và kích thước nằm ở dòng `conversation_files` (xóa mềm giữ dòng), vì bảng audit không có cột cho tên.
- **Web:** chip file giữ ở `useConversation` để không mất khi hội thoại mới được tạo lúc tải file đầu tiên (tải file cần có hội thoại). Tin nhắn vẫn cần chữ. File đính kèm hiện trong dòng hoạt động (Spec 025) qua các dòng có sẵn: `read_file` là dòng tool; lần chạy code dùng file hiện tên file ở phần code/output — không thêm loại dòng mới.
- **Template test** `templates/_sample_files` (`org-sample-files`, người tổng hợp trong people file local): điều phối (`read_file`), agent đọc tài liệu (`read_file`), agent phân tích (`code_sandbox`), agent không tool. Không sửa `_sample`/`_sample_b`; E2E dùng agent của `_sample` (mọi agent đều thấy metadata file).
- **Chưa làm/giới hạn:** file bị xóa khi run đang chạy làm run chuyển sang chờ quyền (evidence `file:` đã vào context bị kiểm lại) — theo thiết kế, chưa có test riêng; bản chép trong `run_files` của cây run không bị xóa theo file hội thoại (không còn vào container vì kiểm quyền mỗi lượt).

## Kiểm chứng (29/09/2026, worktree, chưa merge)

| Lệnh | Kết quả |
| --- | --- |
| `npm run test:api` | 1175 passed, 3 skipped |
| `npm run test:db` (DB riêng `cai_wt_up`) | 409 passed, 1 failed: `test_stream.py::test_delta_theo_thu_tu_roi_tin_nhan_hoan_chinh_chi_toi_thanh_vien` (delta nhận được bắt đầu từ seq 4 thay vì 0 — test phụ thuộc thời gian). Chạy lại riêng `test_stream.py`: 18 passed |
| `npm test` | 136 passed |
| `npm run build` | build xong |
| `python -m api.export_contracts --check` | khớp |
| `npm run test:e2e` (cổng 8531/5531/8532/8533, DB `cai_wt_up_e2e`) | 17 passed (gồm `file-upload.spec.ts`) |

**Smoke thật (một lần, OpenAI thật, dữ liệu tổng hợp):** Template `_sample_files`, `user-files-owner` gửi `file-analyst` (có `code_sandbox`) một CSV 5 dòng (`kho,so_luong`) và một PNG 32×32 một màu, hỏi tổng theo kho và màu ảnh. Run `succeeded` sau 26,7 giây; 3 lần chạy code (liệt kê `/mnt/data`, `groupby` tổng, đọc màu ảnh bằng PIL). Kết quả đúng với dữ liệu: kho-a 13 (cao nhất), kho-b 12, kho-c 12; ảnh màu (220, 20, 20). Hai file vào container qua `run_files` `origin = attachment`. Dọn (retention 0): xóa 1 container + 2 file, kiểm lại trên Files API không còn file nào. Phát hiện: provider tự chép ảnh `input_image` vào container (`/mnt/data/<hash>-image.png`), nằm ngoài `run_files` nhưng bị xóa cùng container.
