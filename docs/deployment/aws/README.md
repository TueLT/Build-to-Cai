# Vận hành cAI trên AWS

Runbook cho staging và production trên AWS. Thiết kế: [Spec 100](../../specs/100-aws-production-infrastructure.md)
(hạ tầng), [Spec 104](../../specs/104-aws-delivery-and-recovery.md) (deploy, rollback, restore drill),
[ADR 018](../../decisions/018-aws-runtime-platform.md).

| Việc | Runbook | Một lệnh |
| --- | --- | --- |
| Dựng tài khoản và môi trường lần đầu | [bootstrap.md](bootstrap.md) | `infra/terraform/env-up.sh <env>` |
| Đưa bản mới lên | [deploy.md](deploy.md) | `gh workflow run aws-delivery.yml` (build rồi deploy production); staging (tùy chọn) tự chạy sau merge |
| Quay lui | [rollback.md](rollback.md) | `gh workflow run aws-rollback.yml -f environment=<env>` |
| Khôi phục dữ liệu, restore drill | [restore.md](restore.md) | `gh workflow run aws-restore-drill.yml -f environment=<env>` |
| Xoay vòng secret | [rotate-secrets.md](rotate-secrets.md) | |
| Xử lý cảnh báo | [alarms.md](alarms.md) | |
| Kiểm soát chi phí | [cost.md](cost.md) | |
| Chuyển dữ liệu từ VPS cũ | [cutover-from-vps.md](cutover-from-vps.md) | |

```mermaid
flowchart LR
  GH["GitHub Actions<br/>(OIDC, không key lâu dài)"] -->|role build| ECR[("ECR")]
  GH -->|role deploy theo environment| ECS["ECS Fargate<br/>api, worker, connector"]
  GH --> S3W[("S3 web<br/>releases/sha")]
  GH --> KVS["CloudFront KeyValueStore<br/>khóa release"]
  U["Người dùng"] --> CF["CloudFront + WAF"]
  CF --> S3W
  CF -->|VPC origin| ALB["ALB nội bộ"] --> ECS
  ECS --> RDS[("RDS PostgreSQL<br/>PITR")]
  ECS --> S3F[("S3 file<br/>versioning")]
  ECS --> SM["Secrets Manager + KMS"]
  ECS -->|log, metric, trace| CW["CloudWatch, X-Ray"] -->|alarm| SNS["SNS → email owner"]
```

Quy ước:

- Mọi lệnh `aws` chạy với credential quản trị của owner (`AWS_PROFILE`) trừ khi runbook nói khác; GitHub Actions dùng role
  riêng của nó.
- Tên tài nguyên: `cai-<env>-...`; tham số SSM `/cai-<env>/release/backend`, `/cai-<env>/release/web`,
  `/cai-<env>/deploy-config`.
- Không bao giờ dán secret vào issue, PR, chat hay log. Secret chỉ đi vào Secrets Manager.
