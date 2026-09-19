# API contract trong scaffold

Hiện chỉ có `GET /api/health`: response `{ "status": "ok", "service": "cai-api" }`. Đây là liveness, chưa phải readiness của PostgreSQL/OpenAI/SharePoint.

Pydantic `HealthResponse` và route trong `backend/api/main.py` là nguồn schema chính. FastAPI cung cấp OpenAPI tại `/openapi.json`; không tạo bản schema JSON sửa tay thứ hai. Test UI kiểm tra response tối thiểu; cách sinh client sẽ được chọn khi có API nghiệp vụ.


Business API tuần 1 có [proposal v1](../../docs/specs/004-api-events.md). Các route/payload đó chưa tồn tại trong code/OpenAPI và chờ P02 review. Khi implement, giữ Pydantic/FastAPI là schema source chính; không copy bảng Markdown thành một schema sửa tay song song.
