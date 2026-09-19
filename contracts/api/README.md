# API contract trong scaffold

`GET /api/health` trả `{ "status": "ok", "service": "cai-api" }`. Đây là liveness, chưa phải readiness của PostgreSQL/OpenAI/SharePoint.

## Nguồn schema

Business API tuần 1 theo [Spec 004 v0.2](../../docs/specs/004-api-events.md), [Spec 007](../../docs/specs/007-week1-configuration.md) và [ADR 004](../../docs/decisions/004-week1-contract-alignment.md). Backend Pydantic là nguồn duy nhất:

| Phần | Nguồn | Artifact sinh ra |
| --- | --- | --- |
| REST view, command body, Error body | `backend/api/schemas/` | `contracts/openapi.json` (từ `app.openapi()`) |
| Route `/api/v1` | `backend/api/v1.py` | `contracts/openapi.json` |
| SSE wire event + control frame (`ready`, `reset_required`) | `backend/api/schemas/events.py` | `contracts/events/<event_type>.schema.json` (từ `model_json_schema()`) |
| Canonical JSON + `content_digest()` | `backend/api/schemas/canonical.py` | — (lựa chọn serializer ghi trong docstring) |

SSE không đăng ký bằng `app.webhooks`. Wire event không có `org_id`. Không sửa tay artifact sinh ra hoặc viết schema song song.

## Lệnh

Từ root repo:

```sh
uv run --directory backend python -m api.export_contracts          # sinh lại artifact
uv run --directory backend python -m api.export_contracts --check  # exit ≠ 0 nếu artifact lệch source
```

Sửa model/route thì chạy lại lệnh sinh và commit artifact cùng thay đổi. `pytest` cũng kiểm drift (`tests/unit/test_export_contracts.py`); CI chưa có gate riêng.

## Trạng thái

Mọi route `/api/v1` hiện chỉ khóa contract và trả **HTTP 501** với Error body `code="not_implemented"`; chưa có authentication, persistence, queue hay SSE thật. Mutation bắt buộc header `Idempotency-Key` (thiếu → 422). Lỗi schema 422 hiện vẫn dùng body mặc định của FastAPI. Error-code enum cuối, pagination default/max, cursor lifetime, cron/timezone của routine và các status còn mở vẫn để kiểu mở, chờ BE/FE chốt.
