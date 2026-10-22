# Onboarding tester: chạy cAI local

Mục tiêu: tester mới chạy được cAI trên máy mình với Template GSM (`templates/green_sm_fleet`, org `org-green-sm`) và
thử được phòng chat "Điều hành đội xe". Chi tiết kỹ thuật đầy đủ ở [development.md](../development.md).

## 1. Quyền truy cập (Project Lead cấp)

- Quyền collaborator repo GitHub `HoangPhong210703/vsf-cAI-prj`.
- `OPENAI_API_KEY`: gửi riêng, **không commit**. Worker gọi model thật nên thiếu key thì run lỗi ngay lượt đầu.
- Tùy chọn: quyền LangSmith để xem trace (mỗi người một project, xem bước 3).

## 2. Cài đặt trên máy

| Công cụ | Phiên bản |
|---|---|
| Git | bất kỳ |
| Node.js / npm | 24.22.1 (`.node-version`) / 11.x |
| Python | 3.12 |
| uv | 0.13.x (tối thiểu 0.9.17) |
| Docker Desktop | đang chạy (PostgreSQL 17 + pgvector, cổng 5433) |

## 3. Lấy code và cấu hình

```shell
git clone https://github.com/HoangPhong210703/vsf-cAI-prj.git
cd vsf-cAI-prj
npm ci
uv sync --directory backend --locked
copy .env.example .env
```

Điền trong `.env`:

| Biến | Giá trị |
|---|---|
| `OPENAI_API_KEY` | key Project Lead gửi |
| `CAI_FLEET_DB_MCP_SHARED_TOKEN` | chuỗi ngẫu nhiên dài, ví dụ `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `CAI_GOOGLE_MCP_SHARED_TOKEN` | một chuỗi ngẫu nhiên khác |
| `CAI_GOOGLE_MCP_FAKE` | `1` (Google giả, xem mục 7) |
| `CAI_PEOPLE_FILE` | `configs/environments/local/people-green-sm.yaml` (mặc định của `.env.example`; people file duy nhất của local) |
| `LANGSMITH_PROJECT` | `cai-local-<tên>` để trace không lẫn với người khác; không dùng LangSmith thì để tracing tắt |

Không commit `.env`.

## 4. Chạy lần đầu

```shell
npm run dev:all
```

Lần đầu lệnh này tự: bật PostgreSQL (`db:up`), migrate DB, dựng DB mock đội xe, chạy các MCP server, API, worker, web và
seed Template `templates/green_sm_fleet` → `org-green-sm`. Ctrl+C dừng tất cả.

## 5. Đóng băng đồng hồ dữ liệu

Kịch bản demo dùng dữ liệu lúc 29/09/2026 06:00. Chạy theo giờ thật thì xe đã hồi phục hết và số liệu không khớp:

```shell
npm run fleet:clock -- --freeze "2026-09-29 06:10"
npm run fleet:clock -- --status
```

## 6. Dùng thử

1. Mở http://127.0.0.1:5173.
2. Chọn người mẫu: `user-fleet-manager` (Quản lý đội xe), `user-fleet-workshop` (Trưởng xưởng), `user-fleet-admin`
   (Quản trị — không thuộc phòng "Điều hành đội xe"; dùng cho màn Quản trị, ticket và trợ lý quản trị).
3. Mở phòng "Điều hành đội xe", gõ ví dụ `@A01 Quản lý đội xe sao sáng nay nhiều xe nằm không chạy được thế? xem giúp tôi`.

Xóa lịch sử chat giữa các lần thử:

```shell
npm run dev:clear-chats -- --org org-green-sm --yes
```

## 7. Google Drive

Corpus quy định của GSM (Docs trên Drive) cần kết nối Google thật. Với `CAI_GOOGLE_MCP_FAKE=1`, platform vẫn chạy, dữ liệu
đội xe và tool chỉ số vẫn đủ, nhưng tra cứu quy định trả "chưa được ingest" và tool Drive trả dữ liệu tổng hợp. Tester
cần Drive thật (lịch họp, Sheet, quy định) thì Project Lead cấp riêng cấu hình OAuth theo
[google-drive-mcp-setup.md](google-drive-mcp-setup.md) và [google-workspace-setup.md](google-workspace-setup.md).

## 8. Lỗi thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| `dev:all` báo cổng bận (8000, 5173, 8765, 8766, 8768, 5433) | Tắt tiến trình đang giữ cổng hoặc phiên `dev:all` cũ |
| Không kết nối được PostgreSQL | Mở Docker Desktop rồi chạy lại |
| Run lỗi ngay lượt đầu | Kiểm `OPENAI_API_KEY` |
| Số liệu khác kịch bản | Đồng hồ chưa đóng băng (mục 5) |
| Danh sách người mẫu thiếu `user-fleet-*` hoặc người không có role | Kiểm `CAI_PEOPLE_FILE` (mục 3) |
| Agent trả lời theo lượt cũ | Xóa lịch sử chat (mục 6) |
