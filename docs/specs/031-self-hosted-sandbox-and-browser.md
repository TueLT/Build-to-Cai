# SPEC 031 — Sandbox tự host (Docker), `run_metric` và browser chỉ đọc

- Trạng thái: **Triển khai một phần** trên nhánh `feat/vm-like-skills` (06/10/2026): §1 workspace + §2 backend `docker` + built-in `workspace_files` đã làm (doc `platform-core.md §53`); **§3 `run_metric` bị bỏ** theo yêu cầu 06/10 (giảm phạm vi); **§4 browser chưa triển khai** — khi làm sẽ gồm cả tương tác (click/nhập) qua effect có người duyệt theo [Spec 022](022-mcp-write-tools-and-connector-limits.md), không còn giới hạn "chỉ đọc" của bản đầu (xem [ADR 013 — cập nhật 06/10](../decisions/013-self-hosted-sandbox-and-browser.md), chờ Project Lead review khi mở PR). Stack thực tế: Docker thường trên cùng server (không cần VM riêng), daemon kiểm khi dùng.
- Quyết định nền: ADR 013, [Spec 024](024-agent-code-sandbox.md) (`code_sandbox`, `run_files`, `SandboxBackend`, audit `sandbox.exec`), [Spec 025](025-run-activity-timeline.md) (dòng hoạt động), [Spec 016](016-google-workspace-mcp-and-connector-directory.md) (danh mục connector), [Spec 022](022-mcp-write-tools-and-connector-limits.md).

## Mục tiêu

1. Backend sandbox `docker`: platform chạy code Python trong container không mạng, theo tool call thường, cùng tên tool `code_sandbox` với Spec 024.
2. `run_metric(metric_id, params)`: metric khai trong Template (`metrics/<id>.yaml` + `.py`), platform chạy tất định trên backend `docker`.
3. Connector `browser` pha 1 chỉ đọc (Playwright MCP trong container), cô lập theo cây run, domain allowlist; file tải về vào workspace chung với sandbox code.

## Ngoài phạm vi

- Click/nhập/gửi form (pha 2, qua effect có duyệt). Điều khiển desktop/app native. Phiên đăng nhập của người dùng.
- Runtime ngoài (Steel, Browserbase, E2B, Daytona, Modal) — chỉ giữ interface để đổi sau.
- gVisor/microVM (ghi vào `vm_requirements.md` cho DevOps; local chạy Docker thường).

## 1. Workspace theo cây run

- Thư mục `/work/<root_run_id>` (volume Docker, gốc cấu hình `CAI_SANDBOX_WORKSPACE_DIR`), tạo khi cần, xóa khi cây run xong (+ `CAI_SANDBOX_FILE_RETENTION_HOURS`). File của run (`run_files`, gồm file export `result: file`, file đính kèm Spec 026) được ghi vào workspace khi agent có quyền (quy tắc quyền Spec 024 §2 giữ nguyên; con chỉ thấy file của mình/được truyền).

## 2. Backend `docker`

- `CAI_SANDBOX_BACKEND=docker|openai_code_interpreter|off`; `local` mặc định `docker`.
- Image `cai-sandbox-python` (Dockerfile trong repo: Python 3.12, pandas, numpy, openpyxl, matplotlib, python-docx, python-pptx; user không phải root; không có credential).
- Mỗi run dùng sandbox: một container sống theo cây run (reuse trong run, như kernel), `--network none`, giới hạn `CAI_SANDBOX_CPU`, `CAI_SANDBOX_MEMORY_MB`, `CAI_SANDBOX_EXEC_TIMEOUT_SECONDS`, `CAI_SANDBOX_MAX_OUTPUT_CHARS`; read-only root filesystem trừ `/work` và `/tmp`.
- Model gọi `code_sandbox(code)` như tool thường (ToolCall): gate `tool.execute` → chạy → stdout/stderr/lỗi + file mới sinh (lưu `run_files` origin `sandbox`) → kết quả về model; audit `sandbox.exec` + `sandbox_executions` như Spec 024; nguồn `sandbox:<call_id>`; dòng hoạt động Spec 025 hiện như tool.
- Interface `SandboxBackend` mở rộng hai kiểu: `hosted` (OpenAI, giữ nguyên) và `platform_exec` (docker).
- Không còn Docker → lỗi cấu hình rõ lúc khởi động/seed, không lặng lẽ bỏ qua.

## 3. `run_metric`

- Template: `metrics/<metric_id>.yaml` (mô tả, tham số — schema phẳng, file đầu vào cần có theo tên/nguồn, phiên bản) + `metrics/<metric_id>.py` (hàm `compute(inputs: dict[str, path], **params) -> dict`, chỉ thư viện có trong image). Validator: tên, schema, file tồn tại, không import mạng/subprocess (kiểm tĩnh đơn giản), kích thước.
- Tool built-in `run_metric(metric_id, params)` bind theo agent; platform chạy code của **Template version đã pin** trong container của run; kết quả JSON + `metric_id`, `metric_version`, digest code, digest dữ liệu đầu vào → nguồn `metric:<call_id>` cite được; cùng code + cùng dữ liệu → cùng kết quả.
- Chỉ bind được khi backend `docker`; `openai_code_interpreter` → seed bị từ chối có lý do.
- AGENTS.md "Template chỉ chứa dữ liệu": code metric là dữ liệu chạy trong sandbox cô lập, không phải code platform — ghi chú bổ sung.

## 4. Connector `browser` (pha 1, chỉ đọc)

- `tools/mcp_browser/`: chạy Playwright MCP (image Microsoft Playwright) sau một lớp bọc nhỏ của cAI: bearer `CAI_BROWSER_MCP_SHARED_TOKEN`, loopback/cổng riêng, một browser context cô lập mỗi cây run (header `X-Cai-Run-Id` hoặc tương đương), đóng khi cây run xong; `--allowed-origins` lấy từ mục danh mục connector (`allowed_origins`, mặc định rỗng = từ chối hết).
- Chỉ lộ tool đọc (tier R): điều hướng, snapshot trang (accessibility tree), screenshot (trả ảnh cho model — model phải hỗ trợ ảnh), scroll/chờ, tải file (ghi vào workspace của cây run → thành `run_files` origin `browser`). Tool tương tác không có trong danh sách.
- Mỗi lệnh audit URL + digest nội dung; screenshot lưu theo retention; nội dung trang là dữ liệu (prompt platform nhắc chống injection).
- Đăng nhập web: chưa có ở pha 1 (chỉ trang không cần đăng nhập hoặc allowlist nội bộ); tài khoản dịch vụ theo org là pha sau.

## 5. Cấu hình, dev, tài liệu

- `npm run sandbox:build` (build image), `dev:all` chạy `mcp:browser` khi có token; `.env.example`; `docs/implementation/platform-core.md`; `docs/guides/template-guide.md` (bind `code_sandbox` với backend docker, `run_metric`, `browser`); `docs/deployment/vm_requirements.md` cho DevOps (tài nguyên, runtime, mạng, gVisor, giám sát).

## Acceptance criteria

1. `docker`: model gọi `code_sandbox` → code chạy không mạng (thử gọi mạng → lỗi), giới hạn thời gian/RAM áp dụng, output + file sinh ra về đúng run, audit có code trước khi chạy.
2. `run_metric`: metric Template chạy tất định (hai lần cùng kết quả, cùng digest), phiên bản theo Template pin; bind khi backend không phải docker → từ chối.
3. `browser`: đọc trang trong allowlist được, ngoài allowlist bị chặn; hai cây run không thấy tab/cookie của nhau; tải file về thành run file đọc được bằng `code_sandbox`.
4. Backend `openai_code_interpreter` vẫn chạy như Spec 024 (test cũ xanh).
5. Unit, integration (có Docker thì chạy thật, không có thì skip rõ), web nếu đổi, E2E liên quan; chạy đủ bộ một lần trước merge.
