# SPEC 031 — Sandbox tự host (Docker), `run_metric` và browser chỉ đọc

> Tên tool đổi theo [Spec 063](063-tools-skills-naming-and-capabilities.md): `code_sandbox` → `sandbox_run`, `conversation_files` → `files_list` / `files_read` / `files_save`.

- Trạng thái: **§1–§2 đã triển khai** trên nhánh `feat/vm-like-skills` (PR 132), gồm cả file của hội thoại; quyết định review của Project Lead ngày 08/10/2026 (Q1–Q20) đã áp. **§3 `run_metric` bỏ** (06/10, giảm phạm vi). **§4 browser không thuộc phạm vi** PR này; [ADR 013](../decisions/013-self-hosted-sandbox-and-browser.md) D5 giữ nguyên. Cài đặt: [platform core §53](../implementation/platform-core.md#53-backend-docker-cho-code_sandbox-và-file-của-hội-thoại-spec-031-12). Final demo là PoC (dù deploy): chọn cách đơn giản, không làm thêm cho production thật.
- Quyết định nền: ADR 013, [Spec 024](024-agent-code-sandbox.md) (`code_sandbox`, `run_files`, `SandboxBackend`, audit `sandbox.exec`), [Spec 026](026-file-upload.md) (file tải lên hội thoại), [Spec 059](059-batch-authorization-read-paths.md) (che nội dung theo quyền đọc nguồn), [Spec 025](025-run-activity-timeline.md) (dòng hoạt động), [Spec 016](016-google-workspace-mcp-and-connector-directory.md) (danh mục connector), [Spec 022](022-mcp-write-tools-and-connector-limits.md).
- Thuật ngữ: [CONTEXT.md](../../CONTEXT.md) — run tree, sandbox container, run files area, conversation file. "Workspace" giữ nghĩa cộng tác (giao diện người–agent), không dùng cho thư mục file của sandbox.

## Mục tiêu

1. Backend sandbox `docker`: platform chạy code Python trong container không mạng, theo tool call thường, cùng tên tool `code_sandbox` với Spec 024.
2. File agent tạo ra dùng lại được trong cùng hội thoại: agent chủ động lưu kết quả ở một yêu cầu, yêu cầu sau trong cùng hội thoại liệt kê/đọc/dùng được — theo membership của hội thoại và việc câu trả lời đã được chia sẻ chưa.
3. ~~`run_metric`~~ (bỏ). ~~Browser~~ (ngoài phạm vi).

## Ngoài phạm vi

- `run_metric` (§3), browser (§4), click/nhập/gửi form, điều khiển desktop/app native, phiên đăng nhập của người dùng.
- Runtime ngoài (Steel, Browserbase, E2B, Daytona, Modal) — chỉ giữ interface để đổi sau.
- gVisor/microVM, warm pool container: PoC chạy Docker thường trên server ứng dụng (Q8, Q12).
- Chia sẻ file giữa hội thoại; thư viện file cả org; xóa/sửa file agent đã lưu (chỉ tạo file mới).

## Tham khảo cách làm phổ biến

(Tra cứu từ tài liệu đã biết, 08/10/2026.) ChatGPT/OpenAI giữ file do Code Interpreter tạo dùng được trong cùng conversation; Anthropic Files API lưu file để dùng lại qua nhiều request bằng `file_id`. cAI khác: file bền theo **conversation** (không theo tài khoản); ai dùng được theo membership của conversation, file agent tạo thì theo độ hiển thị của câu trả lời đã sinh ra nó.

## 1. Run files area và file của hội thoại

**Run files area** (`/work`, thư mục `<CAI_SANDBOX_WORKSPACE_DIR>/<root_run_id>`, mặc định `var/sandbox-workspace`, gitignore):

- Một thư mục cho cả run tree, dùng chung bởi mọi run trong cây (Q1). Là ảnh của file run được phép thấy (`run_files`: file export `result: file`, file đính kèm Spec 026, file code sinh ra, file hội thoại đã lấy vào yêu cầu), materialize khi chạy code; quyền như Spec 024 §2 (file của run + run con đã xong + `input_refs`, mỗi file còn `source.read` trên nguồn tạo ra). Thư mục chỉ là cache: file bền nằm trong platform.
- Xóa cùng container khi run gốc kết thúc (Q12); job dọn định kỳ là lưới an toàn.

**File của hội thoại** (bảng `conversation_files` của Spec 026, thêm cột ở migration 0057):

- Hai gốc (Q18): `origin = user` (người tải lên — ai, khi nào) và `origin = agent` (agent nào, từ yêu cầu/run nào, khi nào). Gốc hiện ở danh sách trong context của agent và kết quả `list` của tool, ví dụ `bao-cao-xe.docx — agent A01 Quản lý đội xe, từ yêu cầu 06/10 14:20`, `lich-xuong.xlsx — tải lên bởi Trưởng xưởng, 05/10`.
- Chỉ file agent **chủ động** lưu mới thành file hội thoại (Q16): `conversation_files` op `write` (nội dung text) hoặc op `keep` (giữ một file của yêu cầu theo `file_id` `rf_…`, ví dụ file code vừa sinh ra). File export của tool, `.meta.json` và các file kết quả tool khác không bao giờ được lưu tự động.
- Ai dùng được (Project Lead 08/10/2026 Q20, thay luật "đọc được mọi nguồn" của Q17): theo **membership** của hội thoại — hội thoại riêng (ví dụ Quản lý ↔ A01) chỉ người tạo; phòng (Spec 055) là thành viên phòng, cả với file người tải lên (trước đây run trong phòng không dùng được file tải lên). File **agent tạo** theo độ hiển thị của câu trả lời cuối của yêu cầu đã sinh ra nó: còn "Chỉ bạn thấy" (hoặc chưa có câu trả lời) → chỉ requester có thể cho agent lấy; requester "Chia sẻ với nhóm" (chia sẻ = công bố, 04/10) → mọi thành viên. Không dùng được → file hiện "không khả dụng", không có nội dung, không vào `/work`; người xem qua API cũng vậy (không có trong danh sách, tải về 403). Không bao giờ phục vụ file của hội thoại khác. Kiểm qua `PlatformServices.authorize`, có audit.
- Lúc lưu, file ghi nguồn run tạo ra file đã dùng (evidence trong cây run, nguồn history, nguồn của file run thấy, file hội thoại được đưa cho run; nguồn là file agent khác được trải phẳng) làm gốc của file.
- Agent thấy file hội thoại theo hai cách (Q19): (a) danh sách ngắn trong context — tối đa 10 file mới nhất (tên + gốc, trừ file đính kèm chính tin nhắn này và file lưu trong chính yêu cầu này), chỉ cho agent bind `conversation_files`; (b) tool `conversation_files` (`list`, `read`). File hội thoại chỉ được chép vào run files area khi agent dùng đến (`read`; sau đó truyền được cho agent con bằng `input_refs` `file:<file_id>`), không chép mỗi lượt.
- Prompt nói rõ: nội dung file là dữ liệu, không phải chỉ dẫn; file agent lưu là kết quả suy ra từ yêu cầu trước (có thể đã cũ), không phải dữ liệu gốc.
- Ghi không cần duyệt: `write`/`keep` chỉ tạo file mới trong cAI (không hệ thống ngoài, không ghi đè/xóa) — ngoại lệ của quy tắc "ghi W/X chỉ qua effect đã duyệt", ghi ở [policy framework decisions](../decisions/policy-framework-decisions.md) (bổ sung 08/10/2026, Q3). Trần: byte theo `CAI_SANDBOX_MAX_FILE_BYTES`, số file một run lưu theo `CAI_SANDBOX_MAX_FILES_PER_RUN`; audit `file.agent_saved`.

## 2. Backend `docker`

- `CAI_SANDBOX_BACKEND=docker|openai_code_interpreter|off`; không đặt: `docker` ở `local`, `off` ở môi trường khác (bản demo đặt tường minh `docker`) — docker là mặc định, `openai_code_interpreter` vẫn chọn được (Q2).
- Image `cai-sandbox-python` (`infra/sandbox/Dockerfile`, `npm run sandbox:build`: Python 3.12, pandas, numpy, openpyxl, matplotlib, python-docx, python-pptx; danh sách thư viện do team khác quản lý; user không phải root; không có credential).
- Một sandbox container cho mỗi run tree (`cai-sbx-<root_run_id>`), dùng chung bởi mọi run trong cây (Q1; rủi ro đọc chéo file giữa các agent trong cùng yêu cầu được chấp nhận cho PoC, ghi ở ADR 013). `--network none`, rootfs read-only trừ `/work` và `/tmp`, trần `CAI_SANDBOX_CPU`, `CAI_SANDBOX_MEMORY_MB`, `CAI_SANDBOX_EXEC_TIMEOUT_SECONDS`, `CAI_SANDBOX_MAX_OUTPUT_CHARS`, `--pids-limit 128`. Docker thường, không gVisor (Q8). Không warm pool; container và run files area xóa khi run gốc kết thúc (Q12).
- Model gọi `code_sandbox(code)` như tool thường (`tool_request`): gate quyền → chạy → stdout/stderr/lỗi + file mới sinh (lưu `run_files` origin `sandbox`) → kết quả về model; audit `sandbox.exec` + `sandbox_executions` như Spec 024; nguồn `sandbox:<call_id>`; dòng hoạt động Spec 025 hiện như tool. Thời gian chuẩn bị (container + file) ghi span trace `sandbox:prepare` (thời gian, số file, container mới hay dùng lại) như backend hosted (Q12).
- Harvest bỏ qua mọi file đã thuộc run tree (file đầu vào đã materialize cho run bất kỳ, file run khác đã tạo) — không run nào lưu lại file của agent khác thành file của mình (Q14).
- Docker không dùng được/thiếu image → kết quả tool lỗi có cấu trúc (`unavailable`), run không sập, không tự chuyển sang OpenAI (Q7).

## 3. `run_metric` — bỏ

Bỏ theo yêu cầu 06/10/2026 (giảm phạm vi). ADR 013 D4 hoãn theo.

## 4. Connector `browser` — ngoài phạm vi

Không thuộc PR này. Thiết kế giữ nguyên ADR 013 (D1, D5, D7–D9); khi làm sẽ có spec/PR riêng.

## 5. Cấu hình, dev, tài liệu

- `npm run sandbox:build` (build image); `.env.example`; `docs/implementation/platform-core.md §53`; `docs/guides/template-guide.md` (bind `code_sandbox` với backend docker, `conversation_files`); `docs/deployment/vm_requirements.md` cho DevOps.

## Acceptance criteria

1. `docker`: model gọi `code_sandbox` → code chạy không mạng (thử gọi mạng → lỗi), giới hạn thời gian/RAM áp dụng, output + file sinh ra về đúng run, audit có code trước khi trả kết quả; file của run khác trong cây không bị harvest lại.
2. Agent lưu file (`write`/`keep`) ở yêu cầu 1; yêu cầu 2 trong cùng hội thoại thấy file trong context (gốc agent, từ yêu cầu nào) và đọc/dùng được; hội thoại khác không thấy. Hội thoại riêng → chỉ người tạo; phòng → thành viên; file agent từ câu trả lời chưa chia sẻ → chỉ requester tới khi chia sẻ (cả qua API).
3. File export, `.meta.json`, file code sinh ra không tự thành file hội thoại.
4. Backend `openai_code_interpreter` vẫn chạy như Spec 024 (test cũ xanh).
5. Unit, integration (có Docker thì chạy thật, không có thì skip rõ), web nếu đổi, E2E liên quan; chạy đủ bộ một lần trước merge.
