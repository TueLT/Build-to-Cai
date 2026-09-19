# API contract trong scaffold

Hiện chỉ có `GET /api/health`: response `{ "status": "ok", "service": "cai-api" }`. Đây là liveness, chưa phải readiness của PostgreSQL/OpenAI/SharePoint.

Pydantic `HealthResponse` và route trong `backend/api/main.py` là nguồn schema chính. FastAPI cung cấp OpenAPI tại `/openapi.json`; không tạo bản schema JSON sửa tay thứ hai. Test UI kiểm tra response tối thiểu; cách sinh client sẽ được chọn khi có API nghiệp vụ.


Business API tuần 1 theo [Spec 004 v0.2](../../docs/specs/004-api-events.md) và [ADR 004](../../docs/decisions/004-week1-contract-alignment.md). Hướng đã duyệt; route/payload chưa tồn tại trong code/OpenAPI. Owner phải khóa schema/enum trước implementation. REST OpenAPI và SSE event JSON Schema đều generate từ backend Pydantic; không dùng webhook giả cho SSE. Khi implement, giữ Pydantic/FastAPI là schema source chính; không copy bảng Markdown thành một schema sửa tay song song.
