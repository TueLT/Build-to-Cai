# Quay lui

Cơ chế: [Spec 104 §3](../../specs/104-aws-delivery-and-recovery.md).

```bash
gh workflow run aws-rollback.yml -f environment=production                # về release ngay trước
gh workflow run aws-rollback.yml -f environment=production -f to=<sha>    # về một sha cụ thể
```

Production cần owner duyệt như deploy. Rollback:

- deploy lại image của bản đích cho mọi task definition và service, **không chạy migration**;
- đổi khóa `release` của CloudFront về bản đích (web đổi ngay, không cần invalidation) nếu bản build web còn trên bucket;
- smoke qua URL thật.

Schema không bị hạ: migration theo kiểu expand/contract nên code cũ chạy được với schema mới, và readiness của image cũ
chấp nhận DB mới hơn. Nếu một migration không tương thích ngược lỡ vào production, rollback code không đủ: khôi phục dữ
liệu theo [restore.md](restore.md) hoặc viết migration sửa và deploy tiếp.

Chỉ quay web (backend giữ nguyên), ví dụ lỗi giao diện:

```bash
aws cloudfront-keyvaluestore describe-key-value-store --kvs-arn <WEB_RELEASE_KVS_ARN>     # lấy ETag
aws cloudfront-keyvaluestore put-key --kvs-arn <WEB_RELEASE_KVS_ARN> --key release --value <sha cũ> --if-match <ETag>
aws ssm put-parameter --name /cai-<env>/release/web --value <sha cũ> --type String --overwrite
```
