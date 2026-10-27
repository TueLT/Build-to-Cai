# Onboarding tester: chạy cAI local

Mục tiêu: tester mới chạy được cAI trên máy mình với org trống `org-new` (Template khởi đầu `templates/starter`) và dựng
thử một tổ chức cùng trợ lý quản trị. Chi tiết kỹ thuật đầy đủ ở [development.md](../development.md).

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
| `CAI_GOOGLE_MCP_SHARED_TOKEN` | chuỗi ngẫu nhiên dài, ví dụ `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `CAI_GOOGLE_MCP_FAKE` | `1` (Google giả, xem mục 7) |
| `CAI_PEOPLE_FILE` | `configs/environments/local/people-new-org.yaml` (mặc định của `.env.example`) |
| `LANGSMITH_PROJECT` | `cai-local-<tên>` để trace không lẫn với người khác; không dùng LangSmith thì để tracing tắt |

Không commit `.env`.

## 4. Chạy lần đầu

```shell
npm run dev:all
```

Lần đầu lệnh này tự: bật PostgreSQL (`db:up`), migrate DB, chạy các MCP server, API, worker, web và tạo org trống
`org-new` từ `templates/starter`. Ctrl+C dừng tất cả.

## 5. Dùng thử

1. Mở http://127.0.0.1:5173.
2. Chọn người mẫu `user-new-admin` (Quản trị tổ chức mới).
3. Trò chuyện với trợ lý quản trị, gõ ví dụ `Giúp tôi dựng tổ chức của tôi từ đầu`; duyệt thẻ diff để áp Template.

Xóa lịch sử chat giữa các lần thử:

```shell
npm run dev:clear-chats -- --org org-new --yes
```

## 6. Google Drive

Với `CAI_GOOGLE_MCP_FAKE=1`, platform vẫn chạy và tool Drive trả dữ liệu tổng hợp. Tester cần Drive thật (lịch họp,
Sheet, tài liệu) thì Project Lead cấp riêng cấu hình OAuth theo
[google-drive-mcp-setup.md](google-drive-mcp-setup.md) và [google-workspace-setup.md](google-workspace-setup.md).

## 7. Lỗi thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| `dev:all` báo cổng bận (8000, 5173, 8765, 8766, 5433) | Tắt tiến trình đang giữ cổng hoặc phiên `dev:all` cũ |
| Không kết nối được PostgreSQL | Mở Docker Desktop rồi chạy lại |
| Run lỗi ngay lượt đầu | Kiểm `OPENAI_API_KEY` |
| Danh sách người mẫu thiếu `user-new-admin` | Kiểm `CAI_PEOPLE_FILE` (mục 3) |
| Agent trả lời theo lượt cũ | Xóa lịch sử chat (mục 5) |
