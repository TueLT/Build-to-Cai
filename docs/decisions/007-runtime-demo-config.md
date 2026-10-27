# ADR 007 — Config vận hành và tài khoản demo

> 20/09/2026. Project Lead: “t08 ok cho vào config”, “t04 ok làm theo suggestion”; T05 và T01/T02 vẫn đang quyết định. Project Lead sau đó làm rõ T04: đề xuất bộ tài khoản/agent và giữ cấu hình dễ thay đổi. Bộ agent theo dõi tin tức mới vẫn là đề xuất, không tự thêm vào task config.

## T08 đã triển khai

> Thay một phần bởi [Spec 177](../specs/177-config-out-of-env.md): thông số tinh chỉnh (stream, poll, timeout, trần
> output, batch) là mặc định trong code (`backend/env_registry.py`); hạn duyệt ở Cài đặt › Tổ chức; `VITE_CAI_POLL_*` là
> hằng số của web. Environment chỉ giữ biến của deployment (`docs/deployment/environment.md`).

Environment là nguồn cấu hình vận hành; `.env.example` là mẫu công khai. Không sửa `.env`/secret của người dùng trong PR. Đổi environment cần restart API/worker; đổi `VITE_*` cần restart Vite hoặc rebuild FE khi deploy. Không thêm UI Settings.

| Biến | Giá trị mẫu | Consumer |
| --- | --- | --- |
| `CAI_PAGE_DEFAULT_LIMIT` / `CAI_PAGE_MAX_LIMIT` | 50 / 100 | Các list API; thiếu thì dùng hai giá trị đã duyệt này |
| `CAI_STREAM_HEARTBEAT_SECONDS` | 15 | SSE heartbeat |
| `CAI_STREAM_POLL_SECONDS` | 1 | SSE đọc outbox phía server |
| `CAI_STREAM_MAX_DURATION_SECONDS` | 900 | Thời lượng kết nối SSE |
| `CAI_STREAM_RETENTION_SECONDS` | 86400 | Cửa sổ replay cursor, không phải retention toàn bộ dữ liệu |
| `CAI_STREAM_BATCH_LIMIT` | 200 | Lô event SSE |
| `CAI_OUTBOX_DISPATCH_BATCH` | 100 | Lô dispatcher |
| `CAI_WORKER_POLL_SECONDS` | 1 | Worker nhận việc |
| `CAI_MODEL_TIMEOUT_SECONDS` / `CAI_MODEL_MAX_OUTPUT_TOKENS` | 120 / 4000 | Model call; giữ các giá trị mẫu hiện có |
| `CAI_APPROVAL_TTL_HOURS` | 24 | Hạn approval; giữ giá trị mẫu hiện có |
| `VITE_CAI_POLL_INTERVAL_MS` / `VITE_CAI_POLL_MAX_ATTEMPTS` | 3000 / 40 | FE polling tạm hiện có, giữ hành vi cũ tới khi task SSE FE hoàn tất |

Các số phải dương/hữu hạn; batch/token/page là số nguyên. Default page không vượt max; request vượt max trả 422. Config server sai trả 503 cho request liên quan hoặc chặn worker khởi động. Ngoài pagination, backend vẫn yêu cầu khai biến rõ ràng. Chỉ `VITE_*` được expose cho browser, tuyệt đối không dùng prefix này cho secret.

Conversations/messages giới hạn số dòng ngay trong SQL. Requests/tasks/notifications được phân trang sau bước lọc quyền hiện có; chúng vẫn đọc tập dữ liệu trước khi cắt trang, cần tối ưu query khi tăng dữ liệu. FE hiện đọc tiếp `next_cursor` để không mất run/task ở trang sau; chưa phải UI phân trang. SSE frontend/reconnect, audit failure semantics, queue/lease/slow-client limits vẫn là các task/chi tiết riêng, không tự đánh dấu toàn T08 hoàn tất.

## T04 — bộ demo chỉnh được bằng config

- `configs/demo-users.json`: `user-van-hanh`, `user-nhan-luc`, `user-khong-quyen`; seed idempotent vào DB. Tài khoản negative không có grant.
- `configs/policies/org-cai-demo.json`: grant cụ thể theo action/resource; không wildcard. Bổ sung quyền conversation/request/notification của vận hành và quyền đọc task do mình giao HR; HR giữ quyền đọc task/nguồn demo hiện có và notification của mình.
- Agent identity vẫn ở `configs/agents/`; không thêm grant human approval cho agent. Không thêm agent headline mới khi chưa có implementation tương ứng.
- Seed principal không tự cấp quyền. Sửa policy cần restart API/worker vì policy hiện được cache trong process. Các route vẫn phải kiểm membership và policy; grant trong file không chứng minh route đã enforce đầy đủ.
- `X-Dev-User` chỉ local/test như trước; chưa thay SSO hay xác nhận tài khoản Entra thật. T05 vẫn pending. Mô hình group-conversation/enterprise roles chưa được chốt bằng demo này.

## Giữ nguyên phần chưa quyết định

T01/T02 (metric, baseline, ngưỡng, bằng chứng/claim mưa lụt) và T05 (tenant/site/SSO/consent) vẫn pending. Không sửa fixture hay công nhận connector/RAG thật. P1/P2 về approval discovery/notification cũng chưa được lần xác nhận này duyệt riêng.

## Căn cứ

[FastAPI settings](https://fastapi.tiangolo.com/advanced/settings/) và [environment variables](https://fastapi.tiangolo.com/environment-variables/): cấu hình môi trường tách khỏi code/secret. Tái sử dụng environment loader hiện có của uv/Vite; không thêm dependency.
