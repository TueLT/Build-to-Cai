# SPEC 100 — Hạ tầng production trên AWS dưới dạng code

- Trạng thái: **Approved** — quyết định dưới phê duyệt thường trực của owner ngày 21/10/2026 cho vòng 1 của kế hoạch
  production ("Approve everything for me while executing the plan"); chưa apply lên tài khoản AWS nào.
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: DEVOPS (Terraform, workflow), BE (cổng blob/secret/email, health, log), step 3 (role DB, RLS),
  step 5 (agent computer), step 6 (MCP connector)
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026
- Kế hoạch: bước 2 của `/mnt/project-files/plans/cai-production-plan.md`; sở hữu check A1, A2, A5, A6, B4.
- Quyết định nền: [ADR 018](../decisions/018-aws-runtime-platform.md) (chọn ECS Fargate, một image backend, CloudFront
  VPC origin, đổi release FE bằng KeyValueStore).
- Spec con: [Spec 101](101-s3-blob-store-and-secrets.md) (blob S3, nạp secret), [Spec 102](102-email-port-and-outbox.md) (email: SES + outbox),
  [Spec 103](103-observability-health-and-shutdown.md) (trace, log JSON, health, dừng worker an toàn),
  [Spec 104](104-aws-delivery-and-recovery.md) (image, deploy, rollback, restore drill, dựng môi trường một lệnh).

## Mục tiêu

Owner (21/10/2026): bỏ VPS, chạy cAI production trên AWS, "production grade". Bước này giao:

1. Toàn bộ hạ tầng staging và production là Terraform: dựng staging từ số 0 bằng một lệnh (A1).
2. Mỗi merge vào `main` tự deploy staging; deploy production và rollback mỗi thứ một lệnh, chỉ sau khi owner đồng ý (A2).
3. Sao lưu theo thời điểm; diễn tập khôi phục mất tối đa 5 phút dữ liệu và chạy lại trong 1 giờ (A5).
4. Mọi run có trace; cảnh báo lỗi, độ trễ, chi phí và độ sâu hàng đợi tới owner (A6).
5. Key và token OAuth nằm trong Secrets Manager/KMS; DB và S3 mã hóa; máy quét không tìm thấy secret trong log hay repo
   (B4).

Code app thay đổi sau cấu hình: không đặt biến AWS thì chạy local như cũ.

## Ngoài phạm vi

- Apply lên tài khoản AWS thật, tạo domain, xác thực SES, nhập secret: hành động của owner ở vòng 2
  (`/mnt/project-files/plans/owner-actions/step-2.md`).
- Tách production sang tài khoản AWS riêng, AWS Organizations, SSO: thiết kế cho phép (ECR `pull_account_ids`, role theo
  môi trường), làm khi có hơn một người vận hành.
- Model tự host trên GPU (step 4), RLS theo org (step 3), agent computer chi tiết (step 5), connector (step 6): bước này
  chỉ cấp hạ tầng chúng cần.
- Gỡ VPS hiện tại: VPS đóng băng tới khi AWS chạy thật.

## Phạm vi file/module

- `infra/terraform/**` (mới), `.tflint.hcl`, `.gitleaks.toml`, `.github/workflows/infra.yml`.
- Spec 101–103 liệt kê file app của từng phần.

## 1. Kiến trúc tổng thể

```mermaid
flowchart LR
  U["Người dùng"] --> CF["CloudFront + WAF"]
  CF -->|"mặc định, OAC"| WEB["S3 web<br/>releases/sha"]
  CF -->|"/api/*, /oauth/*<br/>VPC origin"| ALB["ALB nội bộ"]
  ALB --> API["ECS api"]
  ALB --> MCP["ECS MCP connector"]
  API --> RDS[("RDS PostgreSQL<br/>pgvector")]
  WK["ECS worker"] --> RDS
  API --> FILES[("S3 files")]
  WK --> FILES
  WK -->|"Service Connect"| MCP
  MCP --> SM["Secrets Manager<br/>token vault"]
  WK --> SES["SES"]
  API -.->|"OTLP"| ADOT["ADOT sidecar"]
  WK -.->|"OTLP"| ADOT
  ADOT --> XR["X-Ray + CloudWatch"]
  GH["GitHub Actions<br/>OIDC"] --> ECR["ECR"]
  GH --> API
```

Trust boundary: chỉ CloudFront có địa chỉ public. ALB nằm trong subnet private, security group chỉ nhận
`CloudFront-VPCOrigins-Service-SG`. RDS ở subnet data không có route ra internet. Task gọi ra ngoài (model, Google, Meta,
TikTok) qua NAT, IP cố định để allowlist.

## 2. Môi trường và tài khoản

- Một tài khoản AWS, region `ap-southeast-1` (Singapore, gần người dùng Việt Nam nhất có đủ dịch vụ). Tài nguyên toàn cầu
  của CloudFront, WAF và chứng chỉ ACM cho CloudFront ở `us-east-1` qua đối số `region` theo resource của provider AWS v6.
- Hai môi trường cùng code (`modules/platform`), khác biến: `staging` và `production`. Mỗi môi trường một VPC, khóa KMS,
  bucket, DB, cluster, role riêng; IAM của môi trường này không chạm được tài nguyên môi trường kia (tên có tiền tố
  `cai-<env>`).

## 3. Thành phần

### 3.1 Mạng (`modules/network`)

- VPC /16, mỗi AZ ba subnet: public (chỉ NAT), private-app (ECS, ALB), private-data (RDS, không route ra internet).
- AZ ghim theo zone-id (`apse1-az1..3`) để AZ mới của AWS không lặng lẽ đổi subnet.
- NAT: staging một NAT chung; production một NAT mỗi AZ (một AZ hỏng không cắt đường ra của AZ khác).
- VPC endpoint gateway cho S3 luôn bật; endpoint interface (ECR, Secrets Manager, Logs, KMS, SSM, STS, X-Ray) bật ở
  production để giảm phí NAT và không đi qua internet.
- Flow log vào CloudWatch Logs mã hóa KMS.

### 3.2 Tính toán (`modules/ecs_cluster`, `modules/ecs_app`)

- ECS Fargate, kiến trúc ARM64 (Graviton, rẻ hơn x86 cùng cỡ). Container Insights bật.
- **Một image `backend`** chạy mọi process Python, khác lệnh: `api` (uvicorn), `worker`
  (`harness.coordination.runner`), bốn MCP connector, task một lần `admin` (migrate) và `db-bootstrap`.
- Service có deployment circuit breaker + rollback tự động, autoscaling theo CPU (api) và cố định (worker, connector).
- Image tag lấy từ SSM `/cai-<env>/release/backend`; service `ignore_changes` task definition. Workflow deploy ghi tag mới
  vào SSM rồi đăng ký revision mới từ revision mới nhất của family, nên `terraform apply` sau đó không kéo image về bản cũ.
- Root filesystem chỉ đọc, chỉ `/tmp` ghi được, user không phải root (uid 10001), `initProcessEnabled`.
- Worker: Fargate thường ở production, Fargate Spot ở staging; `stopTimeout` 120 giây để lượt đang chạy xong hoặc nhả
  lease (Spec 103).
- Gọi nội bộ api/worker → connector qua ECS Service Connect (`http://mcp-google:8766/mcp`).
- ECS Exec chỉ bật ở staging, có log và KMS.

### 3.3 Cơ sở dữ liệu (`modules/database`)

- RDS PostgreSQL 17 + pgvector, gp3, mã hóa KMS, `rds.force_ssl=1`, Performance Insights, Enhanced Monitoring, log
  `postgresql`/`upgrade` ra CloudWatch.
- Production: Multi-AZ, PITR 35 ngày, chặn xóa, snapshot cuối. Staging: một AZ, 7 ngày.
- Mật khẩu master do RDS quản lý trong Secrets Manager (không ai đọc trừ task `db-bootstrap`).
- Ba role ứng dụng (thống nhất với step 3): `cai_app` (API/worker, `NOBYPASSRLS`, chỉ DML qua role nhóm `cai_app_rw`),
  `cai_migrator` (sở hữu schema, chạy Alembic và setup checkpoint), `cai_connector` (sở hữu database riêng
  `cai_connectors`, §3.11). Mật khẩu sinh bằng ephemeral resource, ghi bằng thuộc tính write-only nên không nằm trong
  state; tăng `db_credentials_version` để xoay vòng.
- Kết nối `sslmode=verify-full` với CA bundle của RDS nhúng trong image (kiểm checksum khi build).

### 3.4 Lưu trữ (`modules/storage`)

- `files`: blob nội dung file theo org (Spec 064, Spec 101), SSE-KMS, versioning, bản cũ/đã xóa giữ bằng cửa sổ PITR của
  DB nên khôi phục DB về thời điểm nào cũng tìm lại được blob DB lúc đó trỏ tới.
- `web`: bản build FE theo `releases/<sha>/`, CloudFront đọc qua OAC.
- `logs`: access log của ALB và S3.
- Mọi bucket chặn public, bắt TLS, chủ sở hữu object là bucket.

### 3.5 Biên (`modules/edge`, `modules/loadbalancer`)

- CloudFront: mặc định → bucket web (cache tối ưu); `/api/*`, `/oauth/*` → ALB nội bộ qua **VPC origin** (không cache,
  chuyển mọi header kể cả Host, SSE đi thẳng). ALB kiểm chứng chỉ theo domain app vì Host được chuyển nguyên.
- CloudFront Function `web-router` đọc khóa `release` từ CloudFront KeyValueStore và viết lại đường dẫn thành
  `releases/<sha>/...`; đường dẫn SPA (không có đuôi file) → `index.html`. Deploy FE = upload release mới rồi đổi khóa;
  rollback = đổi khóa về sha cũ, có hiệu lực trong vài giây, không cần invalidation.
- Header bảo mật: HSTS 2 năm, `nosniff`, `SAMEORIGIN`, referrer policy, Permissions-Policy (micro chỉ cho chính app để đọc
  chính tả, Spec 140; camera, vị trí, thanh toán tắt).
- IP người dùng: X-Forwarded-For tới api là `<IP người xem>, <IP CloudFront trong VPC>`. Uvicorn chỉ tin địa chỉ trong
  VPC (`request.client` = IP người xem, giá trị client tự gửi ở đầu header bị bỏ qua); app đọc theo
  `CAI_TRUSTED_PROXY_HOPS=2` (Spec 112). ALB không có IP public và chỉ nhận từ CloudFront nên không đi vòng được.
- WAF (scope CloudFront): bộ luật quản lý của AWS (IP reputation, Common, Known bad inputs, SQLi, Anonymous IP), giới
  hạn tốc độ theo IP chung và riêng cho đường dẫn đăng nhập, log ra CloudWatch.
- ALB: TLS 1.2/1.3, xóa header không hợp lệ, access log, chặn xóa ở production.

### 3.6 Khóa và secret (`modules/kms`)

- Ba CMK mỗi môi trường, xoay vòng hằng năm: `data` (RDS, S3 files, snapshot), `secrets` (Secrets Manager), `ops`
  (CloudWatch Logs, SNS, ECS Exec). Thêm khóa `app-envelope` cho mã hóa envelope trong app (step 4 BYOK, step 5 profile
  trình duyệt).
- Secret `cai-<env>/app`: một JSON map biến môi trường (key model, OAuth client, secret phiên). App nạp lúc khởi động
  qua `python -m runtime_secrets` (Spec 101); biến môi trường đặt sẵn thắng, chỉ log tên khóa.
- Không có access key lâu dài: GitHub Actions dùng OIDC (§3.10), task dùng role.

### 3.7 Email (`modules/email`)

SES v2: domain gửi có Easy DKIM, MAIL FROM riêng để SPF/DMARC khớp, configuration set theo dõi reputation và đẩy
bounce/complaint vào SNS. App gửi qua cổng email + outbox có thử lại (Spec 102). Tài khoản mới ở sandbox: owner xin
production access.

### 3.8 Image (`modules/ecr`, stack `shared`)

ECR dùng chung cho hai môi trường: build một lần, staging và production chạy cùng digest. Repository `cai/backend`,
`cai/web` (bản build web, Spec 104 §2) và `cai/desktop`. Tag bất biến (= git sha), quét lỗ hổng khi đẩy, mã hóa KMS,
lifecycle giữ 100 image gần nhất.

### 3.9 Quan sát và cảnh báo (`modules/monitoring`)

- Trace: OpenTelemetry trong app (Spec 103) → ADOT collector sidecar (`localhost:4318`) → X-Ray; LangSmith giữ tùy chọn.
- Log JSON có `trace_id`, `span_id`, `environment`, ra CloudWatch Logs (KMS).
- Metric: EMF do worker ghi mỗi phút (namespace `cAI`, dimension `Environment`): `QueuedRequests`,
  `OldestQueuedRequestAgeSeconds`, `EmailOutboxPending`, `EmailOutboxDead`; `ModelCostUSD` do lớp model (step 4) ghi.
- Cảnh báo → SNS (KMS) → email owner: 5xx của API, p95 latency, target không khỏe, worker không chạy, tuổi hàng đợi, số
  dòng log ERROR, email dead-letter, chi phí model mỗi giờ, CPU/bộ nhớ/dung lượng/kết nối RDS, tỉ lệ bounce SES.
- Dashboard CloudWatch mỗi môi trường; ngân sách và phát hiện chi phí bất thường ở stack `shared`.

### 3.10 Danh tính CI/CD (`modules/github_role`)

- Stack `bootstrap` tạo OIDC provider của GitHub. Role `build` (stack `shared`) chỉ cho nhánh `main` đẩy image lên ECR.
- Role deploy mỗi môi trường chỉ assume được từ đúng GitHub environment (`staging`, `production`); environment
  `production` có người duyệt bắt buộc (owner).
- Mọi workflow deploy tắt cho tới khi biến repository `AWS_DEPLOY_ENABLED=true`.

### 3.11 MCP connector (`modules/platform/connectors.tf`, thống nhất với step 6)

- Bốn service từ image backend: `mcp-google` (8766), `mcp-meta` (8770), `mcp-tiktok` (8771), `mcp-google-marketing`
  (8772). Staging 1 bản, production 2 bản.
- Token OAuth của người dùng nằm trong Secrets Manager dưới tiền tố riêng `cai-<env>/connectors/<tên>/`; role task chỉ
  chạm được tiền tố của chính nó; KMS chỉ dùng được qua Secrets Manager (`kms:ViaService`).
- Terraform sinh (write-only) cho mỗi connector khóa Fernet ký state OAuth và token chia sẻ giữa api/worker và server; sổ
  chống ghi trùng ở database `cai_connectors` (role `cai_connector`). Nhờ vậy nhiều bản sao chạy được.
- Callback OAuth công khai `/oauth/<slug>/*` (mcp-google giữ thêm `/oauth/callback`), ALB định tuyến theo đường dẫn.
- Secret của nhà cung cấp (app id/secret, developer token) owner điền vào `cai-<env>/mcp/<tên>`.

### 3.12 Agent computer (thống nhất với step 5)

Khi `agent_computer.enabled`: task definition `desktop` (image `cai/desktop`) chạy theo yêu cầu bằng RunTask từ worker,
trong subnet riêng có NACL chặn mọi dải nội bộ (VPC, RFC 1918, metadata) trừ HTTPS tới VPC endpoint; quyền AgentCore
Browser cho worker. api/worker nhận `CAI_COMPUTER_*`/`CAI_ECS_*` (cluster, task definition, subnet, security group của
desktop); trình duyệt mặc định chạy trên cùng task (`agent_computer.browser_backend = "ecs"`), đổi sang `"agentcore"`
khi có custom browser và proxy egress (Spec 170 §3).

## 4. Thứ tự dựng

1. `bootstrap` (credential quản trị của owner, state local lần đầu rồi chuyển vào bucket vừa tạo): bucket state (version,
   KMS, chặn public, khóa bằng `use_lockfile`), OIDC provider, CloudTrail nhiều region, GuardDuty, chặn S3 public cấp
   tài khoản.
2. `shared`: ECR, role build, ngân sách tài khoản và theo môi trường, phát hiện chi phí bất thường.
3. Đẩy image đầu tiên lên ECR.
4. `environments/<env>`: apply, thêm bản ghi DNS/ACM/SES mà output `dns_records_to_create` liệt kê (khi domain không ở
   Route 53), đặt `wait_for_certificate = true`, apply lại.
5. Task `db-bootstrap` (role, extension, database connector), task `admin` (migrate), đưa web lên, đổi khóa `release`.

## 5. Cỡ môi trường

| | Staging | Production |
| --- | --- | --- |
| AZ / NAT | 2 / 1 | 3 / 3 |
| RDS | db.t4g.medium, một AZ, PITR 7 ngày | db.m7g.large, Multi-AZ, PITR 35 ngày, chặn xóa |
| api | 0,5 vCPU / 1 GB, 1–2 task | 1 vCPU / 2 GB, 2–8 task, autoscale giữ CPU quanh 50 % |
| worker | 1 vCPU / 2 GB × 4 runner, 1 task Spot | 2 vCPU / 4 GB × 8 runner, 2–4 task theo hàng đợi (Spec 104 §7) |
| connector | 4 × 1 task | 4 × 2 task |
| Log | 30 ngày | 365 ngày |

Ước tính thô (giá niêm yết ap-southeast-1, chưa gồm model API và lưu lượng): staging khoảng 250–350 USD/tháng,
production khoảng 1.000–1.400 USD/tháng; NAT và RDS chiếm phần lớn. Owner đặt `monthly_budget_usd`; cần kiểm lại bằng
AWS Pricing Calculator trước khi apply.

## 6. Quyết định (vòng 1, dưới phê duyệt thường trực của owner)

| Quyết định | Chọn | Lý do ngắn |
| --- | --- | --- |
| Nền chạy | ECS Fargate | Không quản node; đủ cho api/worker/connector; ADR 018 |
| Image | Một image backend cho mọi process Python | Một lần build, một lần quét; ADR 018 |
| Biên | CloudFront + VPC origin tới ALB nội bộ | ALB không có IP public, WAF một chỗ |
| Release FE | KeyValueStore + CloudFront Function | Rollback FE tức thì, không invalidation |
| DB | RDS PostgreSQL 17 (không Aurora) | Rẻ hơn ở cỡ nhỏ, pgvector như local; Aurora khi cần đọc mở rộng |
| Token connector | Secrets Manager (bỏ EFS) | Nhiều bản sao, audit qua CloudTrail; step 6 |
| Tài khoản | Một tài khoản, tách VPC/KMS/IAM theo môi trường | Một người vận hành; đường tách tài khoản đã mở |
| State | S3 + `use_lockfile` | Không cần DynamoDB (Terraform >= 1.10) |

## 7. Bảo mật (check B4)

- Mã hóa nghỉ: RDS, S3, Secrets Manager, Logs, SNS, ECR bằng CMK; mã hóa đường truyền: TLS ở CloudFront, ALB, RDS
  (`verify-full`).
- Secret không bao giờ nằm trong repo, state hay log: mật khẩu sinh write-only; secret app trong Secrets Manager;
  gitleaks trong CI; log JSON che giá trị trông như secret (Spec 103).
- IAM tối thiểu: mỗi task một role, policy theo tiền tố tài nguyên; execution role chỉ đọc đúng secret được tiêm.

## 8. Kiểm tra trong CI

`.github/workflows/infra.yml`: `terraform fmt -check`, `terraform validate` cho mọi stack và module, `tflint` (bộ luật
Terraform + AWS 0.49.0), `checkov` (mọi finding bị bỏ qua có lý do tại resource), `gitleaks` trên commit mới và trên cây
file. Không có credential AWS trong CI kiểm tra.

## Dependency và contract

- Step 3: role `cai_app`/`cai_migrator`/`cai_app_rw`. Task `admin` chạy đúng chuỗi `npm run db:migrate` của step 3: `alembic upgrade head` và `persistence.checkpoint setup` bằng URL migrator (`CAI_ADMIN_DATABASE_URL`), rồi `persistence.app_role ensure` cấp `cai_app_rw` cho role trong `CAI_DATABASE_URL` (URL app). AWS cần migration RLS của step 3: trước đó `cai_app` không có quyền DML nào. Truy vấn hàng đợi của worker (`observability.worker_vitals`) đọc mọi org nên cần `@system_entry` khi RLS vào.
- Step 5: task `desktop`, subnet desktop, AgentCore Browser.
- Step 6: biến môi trường của connector (§3.11), mục `internal: true` trong `configs/environments/aws/mcp-directory.yaml`.
- Workflow GitHub đọc output `deploy_config` của mỗi môi trường làm biến của GitHub environment.

## Acceptance criteria

1. `terraform fmt -check`, `validate`, `tflint`, `checkov` sạch trên mọi stack (CI).
2. Không có giá trị secret nào trong file Terraform, state (write-only) hay output.
3. Staging và production chỉ khác biến; cả hai đi qua cùng `modules/platform`.
4. A1/A2/A5/A6/B4 có cách kiểm rõ ràng; phần cần tài khoản AWS ghi ở owner-actions, chạy ở vòng 2.

## Verification

Đã chạy trong container cloud (Terraform 1.16.6, provider AWS 6.x):

- `terraform validate`: bootstrap, shared, staging, production và 13 module — đạt.
- `tflint --recursive` (ruleset AWS 0.49.0): 0 lỗi.
- `checkov -d infra/terraform`: 1031 đạt, 0 lỗi, 71 bỏ qua có lý do.
- `gitleaks git` trên lịch sử có sẵn và `gitleaks dir` trên cây file: 0 phát hiện (một giá trị giả trong test đưa vào
  allowlist).

Chưa chạy: `terraform plan/apply` (cần tài khoản AWS của owner, vòng 2).

## Nguồn

- AWS Prescriptive Guidance, Terraform AWS provider best practices — cấu trúc repo:
  https://docs.aws.amazon.com/prescriptive-guidance/latest/terraform-aws-provider-best-practices/structure.html
- CloudFront VPC origins: https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-vpc-origins.html
  và https://aws.amazon.com/blogs/networking-and-content-delivery/introducing-cloudfront-virtual-private-cloud-vpc-origins-shield-your-web-applications-from-public-internet
- CloudFront KeyValueStore: https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/kvs-with-functions.html
- ECS deployment circuit breaker: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/deployment-circuit-breaker.html
- Bảo mật Fargate: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/fargate-security-considerations.html
- ADOT collector trên ECS (sidecar):
  https://aws.amazon.com/blogs/opensource/deployment-patterns-for-the-aws-distro-for-opentelemetry-collector-with-amazon-elastic-container-service/
- Extension của RDS PostgreSQL (pgvector):
  https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-extensions.html
- Backend S3 của Terraform (`use_lockfile`): https://developer.hashicorp.com/terraform/language/backend/s3
- Thuộc tính write-only: https://developer.hashicorp.com/terraform/language/manage-sensitive-data/write-only
- GitHub Actions OIDC với AWS:
  https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws
- SaaS Lens, mô hình bridge (tách theo môi trường, dùng chung hạ tầng giữa tenant):
  https://docs.aws.amazon.com/wellarchitected/latest/saas-lens/bridge-model.html

## Kết quả review

Chưa review. Giới hạn còn lại: chưa plan/apply trên AWS; số ước tính chi phí cần kiểm lại; bộ luật WAF và ngưỡng cảnh
báo cần chỉnh theo lưu lượng thật sau khi chạy.
