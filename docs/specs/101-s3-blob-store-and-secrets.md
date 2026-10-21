# SPEC 101 — Kho blob S3 và nạp secret từ Secrets Manager

- Trạng thái: **Approved** — phê duyệt thường trực của owner ngày 21/10/2026 cho vòng 1 kế hoạch production
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: BE, DEVOPS
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026
- Spec cha: [Spec 100](100-aws-production-infrastructure.md) §3.4, §3.6; nối tiếp Spec 064 (kho file).

## Mục tiêu

Chạy được nhiều task API/worker trên ECS dùng chung file và cấu hình bí mật, không đổi hành vi local:

1. Blob nội dung file (Spec 064) nằm trong S3 khi `CAI_BLOB_STORE=s3`.
2. Secret của deployment (key model, OAuth client, secret phiên) nạp từ Secrets Manager lúc process khởi động.

## Ngoài phạm vi

Mã hóa envelope theo org (step 4/5), xoay vòng secret tự động (runbook thủ công, Spec 100), MinIO.

## Phạm vi file/module

`backend/persistence/blobs.py`, `backend/runtime_secrets/`, `backend/scripts/blob_tools.py`, test tương ứng.

## 1. Kho blob S3

- `S3BlobStore` cùng interface `BlobStore`, cùng bố cục khóa `<prefix><org_id>/<sha[:2]>/<sha>`; chọn bằng
  `CAI_BLOB_STORE=s3`, `CAI_BLOB_S3_BUCKET`, `CAI_BLOB_S3_PREFIX` (mặc định `blobs/`). Không đặt → `LocalBlobStore` như cũ.
  Giá trị khác `local`/`s3` hoặc thiếu bucket → từ chối khởi động.
- `put`: blob đã có thì chỉ làm mới mốc; chưa có thì `PutObject` với `If-None-Match: *` và `ChecksumSHA256` (S3 kiểm nội
  dung). Hai task ghi cùng digest: bên thua nhận 412, coi là đã có.
- `touch`: `CopyObject` lên chính nó (đổi metadata) để làm mới `LastModified` — mốc thời gian chờ của GC.
- `delete(older_than)`: đọc metadata, bỏ qua nếu mới hơn mốc, rồi `DeleteObject` với `If-Match: <ETag>` (xóa có điều
  kiện của S3, 412 → giữ).
- Bucket bật versioning, bản cũ/đã xóa giữ bằng cửa sổ PITR của DB. Sau khi khôi phục DB về một thời điểm,
  `python -m scripts.blob_tools undelete` xóa delete marker của blob DB còn trỏ tới; `verify` đếm blob thiếu.
- Chuyển dữ liệu từ VPS: `python -m scripts.blob_tools copy-to-s3 --source <thư mục blobs> --bucket <bucket>` băm lại từng
  file, bỏ qua và báo file hỏng, không ghi lại blob đã có; chạy lại an toàn.

## 2. Nạp secret

- Image chạy `python -m runtime_secrets <lệnh>`: khi `CAI_SECRETS_SOURCE=aws-secretsmanager`, đọc từng secret trong
  `CAI_SECRETS_IDS` (JSON object tên biến → giá trị) bằng role của task, đặt vào môi trường rồi `exec` lệnh. Không đặt
  nguồn → `exec` ngay (local không đổi).
- Tên biến phải khớp `^[A-Z][A-Z0-9_]*$`; giá trị chuỗi/số/boolean. Biến đặt sẵn trong task definition thắng; cảnh báo
  chỉ nêu tên khóa. Secret thiếu, sai JSON → thoát mã 1 trước khi chạy app (fail closed).
- Secret riêng của DB (`CAI_DATABASE_URL`) và của connector tiêm bằng `secrets` của ECS (Spec 100 §3.3, §3.11).

## Acceptance criteria

1. Local không đặt biến mới: kho blob và cấu hình như trước (test hiện có của `LocalBlobStore` vẫn qua).
2. `S3BlobStore` qua cùng bộ hành vi với kho local trên moto: put/get/open/exists, dedup theo org, touch, delete có mốc,
   liệt kê, GC.
3. `copy-to-s3` idempotent, phát hiện file hỏng; `undelete` lấy lại blob bị GC xóa và báo blob không lấy lại được.
4. `runtime_secrets` không bao giờ in giá trị secret; lỗi cấu hình làm process không khởi động.

## Verification

Đã chạy: `pytest tests/unit/test_s3_blob_store.py tests/unit/test_blob_tools.py tests/unit/test_runtime_secrets.py
tests/unit/test_blob_store.py` — đạt (moto 5.2.4). Chưa chạy trên S3/Secrets Manager thật (vòng 2).

## Nguồn

- S3 conditional writes (`If-None-Match`): https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html
- S3 conditional deletes (`If-Match`): https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-deletes.html
- S3 checksum: https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity.html

## Kết quả review

Chưa review.
