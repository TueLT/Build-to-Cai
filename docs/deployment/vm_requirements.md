# Yêu cầu hạ tầng cho sandbox code và browser của agent — đầu vào cho team DevOps

- Trạng thái: **Đầu vào nghiên cứu.** Team DevOps chọn tech stack và cách dựng; tài liệu này chỉ nêu yêu cầu, ràng buộc và các lựa chọn đã biết. Chưa có quyết định kỹ thuật nào ở đây là bắt buộc.
- Bối cảnh: [ADR 013](../decisions/013-self-hosted-sandbox-and-browser.md) (nới ADR 009 cho browser, không cho desktop), [Spec 031](../specs/031-self-hosted-sandbox-and-browser.md) (yêu cầu chức năng), [Spec 024](../specs/024-agent-code-sandbox.md) (sandbox hiện dùng OpenAI Code Interpreter).
- **Cập nhật 06/10/2026:** hai câu đầu của §6 đã có đáp án thực tế — sandbox code chạy **chung máy với platform, bằng Docker thường** (nhánh `feat/vm-like-skills`: `--network none`, rootfs read-only, trần CPU/RAM/PID; gVisor/microVM vẫn là khuyến nghị cho production). Browser (pha sau) dự kiến **Playwright trong container, allowlist domain ở lớp ứng dụng**; chặn egress network-level và tăng cường cô lập cho production vẫn cần DevOps chốt.
- Mọi con số dưới đây là **ước lượng**, cần DevOps đo lại.

## 1. Cần gì

Agent của platform cần hai môi trường chạy tách biệt, sống theo **cây run** (một yêu cầu của người dùng và các agent con của nó):

| Môi trường | Làm gì | Yêu cầu cô lập |
| --- | --- | --- |
| **Sandbox code** | Chạy code Python do model viết (pandas, numpy, openpyxl, matplotlib) và code metric cố định của Template, trên file dữ liệu của run | **Không có mạng.** Giới hạn CPU/RAM/thời gian. Không credential. Filesystem chỉ ghi được thư mục làm việc và /tmp. Hủy khi cây run kết thúc |
| **Browser** | Chromium headless để đọc trang web (pha 1 chỉ đọc: mở trang, đọc cấu trúc trang, chụp màn hình, cuộn, tải file) | Có mạng **chỉ tới danh sách domain được phép**; không tới mạng nội bộ, metadata endpoint của cloud hay các service của platform. Mỗi cây run một phiên riêng (cookie/tab không lẫn). Hủy khi xong |

Hai môi trường **dùng chung một thư mục làm việc theo cây run** (file browser tải về để code đọc), nhưng không chung mạng.

Platform (API, worker) gọi hai môi trường này qua một interface; cách chạy bên dưới (Docker thường, gVisor, microVM, dịch vụ ngoài) do DevOps chọn.

## 2. Thành phần hiện có trên server (từ repo)

Theo `infra/environments/production/compose.yaml`, `Dockerfile.api`, `Dockerfile.web`, `docs/development.md`:

- PostgreSQL (image `pgvector/pgvector` pg17) — DB platform.
- API FastAPI (uvicorn), worker (`python -m harness.coordination.runner`; Spec 029 cho phép nhiều process worker), web tĩnh (Vite build).
- MCP server của repo (process Python): Google Drive/Sheets (`tools/mcp_google`), fixture service desk; Spec 028 thêm `fleet-db` và DB mock `fleet_mock` (Postgres; bộ sinh v3 của Spec 035 sinh ~585 MB SQLite tạm, lớn hơn khi nạp Postgres).
- Telegram gateway (`npm run dev:telegram`, process riêng).
- Python 3.12, Node 24.

Sandbox và browser là **phần thêm mới**; DevOps quyết định chạy chung VM với platform hay tách máy.

## 3. Ước lượng tài nguyên

| Thành phần | Mỗi phiên (ước lượng) | Ghi chú |
| --- | --- | --- |
| Sandbox code | 1 vCPU, 1–2 GB RAM | Tùy kích thước dữ liệu (file tới vài chục MB) |
| Browser (Chromium) | 1 vCPU, 0,5–1 GB RAM | ~200–500 MB mỗi Chromium lúc nhàn, tăng theo trang |
| Workspace | vài trăm MB mỗi cây run | Xóa khi xong + thời gian giữ cấu hình được |
| Platform (API + 2 worker + web + MCP + Postgres) | 4 vCPU, 8 GB RAM | Chưa đo ở tải thật |

Ví dụ cỡ khởi điểm để thử với ~5 cây run đồng thời có sandbox + browser: khoảng **16 vCPU, 32 GB RAM, 200 GB SSD** (nếu platform chạy chung máy). DevOps xác nhận lại bằng đo đạc.

## 4. Yêu cầu bảo mật (bắt buộc)

1. Code do model viết và nội dung trang web là **không tin cậy**: cô lập mạnh hơn container thường được khuyến nghị (ví dụ gVisor `runsc`, Kata, Firecracker microVM, hoặc dịch vụ sandbox có sẵn).
2. Sandbox code: không mạng (kể cả DNS). Browser: egress chỉ tới allowlist (proxy hoặc firewall), chặn dải IP nội bộ và metadata endpoint.
3. Không mount Docker socket hay secret của platform vào sandbox/browser.
4. Giới hạn tài nguyên và thời gian cứng mỗi phiên; phiên treo bị hủy.
5. Log: mỗi lần chạy code và mỗi URL browser mở phải truy vết được (platform ghi audit; hạ tầng ghi log container/runtime).
6. Secret (token MCP, tài khoản dịch vụ web sau này) nằm trong secret store của môi trường, không trong image hay repo.
7. Tracing ([Spec 038](../specs/038-langsmith-tracing.md)): khi `CAI_TRACING_ENABLED=true` (chỉ `local`/`test`/`demo`), process worker cần **outbound HTTPS (443)** tới endpoint LangSmith (`api.smith.langchain.com` cho region US, hoặc `LANGSMITH_ENDPOINT`). `LANGSMITH_API_KEY` là secret của môi trường. Tracing tắt thì không cần đường ra này.

## 5. Các lựa chọn đã biết (để DevOps đánh giá, chưa chọn)

| Lựa chọn | Loại | Ghi chú |
| --- | --- | --- |
| Docker + gVisor | Tự host | Đơn giản nhất nếu đã dùng Docker; gVisor tăng cô lập |
| E2B | Mã nguồn mở + cloud | Sandbox cho agent (code, desktop, browser); tự host phức tạp hơn |
| Daytona | Mã nguồn mở, tự host | Workspace/sandbox cho agent |
| Modal Sandboxes | Dịch vụ | Serverless, dữ liệu qua Modal |
| Playwright MCP (Microsoft) | Mã nguồn mở | Lớp browser dạng MCP tool, platform nối được ngay |
| Steel | Mã nguồn mở, tự host | Hạ tầng browser cho agent (phiên, ghi lại) |
| Browserbase | Dịch vụ | Hạ tầng browser trưởng thành nhất; dữ liệu qua dịch vụ |
| Kubernetes + RuntimeClass gVisor | Tự host | Khi cần mở rộng nhiều máy |

## 6. DevOps cần trả lời

1. Chạy sandbox/browser chung máy với platform hay tách máy/cụm?
2. Runtime cô lập nào (Docker thường, gVisor, microVM, dịch vụ ngoài)? Lý do và chi phí.
3. Cách chặn egress cho browser theo allowlist và chặn hoàn toàn mạng cho sandbox code.
4. Cỡ máy khởi điểm và cách mở rộng khi số phiên đồng thời tăng.
5. Lưu trữ workspace/screenshot/log: ở đâu, giữ bao lâu, backup ra sao.
6. Giám sát: số phiên, RAM/CPU, phiên bị hủy do vượt giới hạn, cảnh báo.
7. Dữ liệu có được rời hạ tầng công ty không (nếu chọn dịch vụ ngoài) — cần Project Lead xác nhận theo loại dữ liệu.
8. Interface đề xuất để platform gọi: tạo phiên theo cây run, chạy code/lệnh browser, lấy file, hủy phiên (REST, gRPC hay SDK của dịch vụ đã chọn).

## 7. Checklist bàn giao lại cho team platform

- [ ] Tech stack đã chọn + lý do.
- [ ] Môi trường dev/staging dựng được, có hướng dẫn.
- [ ] Endpoint/interface để platform tạo và hủy phiên, chạy code, điều khiển browser (chỉ đọc).
- [ ] Chứng minh: sandbox code không ra được mạng; browser không tới được domain ngoài allowlist và mạng nội bộ; hai phiên không thấy dữ liệu của nhau.
- [ ] Giới hạn tài nguyên hoạt động (thử code vòng lặp vô hạn, dùng quá RAM).
- [ ] Chi phí ước tính theo số phiên.
