# Khôi phục dữ liệu và restore drill

Cơ chế: [Spec 104 §4](../../specs/104-aws-delivery-and-recovery.md). RDS giữ PITR (staging 7 ngày, production 35 ngày);
bucket file bật versioning nên blob bị xóa lấy lại được trong cùng cửa sổ.

## Restore drill (check A5)

Từ máy owner (mặc định; AWS CLI đăng nhập quản trị, uv):

```bash
uv run --directory backend --no-dev python -m scripts.aws_release restore-drill --env production --report drill-production.json
```

Qua GitHub Actions (tùy chọn): `gh workflow run aws-restore-drill.yml -f environment=production` (production cần owner
duyệt; staging tự chạy hàng tháng khi Actions bật).

Drill khôi phục bản mới nhất sang instance tạm `cai-<env>-drill-*`, kiểm schema bằng task `admin`, đo RPO (≤ 5 phút) và
RTO (≤ 1 giờ), luôn xóa instance tạm. Bằng chứng: file JSON của `--report` (giữ lại), hoặc bảng ở step summary và
artifact `restore-drill-<env>-<run>` của workflow. Lệnh thoát mã 1 khi không đạt. Lỗi giữa chừng vẫn xóa instance; kiểm lại cho chắc:

```bash
aws rds describe-db-instances --query "DBInstances[?starts_with(DBInstanceIdentifier, 'cai-production-drill-')].DBInstanceIdentifier"
```

## Khôi phục thật (dữ liệu bị hỏng hoặc xóa nhầm)

Ý tưởng: khôi phục về thời điểm T sang instance mới, đổi tên để instance mới mang tên cũ (endpoint giữ nguyên nên URL
database trong Secrets Manager không đổi), cho Terraform quản lý instance mới.

1. Chọn T (UTC) ngay trước sự cố. Mọi dữ liệu ghi sau T sẽ mất; ghi lại để báo người dùng.
2. Dừng ghi: đặt `desiredCount` = 0 cho `api`, `worker` và các connector.

   ```bash
   for s in api worker mcp-google mcp-meta mcp-tiktok mcp-google-marketing mcp-web; do
     aws ecs update-service --cluster cai-production --service "$s" --desired-count 0 >/dev/null
   done
   ```

3. Khôi phục (giá trị lấy từ `terraform output -json deploy_config`):

   ```bash
   aws rds restore-db-instance-to-point-in-time \
     --source-db-instance-identifier cai-production-postgres \
     --target-db-instance-identifier cai-production-postgres-restored \
     --restore-time <T, ví dụ 2026-01-31T09:55:00Z> \
     --db-subnet-group-name <DB_SUBNET_GROUP> --vpc-security-group-ids <DB_SECURITY_GROUP> \
     --db-parameter-group-name <DB_PARAMETER_GROUP> --multi-az --no-publicly-accessible --deletion-protection
   aws rds wait db-instance-available --db-instance-identifier cai-production-postgres-restored
   ```

4. Đổi tên: instance cũ → `cai-production-postgres-before-restore`, instance mới → `cai-production-postgres` (mỗi lệnh
   `--apply-immediately`, chờ `available` giữa hai lệnh).

   ```bash
   aws rds modify-db-instance --db-instance-identifier cai-production-postgres \
     --new-db-instance-identifier cai-production-postgres-before-restore --apply-immediately
   aws rds wait db-instance-available --db-instance-identifier cai-production-postgres-before-restore
   aws rds modify-db-instance --db-instance-identifier cai-production-postgres-restored \
     --new-db-instance-identifier cai-production-postgres --apply-immediately
   aws rds wait db-instance-available --db-instance-identifier cai-production-postgres
   ```

5. Terraform nhận instance mới:

   ```bash
   cd infra/terraform/environments/production
   terraform state rm 'module.platform.module.database.aws_db_instance.this'
   terraform import 'module.platform.module.database.aws_db_instance.this' cai-production-postgres
   terraform plan    # chỉ được đổi cấu hình nhỏ (monitoring, backup); không được thay instance
   terraform apply
   ```

6. Blob: lấy lại blob mà GC đã xóa sau T (task `admin`, cùng mạng với bucket):

   ```bash
   aws ecs run-task --cluster cai-production --launch-type FARGATE --task-definition cai-production-admin \
     --network-configuration "awsvpcConfiguration={subnets=[<ECS_TASK_SUBNETS>],securityGroups=[<ECS_ADMIN_SG>]}" \
     --overrides '{"containerOverrides":[{"name":"app","command":["python","-m","scripts.blob_tools","undelete"]}]}'
   ```

   Rồi chạy lại với `verify` thay cho `undelete`: mã thoát 0 là đủ blob.
7. Mở lại: đặt `desiredCount` về giá trị cũ (production: api 2, worker 2, connector 2), kiểm `https://<domain>/api/health/ready`.
8. Giữ `cai-production-postgres-before-restore` vài ngày để đối chiếu, rồi tắt deletion protection và xóa (có snapshot
   cuối).

Staging làm giống hệt với tên `cai-staging-*`.
