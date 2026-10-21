# Đưa bản mới lên

Cơ chế: [Spec 104 §3](../../specs/104-aws-delivery-and-recovery.md).

## Staging

Tự động: mỗi merge vào `main` chạy workflow "AWS delivery" (build image theo git sha, đẩy ECR) rồi "AWS deploy" cho
staging. Xem tiến trình ở tab Actions; step summary ghi sha và URL.

## Production

1. Chọn sha đã chạy ổn trên staging (thường là sha mới nhất trên `main` mà deploy staging xanh).
2. `gh workflow run aws-deploy.yml -f environment=production -f sha=<sha>` (hoặc tab Actions → AWS deploy → Run workflow).
3. Job dừng ở "Waiting for review": owner mở run, Review deployments → production → Approve.
4. Job chạy: migrate → service mới ổn định → web → smoke. Xanh là xong; URL ở trang run.

`-f migrate=false` khi chỉ đổi cấu hình/secret, không có migration mới.

## Khi deploy lỗi

| Bước lỗi | Ý nghĩa | Làm gì |
| --- | --- | --- |
| "chưa có trên ECR" | Workflow build của sha chưa chạy/lỗi | Chạy "AWS delivery" cho sha đó hoặc chọn sha khác |
| Task admin dừng với mã khác 0 | Migration lỗi; service chưa bị đổi | Đọc 60 dòng log in trong job; sửa migration ở PR mới. Migration lỗi giữa chừng: xem log `/cai/<env>/admin` |
| "Service ... không lên được ... circuit breaker" | Task mới không khỏe, ECS đã tự quay về bản cũ | Log của service ở CloudWatch `/cai/<env>/<service>`; bản cũ vẫn phục vụ |
| "chưa ổn định sau 1800 giây" | Task mới chậm khỏe | Kiểm event của service trong ECS console; nếu cần, [rollback](rollback.md) |
| Smoke không đạt | Bản mới chạy nhưng URL thật lỗi | Kiểm `/api/health/ready` (lý do trong JSON), CloudFront, WAF; [rollback](rollback.md) nếu người dùng bị ảnh hưởng |

## Quy tắc migration (expand/contract)

Mỗi migration phải chạy được với code của bản trước: thêm cột nullable/có default, thêm bảng, thêm index
`CONCURRENTLY` khi bảng lớn. Đổi tên/bỏ cột chia hai bản: bản N thêm cột mới và ghi cả hai, bản N+1 bỏ cột cũ. Nhờ
vậy rollback không cần hạ schema.

## Chạy tay từ máy (khi GitHub Actions không dùng được)

```bash
eval "$(terraform -chdir=infra/terraform/environments/production output -json deploy_config \
  | jq -r 'to_entries[] | "export \(.key)=\(.value)"')"
uv run --directory backend --no-dev python -m scripts.aws_release deploy --sha <sha> --web-dir <thư mục web>
```

Thư mục web lấy từ image `"$WEB_IMAGE:<sha>"` như `infra/terraform/env-up.sh`.
