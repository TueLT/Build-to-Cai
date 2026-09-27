# Hướng dẫn — service account cho MCP server Google Drive/Sheets (Spec 016)

> **CHƯA CHẠY THỬ VỚI GOOGLE THẬT.** Test tự động chỉ chạy chế độ fake (dữ liệu tổng hợp). Các bước dưới đây suy ra từ tài liệu chính thức của Google Cloud (service account, Drive API v3, Sheets API v4), chưa được kiểm trên một project thật. Người chạy đầu tiên sửa lại chỗ khác biệt (tên menu, thứ tự bước, thông báo lỗi) và ghi lại kết quả thử thủ công theo acceptance 10 của [Spec 016](../specs/016-google-workspace-mcp-and-connector-directory.md).

Ngữ cảnh: [Spec 016](../specs/016-google-workspace-mcp-and-connector-directory.md), [platform core §18](../implementation/platform-core.md#18-google-drivesheets-qua-mcp-và-danh-mục-connector-spec-016). Khác với [runbook Google cho corpus](google-workspace-setup.md) (OAuth refresh token của tài khoản ingestion, ingest vào corpus `indexed`): ở đây agent đọc Drive/Sheets **lúc chạy** qua MCP server `tools/mcp_google`, bằng **một service account cho cả org**.

## Điều cần hiểu trước

- **Service account thấy gì thì mọi người dùng agent có tool đó thấy nấy.** ACL Drive không được kiểm theo từng người; quyền cAI (ai chạy được agent nào, agent nào được gắn tool nào) là cổng duy nhất (Q1).
- Chỉ share cho service account các folder/sheet **dành cho agent**, tách theo audience. Không share Drive cá nhân, không share dữ liệu mà không phải ai chạy agent cũng được xem.
- Chỉ đọc: scope `drive.readonly` và `spreadsheets.readonly`; server không có tool ghi.
- Key service account là secret: nằm **ngoài repo**, chỉ server `mcp:google` đọc (qua env của server), không bao giờ đi qua API/worker của cAI, không commit, không gửi qua chat.

## 1. Tạo project và bật API

1. Mở Google Cloud Console bằng tài khoản dùng làm chủ project (app ở chế độ Testing là đủ cho local/demo; service account không bị hạn token 7 ngày như OAuth người dùng — Q7).
2. Tạo project (hoặc dùng project sẵn có cho demo). Không đưa Project ID thật vào repo.
3. **APIs & Services → Library**: bật **Google Drive API** và **Google Sheets API**.

## 2. Tạo service account và key

1. **IAM & Admin → Service Accounts → Create service account**. Tên gợi ý: `cai-agent-reader`. Không cần gán role IAM nào cho project (service account chỉ đọc file được share trực tiếp).
2. Mở service account vừa tạo → **Keys → Add key → Create new key → JSON**. Trình duyệt tải về một file JSON.
3. Chuyển file key vào thư mục ngoài repo, ví dụ `C:\keys\cai-agent-reader.json` hoặc `~/.config/cai/cai-agent-reader.json`; giới hạn quyền đọc cho chính người vận hành.
4. Ghi lại email của service account (dạng `cai-agent-reader@<project-id>.iam.gserviceaccount.com`); server in email này khi khởi động.

Nếu tổ chức chặn tạo key (policy `iam.disableServiceAccountKeyCreation`), cần người quản trị Google Cloud cho phép với project demo; spec này không hỗ trợ cách xác thực khác.

## 3. Share folder/sheet cho service account

1. Tạo (hoặc chọn) folder dành cho agent, chứa tài liệu **tổng hợp** khi thử nghiệm.
2. **Share** folder/sheet đó cho email service account, quyền **Viewer**.
3. Chỉ Google Docs, Google Sheets và file văn bản (`text/*`: txt, markdown, csv) đọc được; PDF, ảnh, file Office nhị phân trả lỗi `unsupported_file_type`.

## 4. Chạy MCP server

Biến môi trường của **server** (đặt trong shell chạy server; `npm run mcp:google` không đọc `.env` của cAI):

| Biến | Ý nghĩa |
| --- | --- |
| `CAI_GOOGLE_SA_KEY_FILE` | Đường dẫn file key JSON của service account (ngoài repo) |
| `CAI_GOOGLE_MCP_FAKE` | `1` = dữ liệu tổng hợp `tools/mcp_google/fixtures/drive.json`, không gọi Google (test, E2E, dev không có key) |

PowerShell:

```powershell
$env:CAI_GOOGLE_SA_KEY_FILE = "C:\keys\cai-agent-reader.json"
npm run mcp:google          # http://127.0.0.1:8766/mcp, chỉ lắng nghe loopback
```

bash:

```shell
CAI_GOOGLE_SA_KEY_FILE=~/.config/cai/cai-agent-reader.json npm run mcp:google
```

Không có key: `npm run mcp:google -- --fake`. `npm run dev:all` tự chạy server khi shell có một trong hai biến trên, thiếu cả hai thì bỏ qua kèm cảnh báo; `npm run dev:all -- --no-google` để bỏ hẳn.

Tool của server (chỉ đọc): `drive_search(query, max_results)`, `drive_read(file_id)`, `sheets_read(spreadsheet_id, range)`. Kết quả là JSON có `source_id` ổn định (`gdrive:<file_id>@<modified_time>`, Sheets thêm `#<range>`), cắt ở 6000 ký tự / 500 ô / 25 file và báo `truncated: true`.

## 5. Khai danh mục và bật connector

1. Deployment khai server trong danh mục connector (`CAI_MCP_DIRECTORY_FILE`). Local đã có sẵn mục `google-workspace` trỏ `http://127.0.0.1:8766/mcp` trong `configs/environments/local/mcp-directory.yaml`. Môi trường ngoài local/test phải dùng HTTPS (egress guard của Spec 012).
2. Chạy API + worker như thường (`npm run dev:all` hoặc từng lệnh).
3. Đăng nhập bằng người giữ role có `connector.manage` (Template mẫu: `org-admin`, ví dụ `user-b-admin`) → mục **Kết nối** → **Google Drive và Sheets** → **Kết nối** → xem danh sách tool server trả về → **Xác nhận kết nối**. Template có version mới chứa binding + manifest đã pin; audit `connector.enabled`.
4. Người giám sát agent mở **Tác tử** → chọn agent → tick `drive_search` / `drive_read` / `sheets_read` → **Lưu và áp dụng**. Từ đây ai chạy được agent đó (hoặc agent giao việc cho nó) dùng được tool.
5. Ngắt: **Kết nối** → **Ngắt kết nối**. Version mới gỡ binding và gỡ tool khỏi mọi agent; run đang chạy xong bình thường.

## 6. Kiểm tra nhanh khi lỗi

| Triệu chứng | Kiểm |
| --- | --- |
| Trang Kết nối báo "Không truy cập được" | Server có chạy ở cổng 8766 không; URL trong danh mục đúng không (kết quả kiểm tra cache 30 giây) |
| "Bị chặn" | Origin không nằm trong danh mục, hoặc `http://` ngoài `CAI_ENV=local|test` |
| Tool trả `not_found` | File chưa được share cho email service account, hoặc `file_id` sai |
| Tool trả `google_error` (HTTP 403 khi lấy token) | Key sai/bị thu hồi, hoặc API chưa bật trong project |
| Tool trả `unsupported_file_type` | File không phải Docs/Sheets/text |
