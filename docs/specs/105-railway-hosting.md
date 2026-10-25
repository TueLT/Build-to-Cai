# SPEC 105 — Chạy cAI trên Railway trước khi lên AWS

- Trạng thái: **Approved** — owner chọn "Railway only" ngày 23/10/2026 (thread "AWS base as code"); chưa apply lên
  project Railway nào.
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: DEVOPS (Railway, Caddy), BE (vault connector, khóa dữ liệu, blob, migrate)
- Người/ngày phê duyệt: owner (Project Lead), 23/10/2026
- Quyết định nền: [ADR 019](../decisions/019-small-host-before-aws.md). Spec 100–104 (AWS) giữ nguyên, dùng khi chuyển
  lên AWS.

## Mục tiêu

Owner (23/10/2026): không đụng production hiện tại (VPS), không dùng AWS lúc này; chạy cAI trên một dịch vụ nhỏ trước,
lên AWS đầy đủ sau. Spec này giao:

1. Toàn bộ môi trường Railway là code (`.railway/railway.ts`): database, bucket, 9 service; dựng bằng `railway config
   apply`, kiểm offline bằng `npm test --prefix .railway`.
2. Cùng image và cùng code với AWS; chỗ khác nhau chỉ là cấu hình (biến môi trường), để lên AWS sau không phải sửa code.
3. Secret không nằm trong repo, file hay log: script đặt secret qua Railway CLI, chỉ in tên biến.
4. Runbook tiếng Việt cho owner: dựng, đặt secret, deploy, quay lui, khôi phục, chuyển lên AWS.

## Ngoài phạm vi

- Deploy hay tạo project Railway (owner làm theo runbook), đổi DNS của `cai.hcao.site`, chuyển dữ liệu từ VPS.
- Email: chưa có backend SMTP; Railway chạy `CAI_EMAIL_BACKEND=disabled` (mời thành viên bằng link vẫn chạy, Spec 114).
- Code sandbox (`CAI_SANDBOX_BACKEND=off`) và máy tính cloud của agent (AgentCore) — chỉ có trên AWS. Máy tính của
  chính người dùng (Spec 173) đi qua relay của api: `CAI_COMPUTER_RELAY_URL=http://api.railway.internal:8000` vì worker
  là service khác; relay nằm trong process nên api giữ một bản sao.
- Trace/metric qua OTel collector: Railway không có sidecar; log JSON ở log của Railway.
- Nhiều bản sao, autoscaling, nhiều region (ưu tiên sản phẩm chạy được trước, 22/10/2026).

## §1 Kiến trúc

```mermaid
flowchart LR
  U["Trình duyệt"] -->|HTTPS| E["Edge Railway<br/>(TLS, X-Real-IP)"]
  E -->|HTTP :8080| W["web<br/>Caddy + SPA"]
  W -->|/api/*| A["api<br/>uvicorn"]
  W -->|/oauth/callback, /oauth/google/*| G["mcp-google"]
  W -->|/oauth/meta/*| M["mcp-meta"]
  W -->|/oauth/tiktok/*| T["mcp-tiktok"]
  W -->|/oauth/google-marketing/*| GM["mcp-google-marketing"]
  A --> P[("postgres<br/>pgvector, PITR")]
  K["worker<br/>supervisor"] --> P
  A --> B[("bucket files<br/>S3 API")]
  K --> B
  A -->|/mcp, bearer| G
  K -->|/mcp, bearer| G
  K --> M
  K --> T
  K --> GM
  K --> WB["mcp-web"]
  G --> C[("database<br/>cai_connectors")]
  M --> C
  T --> C
  GM --> C
  D["db-admin<br/>bootstrap + migrate"] --> P
  subgraph R["Mạng riêng: service.railway.internal"]
    W
    A
    K
    G
    M
    T
    GM
    WB
    D
    P
    C
  end
```

- Chỉ `web` có domain công khai. api, worker, connector và database chỉ nghe trong mạng riêng của project
  (`<service>.railway.internal`, bind `::`).
- `web` là image `Dockerfile.web` với `deploy/Caddyfile.railway`: phục vụ SPA, chuyển `/api/*` tới api (SSE không đệm),
  callback OAuth tới connector (như `public_paths` của connectors.tf). Header bảo mật như response headers policy của
  CloudFront.
- IP người dùng: edge của Railway đặt `X-Real-IP`; Caddy bỏ `X-Forwarded-For` do client gửi và đặt lại bằng `X-Real-IP`;
  api đọc với `CAI_TRUSTED_PROXY_HOPS=1`. uvicorn tin header proxy của mọi địa chỉ (`FORWARDED_ALLOW_IPS=*`) vì api
  không có đường vào nào khác ngoài web.
- Region: Singapore (`asia-southeast1-eqsg3a`, bucket `sin`), gần người dùng Việt Nam.

## §2 Service

| Service | Image, lệnh | Cổng | Ghi chú |
| --- | --- | --- | --- |
| `postgres` | `ghcr.io/railwayapp-templates/postgres-ssl:17` | 5432 | pgvector có sẵn; PITR bật trong tab Backups (§5) |
| `files` | bucket S3 của Railway, `sin` | | blob của app |
| `web` | `Dockerfile.web`, `caddy run --config /etc/caddy/Caddyfile.railway` | 8080 | domain công khai |
| `api` | `Dockerfile.backend`, uvicorn | 8000 | healthcheck `/api/health/ready` (chờ schema ở head) |
| `worker` | `Dockerfile.backend`, `harness.coordination.supervisor` (2 runner) | | pre-deploy `db_migrate --await-head` |
| `db-admin` | `Dockerfile.backend`, `scripts/railway_db_admin.sh` | | bootstrap + migrate mỗi deploy, rồi chờ (shell quản trị) |
| `mcp-google`, `mcp-meta`, `mcp-tiktok`, `mcp-google-marketing`, `mcp-web` | `Dockerfile.backend`, `tools/<connector>/server.py` | 8766, 8770, 8771, 8772, 8773 | healthcheck `/healthz` |

Danh mục connector của api/worker: `configs/environments/railway/mcp-directory.yaml` (bản sao danh mục AWS, host
`<service>.railway.internal`; test so hai file).

Build: Railway build từng service từ repo, nhánh `production`, bằng Dockerfile (linux/amd64; base ghim theo digest của
index đa kiến trúc). Builder của Railway đòi id cache mount mang id service, nên `Dockerfile.backend` bỏ cache mount
của `uv sync` (layer vẫn cache theo `uv.lock`).

## §3 Database và migrate

- Một PostgreSQL 17. Database app là database mặc định của template (`PGDATABASE`); database `cai_connectors` cho
  connector. Ba vai trò như AWS: `cai_migrator` (chủ bảng, migrate), `cai_app` (api/worker, qua RLS), `cai_connector`.
- `db-admin` mỗi lần deploy: `db_bootstrap --wait 600` (bằng superuser của template: tạo/cập nhật vai trò, extension,
  database connector), rồi `db_migrate --wait 600` (Alembic, bảng checkpoint, vai trò app, dưới advisory lock), rồi
  `sleep infinity`. Chỉ `db-admin` giữ mật khẩu superuser và vai trò migration.
- Railway deploy các service cùng lúc, không xếp thứ tự. Thứ tự đến từ cổng chờ:
  - api chỉ nhận traffic khi `/api/health/ready` thấy schema ở head (healthcheck tối đa 20 phút);
  - worker chờ trong pre-deploy `python -m scripts.db_migrate --await-head --wait 1200` bằng vai trò app;
  - connector khởi động lại (`ALWAYS`) tới khi vai trò `cai_connector` có.
- Advisory lock lấy bằng `pg_try_advisory_lock` lặp lại (`persistence.db.wait_advisory_lock`), không chờ trong
  `pg_advisory_lock`: phiên chờ trong một câu lệnh giữ snapshot, mà `setup()` bảng checkpoint của LangGraph dựng index
  `CONCURRENTLY` (chờ mọi snapshot cũ hơn), nên hai process cùng migrate/cùng dựng bảng checkpoint sẽ treo. Sửa cả
  `setup_checkpoint_schema` (worker khởi động song song trên DB mới, mọi môi trường).

## §4 Thay thế dịch vụ chỉ có trên AWS

| AWS | Railway | Cấu hình |
| --- | --- | --- |
| KMS (khóa envelope theo org) | khóa chủ trong biến môi trường | `CAI_DATA_KEY_PROVIDER=env`, `CAI_LOCAL_ENVELOPE_KEY` (32 byte base64) |
| Secrets Manager (token connector) | bảng `connector_vault` trong database `cai_connectors`, mã hóa Fernet từng bản ghi | `CAI_CONNECTOR_VAULT=postgres`, `<PREFIX>_STORE_KEY` |
| S3 có versioning, ghi có điều kiện | bucket Railway (API S3, không versioning/lifecycle) | `CAI_BLOB_S3_COMPAT=basic`, `CAI_BLOB_S3_ADDRESSING=virtual`, `AWS_ENDPOINT_URL_S3` |
| SES | chưa có | `CAI_EMAIL_BACKEND=disabled` |
| Secrets Manager (secret của app) | biến của Railway | `python -m scripts.railway_secrets` |

- `CAI_DATA_KEY_PROVIDER` (`kms` | `env`) là lựa chọn tường minh: production vẫn từ chối khóa local khi không đặt `env`,
  nên cấu hình AWS thiếu KMS không âm thầm rơi về khóa local.
- `PostgresVault`: bản ghi `{"key", "record"}` mã hóa Fernet, khóa chính `(namespace, key)`; đọc kiểm khóa trong bản ghi
  khớp khóa hàng (chép hàng sang khóa khác không mở được). Lỗi kết nối là `vault_unavailable`. Kho sống cùng database
  nên được sao lưu cùng PITR, không cần volume. Production chỉ nhận `aws` hoặc `postgres`.
- Bucket chế độ `basic`: không gửi `IfNoneMatch`/`IfMatch`/`ChecksumSHA256`, checksum boto3 chỉ khi bắt buộc. Blob đánh
  địa chỉ theo nội dung (sha256), nên ghi trùng ghi cùng nội dung. `blob_tools probe-s3` thử ghi có điều kiện và
  checksum trên bucket thật; hỗ trợ đủ thì đặt `CAI_BLOB_S3_COMPAT=aws`.

## §5 Secret, sao lưu, quay lui

- `.railway/secrets.json` liệt kê secret của từng service (`generate` hoặc `provide`). `railway.ts` khai chúng bằng
  `preserve()` (apply không ghi đè), service khác tham chiếu `${{<service>.<BIẾN>}}`. Railway IaC đòi khai mọi biến, và
  `ctx.randomString()` của SDK là sha256 của tên (đoán được), nên không dùng để sinh secret.
- `scripts.railway_secrets` sinh hoặc hỏi giá trị còn thiếu, đặt qua stdin của `railway variable set --stdin
  --skip-deploys`, chỉ in tên biến. Không xoay vòng `CAI_LOCAL_ENVELOPE_KEY` hay `*_STORE_KEY` (mất dữ liệu đã mã hóa).
- Sao lưu: PITR của Railway cho Postgres (bật một lần trong tab Backups hoặc `railway postgres pitr`; khoảng 4 tuần,
  tính tiền như bucket). Khôi phục tạo service mới `postgres-restored-…`, không sửa bản gốc. Bucket không có sao lưu hay
  versioning: blob xóa là mất (GC chỉ xóa blob không còn dòng nào trỏ tới).
- `partial = "cai"`: bucket PITR mà Railway tự tạo không thuộc file nên apply không xóa.
- Quay lui: Rollback một deployment trong dashboard (khôi phục image và biến). Schema không hạ: migration theo kiểu
  expand/contract như trên AWS.

## §6 Lên AWS sau này

Code giữ cả hai đường. Chuyển: dựng AWS theo docs/deployment/aws, `pg_dump` database Railway → `pg_restore` vào RDS,
`blob_tools copy-to-s3` từ bucket Railway sang S3, chép token connector từ `connector_vault` sang Secrets Manager (cần
script nhỏ khi chuyển), mở lại secret envelope của org bằng khóa KMS (`CAI_DATA_KEY_PROVIDER=kms`; dữ liệu đã niêm phong
bằng khóa local phải niêm phong lại), đổi DNS.

## Dependency và contract

- Biến mới: `CAI_DATA_KEY_PROVIDER`, `CAI_CONNECTOR_VAULT=postgres`, `CAI_CONNECTOR_VAULT_DSN` (mặc định
  `CAI_CONNECTOR_LEDGER_DSN`), `CAI_BLOB_S3_COMPAT`, `CAI_BLOB_S3_ADDRESSING`.
- Lệnh mới: `python -m scripts.db_migrate [--await-head] [--wait N]`, `python -m scripts.db_bootstrap --wait N`,
  `python -m scripts.blob_tools probe-s3`, `python -m scripts.railway_secrets`.
- Railway: CLI >= 5.42.1, gói `railway` 3.16.0 (`npm ci --prefix .railway`). IaC của Railway đang beta; Config as Code
  (`railway.json`) ngừng đọc từ 01/12/2026 nên không dùng.

## Acceptance criteria

1. `npm test --prefix .railway`: đủ 10 tài nguyên; mọi `${{service.BIẾN}}` trỏ tới service và biến có thật; secret chỉ
   là `preserve()` ở service giữ nó; cổng và đường khớp Caddyfile, danh mục MCP và connectors.tf; chỉ db-admin giữ mật
   khẩu vai trò migration.
2. Hai `db_migrate` chạy cùng lúc trên database trống đều thoát 0, schema ở head, vai trò app thuộc `cai_app_rw`;
   `--await-head` chờ tới khi migrate xong; database chưa migrate thì `--await-head --wait 0` thoát 1.
3. `PostgresVault` dùng chung giữa hai bản sao; sai khóa hoặc bản ghi bị chép sang khóa khác thì báo `store_unreadable`.
4. `CAI_ENV=production` với `CAI_DATA_KEY_PROVIDER=env` mở được khóa local; không đặt thì vẫn từ chối.
5. Kho S3 chế độ `basic` không gửi điều kiện hay checksum; `probe-s3` báo đúng khả năng và dọn object thử.
6. Caddy: `/api/*` và callback OAuth tới đúng upstream; `X-Forwarded-For` là `X-Real-IP` (giá trị client tự gửi bị bỏ);
   header bảo mật có, `X-Frame-Options` của api giữ nguyên; asset cache 1 năm, trang SPA `no-cache`.
7. `railway_secrets` chỉ đặt biến còn thiếu, giá trị đi qua stdin, không in giá trị, từ chối xoay vòng khóa dữ liệu.

## Verification

- Đã chạy (cloud, PostgreSQL 16 + pgvector): test unit và DB của §Acceptance 2–5, 7
  (`tests/integration/test_db_migrate.py`, `test_connector_vault_postgres.py`, `tests/unit/test_db_wait.py`,
  `test_railway_secrets.py`, `test_railway_mcp_directory.py`, `test_s3_blob_store.py`, `test_crypto_envelope.py`,
  `test_connector_kit.py`, `test_blob_tools.py`), `npm test --prefix .railway`, Caddy 2.11.7 `validate` và chạy thử với
  upstream giả (§Acceptance 6).
- Trước merge: bộ test đầy đủ trên máy owner.
- Chưa chạy: apply lên Railway thật, `probe-s3` trên bucket Railway, PITR. Làm khi owner dựng project (runbook).

## Kết quả review

Nguồn: Railway docs — Infrastructure as Code (partial, preserve, apply), CLI `config`, `variable`, `redeploy`, Storage
Buckets (biến, URL virtual-hosted, không versioning/lifecycle/sao lưu), Point-in-Time Recovery (bật trong Backups, 4 bản
full, khôi phục ra service mới); trả lời trên Railway Station về bật PITR bằng code; gói `railway` 3.16.0 (README, kiểu
của `railway/iac`).
