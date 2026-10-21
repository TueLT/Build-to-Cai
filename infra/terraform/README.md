# Hạ tầng AWS của cAI (Terraform)

Thiết kế: [Spec 100](../../docs/specs/100-aws-production-infrastructure.md) và
[ADR 018](../../docs/decisions/018-aws-runtime-platform.md).

## Cấu trúc

| Thư mục | Nội dung | Apply |
| --- | --- | --- |
| `bootstrap/` | Bucket state + khóa KMS, OIDC provider của GitHub, CloudTrail, GuardDuty, chặn S3 public cấp tài khoản | Một lần, credential quản trị của owner |
| `shared/` | ECR (`cai/backend`, `cai/web`, `cai/desktop`), role build của GitHub Actions, ngân sách, phát hiện chi phí bất thường | Sau bootstrap |
| `environments/staging/`, `environments/production/` | Một môi trường hoàn chỉnh: gọi `modules/platform` với cỡ khác nhau | Sau shared |
| `modules/` | `network`, `kms`, `database`, `storage`, `ecr`, `ecs_cluster`, `ecs_app`, `loadbalancer`, `edge`, `email`, `monitoring`, `github_role`, `platform` (ghép tất cả) | Qua môi trường |

```mermaid
flowchart LR
  B["bootstrap<br/>state, OIDC, CloudTrail"] --> S["shared<br/>ECR, role build, budget"]
  S --> ST["environments/staging"]
  S --> PR["environments/production"]
  ST -.->|modules/platform| M["network, kms, database, storage,<br/>ecs, loadbalancer, edge, email, monitoring"]
  PR -.->|modules/platform| M
```

## Yêu cầu

- Terraform >= 1.11 (CI dùng 1.16.6): ephemeral resource và thuộc tính write-only giữ mật khẩu ngoài state.
- Provider AWS ~> 6.69 (đối số `region` theo resource cho CloudFront/WAF/ACM ở us-east-1).
- Lock file của provider đã commit cho cả Linux, macOS và Windows.

## Kiểm tra cục bộ (giống CI `.github/workflows/infra.yml`)

```bash
cd infra/terraform
terraform fmt -check -recursive
for d in bootstrap shared environments/staging environments/production modules/*/; do
  (cd "$d" && terraform init -backend=false -input=false >/dev/null && terraform validate)
done
tflint --init && tflint --recursive
checkov -d . --framework terraform --quiet --compact --skip-path '\.terraform'
```

Mọi finding checkov bị bỏ qua đều có lý do ngay tại resource (`#checkov:skip=<ID>:<lý do>`).

## Dựng một môi trường

Runbook đầy đủ: [docs/deployment/aws/bootstrap.md](../../docs/deployment/aws/bootstrap.md). Tóm tắt (Spec 100 §4):

1. `bootstrap/`: `terraform init && terraform apply` bằng credential quản trị, rồi chuyển state vào bucket vừa tạo.
2. Tạo `backend.hcl` từ `backend.hcl.example` (không commit).
3. `shared/`: `terraform init -backend-config=../backend.hcl -backend-config="key=shared/terraform.tfstate"`, apply.
4. Đẩy image đầu tiên lên ECR (workflow "AWS delivery").
5. Sao chép `environments/<env>/terraform.tfvars.example` thành `terraform.tfvars`, điền, rồi một lệnh:
   `./env-up.sh <env> [sha]` (apply, `db-bootstrap`, migrate, service, web, smoke; Spec 104 §5).

Không bao giờ commit `terraform.tfvars`, `backend.hcl` hay state: `.gitignore` đã chặn.
