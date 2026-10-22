# Đưa bản mới lên

Cơ chế: [Spec 104 §3](../../specs/104-aws-delivery-and-recovery.md). Mặc định owner release từ máy của mình (Windows có
Docker Desktop, macOS hoặc Linux); GitHub Actions là đường tùy chọn.

## Production từ máy owner (mặc định)

Cần: Docker Desktop đang chạy, AWS CLI v2 đã đăng nhập quản trị (`aws sso login --profile cai-admin` và
`AWS_PROFILE=cai-admin`; PowerShell: `$env:AWS_PROFILE = "cai-admin"`), uv, git. Region luôn là `ap-southeast-1`, dù
profile mặc định region khác; chỉ đặt `AWS_REGION` khi môi trường ở region khác. Chạy ở thư mục gốc của repo, trong
PowerShell, Git Bash hay terminal nào cũng được:

```bash
uv run --directory backend --no-dev python -m scripts.aws_release release --env production
```

Lệnh lấy đầu `origin/main` (tự `git fetch`), build image của commit đó nếu ECR chưa có (backend và máy tính của agent
cho linux/arm64, bản build web), đẩy lên ECR, rồi deploy: migrate → service mới ổn định → web → smoke. Xong khi in dòng
`smoke: ...` cuối cùng. Context build là đúng nội dung commit (`git archive`), nên file đang sửa, `.env` hay dữ liệu
local của máy không bao giờ vào image; chỉ commit đã có trên `main` được build.

- Commit cụ thể đã merge: thêm `--sha <sha>`.
- Chỉ đổi cấu hình/secret, không có migration mới: thêm `--skip-migrations`.
- Chỉ build: `... aws_release build [--sha <sha>] [--only backend web]`. Chỉ deploy một sha đã có image:
  `... aws_release deploy --env production --sha <sha>`.
- Lần build đầu chậm (image arm64 build qua giả lập của Docker Desktop trên máy x86); lần sau dùng cache, và image đã có
  trên ECR thì bỏ qua.
- Staging (nếu dựng): giống hệt với `--env staging`.

## GitHub Actions (tùy chọn)

Khi Actions có runner và biến `AWS_DEPLOY_ENABLED = true` ([bootstrap.md](bootstrap.md) §4):

1. `gh workflow run aws-delivery.yml` (hoặc tab Actions → AWS delivery → Run workflow, `deploy_to = production`).
   Workflow build image của sha mới nhất trên `main` nếu ECR chưa có, rồi deploy production. Sha cũ hơn đã có image:
   `gh workflow run aws-deploy.yml -f environment=production -f sha=<sha>`.
2. Job dừng ở "Waiting for review": owner mở run, Review deployments → production → Approve.
3. Job chạy: migrate → service mới ổn định → web → smoke. Xanh là xong; URL ở trang run.

`-f migrate=false` khi chỉ đổi cấu hình/secret. Có staging và `AWS_STAGING_ENABLED = true` thì mỗi merge vào `main`
build rồi deploy staging; không có staging thì merge không chạy gì.

## Khi deploy lỗi

| Bước lỗi | Ý nghĩa | Làm gì |
| --- | --- | --- |
| "chưa có trên ECR" | Image của sha chưa build | `aws_release build --sha <sha>` (hoặc workflow "AWS delivery"), hoặc chọn sha khác |
| "docker login ... lỗi" / "Cần Docker có buildx" | Docker Desktop chưa chạy | Mở Docker Desktop, chờ "Engine running", chạy lại |
| "Chưa có tham số SSM /cai-<env>/deploy-config" | Môi trường chưa dựng, hoặc sai profile/`AWS_REGION` | `infra/terraform/env-up.sh <env>`; kiểm `AWS_PROFILE`, bỏ `AWS_REGION` nếu không phải region của môi trường |
| Task admin dừng với mã khác 0 | Migration lỗi; service chưa bị đổi | Đọc 60 dòng log in ra; sửa migration ở PR mới. Migration lỗi giữa chừng: xem log `/cai/<env>/admin` |
| "Service ... không lên được ... circuit breaker" | Task mới không khỏe, ECS đã tự quay về bản cũ | Log của service ở CloudWatch `/cai/<env>/<service>`; bản cũ vẫn phục vụ |
| "chưa ổn định sau 1800 giây" | Task mới chậm khỏe | Kiểm event của service trong ECS console; nếu cần, [rollback](rollback.md) |
| Smoke không đạt | Bản mới chạy nhưng URL thật lỗi | Kiểm `/api/health/ready` (lý do trong JSON), CloudFront, WAF; [rollback](rollback.md) nếu người dùng bị ảnh hưởng |

Build hay deploy dừng giữa chừng thì chạy lại cùng lệnh: image đã đẩy được bỏ qua, deploy đăng ký revision mới từ đầu.

## Quy tắc migration (expand/contract)

Mỗi migration phải chạy được với code của bản trước: thêm cột nullable/có default, thêm bảng, thêm index
`CONCURRENTLY` khi bảng lớn. Đổi tên/bỏ cột chia hai bản: bản N thêm cột mới và ghi cả hai, bản N+1 bỏ cột cũ. Nhờ
vậy rollback không cần hạ schema.
