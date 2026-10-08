# ADR 013 — Sandbox tự host và browser cho agent (nới ADR 009 về computer use)

- Trạng thái: **Proposed** — Project Lead yêu cầu 30/09/2026 ("sandbox + computer use"); tech stack giao team DevOps nghiên cứu ([`vm_requirements.md`](../deployment/vm_requirements.md)), chưa implement. Ba điểm D2, D4, D5 là **mặc định do Claude chọn khi Project Lead chưa trả lời**, cần Project Lead review khi mở PR.
- **Cập nhật 08/10/2026 (Project Lead review PR 132):** Spec 031 §1–§2 đã triển khai (backend `docker`, run files area, file của hội thoại); §3 `run_metric` bỏ; §4 browser ngoài phạm vi PR này — D5 giữ nguyên như dưới.
- Decision owner: Project Lead
- Spec liên quan: [Spec 031](../specs/031-self-hosted-sandbox-and-browser.md); [Spec 024](../specs/024-agent-code-sandbox.md); [Spec 022](../specs/022-mcp-write-tools-and-connector-limits.md); [ADR 009](009-platform-first-scope-reset.md); [ADR 011](011-tool-platform-and-connector-framework.md)

## Bối cảnh

- ADR 009 cấm khôi phục Shared VM, computer use, teach-by-demo.
- Spec 024 dùng OpenAI Code Interpreter: code chạy trong response của OpenAI (platform chỉ audit sau), dữ liệu lên OpenAI, không chạy được code cố định nên đã bỏ `run_metric`.
- Project Lead muốn agent làm được phần lớn việc Claude in Chrome làm (đọc trang web, bảng tính "cho người đọc", dashboard) và giữ dữ liệu trên hạ tầng của mình.

## Quyết định

- **D1 — Nới ADR 009 cho browser, không cho desktop.** Cho phép agent dùng **trình duyệt headless trong container cô lập** qua connector MCP. Vẫn cấm: Shared VM, điều khiển desktop/ứng dụng native, dùng phiên đăng nhập trình duyệt của người dùng, teach-by-demo.
- **D2 — Hai backend sandbox cùng tồn tại** *(mặc định, chờ review)*: `openai_code_interpreter` (Spec 024) và `docker` (mới). Template giữ tên tool `code_sandbox`; backend chọn theo deployment (`CAI_SANDBOX_BACKEND`). Mặc định local: `docker`.
- **D3 — Backend `docker` chạy code như tool call thường:** model gửi code → platform chạy trong container → trả output; mọi lần chạy đi qua gate `tool.execute` + audit **trước** khi chạy. Container code **không có mạng**, giới hạn CPU/RAM/thời gian, workspace theo cây run, xóa khi xong.
- **D4 — `run_metric` quay lại, chỉ trên backend `docker`** *(mặc định, chờ review)*: metric là code + khai báo trong Template, platform chạy tất định; model chỉ chọn metric và tham số.
- **D5 — Browser pha 1 chỉ đọc** *(mặc định, chờ review)*: `navigate`, snapshot trang (accessibility tree), screenshot, scroll, tải file về workspace. Click/nhập/gửi là pha 2, đi qua effect có con người duyệt (Spec 022). Danh sách domain được phép khai trong danh mục connector, mặc định rỗng (từ chối hết).
- **D6 — Dùng phần mềm có sẵn:** runtime (Docker/gVisor, E2B, Daytona, Modal, Steel, Browserbase, Playwright MCP…) do team DevOps chọn; platform giữ interface để đổi runtime không đổi Template.
- **D7 — Browser và code tách container, chung workspace:** browser có mạng theo allowlist; code không mạng. File browser tải về nằm trong workspace để code đọc.
- **D8 — Danh tính khi đăng nhập web:** tài khoản dịch vụ theo org lưu trong secret của deployment; không dùng mật khẩu/phiên của người dùng.
- **D9 — Nội dung trang web là dữ liệu, không phải chỉ dẫn** (chống prompt injection): prompt platform nhắc rõ; hành động có tác động luôn qua duyệt.

## Một sandbox container cho mỗi run tree (Project Lead 08/10/2026)

- Mọi run trong một run tree (một tin nhắn/yêu cầu và các run con) dùng chung một sandbox container và một run files area (`/work`); container và thư mục xóa khi run gốc kết thúc.
- Lý do: final demo là PoC — đơn giản và nhanh (mỗi yêu cầu tạo container một lần, file con trả về cha không phải chép lại).
- Rủi ro chấp nhận: các agent trong cùng một yêu cầu đọc được file của nhau trên đĩa của container (`source.read` chỉ chặn ở bước đưa file vào và ở kết quả); không chia sẻ giữa các yêu cầu hay hội thoại.

## Hệ quả

- Thêm vận hành: image, giới hạn tài nguyên, dọn container, hardening (gVisor khi triển khai thật). Mỗi Chromium ~200–500 MB RAM.
- Mỗi lần chạy code là một bước model (tốn budget, chậm hơn Code Interpreter) nhưng được governance đầy đủ.
- Máy dev cần Docker (đã có cho Postgres).
- Cần tài liệu yêu cầu hạ tầng cho DevOps (`vm_requirements.md`) khi Spec 031 xong.
