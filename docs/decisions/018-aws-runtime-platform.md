# ADR 018 — Nền chạy production trên AWS: ECS Fargate, một image backend, CloudFront trước ALB nội bộ

- Trạng thái: Accepted — dưới phê duyệt thường trực của owner ngày 21/10/2026 cho vòng 1 kế hoạch production
- Ngày soạn: 21/10/2026
- Decision owner: Project Lead
- Người/ngày phê duyệt: owner (Hoang Phong), phê duyệt thường trực 21/10/2026 ("Approve everything for me while
  executing the plan"); owner xem lại khi apply ở vòng 2
- Spec liên quan: [Spec 100](../specs/100-aws-production-infrastructure.md)

## Bối cảnh

- Owner (21/10/2026): đưa cAI lên production trên AWS, "production grade", tự vận hành; VPS hiện tại đóng băng.
- cAI gồm: API FastAPI (SSE), worker Python chạy run agent dài, các MCP connector (Google, Meta, TikTok, Google
  Marketing), FE tĩnh (Vite), PostgreSQL + pgvector, blob file theo org. Sắp có agent computer (desktop theo yêu cầu).
- Một người vận hành, chưa có đội platform; chi phí cố định cần thấp ở giai đoạn đầu.

## Phương án

| Câu hỏi | Phương án | Kết quả |
| --- | --- | --- |
| Nền chạy container | EKS | Bác bỏ — phải vận hành control plane, node, add-on; quá nặng cho một người |
| | App Runner | Bác bỏ — không hợp worker nền dài, không sidecar, ít kiểm soát mạng |
| | EC2 + Docker Compose (như VPS) | Bác bỏ — tự vá OS, tự HA, không có deploy cuốn chiếu |
| | **ECS Fargate** | **Chọn** — không quản node, deploy cuốn chiếu có circuit breaker, sidecar ADOT, Service Connect, RunTask cho task một lần và desktop |
| Image | Một image mỗi process | Bác bỏ — nhiều lần build/quét cho cùng một code Python |
| | **Một image `backend`, khác lệnh** | **Chọn** — cùng digest cho api, worker, connector, migrate; staging và production chạy đúng bản đã kiểm |
| Biên | ALB public + CloudFront | Bác bỏ — ALB lộ ra internet, phải giữ hai lớp chặn |
| | **CloudFront VPC origin → ALB nội bộ** | **Chọn** — ALB không có IP public, WAF ở một chỗ, SSE đi qua CloudFront không cache |
| Release FE | Ghi đè bucket + invalidation | Bác bỏ — rollback chậm, có lúc trộn asset hai bản |
| | **Thư mục theo sha + khóa `release` trong CloudFront KeyValueStore** | **Chọn** — deploy/rollback FE là đổi một khóa, tức thì |
| DB | Aurora PostgreSQL (Serverless v2) | Hoãn — đắt hơn ở cỡ nhỏ; chuyển khi cần đọc mở rộng |
| | **RDS PostgreSQL 17 Multi-AZ** | **Chọn** — pgvector giống local, PITR 35 ngày |

## Quyết định

1. **ECS Fargate (ARM64)** cho mọi process backend; task một lần (migrate, db-bootstrap, desktop) chạy bằng RunTask.
2. **Một image `backend`** cho mọi process Python; tag bất biến = git sha; build một lần, đẩy cùng digest lên staging rồi
   production. Image desktop riêng (`cai/desktop`) của step 5.
3. **CloudFront là cửa duy nhất**: `/api/*` và `/oauth/*` qua VPC origin tới ALB nội bộ; còn lại từ bucket web qua OAC.
   WAF gắn ở CloudFront.
4. **Release FE bằng KeyValueStore**: mỗi bản ở `releases/<sha>/`, CloudFront Function đọc khóa `release`.
5. **Image tag sống trong SSM**, Terraform đọc và bỏ qua thay đổi task definition của service: deploy không cần
   Terraform, Terraform apply không kéo image về bản cũ.
6. **Mật khẩu và token do Terraform sinh đi qua thuộc tính write-only**, không bao giờ nằm trong state.

## Hệ quả

- Tốt: không node để vá; rollback backend là deploy lại revision trước, rollback FE là đổi khóa; một nơi chặn truy cập
  (CloudFront + WAF); cùng một artifact từ CI tới production.
- Xấu: Fargate đắt hơn EC2 cùng cỡ khi tải ổn định cao (xem lại khi tải tăng, Savings Plans hoặc capacity provider EC2);
  CloudFront VPC origin không đi cùng Lambda@Edge (không cần); NAT là chi phí cố định lớn nhất (VPC endpoint ở production
  giảm phần này).
- Đường lùi: task definition là container chuẩn, chuyển sang EKS hay EC2 không phải đổi code app.

## Nguồn

- https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-vpc-origins.html
- https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/kvs-with-functions.html
- https://docs.aws.amazon.com/AmazonECS/latest/developerguide/deployment-circuit-breaker.html
- https://docs.aws.amazon.com/AmazonECS/latest/developerguide/fargate-security-considerations.html
- https://developer.hashicorp.com/terraform/language/manage-sensitive-data/write-only
