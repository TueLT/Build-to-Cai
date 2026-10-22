# SPEC 104 — Đưa bản mới lên AWS và khôi phục: image, deploy, rollback, restore drill

- Trạng thái: **Approved** — phê duyệt thường trực của owner ngày 21/10/2026 cho vòng 1 kế hoạch production
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: DEVOPS, BE
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026
- Spec cha: [Spec 100](100-aws-production-infrastructure.md) §3.8, §3.10, §4; [Spec 103](103-observability-health-and-shutdown.md)
  §4 (readiness).

## Mục tiêu

1. Check A1: một lệnh dựng một môi trường từ đầu (Terraform, database, bản đầu tiên).
2. Check A2: deploy và rollback production mỗi việc một lệnh, chỉ chạy khi owner chạy hoặc duyệt. Mặc định owner chạy
   từ máy của mình (`aws_release release`, `rollback`), GitHub Actions là đường tùy chọn. Staging là tùy chọn (plan v3:
   owner quyết theo ngân sách AWS); khi có và Actions bật (`AWS_STAGING_ENABLED`), mỗi merge vào `main` lên staging.
3. Check A5: restore drill đo được RPO (mục tiêu ≤ 5 phút) và RTO (≤ 1 giờ), có bằng chứng lưu lại.
4. Không có gì chạy lên AWS cho tới khi owner bật (`AWS_DEPLOY_ENABLED`); VPS cũ không bị deploy ngoài ý muốn.

## Ngoài phạm vi

Blue/green bằng CodeDeploy, canary theo phần trăm, hạ schema tự động, multi-region. Cutover dữ liệu từ VPS là runbook
(`docs/deployment/aws/cutover-from-vps.md`), không tự động.

## Phạm vi file/module

`Dockerfile.backend`, `Dockerfile.web-bundle` (cùng `infra/computer/Dockerfile.desktop` của bước 5 khi build), `.github/workflows/{images,aws-delivery,aws-deploy,aws-rollback,
aws-restore-drill}.yml`, `.github/actions/aws-release-env/`, `backend/scripts/aws_release.py`,
`backend/scripts/restore_smoke.py`, `infra/terraform/env-up.sh`, `configs/environments/aws/mcp-directory.yaml`,
`docs/deployment/aws/`, readiness trong `backend/api/health.py`, tham số SSM `deploy-config` trong Terraform;
`backend/harness/coordination/supervisor.py`, metric hàng đợi trong `backend/observability/worker_vitals.py`, autoscaling
worker trong `infra/terraform/modules/ecs_app` (§7).

## 1. Luồng

```mermaid
flowchart LR
  E[("ECR<br/>tag = git sha, bất biến")]
  O["máy owner (mặc định):<br/>aws_release release --env production"] --> BL["build: git archive của sha trên main,<br/>docker buildx, đẩy ECR"]
  BL --> E
  M["merge vào main<br/>(Actions, khi có staging)"] --> B["aws-delivery: build image<br/>backend arm64 + web bundle"]
  P["owner: gh workflow run aws-delivery<br/>(Actions, tùy chọn)"] --> B
  B --> E
  B --> D1["aws-deploy staging"]
  B --> R{"GitHub environment<br/>production: duyệt"}
  R --> D2["aws-deploy production"]
  subgraph deploy["scripts.aws_release deploy"]
    direction TB
    T1["revision mới cho mọi task definition"] --> T2["task admin: migrate"]
    T2 --> T3["UpdateService, chờ ổn định"]
    T3 --> T4["SSM release = sha"]
    T4 --> T5["web lên S3 releases/sha"]
    T5 --> T6["KeyValueStore release = sha"]
    T6 --> T7["smoke qua CloudFront"]
  end
  BL --> deploy
  D1 --> deploy
  D2 --> deploy
  E --> deploy
```

Cấu hình của mọi lệnh là tham số SSM `/cai-<env>/deploy-config` do Terraform ghi. Từ máy owner, `aws_release --env <env>`
đọc nó bằng credential quản trị (`AWS_PROFILE`), không cần Terraform hay jq; chạy được trong PowerShell. Region là
`AWS_REGION` nếu đặt, không thì `ap-southeast-1`; không theo region mặc định của profile (máy owner có thể là us-east-1). Workflow assume
role deploy của môi trường bằng OIDC (chỉ GitHub environment cùng tên assume được, Spec 100 §3.10), nạp cùng tham số vào
biến môi trường rồi chạy `scripts.aws_release`; GitHub environment chỉ cần `AWS_REGION` và `AWS_DEPLOY_ROLE_ARN`.
Terraform đổi tài nguyên thì cả hai đường thấy ngay.

## 2. Image

- `Dockerfile.backend` (đã có từ Spec 100): một image cho api, worker, connector và task một lần; user 10001, root
  filesystem chỉ đọc, base và uv ghim theo digest, CA của RDS kiểm checksum. Build `linux/arm64` (Graviton).
- `Dockerfile.web-bundle`: image `scratch` chỉ chứa `apps/web/dist` dưới `/web`. Bản build không phụ thuộc môi trường
  (API cùng origin), nên staging và production dùng cùng một bản; deploy kéo image, chép file ra rồi đưa lên S3.
- ECR: tag là git sha, bất biến, quét khi đẩy. Build tắt provenance/SBOM attestation để mỗi tag là một manifest đơn.
- Build từ máy owner (`aws_release build [--sha] [--only]`, mặc định đầu `origin/main`): chỉ commit đã có trên `main`
  (`git merge-base --is-ancestor`). Context là `git archive` của commit giải nén vào thư mục tạm (`.dockerignore` vẫn áp
  dụng), không phải thư mục làm việc: máy owner chạy app local nên có file đang sửa, `.env` và `var/data/` (file người
  dùng); không file nào trong số đó được vào image, và tag = sha đúng nghĩa. `docker buildx build --push` với
  `--provenance=false --sbom=false`: backend và desktop `linux/arm64` (Docker Desktop giả lập trên máy x86), web theo
  nền tảng máy (chỉ chứa file tĩnh) với `CAI_BUILD_SHA`. Image đã có trên ECR thì bỏ qua; build xong kiểm lại ECR.
  `docker login` lấy token bằng boto3 và đưa mật khẩu qua stdin (không pipe của shell, chạy được trên Windows).
- PR đụng code: `images.yml` build cả hai image (không đẩy) và chạy smoke: user không phải root, import các lệnh của
  task dưới root filesystem chỉ đọc, heartbeat và runtime_secrets từ chối đúng, API trả `/api/health` 200 và
  `/api/health/ready` 503 khi chưa có DB, log JSON.

## 3. Deploy và rollback

- `deploy --sha`: image phải có trên ECR. Mỗi task definition (admin, db-bootstrap, api, worker, connector) được đăng ký
  revision mới **từ revision mới nhất của family** (nên mang theo thay đổi Terraform gần nhất), chỉ đổi image của
  container `app`; tag của revision được giữ. Migrate chạy trước (task `admin`: alembic, checkpoint,
  `persistence.app_role ensure`); task không thoát 0 thì dừng, in 60 dòng log cuối, không đụng service.
- Service: `UpdateService` rồi chờ deployment chính ở revision mới, `COMPLETED`, đủ task. Circuit breaker của ECS quay
  lui (deployment của mình `FAILED` hoặc deployment chính không còn là revision mới) thì deploy báo lỗi ngay. Hết 30
  phút chưa ổn định cũng là lỗi.
- Sau đó ghi tag vào SSM `/cai-<env>/release/backend` (Terraform đọc lại, nên `terraform apply` không bao giờ kéo image
  về bản cũ), đưa web lên `releases/<sha>/` (`index.html` lên sau cùng, `no-cache`; `assets/` `immutable`; file khác 1
  giờ), chép thêm asset của release đang chạy để tab đang mở không gặp lỗi tải chunk, đổi khóa `release` của
  KeyValueStore (CloudFront Function đọc khóa này, không cần invalidation), ghi `/cai-<env>/release/web`, rồi smoke:
  `/api/health/ready` 200 và trang chủ là HTML của SPA, qua URL thật.
- `rollback [--to SHA]`: bản đích mặc định là giá trị trước đó trong lịch sử tham số SSM. Deploy lại bản đó **không
  migrate**, đổi khóa web về bản đó nếu bản build còn trên bucket.
- Migration theo kiểu expand/contract (parallel change): mỗi migration phải chạy được với code của bản trước; bước "bỏ cột
  cũ" là một migration của bản sau nữa. Readiness (Spec 103 §4) coi DB ở revision image không biết (mới hơn) là ready,
  nên task cũ không rớt khỏi ALB ngay sau bước migrate và rollback không cần hạ schema.
- Một lệnh mỗi việc, từ máy owner (mặc định): `aws_release release --env production` (build image của đầu `origin/main`
  nếu chưa có, rồi deploy; owner chạy lệnh là owner duyệt), `aws_release rollback --env production`; `deploy --sha
  current --skip-migrations` deploy lại release đang chạy để nạp secret mới. `deploy` không có `--web-dir` thì lấy bản
  build web từ image `WEB_IMAGE:<sha>` trước khi đổi gì.
- Qua GitHub Actions (tùy chọn, khi `AWS_DEPLOY_ENABLED`): `gh workflow run aws-delivery.yml` (mặc định
  `deploy_to=production`: build rồi deploy) và owner duyệt trong GitHub; sha đã có image thì
  `gh workflow run aws-deploy.yml -f environment=production -f sha=<sha>`; rollback
  `gh workflow run aws-rollback.yml -f environment=production`. Staging (khi `AWS_STAGING_ENABLED = 'true'`) tự chạy sau
  mỗi merge; không có staging thì merge không build gì. Hai workflow cùng môi trường xếp hàng, không chạy song song
  (`concurrency`).

## 4. Restore drill (check A5)

- `restore-drill`: đọc `LatestRestorableTime` của instance gốc, khôi phục PITR bản mới nhất sang instance tạm
  `cai-<env>-drill-<thời điểm>` (cùng subnet group, parameter group, security group, không Multi-AZ, không public), chờ
  `available`, rồi chạy task `admin` với lệnh `python -m scripts.restore_smoke --host <endpoint>`: kết nối bằng role
  migrator (role và mật khẩu nằm trong database nên khôi phục mang theo, `verify-full`), kiểm `alembic_version` là head
  của image, có pgvector, có bảng.
- RPO = thời điểm yêu cầu − điểm khôi phục (RDS đẩy transaction log lên S3 mỗi 5 phút). RTO = từ lúc yêu cầu tới lúc
  smoke đạt. Đạt khi RPO ≤ 300 giây và RTO ≤ 3600 giây. Instance tạm luôn bị xóa (kể cả khi lỗi), không snapshot cuối.
- Kết quả: file JSON (`aws_release restore-drill --env <env> --report <file>` từ máy owner; hoặc bảng ở step summary và
  artifact giữ 400 ngày của workflow) là bằng chứng của A5. Lệnh thoát mã 1 khi không đạt. Khi Actions bật, staging chạy
  hàng tháng theo lịch.
- Blob: bucket file bật versioning; sau khi khôi phục DB về một thời điểm, `python -m scripts.blob_tools undelete` lấy
  lại blob mà GC đã xóa sau thời điểm đó (Spec 101).

## 5. Dựng môi trường bằng một lệnh (check A1)

`infra/terraform/env-up.sh <env> [SHA]` (Git Bash hoặc WSL trên Windows): `aws_release build --sha` (image đã có thì bỏ
qua), `terraform init` + `apply` (release ban đầu = SHA khi môi trường mới tạo), rồi `aws_release deploy --env <env>
--bootstrap-db` (task `db-bootstrap` tạo role/extension/database connector trước migrate; web lấy từ image). Chạy lại
trên môi trường có sẵn là cập nhật, không phá dữ liệu.

## 6. Công tắc

- Mọi workflow AWS chỉ chạy khi biến repository `AWS_DEPLOY_ENABLED = 'true'`. Lệnh từ máy chỉ chạy khi owner gõ nó, với
  credential quản trị của owner.
- Job deploy VPS trong `cd.yml` chỉ chạy khi `VPS_DEPLOY_ENABLED = 'true'`: VPS đóng băng cho tới khi chuyển xong sang
  AWS, và bật lại GitHub Actions không được vô tình deploy lên VPS.

## 7. Sức chứa worker

Một runner (`python -m harness.coordination.runner`) chạy một request tới điểm dừng đầu tiên rồi mới claim request khác;
phần lớn thời gian là chờ model, nên CPU của task thấp ngay cả khi mọi runner đều bận. Một task worker vì vậy chạy nhiều
runner và autoscale theo tải hàng đợi, không theo CPU (phát hiện ở check tải A7 của bước 9).

```mermaid
flowchart LR
  ECS["ECS: SIGTERM, health check"] --> SUP["supervisor<br/>CAI_WORKER_PROCESSES = N"]
  SUP -->|"chạy, chuyển SIGTERM,<br/>khởi động lại khi chết/treo"| R["runner 0..N-1<br/>heartbeat riêng"]
  R -->|"claim/lease"| DB[("turn_requests")]
  L["runner giữ leader lock"] -->|"EMF mỗi phút"| CW["CloudWatch: ActiveRequests,<br/>ClaimableRequests"]
  CW --> AS["target tracking:<br/>100 x (Active + Claimable) / (task x N)"]
  AS -->|"số task"| ECS
```

- `python -m harness.coordination.supervisor` (lệnh của service worker trên AWS) chạy `CAI_WORKER_PROCESSES` runner
  (mặc định 1). Mỗi runner có `CAI_WORKER_INDEX` và file heartbeat riêng `<CAI_WORKER_HEARTBEAT_FILE>.<i>`; supervisor ghi
  file heartbeat chính mà health check của ECS đọc. Runner chết thì khởi động lại sau 1, 2, 5, 10, 30 giây; runner treo
  (heartbeat cũ hơn `CAI_WORKER_HEARTBEAT_MAX_AGE_SECONDS`) bị kill rồi khởi động lại, lease của nó hết hạn và request
  được claim lại (Spec 029). Runner chết 5 lần trong 5 phút (thường là cấu hình sai) thì supervisor dừng mọi runner và
  thoát mã 1: ECS thay task, deploy mới thì circuit breaker quay lui. SIGTERM được chuyển cho mọi runner; runner làm nốt
  lượt đang chạy, quá `CAI_WORKER_STOP_GRACE_SECONDS` (110) thì bị kill.
- Local không đổi: `npm run dev:worker` vẫn chạy một runner.
- Metric mới của leader: `ActiveRequests` (request đang chạy) và `ClaimableRequests` (request worker rảnh claim được ngay:
  đầu hàng của requester còn dưới trần active, cùng điều kiện với `TurnQueue.claim_next`). Request chờ trần của chính
  requester không làm tăng số task.
- Autoscaling (production): target tracking giữ `100 × (ActiveRequests + ClaimableRequests) / (RunningTaskCount × N)`
  quanh 70 %; scale out sau 1 phút, scale in sau 10 phút. Số task chạy lấy từ Container Insights (đã bật `enhanced`).
  Staging một task cố định.
- Cỡ: production 8 runner trong task 2 vCPU / 4 GB (một runner khoảng 170 MB sau khi nạp, vài trăm MB khi chạy), 2–4 task
  = 16–32 lượt chạy cùng lúc; staging 4 runner trong task 1 vCPU / 2 GB.
- Kết nối DB (đo ở check tải A7 của bước 9, Spec 150 §7.4): khoảng 16 kết nối mỗi process api (pool 5 + 10 và một
  LISTEN), khoảng 6 mỗi runner. Trường hợp xấu nhất của production (8 task api, 4 × 8 runner) khoảng 320 kết nối, dưới
  trần khoảng 800 của db.m7g.large, nên chưa cần RDS Proxy; cảnh báo `db-connections` báo khi gần trần.
- Cỡ api theo A7: khoảng 19 ms CPU mỗi request; tải A7 (khoảng 155 request/giây) cần khoảng 3 vCPU, nên production cho
  api 2–8 task 1 vCPU, autoscale giữ CPU quanh 50 %. RDS cần khoảng 0,8 vCPU ở tải A7, db.m7g.large đủ. Đọc lại các số
  này từ metric thật sau lần chạy A7 trên AWS.
- Không dùng task scale-in protection: ECS chờ hết protection cả khi deploy, làm deploy chậm tới cả giờ; lượt bị cắt khi
  scale in được resume từ checkpoint như khi worker chết.

## Quyết định (vòng 1, dưới phê duyệt thường trực của owner)

| Quyết định | Chọn | Lý do ngắn |
| --- | --- | --- |
| Cách deploy | ECS rolling update + circuit breaker, script Python | Không thêm CodeDeploy; circuit breaker tự quay lui; script test được bằng moto |
| Bản web | Image `scratch` trên ECR, build một lần | Cùng bản cho staging và production, tag bất biến, không thêm bucket artifact |
| Cấu hình workflow | Tham số SSM do Terraform ghi | GitHub chỉ giữ role ARN; không lệch giữa Terraform và workflow |
| Schema khi rollback | Không hạ; expand/contract | Hạ schema dễ mất dữ liệu; readiness chấp nhận DB mới hơn |
| KeyValueStore | Gọi qua AWS CLI | API ký SigV4A; boto3 cần thêm awscrt, CLI v2 có sẵn trên runner |
| Không có staging | Merge không build; production build và deploy trong một lần chạy tay | Plan v3: staging là quyết định ngân sách của owner; build arm64 tốn phút Actions, chỉ build khi release |
| Đường release mặc định | Máy owner (`aws_release build`/`release`), Actions tùy chọn | Owner không chạy GitHub Actions (22/10; runner GitHub không được cấp từ 21/10); một lệnh vẫn giữ: `release` = build + deploy; máy owner có Docker Desktop và credential quản trị |
| Context build trên máy | `git archive` của commit đã có trên `main` | Thư mục làm việc của máy owner có file chưa commit và dữ liệu local (`.env`, `var/data/`); image phải đúng bằng commit mang tag |
| Sức chứa worker | Nhiều runner mỗi task (supervisor), scale theo việc đang chạy + claim được | Runner chờ model nên CPU không phản ánh tải; process riêng tránh GIL và cô lập lỗi; supervisor tự viết nhỏ, không thêm phụ thuộc |

## Acceptance criteria

1. `images.yml` build được hai image và smoke đạt (đã chạy cục bộ bằng Docker; CI chạy khi Actions bật lại).
2. `aws_release` có test cho: đăng ký revision giữ tag và sidecar; deploy đầy đủ (migrate, service, SSM, web có
   cache header đúng và mang theo asset cũ, KeyValueStore, smoke); image chưa build; migrate lỗi không đụng service;
   circuit breaker quay lui; rollback (có và không có web); restore drill đạt, lỗi, AWS từ chối (instance tạm luôn bị xóa);
   build từ máy (chỉ commit trên `main`, context không có file chưa commit/gitignore, bỏ qua image đã có, desktop khi có
   Dockerfile, build lỗi, thiếu repository ECR, mật khẩu ECR không lên dòng lệnh); cấu hình từ SSM; web lấy từ image;
   `release` build rồi deploy; `deploy --sha current`.
3. `restore_smoke` đạt trên PostgreSQL thật ở head, lỗi kết nối không in URL.
4. Readiness: ready ở head và khi DB mới hơn image; not_ready khi DB cũ hơn hoặc trống.
5. Workflow qua actionlint; mọi job AWS có điều kiện `AWS_DEPLOY_ENABLED`.
6. Phần cần tài khoản AWS (deploy thật, drill thật) ghi trong `/mnt/project-files/plans/owner-actions/step-2.md`.
7. Supervisor: mỗi runner có chỉ số và heartbeat riêng, SIGTERM dừng êm, runner chết/treo được khởi động lại, chết liên
   tục thì thoát mã 1, runner không dừng sau thời gian chờ bị kill; `ClaimableRequests` khớp điều kiện claim trên DB thật.

## Verification

`npm run build`, `npm test`, `npm run test:api`, `npm run test:db`; `actionlint`; Terraform fmt/validate/tflint/checkov;
build và smoke hai image bằng Docker cục bộ; chạy `db_bootstrap`, migrate bằng role migrator và `restore_smoke` từ image
vào PostgreSQL cục bộ; chạy thử `env-up.sh` với công cụ giả; `aws_release build` thật với buildx và registry cục bộ
(manifest đơn linux/arm64, `.dockerignore` áp dụng, chỉ nội dung commit) rồi lấy web từ image.

## Nguồn

- ECS circuit breaker: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/deployment-circuit-breaker.html
- `docker buildx build` (`--push`, `--platform`, attestation): https://docs.docker.com/reference/cli/docker/buildx/build/
- Build đa nền tảng bằng giả lập QEMU (Docker Desktop có sẵn): https://docs.docker.com/build/building/multi-platform/
- Đăng nhập registry ECR bằng token (`--password-stdin`): https://docs.aws.amazon.com/AmazonECR/latest/userguide/registry_auth.html
- `git archive`: https://git-scm.com/docs/git-archive
- RDS PITR, log lên S3 mỗi 5 phút: https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_PIT.html
- `RestoreDBInstanceToPointInTime`: https://docs.aws.amazon.com/cli/latest/reference/rds/restore-db-instance-to-point-in-time.html
- CloudFront KeyValueStore với CloudFront Functions: https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/kvs-with-functions.html
- GitHub OIDC với AWS: https://docs.github.com/en/actions/security-for-github-actions/security-hardening-your-deployments/configuring-openid-connect-in-amazon-web-services
- GitHub environment và người duyệt: https://docs.github.com/en/actions/managing-workflow-runs-and-deployments/managing-deployments/managing-environments-for-deployment
- Parallel change (expand/contract): https://martinfowler.com/bliki/ParallelChange.html
- Target tracking với metric math: https://docs.aws.amazon.com/autoscaling/application/userguide/application-auto-scaling-target-tracking-metric-math.html
- Scale theo backlog mỗi instance (mẫu hàng đợi): https://docs.aws.amazon.com/autoscaling/ec2/userguide/as-using-sqs-queue.html
- Metric Container Insights của ECS (`RunningTaskCount`): https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/Container-Insights-metrics-enhanced-ECS.html
- Task scale-in protection và deploy: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-scale-in-protection.html
