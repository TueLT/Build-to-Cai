# Vận hành cAI trên AWS

Runbook cho staging và production trên AWS. Thiết kế: [Spec 100](../../specs/100-aws-production-infrastructure.md)
(hạ tầng), [Spec 104](../../specs/104-aws-delivery-and-recovery.md) (deploy, rollback, restore drill),
[ADR 018](../../decisions/018-aws-runtime-platform.md).

| Việc | Runbook | Một lệnh |
| --- | --- | --- |
| Dựng tài khoản và môi trường lần đầu | [bootstrap.md](bootstrap.md) | `infra/terraform/env-up.sh <env>` (build image trên máy, Terraform, deploy) |
| Đưa bản mới lên | [deploy.md](deploy.md) | `aws_release release --env production` (build trên máy rồi deploy) |
| Quay lui | [rollback.md](rollback.md) | `aws_release rollback --env <env>` |
| Khôi phục dữ liệu, restore drill | [restore.md](restore.md) | `aws_release restore-drill --env <env> --report <file>` |
| Xoay vòng secret | [rotate-secrets.md](rotate-secrets.md) | |
| Xử lý cảnh báo | [alarms.md](alarms.md) | |
| Kiểm soát chi phí | [cost.md](cost.md) | |
| Chuyển dữ liệu từ VPS cũ | [cutover-from-vps.md](cutover-from-vps.md) | |

`aws_release` là `uv run --directory backend --no-dev python -m scripts.aws_release`, chạy từ máy owner (mặc định).
Mỗi việc cũng có workflow GitHub Actions tương ứng (tùy chọn, `aws-delivery`, `aws-rollback`, `aws-restore-drill`).

```mermaid
flowchart LR
  OW["Máy owner: aws_release<br/>(credential quản trị)"] -->|docker buildx push| ECR[("ECR")]
  GH["GitHub Actions, tùy chọn<br/>(OIDC, không key lâu dài)"] -->|role build| ECR
  OW --> ECS["ECS Fargate<br/>api, worker, connector"]
  GH -->|role deploy theo environment| ECS
  OW --> S3W[("S3 web<br/>releases/sha")]
  GH --> S3W
  OW --> KVS["CloudFront KeyValueStore<br/>khóa release"]
  GH --> KVS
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
