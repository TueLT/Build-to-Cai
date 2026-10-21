# Xử lý cảnh báo

Cảnh báo đi qua SNS `cai-<env>-alerts` tới email trong `alert_emails`; chi phí qua `cai-cost-alerts`. Dashboard CloudWatch
`cai-<env>` có đủ số liệu dưới đây. Trace của một request: lấy `trace_id` trong log JSON, tìm ở X-Ray → Traces.

| Cảnh báo | Ý nghĩa | Bước đầu |
| --- | --- | --- |
| `api-5xx` | API trả 5xx vượt ngưỡng | Logs Insights trên `/cai/<env>/api`: `filter level = "ERROR"`; vừa deploy thì [rollback](rollback.md) |
| `api-latency-p95` | p95 thời gian phản hồi cao | X-Ray xem đoạn chậm; RDS CPU/kết nối; số task api (autoscaling) |
| `api-no-healthy-targets` | ALB không còn target khỏe | `/api/health/ready` trả lý do: `database_unavailable` → RDS; `migrations_pending` → chạy migrate; event của service |
| `worker-not-running` | Không còn task worker | Event service `worker`; heartbeat hỏng (worker treo) thì ECS đã thay task; log `/cai/<env>/worker` |
| `queue-oldest-age` | Yêu cầu chờ lâu trong hàng đợi | Worker có chạy và giữ leader lock không; model chậm/giới hạn tốc độ; dashboard `ActiveRequests`/`ClaimableRequests`: autoscaling đã ở `worker.max_count` thì tăng `max_count` hoặc `processes` (Spec 104 §7) |
| `error-logs` | Nhiều dòng log ERROR | Logs Insights theo `logger`, `trace_id` |
| `email-dead-letters` | Email gửi lỗi hết lượt thử | Log worker (`cai.email`, mã lỗi); SES (sandbox, domain chưa xác thực, địa chỉ bị chặn); kiểm cấu hình bằng `aws_release run-task admin -- python -m mailer send-test --to <địa chỉ>`; sửa xong thì `run-task admin -- python -m mailer requeue-dead` (Spec 102 §6) |
| `model-cost-hourly` | Chi phí model mỗi giờ vượt ngưỡng | Org/agent nào tiêu nhiều (trace); vòng lặp agent; tạm hạ giới hạn ngân sách run |
| `db-cpu`, `db-freeable-memory` | RDS quá tải | Performance Insights → truy vấn nặng; tăng cỡ instance qua Terraform |
| `db-free-storage` | Sắp hết dung lượng | Storage autoscaling có bật; kiểm bảng phình (log, checkpoint) |
| `db-connections` | Nhiều kết nối | Số task × pool; task kẹt |
| `ses-bounce-rate` | Tỉ lệ bounce cao (SES có thể khóa gửi) | Danh sách nhận lỗi, dọn địa chỉ sai |
| Ngân sách, chi phí bất thường | Chi phí tài khoản vượt mức | Cost Explorer theo service và tag `Environment`; xem [cost.md](cost.md) |

Sau sự cố: ghi lại nguyên nhân, cách phát hiện, cách sửa và việc phòng ngừa vào issue của repo.
