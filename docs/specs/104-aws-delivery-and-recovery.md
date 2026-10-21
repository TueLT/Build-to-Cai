# SPEC 104 — Đưa bản mới lên AWS và khôi phục: image, deploy, rollback, restore drill

- Trạng thái: **Approved** — phê duyệt thường trực của owner ngày 21/10/2026 cho vòng 1 kế hoạch production
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: DEVOPS, BE
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026
- Spec cha: [Spec 100](100-aws-production-infrastructure.md) §3.8, §3.10, §4; [Spec 103](103-observability-health-and-shutdown.md)
  §4 (readiness).

## Mục tiêu

1. Check A1: một lệnh dựng một môi trường từ đầu (Terraform, database, bản đầu tiên).
2. Check A2: mỗi merge vào `main` lên staging; deploy và rollback production mỗi việc một lệnh, chỉ chạy sau khi owner
   duyệt.
3. Check A5: restore drill đo được RPO (mục tiêu ≤ 5 phút) và RTO (≤ 1 giờ), có bằng chứng lưu lại.
4. Không có gì chạy lên AWS cho tới khi owner bật (`AWS_DEPLOY_ENABLED`); VPS cũ không bị deploy ngoài ý muốn.

## Ngoài phạm vi

Blue/green bằng CodeDeploy, canary theo phần trăm, hạ schema tự động, multi-region. Cutover dữ liệu từ VPS là runbook
(`docs/deployment/aws/cutover-from-vps.md`), không tự động.

## Phạm vi file/module

`Dockerfile.backend`, `Dockerfile.web-bundle`, `.github/workflows/{images,aws-delivery,aws-deploy,aws-rollback,
aws-restore-drill}.yml`, `.github/actions/aws-release-env/`, `backend/scripts/aws_release.py`,
`backend/scripts/restore_smoke.py`, `infra/terraform/env-up.sh`, `configs/environments/aws/mcp-directory.yaml`,
`docs/deployment/aws/`, readiness trong `backend/api/health.py`, tham số SSM `deploy-config` trong Terraform.

## 1. Luồng

```mermaid
flowchart LR
  M["merge vào main"] --> B["aws-delivery: build image<br/>backend arm64 + web bundle"]
  B --> E[("ECR<br/>tag = git sha, bất biến")]
  B --> D1["aws-deploy staging"]
  P["owner chạy aws-deploy production"] --> R{"GitHub environment<br/>production: duyệt"}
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
  D1 --> deploy
  D2 --> deploy
  E --> deploy
```

Workflow assume role deploy của môi trường bằng OIDC (chỉ GitHub environment cùng tên assume được, Spec 100 §3.10), đọc
cấu hình từ tham số SSM `/cai-<env>/deploy-config` do Terraform ghi, rồi chạy `scripts.aws_release`. Nhờ vậy GitHub
environment chỉ cần `AWS_REGION` và `AWS_DEPLOY_ROLE_ARN`; Terraform đổi tài nguyên thì workflow thấy ngay.

## 2. Image

- `Dockerfile.backend` (đã có từ Spec 100): một image cho api, worker, connector và task một lần; user 10001, root
  filesystem chỉ đọc, base và uv ghim theo digest, CA của RDS kiểm checksum. Build `linux/arm64` (Graviton).
- `Dockerfile.web-bundle`: image `scratch` chỉ chứa `apps/web/dist` dưới `/web`. Bản build không phụ thuộc môi trường
  (API cùng origin), nên staging và production dùng cùng một bản; deploy kéo image, chép file ra rồi đưa lên S3.
- ECR: tag là git sha, bất biến, quét khi đẩy. Build tắt provenance/SBOM attestation để mỗi tag là một manifest đơn.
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
- Một lệnh mỗi việc: staging tự chạy sau merge; production
  `gh workflow run aws-deploy.yml -f environment=production -f sha=<sha>` rồi owner duyệt trong GitHub; rollback
  `gh workflow run aws-rollback.yml -f environment=production`. Hai workflow cùng môi trường xếp hàng, không chạy song song
  (`concurrency`).

## 4. Restore drill (check A5)

- `restore-drill`: đọc `LatestRestorableTime` của instance gốc, khôi phục PITR bản mới nhất sang instance tạm
  `cai-<env>-drill-<thời điểm>` (cùng subnet group, parameter group, security group, không Multi-AZ, không public), chờ
  `available`, rồi chạy task `admin` với lệnh `python -m scripts.restore_smoke --host <endpoint>`: kết nối bằng role
  migrator (role và mật khẩu nằm trong database nên khôi phục mang theo, `verify-full`), kiểm `alembic_version` là head
  của image, có pgvector, có bảng.
- RPO = thời điểm yêu cầu − điểm khôi phục (RDS đẩy transaction log lên S3 mỗi 5 phút). RTO = từ lúc yêu cầu tới lúc
  smoke đạt. Đạt khi RPO ≤ 300 giây và RTO ≤ 3600 giây. Instance tạm luôn bị xóa (kể cả khi lỗi), không snapshot cuối.
- Kết quả: bảng ở step summary và file JSON (artifact giữ 400 ngày) là bằng chứng của A5. Staging chạy hàng tháng theo
  lịch; production chạy tay (cần người duyệt).
- Blob: bucket file bật versioning; sau khi khôi phục DB về một thời điểm, `python -m scripts.blob_tools undelete` lấy
  lại blob mà GC đã xóa sau thời điểm đó (Spec 101).

## 5. Dựng môi trường bằng một lệnh (check A1)

`infra/terraform/env-up.sh <env> [SHA]`: `terraform init` + `apply` (release ban đầu = SHA khi môi trường mới tạo), đọc
output `deploy_config`, kéo bản build web của SHA, rồi `aws_release deploy --bootstrap-db` (task `db-bootstrap` tạo
role/extension/database connector trước migrate). Chạy lại trên môi trường có sẵn là cập nhật, không phá dữ liệu.

## 6. Công tắc

- Mọi workflow AWS chỉ chạy khi biến repository `AWS_DEPLOY_ENABLED = 'true'`.
- Job deploy VPS trong `cd.yml` chỉ chạy khi `VPS_DEPLOY_ENABLED = 'true'`: VPS đóng băng cho tới khi chuyển xong sang
  AWS, và bật lại GitHub Actions không được vô tình deploy lên VPS.

## Quyết định (vòng 1, dưới phê duyệt thường trực của owner)

| Quyết định | Chọn | Lý do ngắn |
| --- | --- | --- |
| Cách deploy | ECS rolling update + circuit breaker, script Python | Không thêm CodeDeploy; circuit breaker tự quay lui; script test được bằng moto |
| Bản web | Image `scratch` trên ECR, build một lần | Cùng bản cho staging và production, tag bất biến, không thêm bucket artifact |
| Cấu hình workflow | Tham số SSM do Terraform ghi | GitHub chỉ giữ role ARN; không lệch giữa Terraform và workflow |
| Schema khi rollback | Không hạ; expand/contract | Hạ schema dễ mất dữ liệu; readiness chấp nhận DB mới hơn |
| KeyValueStore | Gọi qua AWS CLI | API ký SigV4A; boto3 cần thêm awscrt, CLI v2 có sẵn trên runner |

## Acceptance criteria

1. `images.yml` build được hai image và smoke đạt (đã chạy cục bộ bằng Docker; CI chạy khi Actions bật lại).
2. `aws_release` có test cho: đăng ký revision giữ tag và sidecar; deploy đầy đủ (migrate, service, SSM, web có
   cache header đúng và mang theo asset cũ, KeyValueStore, smoke); image chưa build; migrate lỗi không đụng service;
   circuit breaker quay lui; rollback (có và không có web); restore drill đạt, lỗi, AWS từ chối (instance tạm luôn bị xóa).
3. `restore_smoke` đạt trên PostgreSQL thật ở head, lỗi kết nối không in URL.
4. Readiness: ready ở head và khi DB mới hơn image; not_ready khi DB cũ hơn hoặc trống.
5. Workflow qua actionlint; mọi job AWS có điều kiện `AWS_DEPLOY_ENABLED`.
6. Phần cần tài khoản AWS (deploy thật, drill thật) ghi trong `/mnt/project-files/plans/owner-actions/step-2.md`.

## Verification

`npm run build`, `npm test`, `npm run test:api`, `npm run test:db`; `actionlint`; Terraform fmt/validate/tflint/checkov;
build và smoke hai image bằng Docker cục bộ; chạy `db_bootstrap`, migrate bằng role migrator và `restore_smoke` từ image
vào PostgreSQL cục bộ; chạy thử `env-up.sh` với công cụ giả.

## Nguồn

- ECS circuit breaker: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/deployment-circuit-breaker.html
- RDS PITR, log lên S3 mỗi 5 phút: https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_PIT.html
- `RestoreDBInstanceToPointInTime`: https://docs.aws.amazon.com/cli/latest/reference/rds/restore-db-instance-to-point-in-time.html
- CloudFront KeyValueStore với CloudFront Functions: https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/kvs-with-functions.html
- GitHub OIDC với AWS: https://docs.github.com/en/actions/security-for-github-actions/security-hardening-your-deployments/configuring-openid-connect-in-amazon-web-services
- GitHub environment và người duyệt: https://docs.github.com/en/actions/managing-workflow-runs-and-deployments/managing-deployments/managing-environments-for-deployment
- Parallel change (expand/contract): https://martinfowler.com/bliki/ParallelChange.html
