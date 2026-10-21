# SPEC 169 — Tài liệu PDF và DOCX trong hội thoại

- Trạng thái: **Approved** 21/10/2026, quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026 cho vòng 1 của kế
  hoạch production (`/mnt/project-files/plans/streams/README.md`, quy tắc 1: Q&A của rule 6 được miễn; mọi quyết định ghi ở
  mục [Quyết định](#quyết-định)).
- Issue/PR: PR của thread "Platform features backlog" (bước 7 của kế hoạch).
- Owner và nhóm phối hợp: BE + FE
- Người/ngày phê duyệt: owner (Project Lead), chấp thuận chung 21/10/2026
- Bảng north-star (`/mnt/project-files/research/north-star/north-star-map.md`): CV-3 (thêm loại file: vòng này là chữ của
  PDF và Word, cho brief và hướng dẫn thương hiệu).
- Nền: [Spec 026](026-file-upload.md) (tải file lên hội thoại), [Spec 031](031-self-hosted-sandbox-and-browser.md) §1
  (file của hội thoại) và [Spec 063](063-tools-skills-naming-and-capabilities.md) (`files_read`),
  [Spec 064](064-storage-refactor.md) (kho blob).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `676a225`.

## Bối cảnh

Người dùng mục tiêu (đội marketing của doanh nghiệp nhỏ) gửi brief, hướng dẫn thương hiệu, báo giá dưới dạng PDF hoặc
Word. Spec 026 chỉ nhận CSV, XLSX, TXT, MD, JSON, PNG, JPG; PDF và DOCX bị từ chối 415 (`backend/domain/uploads.py`). Agent
đọc file văn bản bằng `files_read` theo đoạn ký tự; bảng qua sandbox; ảnh gửi kèm request model.

## Cách ngành làm

| Hệ thống | PDF/Word | Ghi chú |
|---|---|---|
| ChatGPT ([File uploads FAQ](https://help.openai.com/en/articles/8555545-file-uploads-faq)) | rút chữ để tìm và đọc; ảnh trong PDF chỉ đọc ở gói/ model có thị giác | trần 512 MB/file, 2M token chữ mỗi tài liệu |
| Claude ([PDF support](https://docs.claude.com/en/docs/build-with-claude/pdf-support)) | mỗi trang có chữ rút ra + ảnh trang | trần 100 trang, 32 MB mỗi request |
| Grok Bot (bảng north-star CV-3) | ảnh, audio, video, PDF, Word, Excel, PowerPoint | 6 file một lần |
| Open WebUI, LibreChat | rút chữ khi tải lên (pypdf/Tika), chia đoạn, đưa vào RAG | parser chạy phía server |

Điểm chung: chữ được rút **một lần lúc tải lên**, không mỗi lượt; file gốc giữ để tải về; bản scan không có chữ được nói rõ
(hoặc chuyển qua OCR/thị giác, ngoài phạm vi vòng này).

## Quyết định

1. **Rút chữ lúc tải lên, lưu thành blob riêng.** `conversation_files.text_sha256` trỏ blob chữ UTF-8 (kho blob của org,
   Spec 064), `text_meta` = `{format, pages, chars, truncated}` (migration 0077, cột nullable). File gốc giữ nguyên để tải
   về. Loại file là `text` (agent đọc như văn bản), mime giữ gốc. Lý do: rút một lần, không phụ thuộc model nhận PDF, mọi
   đường đọc (`files_read`, source viewer, bản chép trong `/work`) dùng cùng phần chữ.
2. **Parser chạy trong process con có trần.** PDF là định dạng phức tạp, parser từng có lỗi DoS (vòng lặp vô hạn, ăn bộ
   nhớ). Mỗi file một process `python -m task_services.document_text_worker`: trần bộ nhớ 512 MB, trần CPU và thời gian
   `CAI_DOCUMENT_TEXT_TIMEOUT_SECONDS` (mặc định 30, tối đa 120), env tối thiểu (không mang secret của API), tối đa
   `CAI_DOCUMENT_TEXT_CONCURRENCY` (mặc định 2) process cùng lúc mỗi process API; hết chỗ quá lâu → 503
   `document_text_busy`. Đo: PDF 300 trang (390 KB) rút trong khoảng 4 giây, khoảng 40 MB RSS.
3. **PDF bằng pypdf** (BSD, thuần Python, pin `6.21.1`; `cryptography` có sẵn qua dependency khác cho PDF mã hóa AES).
   Mỗi trang mở đầu `--- Trang N ---` để agent dẫn số trang. Tối đa 1000 trang, 1.000.000 ký tự (`truncated`). PDF có mật
   khẩu mở → 422 `file_encrypted`; PDF chỉ đặt quyền (mật khẩu người đọc rỗng) thì đọc được.
4. **DOCX đọc thẳng Office Open XML** (không thêm dependency, như XLSX của Spec 026): đoạn văn theo thứ tự; tiêu đề nhận
   theo **tên** style gốc (`heading N`, `title`; Word bản địa đổi style ID nhưng giữ tên tiếng Anh) → `#`; mục danh sách →
   `- `; bảng → `| ô | ô |`. Bỏ header/footer, chú thích, ghi chú lề, phần đã xóa của theo dõi thay đổi; phần chèn được
   giữ. XML có DOCTYPE/ENTITY bị từ chối; trần giải nén chống zip bomb.
5. **Bản scan được nhận, không lỗi.** Không có lớp chữ → `text_meta.chars = 0`, không có blob chữ. Chip trên web và ghi chú
   cho model nói rõ "không có lớp chữ (có thể là bản scan)"; `files_read` trả lỗi có cấu trúc. OCR là việc sau.
6. **File agent lưu dạng PDF/DOCX** (`files_save` từ sandbox) vẫn là loại `file` như trước: chữ chỉ rút khi người dùng tải
   lên.
7. **Chưa có Excel/PowerPoint/audio/video mới**: CV-3 vòng này chỉ là PDF và Word (brief, hướng dẫn thương hiệu).

## Phạm vi

### Backend

- `domain/uploads.py`: nhận `pdf`, `docx` (loại `text`); `looks_like` kiểm nhanh trong process API (`%PDF-` trong 1024
  byte đầu; DOCX là zip có `word/document.xml`). `describe_for_model` thêm số trang, số ký tự hoặc "không có lớp chữ".
- `domain/documents.py` (thuần): `pdf_text`, `docx_text`, `DocumentText.meta`.
- `task_services/document_text.py` (cha: semaphore, subprocess, ánh xạ lỗi) và `task_services/document_text_worker.py`
  (con: tự đặt `RLIMIT_AS`/`RLIMIT_CPU`, tắt log, JSON qua stdout).
- `task_services/files.py`: rút chữ sau khi kiểm loại, trước khi bind digest; lỗi 422 `file_encrypted`/`file_unreadable`.
- `persistence/conversation_files.py`: `create(document_text=, text_meta=)`, `ConversationFileContent.read_text`,
  `PgConversationFiles.text`, `PgRunAttachments.text`; `persistence/sandbox.py` `text`; `persistence/blobs.py`
  `blob_references()` thêm `conversation_files.text_sha256` (GC giữ blob chữ).
- `harness/runtime/attachments.py`: `FileReader` đọc phần chữ; ghi chú tài liệu (số trang, dòng trang, không có hình và
  bố cục, bị cắt, bản scan); `readable` chỉ khi có chữ. `harness/runtime/conversation_files.py`: `files_read` file hội thoại
  tài liệu đọc phần chữ (không chặn theo cỡ file gốc), bản chép `rf_` của tài liệu đọc qua file hội thoại gốc.
- `task_services/evidence.py`: source viewer của `file:` hiện phần chữ đã rút.
- API: `ConversationFileView.text_meta` (`FileTextMeta`); upload thêm 503 trong contract.

### Web

- Nhận `.pdf`, `.docx` (`ALLOWED_UPLOAD_EXTENSIONS`). Chip: sau khi gửi xong byte hiện "Đang đọc chữ trong …"; xong hiện
  "cỡ · N trang"; bản scan và tài liệu bị cắt có cảnh báo màu hổ phách; lỗi `file_encrypted`, `file_unreadable`,
  `document_text_busy` có câu riêng. Panel file của cuộc trò chuyện hiện số trang và cảnh báo. Chuỗi vi + en.

## Acceptance

1. Tải lên PDF có chữ → 201, `text_meta` có số trang và số ký tự; agent đọc được chữ bằng `files_read` theo đoạn, có dòng
   trang; tải về là file gốc. *(test_document_upload, test_documents, documents.spec.ts)*
2. Tải lên DOCX → tiêu đề, danh sách, bảng giữ cấu trúc trong chữ. *(test_documents)*
3. PDF bản scan → 201, `chars = 0`, chip cảnh báo, agent được báo không đọc được. *(test_documents, test_document_upload,
   test_conversation_files, documents.spec.ts)*
4. PDF có mật khẩu → 422 `file_encrypted`; file giả đuôi/hỏng → 422 `file_content_mismatch`; quá lâu hoặc process con chết
   → 422 `file_unreadable`; hết chỗ → 503 `document_text_busy`. *(test_documents, test_document_upload)*
5. Parser không chạy trong process API: process con có trần bộ nhớ/CPU/thời gian và env không có secret. *(test_documents)*
6. Blob chữ được GC coi là còn dùng; source viewer hiện chữ, không phải byte PDF. *(test_document_upload, documents.spec.ts)*
7. Browser: `tests/e2e/documents.spec.ts` (`@goal:H2`, `@ns:CV-3`).

## Ngoài phạm vi

- OCR cho bản scan, đọc ảnh/biểu đồ trong PDF (gửi trang dưới dạng ảnh cho model có thị giác).
- XLSX đã có; PPTX, DOC (Word cũ), ODT, audio, video.
- Chia đoạn và đưa tài liệu hội thoại vào RAG (`knowledge_search`); agent đọc theo đoạn bằng `files_read`.
- Rút chữ lại cho file đã tải lên trước migration 0077 (trước đó PDF/DOCX bị từ chối nên không có dòng nào).
