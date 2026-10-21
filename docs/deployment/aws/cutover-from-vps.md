# Chuyển dữ liệu từ VPS cũ sang AWS

Làm một lần khi production trên AWS sẵn sàng. Tập dượt trước trên staging bằng đúng các bước này (thay `production` bằng
`staging`). Trong lúc chuyển, app tạm dừng nhận ghi.

```mermaid
flowchart LR
  V[("VPS: PostgreSQL<br/>+ thư mục blobs")] -->|pg_dump, tar| L["Máy owner"]
  L -->|pg_restore qua port forwarding<br/>ECS Exec + Session Manager| R[("RDS")]
  L -->|blob_tools copy-to-s3| S[("S3 file")]
  R --> D["env-up.sh: migrate, deploy, smoke"]
  S --> D
  D --> N["Đổi DNS sang CloudFront"]
```

## Chuẩn bị

1. Production đã dựng phần hạ tầng: `infra/terraform/env-up.sh production <sha> --infra-only` (Terraform, task
   `db-bootstrap`; database trống, chưa migrate). Secret đã điền ([bootstrap.md](bootstrap.md) §7).
2. Bật ECS Exec cho task `admin`: `enable_execute_command = true` trong `terraform.tfvars`, `terraform apply`.
3. Máy owner có `pg_restore` 17 (PostgreSQL client), AWS CLI v2 và Session Manager plugin.
4. Hạ TTL bản ghi DNS của domain app xuống 60 giây từ trước.

## Các bước

1. **Dừng ghi trên VPS**: dừng `api` và `worker` của compose (FE tĩnh vẫn trả trang bảo trì nếu có).
2. **Dump** trên VPS (container PostgreSQL của compose, database đang chạy):

   ```bash
   docker exec <container postgres> pg_dump -Fc --no-owner --no-privileges -U cai -d <database> > cai.dump
   tar -C <CAI_DATA_DIR> -czf blobs.tgz blobs
   ```

   Chép `cai.dump` và `blobs.tgz` về máy owner (scp), giải nén `blobs.tgz`.
3. **Mở đường tới RDS** từ máy owner qua task `admin`:

   ```bash
   eval "$(terraform -chdir=infra/terraform/environments/production output -json deploy_config \
     | jq -r 'to_entries[] | "export \(.key)=\(.value)"')"
   task=$(aws ecs run-task --cluster "$ECS_CLUSTER" --launch-type FARGATE --task-definition "$ECS_ADMIN_TASK" \
     --enable-execute-command --network-configuration \
     "awsvpcConfiguration={subnets=[${ECS_TASK_SUBNETS}],securityGroups=[$ECS_ADMIN_SG]}" \
     --overrides '{"containerOverrides":[{"name":"app","command":["sleep","7200"]}]}' \
     --query 'tasks[0].taskArn' --output text)
   aws ecs wait tasks-running --cluster "$ECS_CLUSTER" --tasks "$task"
   runtime=$(aws ecs describe-tasks --cluster "$ECS_CLUSTER" --tasks "$task" \
     --query "tasks[0].containers[?name=='app'].runtimeId | [0]" --output text)
   host=$(aws rds describe-db-instances --db-instance-identifier "$DB_INSTANCE" \
     --query 'DBInstances[0].Endpoint.Address' --output text)
   aws ssm start-session --target "ecs:${ECS_CLUSTER}_${task##*/}_${runtime}" \
     --document-name AWS-StartPortForwardingSessionToRemoteHost \
     --parameters "{\"host\":[\"$host\"],\"portNumber\":[\"5432\"],\"localPortNumber\":[\"15432\"]}"
   ```

4. **Khôi phục** (cửa sổ khác, khi port forwarding đang mở). Đăng nhập bằng role `cai_migrator` (mật khẩu trong secret
   `cai-production/db/migrator`, khóa `password`); bỏ các mục extension (đã do `db-bootstrap` tạo):

   ```bash
   pg_restore -l cai.dump | grep -v ' EXTENSION ' > restore.list
   PGPASSWORD=<mật khẩu migrator> PGSSLMODE=require pg_restore -h 127.0.0.1 -p 15432 -U cai_migrator -d cai \
     --no-owner --no-privileges -L restore.list --exit-on-error cai.dump
   ```

   Dừng task `admin` (`aws ecs stop-task --cluster "$ECS_CLUSTER" --task "$task"`) khi xong.
5. **Blob** lên S3 (credential quản trị trên máy owner):

   ```bash
   uv run --directory backend --no-dev python -m scripts.blob_tools copy-to-s3 --source <thư mục blobs> \
     --bucket <output files_bucket>
   ```

   Mã thoát 0 là mọi blob đã lên và khớp digest.
6. **Migrate và mở**: `infra/terraform/env-up.sh production <sha>` (migrate từ revision của VPS lên head, cấp quyền role
   app, bật service, web, smoke). Rồi kiểm blob: chạy task `admin` với lệnh `python -m scripts.blob_tools verify`
   ([restore.md](restore.md) bước 6).
7. **Đổi DNS**: CNAME domain app → output `cloudfront_domain_name`. Kiểm `https://<domain>/api/health/ready` và đăng nhập.
8. Tắt lại ECS Exec (`enable_execute_command = false`, apply).

## Sau khi chuyển

- Người dùng đăng nhập lại (phiên của VPS không mang sang). Persona chọn nhanh của bản demo không có ở production.
- Kết nối Google/Meta/TikTok của org phải kết nối lại: token trên VPS mã hóa bằng khóa của VPS, không chuyển.
- Giữ VPS dừng nhưng nguyên vẹn một thời gian để quay về nếu cần (đổi DNS về VPS, bật lại compose; dữ liệu ghi trên AWS
  trong lúc đó không có ở VPS).
