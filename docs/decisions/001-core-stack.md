# ADR 001 — Stack lõi của cAI

- Trạng thái tài liệu: Proposed — chờ Project Lead duyệt
- Ngày soạn: 2026-09-17
- Decision owner: Project Lead / Tech Lead
- Quyết định trong hội thoại: đã xác nhận
- Người/ngày phê duyệt tài liệu: chưa có

## Quyết định

| Phần | Công nghệ |
| --- | --- |
| FE | React |
| BE | Python + FastAPI + Pydantic |
| Harness | LangGraph |
| Dữ liệu nền tảng | PostgreSQL |
| Model provider | OpenAI |

Cập nhật theo xác nhận tiếp theo: FE dùng TypeScript + Vite + npm; BE dùng uv. Testing gồm Vitest + React Testing Library, pytest và Playwright. Lint/formatter bị loại khỏi tooling hiện tại. UI library đã chọn ở [ADR 006](006-frontend-ui-stack.md); router và starter template vẫn chưa chọn. Không chọn PydanticAI chỉ vì đã chọn Pydantic.

## Bối cảnh và lý do

Người dùng xác nhận framework chính theo ba phần FE, BE và harness; sau đó xác nhận bốn công nghệ hỗ trợ. Đây là lựa chọn định hướng dự án, chưa phải kết quả benchmark hay PoC runtime đã kiểm chứng.

Lập luận kiến trúc để review: FastAPI/Pydantic tạo ranh giới API/validation; LangGraph phục vụ execution flow/state; PostgreSQL lưu dữ liệu nền tảng. Chi tiết triển khai, hiệu năng và tradeoff vẫn cần kiểm chứng bằng flow thực tế.

## Giới hạn và hệ quả

Không suy ra microservices, queue, container, hosting provider, model cụ thể, vector extension hoặc schema. Scaffold đề xuất version được pin và lệnh run/test trong [Development](../development.md); việc có code chưa thay thế approval của con người.

Các lựa chọn bổ sung từng được thảo luận như MCP SDK, identity SDK, observability backend và deployment tooling cần được đối chiếu riêng; ADR này không tự reconfirm chúng.

## Phương án và evidence

Không có so sánh benchmark hoặc biên bản loại trừ đầy đủ trong đợt baseline này. Không ghi DBOS, LangChain hoặc framework khác là đã bị loại bằng thử nghiệm.

Liên quan: [Architecture](../architecture.md), [Teams](../teams.md).
