# Dựng tài khoản và môi trường lần đầu

Làm một lần cho tài khoản, rồi một lần cho mỗi môi trường. Thứ tự theo Spec 100 §4. Cần trên máy: Terraform >= 1.11, AWS
CLI v2, Docker (Docker Desktop có buildx), uv, git; `gh` (GitHub CLI) chỉ khi dùng GitHub Actions. Trên Windows: lệnh
`aws_release` chạy trong PowerShell hay Git Bash đều được; `env-up.sh` chạy trong Git Bash (đi kèm Git for Windows) hoặc
WSL. Image build trên máy này (`aws_release build`), không cần GitHub Actions.

## 1. Tài khoản AWS

1. Tạo tài khoản AWS, bật MFA cho root, tạo một user/role quản trị qua IAM Identity Center; không dùng root hằng ngày.
2. Cấu hình profile: `aws configure sso` → `export AWS_PROFILE=cai-admin`; kiểm `aws sts get-caller-identity`.
3. Chọn region `ap-southeast-1` (Spec 100 §2).

## 2. Stack `bootstrap` (state, OIDC GitHub, CloudTrail, GuardDuty)

```bash
cd infra/terraform/bootstrap
terraform init
terraform apply
```

State lần đầu nằm local. Chuyển vào bucket vừa tạo: bỏ comment dòng `# backend "s3" {}` trong `bootstrap/versions.tf`
(chỉ trên máy, không commit), rồi:

```bash
cp ../backend.hcl.example ../backend.hcl      # điền bucket = output state_bucket, kms_key_id = output state_kms_key_arn
terraform init -migrate-state -backend-config=../backend.hcl -backend-config="key=bootstrap/terraform.tfstate"
rm -f terraform.tfstate terraform.tfstate.backup
```

## 3. Stack `shared` (ECR, role build, ngân sách)

```bash
cd ../shared
terraform init -backend-config=../backend.hcl -backend-config="key=shared/terraform.tfstate"
terraform apply -var 'github_repository=HoangPhong210703/vsf-cAI-prj' \
  -var "github_oidc_provider_arn=$(terraform -chdir=../bootstrap output -raw github_oidc_provider_arn)" \
  -var 'alert_emails=["<email owner>"]' -var 'monthly_budget_usd=<số>'
```

Mở email "AWS Notification - Subscription Confirmation" và bấm xác nhận (cảnh báo chi phí).

## 4. GitHub Actions (tùy chọn)

Bỏ qua mục này khi release từ máy owner (mặc định, [deploy.md](deploy.md)); không đặt `AWS_DEPLOY_ENABLED` thì mọi
workflow AWS bỏ qua. Khi muốn Actions build và deploy thay máy: Settings → Actions → General: bật Actions cho repository.
Settings → Secrets and variables → Actions → Variables:

| Biến repository | Giá trị |
| --- | --- |
| `AWS_REGION` | `ap-southeast-1` |
| `AWS_BUILD_ROLE_ARN` | `terraform -chdir=infra/terraform/shared output -raw build_role_arn` |
| `ECR_NAME_PREFIX` | `cai` |
| `AWS_DEPLOY_ENABLED` | `true` (chỉ khi sẵn sàng; trước đó mọi workflow AWS bỏ qua) |
| `AWS_STAGING_ENABLED` | `true` chỉ khi dựng môi trường staging (mỗi merge vào `main` lên staging); không đặt thì merge không build gì |
| `VPS_DEPLOY_ENABLED` | không đặt (VPS đóng băng) |

Settings → Environments: tạo `production` (và `staging` nếu dựng staging). Mỗi environment có biến `AWS_REGION` và `AWS_DEPLOY_ROLE_ARN`
(output `deploy_role_arn` của môi trường, bước 6). `production`: bật "Required reviewers" = owner, và "Deployment
branches" = `main`.

## 5. Domain, chứng chỉ, email

- Domain ở Route 53: đặt `route53_zone_id` trong `terraform.tfvars`, Terraform tự tạo bản ghi.
- Domain ở nhà đăng ký khác: apply lần đầu với `wait_for_certificate = false`, lấy bản ghi từ
  `terraform output dns_records_to_create` (xác thực ACM, CNAME app, DKIM/MAIL FROM/DMARC của SES), tạo ở nhà đăng ký,
  chờ ACM `ISSUED`, đặt `wait_for_certificate = true`, apply lại.
- SES: tài khoản mới ở sandbox. SES console → Account dashboard → Request production access (mô tả: email giao dịch của
  ứng dụng B2B, có xử lý bounce/complaint qua SNS).

## 6. Môi trường (một lệnh)

```bash
cp infra/terraform/environments/production/terraform.tfvars.example infra/terraform/environments/production/terraform.tfvars
# điền domain_name, github_oidc_provider_arn, email_sending_domain, alert_emails, ...
infra/terraform/env-up.sh production         # SHA mặc định: origin/main
```

Script build image của SHA trên máy và đẩy lên ECR (bỏ qua image đã có; lần đầu lâu nhất), apply Terraform, chạy
`db-bootstrap` (role `cai_app`, `cai_migrator`, `cai_connector`, extension, database connector), migrate, bật service,
đưa web lên và smoke. Staging (tùy chọn) giống hệt với `staging`. Xác nhận email
đăng ký SNS của `alert_emails`.

## 7. Secret ứng dụng

Terraform tạo secret rỗng; owner điền giá trị (JSON map tên biến → giá trị). Không có trong repo.

```bash
aws secretsmanager put-secret-value --secret-id cai-production/app --secret-string file://app.json   # rồi xóa app.json
```

| Secret | Khóa |
| --- | --- |
| `cai-<env>/app` | `CAI_SESSION_SECRET` (chuỗi ngẫu nhiên ≥ 32 byte), `CAI_GOOGLE_SIGNIN_CLIENT_ID`, `CAI_GOOGLE_SIGNIN_CLIENT_SECRET`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` (khi bật model Anthropic), tùy chọn `LANGSMITH_API_KEY` |
| `cai-<env>/mcp/mcp-google` | `CAI_GOOGLE_MCP_CLIENT_ID`, `CAI_GOOGLE_MCP_CLIENT_SECRET`, `CAI_GOOGLE_PICKER_API_KEY` và `CAI_GOOGLE_PICKER_APP_ID` (trang chọn file Google Picker, Spec 131 §5: API key giới hạn referrer `https://<domain>/*` và chỉ Picker API, app id = project number; có đủ hai khóa thì server mặc định hồ sơ `picked`, ADR 025; xem docs/guides/google-drive-mcp-setup.md A6) |
| `cai-<env>/mcp/mcp-meta` | `CAI_META_APP_ID`, `CAI_META_APP_SECRET`, `CAI_META_LOGIN_CONFIG_ID` (cấu hình Facebook Login for Business cho Page/Instagram), `CAI_META_ADS_LOGIN_CONFIG_ID` (cấu hình cho quảng cáo); xem docs/guides/meta-connector-setup.md |
| `cai-<env>/mcp/mcp-tiktok` | `CAI_TIKTOK_CLIENT_KEY`, `CAI_TIKTOK_CLIENT_SECRET` (TikTok for Developers: Login Kit, Content Posting API), `CAI_TIKTOK_ADS_APP_ID`, `CAI_TIKTOK_ADS_SECRET` (TikTok API for Business); có một cặp là đủ chạy product đó. Không bí mật, đặt qua `connector_environment` của Terraform: `CAI_TIKTOK_VERIFIED_URL_PREFIXES` (tiền tố URL đã xác minh trong app), `CAI_TIKTOK_APP_AUDITED=1` (sau audit); xem docs/guides/tiktok-connector-setup.md |
| `cai-<env>/mcp/mcp-google-marketing` | `CAI_GOOGLE_MARKETING_CLIENT_ID`, `CAI_GOOGLE_MARKETING_CLIENT_SECRET` (OAuth client Web application cùng Cloud project với `mcp-google`; Google Ads không còn developer token, Spec 134 §2); xem docs/guides/google-marketing-connector-setup.md |
| `cai-<env>/mcp/mcp-web` | `CAI_BRAVE_SEARCH_API_KEY` (khóa Brave Search API, api-dashboard.search.brave.com). Chưa có khóa thì điền `{}`: web_fetch chạy, web_search báo thiếu khóa |

Token chia sẻ giữa api/worker và connector, khóa state OAuth và mật khẩu database do Terraform sinh (write-only), không
cần điền. Redirect URI cần khai ở Google/Meta/TikTok: `https://<domain>/oauth/callback` (Google MCP),
`https://<domain>/api/v1/auth/google/callback` (đăng nhập), `https://<domain>/oauth/<meta|tiktok|google-marketing>/callback`.
OAuth client của Google MCP cần thêm *Authorized JavaScript origin* `https://<domain>` cho trang chọn file
(`/oauth/google/picker`, cùng nhóm đường công khai `/oauth/google/*`).

Sau khi điền secret, deploy lại release đang chạy (task mới đọc secret lúc khởi động):

```bash
uv run --directory backend --no-dev python -m scripts.aws_release deploy --env production --sha current --skip-migrations
```
