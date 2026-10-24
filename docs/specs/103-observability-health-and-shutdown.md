# SPEC 103 — Trace, log JSON, metric, health và dừng worker an toàn

- Trạng thái: **Approved** — phê duyệt thường trực của owner ngày 21/10/2026 cho vòng 1 kế hoạch production
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: BE, DEVOPS
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026
- Spec cha: [Spec 100](100-aws-production-infrastructure.md) §3.2, §3.9; check A6 và B4 (log) của kế hoạch production.

## Mục tiêu

Trên ECS: mỗi request API và mỗi bước worker có việc là một trace; log tìm được theo trace; metric hàng đợi cho cảnh
báo; ECS biết task nào hỏng; dừng task không làm mất lượt đang chạy. Local không đổi khi không đặt biến.

## Ngoài phạm vi

Metric chi phí model (`ModelCostUSD`, step 4), dashboard người dùng, trace LangSmith (Spec 038 giữ nguyên, tùy chọn).

## Phạm vi file/module

`backend/observability/{logs,otel,metrics,heartbeat,worker_vitals}.py`, `backend/api/health.py`, `backend/api/main.py`,
`backend/harness/coordination/runner.py` (hàm `main` và `run_stage`), `backend/tests/route_authorization.py`.

## 1. Log

- `CAI_LOG_FORMAT=json`: mỗi bản ghi một dòng JSON (`time`, `level`, `logger`, `message`, `service`, `environment`,
  `trace_id`, `span_id`, `exception`). Log của uvicorn đi qua cùng handler; log truy cập của health check bị bỏ.
- Mọi dạng (cả chữ ở local) che secret: giá trị biến môi trường kiểu secret (kể cả biến nạp từ Secrets Manager), mẫu
  Bearer, key OpenAI/Anthropic/LangSmith/GitHub/AWS, JWT, mật khẩu trong URL kết nối → `[REDACTED]`.
- Tham số query mang mã dùng một lần hoặc chữ ký cũng bị che, vì log truy cập của uvicorn ghi nguyên URL: `code`,
  `state` (callback OAuth), `token`, `access_token`, `id_token`, `refresh_token`, `client_secret`, `api_key`, `key`,
  `sig`, `signature`, `X-Amz-Signature`/`X-Amz-Credential`/`X-Amz-Security-Token` (URL ký trước của S3), ví dụ
  `GET /api/v1/auth/google/callback?state=[REDACTED]&code=[REDACTED]` (check B7 của kế hoạch production). Link mời
  hoặc link một lần nào sau này đặt token trong query thì được che sẵn; token nằm trong path thì phải đưa tên tham số
  mới vào `_QUERY_SECRET` hoặc chuyển sang query.

## 2. Trace

- `CAI_OTEL_ENABLED=true`: TracerProvider với `service.name`, `deployment.environment.name`; xuất OTLP/HTTP tới ADOT
  sidecar (`OTEL_EXPORTER_OTLP_ENDPOINT`) → X-Ray. API: FastAPIInstrumentor (bỏ health check).
- Worker: mỗi bước của vòng (`run_stage`) là span `worker.<bước>`; bước không có việc gắn `cai.idle` và không được xuất,
  nên vòng poll rảnh không sinh trace. Bước lỗi ghi exception vào span.

## 3. Metric

Worker leader, mỗi phút, khi `CAI_WORKER_METRICS_ENABLED=true`: một dòng CloudWatch EMF trên stdout (namespace `cAI`,
dimension `Environment`) gồm `QueuedRequests`, `OldestQueuedRequestAgeSeconds` và nguồn đăng ký thêm (outbox email,
Spec 102). Driver awslogs của ECS đưa vào CloudWatch, CloudWatch tách thành metric; cảnh báo ở Spec 100 §3.9.

## 4. Health và dừng an toàn

- `GET /api/health` giữ nguyên (liveness, health check của container).
- `GET /api/health/ready` (công khai, không dữ liệu nghiệp vụ): 200 `{"status":"ready"}` khi DB trả lời và schema
  không cũ hơn image: `alembic_version` là head của image, hoặc là revision image không biết (image mới hơn đã migrate;
  migration theo kiểu expand/contract nên code cũ vẫn chạy). 503 kèm `reason` `database_not_configured` |
  `database_unavailable` | `migrations_pending` (DB chưa có revision hoặc ở revision cũ hơn head). ALB dùng làm health
  check của target group; nhờ quy tắc "không cũ hơn", task cũ không rớt khỏi ALB ngay sau bước migrate của deploy, và
  rollback về image cũ không cần hạ schema (Spec 104).
- Worker: thread nền ghi heartbeat (`CAI_WORKER_HEARTBEAT_FILE`) mỗi 15 giây khi vòng còn tiến trong thời gian lease;
  health check của container chạy `python -m observability.heartbeat check` (file mới hơn 300 giây).
- SIGTERM: cờ dừng là `threading.Event`, giấc chờ giữa hai lượt bị cắt ngay; lượt đang chạy làm nốt trong
  `stopTimeout` 120 giây; lượt dài hơn bị ECS dừng, lease hết hạn và lượt chạy lại từ checkpoint (C-1).
- Migration là task một lần (`admin`) trước khi deploy service, không chạy trong process API/worker.

## Acceptance criteria

1. Không đặt biến: log dạng chữ như cũ, không TracerProvider, không metric, không heartbeat.
2. Log JSON có trace_id khi trong span và không bao giờ chứa giá trị secret đã biết.
3. Span bước rảnh không được xuất; bước có việc được xuất.
4. `/api/health/ready` trả đúng ba lý do not_ready, ready ở head và khi DB mới hơn image; route có dòng trong bảng
   authorization.
5. Heartbeat ngừng khi vòng worker không tiến quá thời gian lease.

## Verification

Đã chạy: `pytest tests/unit/test_observability_runtime.py` (11 test), `pytest tests/integration/test_readiness.py`
(PostgreSQL 16 local) — đạt. Chưa chạy trên ECS/X-Ray thật (vòng 2).

Check B7 (bước 3 của kế hoạch): `tests/integration/test_log_redaction.py` chạy app thật dưới uvicorn thật với
`CAI_LOG_FORMAT=json`, `CAI_LOG_LEVEL=DEBUG`, gửi callback Google có `state`/`code`, `?token=`, giá trị biến môi trường
secret trong path, header Authorization và cookie phiên; mọi dòng log là JSON và không chứa giá trị nào (kể cả dạng đã
URL-encode). Bỏ phần che query thì test đỏ.

## Nguồn

- Metric EMF qua driver awslogs trên ECS:
  https://docs.aws.amazon.com/prescriptive-guidance/latest/implementing-logging-monitoring-cloudwatch/ecs-metrics.html
- Đặc tả EMF: https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch_Embedded_Metric_Format_Specification.html
- ADOT collector trên ECS:
  https://aws.amazon.com/blogs/opensource/deployment-patterns-for-the-aws-distro-for-opentelemetry-collector-with-amazon-elastic-container-service/

## Kết quả review

Chưa review.
