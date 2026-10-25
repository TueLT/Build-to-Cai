# ADR 019 — Chạy trên Railway trước, AWS sau

- Trạng thái: Accepted
- Ngày soạn: 23/10/2026
- Decision owner: owner (Project Lead)
- Người/ngày phê duyệt: owner, 23/10/2026 (chọn "Railway only" trên thẻ quyết định của thread "AWS base as code")
- Spec liên quan: [Spec 105](../specs/105-railway-hosting.md); [ADR 018](018-aws-runtime-platform.md) giữ nguyên cho
  lúc lên AWS.

## Bối cảnh

Hạ tầng AWS (Spec 100–104) đã viết xong nhưng chưa dựng. Owner hỏi (23/10/2026) AWS có cần cho quy mô hiện tại không,
rồi quyết: không đụng production đang chạy trên VPS, không dùng AWS lúc này, chạy trên một dịch vụ nhỏ trước (owner nêu
Supabase hoặc Railway, nhận đề xuất khác) và lên AWS đầy đủ sau. Ưu tiên của owner (22/10/2026): sản phẩm chạy được trước,
chưa lo quy mô và pháp lý, nhưng không phải làm lại lớn khi lên quy mô.

Ước tính chi phí AWS như đã viết khoảng 1.200 USD/tháng, bản gọn khoảng 250–320 USD/tháng (AWS Price List,
ap-southeast-1).

## Phương án

Phân tích của tác giả để owner chọn (thread "AWS base as code", 23/10/2026):

1. **Railway toàn bộ** (gói Pro, Singapore): chạy được container Python (api, worker, connector), Postgres có pgvector và
   PITR, bucket S3, mạng riêng; ước khoảng 30–50 USD/tháng ở tải hiện tại.
2. **Railway + Supabase làm database**: Supabase không chạy được api/worker/connector Python, chỉ thay phần database;
   thêm một nhà cung cấp và kết nối qua internet; ước khoảng 55–85 USD/tháng.
3. **Render**: tương tự Railway, đắt hơn ở cấu hình tương đương (ước khoảng 100–130 USD/tháng).

## Quyết định

Chạy cAI trên Railway (phương án 1) cho tới khi lên AWS. Cùng image và code cho cả hai nơi; khác biệt nằm ở cấu hình
(Spec 105 §4). Hạ tầng Railway là code trong `.railway/`. Terraform AWS giữ trong repo và được bảo trì cùng code.

Không quyết định ở đây: domain của bản Railway, thời điểm chuyển dữ liệu từ VPS, thời điểm lên AWS.

## Lý do và hệ quả

- Chi phí thấp hơn một bậc, dựng trong một buổi, không quản lý VPC/IAM/KMS. (Phân tích của tác giả.)
- Mất so với AWS: KMS (khóa dữ liệu nằm trong biến môi trường, `CAI_DATA_KEY_PROVIDER=env`), versioning và sao lưu của
  bucket, email (chưa có SMTP), sandbox chạy code và agent computer, trace qua OTel, autoscaling. Chấp nhận được ở giai
  đoạn sản phẩm chạy được trước.
- Khóa vào Railway thấp: không dùng API riêng của Railway trong code; database là PostgreSQL thường, bucket là API S3.
  Chuyển lên AWS = dump/restore, chép blob, chép token connector, niêm phong lại secret envelope, đổi DNS (Spec 105 §6).
- IaC của Railway đang beta (Config as Code ngừng ngày 01/12/2026): test offline của `.railway/` giữ cấu hình đúng; nếu
  IaC đổi API thì sửa file `railway.ts`, không ảnh hưởng code app.

## Quan hệ với quyết định khác

ADR 018 (nền chạy AWS) vẫn Accepted và là đích sau Railway. Không thay ADR nào.
