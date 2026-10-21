# Kiểm soát chi phí

- Ngân sách tài khoản (`monthly_budget_usd`) và theo môi trường (`environment_budgets_usd`, tag `Environment`) ở stack
  `shared`, báo ở 50%, 80%, 100% thực tế và 100% dự báo; phát hiện chi phí bất thường báo khi vượt
  `anomaly_threshold_usd`.
- Ước tính và cỡ từng môi trường: [Spec 100 §5](../../specs/100-aws-production-infrastructure.md). Kiểm lại bằng AWS
  Pricing Calculator trước khi đổi cỡ.

## Phần tốn nhất và cách giảm

| Mục | Ghi chú | Đòn bẩy |
| --- | --- | --- |
| NAT Gateway | Theo giờ và theo GB | Staging một NAT; VPC endpoint (S3 gateway miễn phí; interface endpoint chỉ bật ở production) |
| RDS | Cỡ instance, Multi-AZ, dung lượng | Staging một AZ, cỡ nhỏ; xem Performance Insights trước khi tăng cỡ |
| Fargate | vCPU, bộ nhớ, số task | ARM64 (rẻ hơn x86); worker staging chạy Spot; autoscaling api theo tải |
| CloudWatch Logs | GB ghi và giữ | Giữ 30 ngày ở staging; không log nội dung tin nhắn; bỏ log truy cập health check |
| Model API | Không thuộc AWS | Cảnh báo `model-cost-hourly`; giới hạn ngân sách run |
| ECR | Dung lượng image | Lifecycle giữ 100 image mỗi repository (`keep_images`) |
| Bucket web | Mỗi release vài MB | Định kỳ xóa release cũ không còn dùng (giữ 20 bản gần nhất để rollback) |

Xóa release web cũ:

```bash
aws s3 ls s3://<WEB_BUCKET>/releases/ | awk '{print $2}' | sort   # chọn bản cần xóa, không xóa bản trong /cai-<env>/release/web
aws s3 rm --recursive s3://<WEB_BUCKET>/releases/<sha>/
```

Môi trường staging không dùng tới có thể hạ `desiredCount` về 0 cho api, worker, connector (RDS vẫn tính tiền); bật lại
bằng cách đặt lại số task hoặc deploy.
