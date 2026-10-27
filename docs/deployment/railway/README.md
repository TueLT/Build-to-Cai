# Vận hành cAI trên Railway

Runbook cho bản cAI trên Railway, chạy trước khi lên AWS. Thiết kế: [Spec 105](../../specs/105-railway-hosting.md),
[ADR 019](../../decisions/019-small-host-before-aws.md). Production trên VPS (`cai.hcao.site`) không bị đụng tới; đổi DNS
và chuyển dữ liệu từ VPS là việc riêng (§9), chỉ làm khi owner quyết.

```mermaid
flowchart LR
  OW["Máy owner<br/>railway CLI, git"] -->|railway config apply| RW["Project Railway<br/>(railway.ts)"]
  OW -->|railway_secrets| RW
  OW -->|git push nhánh production| GH["GitHub"]
  GH -->|build Dockerfile| RW
  RW --> S["web, api, worker,<br/>db-admin, 5 connector"]
  RW --> D[("postgres + bucket")]
```

| Việc | Mục | Lệnh |
| --- | --- | --- |
| Dựng lần đầu | §2 | `railway config apply`, rồi `railway_secrets --redeploy` |
| Đưa bản mới lên | §3 | `git push origin origin/main:refs/heads/production` |
| Quay lui | §4 | Rollback trong dashboard |
| Khôi phục dữ liệu | §5 | Backups → Restore |
| Xoay vòng secret | §6 | `railway_secrets --rotate <BIẾN> --redeploy` |
| Lệnh quản trị | §7 | `railway ssh --service db-admin` |

`railway_secrets` là `uv run --directory backend python -m scripts.railway_secrets`, chạy từ thư mục repo.

## 1. Cần có

- Tài khoản Railway gói **Pro** (gói thấp hơn chặn SMTP, giới hạn tài nguyên). Đặt giới hạn chi tiêu ở Workspace →
  Usage (ví dụ 100 USD/tháng) để không bị bất ngờ.
- Railway CLI **5.42.1** trở lên (`railway --version`), Node 22.18+ (hoặc 24), `uv`, git.
- Railway được cài GitHub App và có quyền đọc repo `HoangPhong210703/vsf-cAI-prj`.
- Một domain cho bản Railway, ví dụ một subdomain của `hcao.site` (quản lý DNS được để thêm CNAME và TXT).

## 2. Dựng lần đầu

1. **Project trống**: dashboard → New Project → Empty Project, đặt tên `cai`. Trên máy, trong thư mục repo:

   ```bash
   railway login
   railway link            # chọn project cai, environment production
   ```

2. **Nhánh deploy**: Railway build từ nhánh `production`. Tạo nhánh từ commit đã test của main:

   ```bash
   git fetch origin main
   git push origin origin/main:refs/heads/production
   ```

3. **Domain**: đặt `PUBLIC_HOST` trong `.railway/railway.ts` (commit cùng repo), hoặc `export CAI_PUBLIC_HOST=<domain>`
   trước mỗi lệnh `railway config`.

4. **Kiểm cấu hình rồi áp**:

   ```bash
   npm ci --prefix .railway
   npm test --prefix .railway
   railway config plan       # xem: 1 database, 1 bucket, 9 service; không có dòng xóa
   railway config apply
   ```

   Railway bắt đầu build ngay. Lần đầu các service chưa có secret nên `db-admin` và connector sẽ khởi động lại liên tục;
   bình thường, xong bước 5 là chạy.

5. **Secret**:

   ```bash
   uv run --directory backend python -m scripts.railway_secrets --redeploy
   ```

   Script sinh mật khẩu database, khóa phiên, khóa dữ liệu, khóa kho token và token giữa các service; hỏi những giá trị
   owner phải có (gõ không hiện): `OPENAI_API_KEY`, OAuth client đăng nhập Google, OAuth client connector Google; các khóa
   khác (Anthropic, Meta, TikTok, Google marketing, Brave, Google Picker, khóa web push) Enter để bỏ qua, thêm sau bằng cách chạy lại script. Script chỉ
   đặt biến còn thiếu và chỉ in tên biến. Danh sách: `.railway/secrets.json`. Mọi biến của deployment (bắt buộc, tùy chọn,
   giới hạn ghi đè được): [docs/deployment/environment.md](../environment.md); thông số tinh chỉnh không cần đặt (mặc
   định trong code), múi giờ và hạn duyệt của tổ chức đặt trong app ở Cài đặt › Tổ chức (Spec 177).

   `railway.ts` khai các secret bằng `preserve()` (giữ giá trị đang có). Nếu `railway config apply` ở bước 4 báo lỗi vì
   biến `preserve()` chưa có giá trị, dừng và gửi nguyên thông báo lỗi cho Claude (IaC của Railway còn beta).

6. **DNS**: dashboard → service `web` → Settings → Networking: domain đã khai hiện bản ghi CNAME (và TXT xác minh). Tạo
   ở nơi quản lý DNS; Railway tự cấp chứng chỉ.

7. **OAuth**: thêm cho domain mới (giữ nguyên của `cai.hcao.site`):
   - Google Cloud, OAuth client đăng nhập: redirect `https://<domain>/api/v1/auth/google/callback`.
   - OAuth client connector Google: redirect `https://<domain>/oauth/callback`, JavaScript origin `https://<domain>`.
   - Meta: `https://<domain>/oauth/meta/callback`; TikTok: `https://<domain>/oauth/tiktok/callback`.
   - OAuth client connector Google marketing (Ads, Analytics, YouTube, Search Console):
     `https://<domain>/oauth/google-marketing/callback`.

8. **Sao lưu**: service `postgres` → Backups → **Enable PITR** (hoặc `railway postgres pitr`). Railway tự tạo bucket
   `Postgres-PITR` và biến `WAL_ARCHIVE_*` rồi redeploy database. Sau đó `railway config plan` phải không có thay đổi nào
   ở `postgres` hay bucket PITR; nếu plan muốn xóa gì, dừng và hỏi.

9. **Kiểm tra**:
   - `https://<domain>/api/health/ready` trả `{"status":"ready"}`; đăng nhập Google; tạo hội thoại; tải lên một file.
   - Bucket: `railway ssh --service db-admin`, rồi `python -m scripts.blob_tools probe-s3`. Cả ba dòng `có` thì đổi
     `CAI_BLOB_S3_COMPAT` thành `aws` trong `railway.ts` (ghi có điều kiện, chống ghi đè), apply, redeploy api và worker.

10. **Org đầu tiên**: `railway ssh --service db-admin`, rồi `python -m template.cli create-org` (như `npm run
    org:create`), hoặc tự đăng ký org trên web (Spec 098).

## 3. Đưa bản mới lên

Chỉ đẩy commit của main đã qua bộ test đầy đủ trên máy owner:

```bash
git fetch origin main
git push origin origin/main:refs/heads/production
```

Railway build lại mọi service từ commit đó. `db-admin` dựng role và migrate; api chỉ nhận traffic khi schema ở head;
worker chờ trong pre-deploy (tối đa 20 phút) rồi mới thay bản cũ; lượt đang chạy có 120 giây để xong. Theo dõi ở
dashboard → Deployments. Bản mới hỏng thì bản cũ vẫn chạy.

Sửa hạ tầng (`.railway/railway.ts`): `npm test --prefix .railway`, `railway config plan`, đọc kỹ các dòng xóa, rồi
`railway config apply`.

## 4. Quay lui

Dashboard → service (`api`, `worker`, `web`, connector) → Deployments → bản trước → **Rollback**: Railway dựng lại image
và biến của bản đó, không build lại. Không cần quay lui `db-admin`. Schema không hạ: migration viết theo kiểu
expand/contract, code cũ chạy được trên schema mới; `db-admin` của bản cũ thấy database mới hơn thì bỏ qua migrate.

Quay lui bằng git (build lại bản cũ): `git push --force-with-lease origin <sha cũ>:refs/heads/production`.

## 5. Khôi phục dữ liệu

PITR giữ khoảng 4 tuần, tính từ lúc bật. Dashboard → `postgres` → Backups → Restore → chọn thời điểm: Railway tạo
service mới `postgres-restored-<ngày giờ>`, không sửa bản đang chạy. Kiểm dữ liệu trên bản khôi phục, rồi chép về
database chính (chưa diễn tập; làm cùng Claude):

1. Dừng ghi: scale `api` và `worker` về 0 (dashboard → Settings → Replicas), hoặc tạm Remove deployment.
2. `railway ssh --service db-admin`: `pg_dump` từ `postgres-restored-….railway.internal` rồi `pg_restore --clean` vào
   database chính bằng tài khoản superuser (`$CAI_DB_MASTER_USERNAME`).
3. Bật lại api và worker; xóa service khôi phục.

Bucket `files` không có sao lưu hay versioning: blob đã xóa không lấy lại được.

## 6. Xoay vòng secret

```bash
uv run --directory backend python -m scripts.railway_secrets --rotate CAI_SESSION_SECRET --redeploy
```

- Mật khẩu database (`CAI_DB_*_PASSWORD`): `db-admin` đổi mật khẩu vai trò khi redeploy; api/worker/connector có thể lỗi
  đăng nhập vài chục giây tới khi `db-admin` xong.
- Token giữa service (`*_SHARED_TOKEN`), khóa state (`CAI_CONNECTOR_STATE_KEY`), `CAI_SESSION_SECRET` (mọi người đăng
  nhập lại): xoay được.
- Không xoay bằng script: `CAI_LOCAL_ENVELOPE_KEY` (khóa dữ liệu đã mã hóa) và `*_STORE_KEY` (token connector đã lưu;
  đổi là mọi tài khoản phải kết nối lại). Cần xoay thì hỏi trước.
- Khóa nhà cung cấp (OpenAI, Google, Meta, TikTok, Brave): `--rotate <BIẾN>` rồi nhập giá trị mới.

## 7. Lệnh quản trị

`railway ssh --service db-admin` mở shell trong container có vai trò migration và mọi biến của app (như task `admin` trên
AWS). Ví dụ: `python -m template.cli create-org`, `python -m scripts.blob_tools probe-s3`, `python -m
scripts.db_migrate`. Log: dashboard → service → Logs (JSON).

## 8. Chi phí và giới hạn

- Gói Pro tính theo dùng thực (CPU, RAM, ổ, egress) cộng phí gói; bucket 0,015 USD/GB-tháng, egress bucket miễn phí;
  PITR tính như dung lượng bucket. Ở tải hiện tại ước 30–50 USD/tháng (ADR 019).
- Mỗi service một bản sao. Tăng: `replicas` trong `railway.ts` (api, connector), `CAI_WORKER_PROCESSES` (worker).
  Máy tính của người dùng (Spec 173) cần api một bản sao: helper nối vào relay trong process api
  (`CAI_COMPUTER_RELAY_URL`), worker gọi relay qua `api.railway.internal`.
- Web push (Spec 168): đặt cả ba `CAI_VAPID_*` của `api` (cặp khóa từ `python -m notify vapid-keys` trong
  `railway ssh --service db-admin`) rồi redeploy api và worker; để trống thì push tắt.
- Không có trên Railway: email (chưa có SMTP), sandbox chạy code, máy tính cloud của agent, trace qua OTel (Spec 105
  §Ngoài phạm vi).

## 9. Chuyển dữ liệu từ VPS (khi owner quyết)

Chưa làm; VPS giữ nguyên. Hướng: dừng ghi trên VPS, `pg_dump`, `pg_restore` vào Railway qua `railway ssh --service
db-admin` (hoặc TCP proxy tạm của `postgres`, tắt ngay sau đó), chép thư mục blob bằng `blob_tools copy-to-s3` với biến
của bucket, migrate, đổi DNS `cai.hcao.site` sang Railway (khai thêm domain trong `railway.ts`). Làm cùng Claude, diễn
tập trước trên một project Railway thử.

## 10. Lên AWS sau này

Theo [Spec 105 §6](../../specs/105-railway-hosting.md): dựng AWS theo [docs/deployment/aws](../aws/README.md), chuyển
database, blob, token connector và secret envelope, rồi đổi DNS.
