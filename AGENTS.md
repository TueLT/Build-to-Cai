# Hướng dẫn cho AI coding agent

Repo cAI đang ở giai đoạn chuẩn bị; bộ tài liệu ban đầu chờ Project Lead duyệt. Không hiểu việc tồn tại một tài liệu hoặc template là đã được phép triển khai toàn bộ nội dung.

## Trước khi thực hiện task

Đọc [roadmap](roadmap.md) để xác định mã feature, milestone và câu hỏi mở; kiểm tra trạng thái duyệt trước khi thực hiện. Deadline tuần 1 là 22/09/2026; lịch và phân bổ tuần sau còn chờ xác nhận. Mỗi task cần mã feature/spec, allowed paths, dependency và acceptance; không coi roadmap là lệnh triển khai mọi feature.

Đọc [scope](docs/scope.md), [architecture](docs/architecture.md), [team ownership](docs/teams.md), [CONTRIBUTING](CONTRIBUTING.md) và các ADR liên quan. Phân biệt quyết định đã xác nhận, đề xuất và phần còn mở. Hỏi khi thiếu thông tin ảnh hưởng thiết kế hoặc phạm vi; không tự chốt.

## Giới hạn công việc

- Chỉ sửa trong phạm vi task; không thêm feature, framework hoặc thay đổi contract ngoài phạm vi được duyệt.
- Không ghi đè thay đổi của người khác; giữ diff dễ review.
- Dùng task branch và PR. Không push trực tiếp vào main, không tự merge hoặc tự coi review của agent là approval của con người.
- Không đưa credential, token, dữ liệu công ty thật hoặc agent session log vào repo.
- Không thay real connector bằng fake adapter khi task yêu cầu integration thật. Demo SharePoint dùng tài liệu tổng hợp.
- Không khôi phục Shared VM, computer use hay teach-by-demo từ tài liệu cũ.
- Không sửa diagram khi chưa được yêu cầu.

## Lệnh và kiểm chứng

Scaffold: React + TypeScript + Vite + npm; Python + FastAPI + Pydantic + uv; LangGraph. Testing: Vitest + React Testing Library, pytest, Playwright. Không thêm ESLint/Prettier/Ruff hoặc lint/format gate.

Từ root: `npm ci`, `uv sync --directory backend --locked`; `npm run build`, `npm test`, `npm run test:api`, `npm run test:e2e`. E2E cần browser và cổng 8000/5173 trống. Xem docs/development.md. Không khẳng định check đã chạy nếu chưa chạy; không coi health/smoke graph là feature nghiệp vụ đã hoàn thành.

Báo cáo ngắn gọn: đã thay đổi gì, đã kiểm chứng gì và còn hạn chế nào. Tài liệu và trao đổi dự án dùng tiếng Việt; giữ nguyên thuật ngữ kỹ thuật, API, identifier và tên công nghệ.
