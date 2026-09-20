# Trách nhiệm các nhóm

> Bản nháp ghi lại phân công đã xác nhận; chờ Project Lead duyệt tài liệu.

| Vai trò/nhóm | Trách nhiệm đã xác nhận |
| --- | --- |
| Project Lead / Tech Lead | Người dùng giữ cả hai vai trò; duyệt tất cả tài liệu; cùng team lead duyệt mọi PR. |
| FE | UI/UX, frontend React và API integration; React + TypeScript + Vite + npm; UI library theo ADR 006 (Tailwind), router vẫn chờ đề xuất. |
| BE | Project skeleton, platform API và shared contract để các nhóm tích hợp module. |
| AI | Harness/runtime, agent behavior, benchmarking và evaluation. |
| DEVOPS | Real integration với BE hỗ trợ; CI/CD và deployment. |
| TESTING | Kiểm tra flow và báo cáo defect. |

## Trách nhiệm xuyên nhóm

Project Lead là primary owner cho **RBAC/approvals/audit**, **RAG ingestion/retrieval**, và **persistent memory/skills**. Primary owner chịu trách nhiệm hướng thiết kế và phối hợp; không có nghĩa một người phải tự viết toàn bộ code.

BE sở hữu skeleton không đồng nghĩa sở hữu harness. AI sở hữu harness engineering. DEVOPS sở hữu connector; BE hỗ trợ API và contract. TESTING kiểm chứng flow không đồng nghĩa phải viết mọi unit test hoặc sửa mọi defect.

Tên thành viên, team lead, backup và GitHub handle sẽ bổ sung sau. Chưa tạo CODEOWNERS khi chưa biết đường dẫn và người phụ trách thực tế. Phân công chi tiết implementation của các phần xuyên nhóm và observability sẽ được chốt qua task.
