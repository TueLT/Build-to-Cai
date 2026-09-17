# API contract trong scaffold

Hiện chỉ có `GET /api/health`: response `{ "status": "ok", "service": "cai-api" }`. Đây là liveness, chưa phải readiness của PostgreSQL/OpenAI/SharePoint.

Pydantic `HealthResponse` và route trong `backend/api/main.py` là nguồn schema chính. FastAPI cung cấp OpenAPI tại `/openapi.json`; không tạo bản schema JSON sửa tay thứ hai. Test UI kiểm tra response tối thiểu; cách sinh client sẽ được chọn khi có API nghiệp vụ.
