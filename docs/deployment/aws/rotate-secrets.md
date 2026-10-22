# Xoay vòng secret

Không có access key lâu dài: GitHub Actions dùng OIDC, task ECS dùng role. Khóa KMS tự xoay hằng năm. Mật khẩu master của
RDS do RDS quản lý trong Secrets Manager và tự xoay; chỉ task `db-bootstrap` đọc nó.

## Khóa của nhà cung cấp (model, Google, Meta, TikTok) và secret phiên

1. Tạo khóa mới ở nhà cung cấp (khóa cũ vẫn còn hiệu lực).
2. Ghi JSON mới vào secret (giữ nguyên các khóa khác):

   ```bash
   aws secretsmanager get-secret-value --secret-id cai-production/app --query SecretString --output text > app.json
   # sửa giá trị trong app.json
   aws secretsmanager put-secret-value --secret-id cai-production/app --secret-string file://app.json && rm app.json
   ```

3. Khởi động lại task để nạp secret: deploy lại đúng release hiện hành, không migrate:

   ```bash
   uv run --directory backend --no-dev python -m scripts.aws_release deploy --env production --sha current --skip-migrations
   ```

   Qua GitHub Actions (tùy chọn): `gh workflow run aws-deploy.yml -f environment=production -f migrate=false -f sha=<sha>`
   với sha của `aws ssm get-parameter --name /cai-production/release/backend --query Parameter.Value --output text`.

4. Thu hồi khóa cũ ở nhà cung cấp.

Đổi `CAI_SESSION_SECRET` làm mọi người dùng phải đăng nhập lại. Secret của connector nằm ở `cai-<env>/mcp/<tên>`, làm
tương tự.

## Mật khẩu role database (`cai_app`, `cai_migrator`, `cai_connector`)

1. Tăng `db_credentials_version` trong `terraform.tfvars` của môi trường, `terraform apply` (sinh mật khẩu mới, ghi
   write-only vào secret).
2. Đặt mật khẩu mới trong PostgreSQL: `uv run --directory backend --no-dev python -m scripts.aws_release run-task
   --env production db-bootstrap`.
3. Deploy lại release hiện hành (như trên) để task dùng URL mới.

Giữa bước 1 và 3, task đang chạy vẫn dùng kết nối cũ; task mới khởi động trong khoảng đó có thể lỗi rồi được thay. Làm
lúc ít người dùng.

## Token chia sẻ và khóa state OAuth của connector

Tăng `connector_secrets_version`, `terraform apply`, rồi deploy lại release hiện hành. Trong lúc thay task, lời gọi
connector có thể lỗi xác thực ngắn; luồng OAuth đang dở phải làm lại. Token OAuth của người dùng (trong
`cai-<env>/connectors/...`) không bị ảnh hưởng.

## Nghi lộ secret

Xoay ngay theo các mục trên, rồi tra CloudTrail (log group trong output `cloudtrail_log_group` của stack `bootstrap`)
xem ai đã đọc secret (`GetSecretValue`) và từ đâu.
