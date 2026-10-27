# SPEC 177 — Đưa cấu hình ra khỏi .env: env chỉ giữ những gì khác nhau giữa các deployment

- Trạng thái: **Draft, đã cài trên nhánh của PR** — owner (Project Lead) đã chốt hướng trong thread "Grill me to spec
  changes" và bảo bắt đầu cài; chờ owner review PR và full suite trên laptop.
- Issue/PR: PR spec của thread "Grill me to spec changes" (cùng Spec 174–176, 178).
- Owner và nhóm phối hợp: BE (`backend/runtime_config.py`, worker, thiết lập org) + FE (Cài đặt › Tổ chức, hằng số web) +
  hạ tầng (`.railway/`, `infra/terraform/`, `docker-compose.container-local.yml`) + test (`tools/e2e/`).
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead — duyệt hướng trong thread; văn bản chờ review PR.
- Nền: [ADR 007](../decisions/007-runtime-demo-config.md) (environment là nguồn cấu hình vận hành), [Spec 057](057-google-sign-in-and-meetings.md)
  §4 (giờ họp), [Spec 140](140-commercial-grade-ux.md) (registry của Cài đặt, múi giờ của người dùng §8c),
  [Spec 167](167-approvals-v2.md) (thiết lập duyệt của tổ chức), [Spec 176](176-knowledge-maps-replace-knowledge-bases.md)
  (gỡ nối kho tri thức), [Spec 178](178-delete-gsm-template.md) (xóa Template GSM).
- **Thay một phần** ADR 007: environment chỉ còn là nguồn của cấu hình theo deployment; thông số tinh chỉnh có mặc định trong
  code, thiết lập của tổ chức nằm trong app.
- Nghiên cứu: `/mnt/project-files/architecture/env-config-inventory.md` (bảng phân loại đủ 182 biến).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `e8ee634`.

## Hiện trạng (trước spec này)

- `.env.example` có **182 biến**. Code backend (trừ test) đọc **257 tên** biến; **105** tên không có trong `.env.example`
  (máy tính của agent, blob store, ECS, log, E2E, eval, Telegram…), nên không ai biết đủ một deployment cần đặt gì.
- Sáu thông số tinh chỉnh **không có mặc định**: thiếu là worker không khởi động (`backend/harness/coordination/runner.py`,
  `RunnerSettings.from_env`, gọi `positive_number` không `default`): `CAI_WORKER_POLL_SECONDS`, `CAI_MODEL_TIMEOUT_SECONDS`,
  `CAI_MODEL_MAX_OUTPUT_TOKENS`, `CAI_APPROVAL_TTL_HOURS`, `CAI_OUTBOX_DISPATCH_BATCH`, `CAI_STREAM_POLL_SECONDS`.
  `.railway/railway.ts` không đặt sáu biến này, nên worker trên Railway như code hiện tại sẽ dừng ngay lúc khởi động.
- Múi giờ, giờ làm việc, ngày làm việc (`CAI_MEETING_*`, `backend/runtime_config.py` `meeting_settings`, `org_timezone`)
  và hạn duyệt (`CAI_APPROVAL_TTL_HOURS`) là **một giá trị cho cả deployment**, dù đó là việc của từng tổ chức. Người dùng
  đã có múi giờ riêng (`user_preferences.timezone`, Spec 140 §8c), rơi về múi giờ của org.
- Một số thiết lập của org đã nằm trong DB: `org_model_settings`, `org_provider_keys`, `org_usage_caps`,
  `org_approval_settings` (`backend/persistence/schema.py`). Chưa có trang quản trị cho người vận hành (Spec 013 để ngoài).
- Web đọc sáu biến `VITE_CAI_POLL_*` / `VITE_CAI_STREAM_*` (`apps/web/src/api/runtimeConfig.ts`), đã có mặc định.

Owner: "config out of .env", hỏi env nên giữ gì; chốt: thiết lập của tổ chức vào app, giới hạn của deployment giữ mặc định
trong code cộng env ghi đè, **chưa làm trang người vận hành** ở vòng này.

## Cách ngành làm

| Nguồn | Luật | Hệ quả cho cAI |
|---|---|---|
| [Twelve-Factor App, Config](https://12factor.net/config) | Config là "everything that is likely to vary between deploys": handle tới dịch vụ phía sau, credential, giá trị theo deploy như hostname; "does not include internal application config" | Env giữ chỗ ở, secret, tích hợp nào bật; tinh chỉnh nội bộ là hằng số trong code |
| [Mattermost, environment variables](https://docs.mattermost.com/administration-guide/configure/environment-variables.html), [config in database](https://docs.mattermost.com/administration-guide/configure/configuration-in-your-database.html) | Thiết lập admin sửa được nằm trong DB và System Console; biến env ghi đè thì thiết lập đó thành chỉ đọc | Thiết lập có chủ là admin thì nằm trong app; env chỉ là lối thoát |
| [Discourse, settings precedence](https://meta.discourse.org/t/settings-order-of-precedence-with-env-vs-db/248965?tl=en) | "Global settings" hạ tầng từ env; "site settings" trong DB và trang admin; env ghi đè DB | Tách lớp hạ tầng (env) khỏi lớp của site/tổ chức (DB) |

cAI chọn thêm một điểm khác Mattermost/Discourse: **thiết lập của tổ chức không có env ghi đè** (cAI nhiều tổ chức trên một
deployment; một biến env ghi đè sẽ đè mọi tổ chức).

## Mục tiêu

1. `.env.example` chỉ liệt kê biến **theo deployment**; deployment mới chỉ cần đặt khoảng một chục biến bắt buộc (DB, `CAI_ENV`,
   secret phiên, khóa mã hóa, URL của app, khóa model) để API và worker chạy.
2. Mọi tên biến code đọc nằm trong **một registry** có loại và mặc định; một unit test giữ registry, code và `.env.example`
   khớp nhau.
3. Múi giờ, giờ làm việc, ngày làm việc, hạn duyệt là **thiết lập của tổ chức** ở Cài đặt › Tổ chức.
4. Không còn thông số tinh chỉnh bắt buộc: thiếu thì dùng mặc định trong code.

## Ngoài phạm vi

- Trang quản trị cho người vận hành (super-admin) để sửa giới hạn của deployment: có thể làm sau, registry đã sẵn loại
  `limit` cho nó.
- File env riêng của các tiến trình khác: server MCP (`tools/mcp_*`), daemon phiên máy tính (`backend/computer/sessiond.py`),
  helper máy cá nhân (`backend/computer/helper.py`). `.env.example` gốc không còn liệt kê biến của chúng (như
  `CAI_WEB_MCP_FAKE`).
- Đổi giá trị mặc định nào: mặc định trong code bằng giá trị mẫu đang có trong `.env.example`.
- Thiết lập theo space (space kế thừa của org gốc ở vòng này).
- `configs/` (`models.json`, `mcp-directory.yaml`…): là cấu hình theo file, không phải env.

## Thiết kế

```mermaid
flowchart TD
  read["Code đọc một thông số"] --> kind{"Loại trong registry"}
  kind -->|deployment| env1["Env của deployment; thiếu biến bắt buộc thì từ chối khởi động"]
  kind -->|limit hoặc tuning| env2{"Env có đặt?"}
  env2 -->|có| over["Giá trị env, kiểm như cũ"]
  env2 -->|không| def1["Mặc định trong code"]
  kind -->|test| test["Chỉ cho test và seed dev, không có trong .env.example"]
  org["Thiết lập của tổ chức"] --> row{"org_settings của org gốc có giá trị?"}
  row -->|có| val["Giá trị của tổ chức"]
  row -->|không| def2["Mặc định trong code; env không ghi đè"]
```

### §1 Luật: env giữ gì

| Loại | Là gì | Mặc định | Trong `.env.example` |
|---|---|---|---|
| `deployment` | Khác nhau giữa các deployment: chỗ ở (DB, URL, thư mục), secret và credential, tích hợp hoặc backend nào bật, tên môi trường | Không (bắt buộc) hoặc tùy chọn | Có; biến tùy chọn để dạng comment |
| `limit` | Chính sách của cả deployment mà người vận hành có thể chỉnh: hạn mức đăng ký, rate limit, trần của run, lưu giữ | Có, trong code | Không; liệt kê trong tài liệu vận hành |
| `tuning` | Tinh chỉnh nội bộ giống nhau ở mọi deployment: polling, retry, trần context, kết nối lại của stream | Có, trong code | Không; env ghi đè chỉ là lối thoát cho test và sự cố |
| `test` | Chỉ cho test, E2E, eval, fixture, seed dev (`CAI_E2E_*`, `CAI_EVAL_*`, `CAI_FIXTURE_*`, `CAI_MODEL_PROVIDER`, `CAI_MODEL_SCRIPT`, `*_FAKE*`, `CAI_PEOPLE_FILE`, `MCP_SERVICEDESK_URL`) | Tùy biến | Không |
| `legacy` | Code còn giữ nhưng đã gỡ nối: Telegram (`CAI_TELEGRAM_*`), kho tri thức (Spec 176: `CAI_RETRIEVAL_*`, `CAI_RERANK_*`, `CAI_OUTLINE_MAX_SECTIONS_PER_CALL`, `CAI_CORPUS_AUTOLOAD_SECONDS`, `CAI_TEMPLATE_FULL_CONTEXT_MAX_TOKENS`, `CAI_GOOGLE_CLIENT_ID`, `CAI_GOOGLE_CLIENT_SECRET`, `CAI_GOOGLE_INGESTION_REFRESH_TOKEN`) | Như hiện tại | Không |

Biến đã bỏ hẳn (code thôi đọc) ghi ở danh sách `REMOVED` của registry kèm chỗ thay thế (vd `CAI_MEETING_TIMEZONE` →
"Cài đặt › Tổ chức"). API và worker lúc khởi động ghi **một cảnh báo** cho mỗi biến `REMOVED` còn được đặt; không từ chối
khởi động.

### §2 Registry và test giữ khớp

- Module mới `backend/env_registry.py`: `ENV_VARS: dict[str, EnvVar]`, `EnvVar(kind, default, secret, note)`; `REMOVED:
  dict[str, str]` (tên → chỗ thay thế). Registry chỉ mô tả; mỗi module vẫn tự đọc và kiểm giá trị như hiện nay.
- `positive_number(name, ...)` (`backend/runtime_config.py`) lấy `default` từ registry khi caller không truyền; bỏ thông báo
  "Chưa đặt …; xem .env.example" cho biến `limit`/`tuning`.
- Sáu thông số đang bắt buộc lấy mặc định bằng giá trị mẫu hiện có: worker poll 1 giây, timeout model 120 giây, token đầu ra
  tối đa 25000, hạn duyệt 24 giờ (thành thiết lập org, §3), lô outbox 100, poll stream 1 giây.
- Unit test mới `backend/tests/unit/test_env_registry.py`:
  1. Mọi tên biến (chuỗi khớp `^(CAI|LANGSMITH|OPENAI|ANTHROPIC|MCP|AWS)_[A-Z0-9_]+$`) trong code backend trừ `tests/` và các
     tiến trình có env riêng (§Ngoài phạm vi) có trong `ENV_VARS` hoặc `REMOVED`. Thêm biến mới mà quên registry thì test đỏ.
  2. Tên trong `.env.example` (kể cả dòng comment) đúng bằng tập `kind == "deployment"`.
  3. Mọi `limit` và `tuning` có `default`; mọi `secret` là `deployment`.
  4. Không tên nào trong `REMOVED` còn được đọc.
- Tài liệu vận hành mới `docs/deployment/environment.md` sinh từ registry (script `backend/scripts/env_docs.py`, test kiểm
  file khớp registry): bảng biến `deployment` (bắt buộc hay không) và bảng `limit` (mặc định, ý nghĩa).

### §3 Thiết lập của tổ chức

- Bảng mới `org_settings` (RLS theo Spec 110): `org_id` (khóa chính), `timezone` (IANA), `workday_start` và `workday_end`
  (`HH:MM`), `workdays` (mảng số 1..7, ISO), `approval_ttl_hours` (1..168), `version`, `updated_by`, `updated_at`. Cột nào
  NULL thì dùng mặc định trong code; không có dòng = toàn mặc định. Migration không chép giá trị từ env.
- Chỉ đặt ở **org gốc**; space đọc của org gốc (`persistence/orgs.py`, `root_org`).
- Mặc định trong code giữ nguyên giá trị hiện có: `Asia/Ho_Chi_Minh`, 09:30–17:30, thứ Hai–thứ Sáu, 24 giờ.
- `backend/runtime_config.py`: `meeting_settings()` và `org_timezone()` nhận `org_id` và đọc `org_settings` (cache ngắn trong
  process như cache khóa model, `CAI_PROVIDER_KEY_CACHE_SECONDS`); bỏ đọc `CAI_MEETING_*`. Mọi chỗ gọi
  (`integrations/meeting_time.py`, `harness/runtime/openai_model.py`, `harness/runtime/conversation_files.py`,
  `task_services/platform.py`, `api/schemas/views.py`) truyền org của run hoặc của người xem. Múi giờ riêng của người dùng
  (Spec 140 §8c) vẫn đứng trước múi giờ của org.
- Hạn duyệt: `PgProposalRecorder` (runner) và `task_services/template_changes.py` tính `expires_at` theo
  `approval_ttl_hours` của org gốc của run lúc ghi đề xuất; `expire_approvals` không đổi (so `expires_at` với giờ hiện tại).
  Đổi hạn chỉ áp dụng cho đề xuất ghi sau đó.
- API: `GET /api/v1/settings/organization` (giá trị hiệu lực + cột nào đang theo mặc định + `version`) và
  `PUT /api/v1/settings/organization` (`expected_version`, header `Idempotency-Key`, lệch version → 409, giá trị sai → 422
  `invalid_org_setting` kèm tên trường). Quyền: cùng quyền với thiết lập duyệt của tổ chức (`agent.configure` trên mọi agent,
  `ApprovalRuleServices._org_admin`). Audit `org_settings.updated` (tên trường đổi, không ghi giá trị cũ).
- Web: mục mới `organization` ("Tổ chức") nhóm `org` trong `apps/web/src/components/settings/sections.tsx`, hiện theo cờ mới
  `org_settings` của `GET /me/access`. Bốn trường: Múi giờ (chọn từ danh sách IANA như trang Tùy chọn), Giờ làm việc
  (bắt đầu, kết thúc), Ngày làm việc (bảy ô chọn), Hạn duyệt (giờ). Mỗi trường có "Mặc định: …" và nút "Về mặc định".
  Chuỗi qua `t()`, vi và en.

### §4 Web

- `apps/web/src/api/runtimeConfig.ts`: sáu giá trị poll và stream thành hằng số; bỏ đọc `VITE_CAI_POLL_*` và
  `VITE_CAI_STREAM_*`. `VITE_CAI_TEST_PERSONAS` là loại `test` (giữ).

### §5 Deployment, test và tài liệu

- `.env.example`: viết lại theo §1, nhóm theo chủ đề (DB, môi trường, phiên và mã hóa, URL, model, connector, email, push,
  tracing, sandbox, máy tính của agent, worker); thêm biến `deployment` đang thiếu (blob store, `CAI_DATA_KEY_PROVIDER`,
  `CAI_LOG_FORMAT`, `CAI_OTEL_ENABLED`, `CAI_DEPLOYMENT_NAME`, `CAI_WORKER_HEARTBEAT_FILE`, `CAI_COMPUTER_RELAY_URL`…).
- `.railway/railway.ts`, `.railway/secrets.json`, `infra/terraform/modules/platform/services.tf`,
  `docker-compose.container-local.yml`, `tools/e2e/start-backend.mjs`, `tools/load/run.py`: bỏ biến `tuning` đang đặt bằng
  đúng mặc định, bỏ biến `REMOVED` (`CAI_ORG_ID`, `CAI_MEETING_*`, `CAI_APPROVAL_TTL_HOURS`). Test của `.railway/railway.test.ts`
  kiểm worker có đủ biến `deployment` bắt buộc.
- Bỏ đọc `CAI_ORG_ID` ở worker (`RunnerSettings.org_id`): worker luôn phục vụ mọi org như mọi deployment hiện nay.
- `docs/development.md`, `docs/deployment/railway/README.md`, `docs/deployment/container-local.md`, docstring của
  `backend/scripts/railway_secrets.py`: trỏ tới `docs/deployment/environment.md`.
- ADR 007: thêm ghi chú ở đầu "Thay một phần bởi Spec 177".

## Quyết định

1. **Env chỉ giữ cấu hình theo deployment** (Twelve-Factor); 55 trong 182 biến hiện có ở lại `.env.example` (owner hỏi "env
   nên giữ gì", Claude kiểm kê; owner đồng ý).
2. **Năm biến thành thiết lập của tổ chức**: múi giờ, giờ bắt đầu, giờ kết thúc, ngày làm việc, hạn duyệt. Giá trị của tổ
   chức, không có thì mặc định trong code; **env không ghi đè** thiết lập của tổ chức.
3. **26 giới hạn của deployment**: mặc định trong code, env ghi đè được, không có trong `.env.example`. **Không làm trang
   người vận hành** ở vòng này (owner: "keep env override for now").
4. **65 thông số tinh chỉnh**: hằng số trong code (gồm sáu `VITE_*` của web); env ghi đè giữ làm lối thoát cho test và sự cố.
5. **31 biến rời `.env.example`**: đi theo Template GSM (Spec 178), kho tri thức đã gỡ nối (Spec 176, thành `legacy`), hoặc
   chỉ dùng cho test. Code thôi đọc `GSM_DRIVE_*`, `CAI_FLEET_DB_MCP_SHARED_TOKEN`, `CAI_DEV_SEED`, `CAI_ORG_ID`.
6. **Một registry, một test**: registry là nguồn duy nhất của tên biến, loại và mặc định; test đỏ khi code, registry và
   `.env.example` lệch nhau.
7. **Biến đã bỏ chỉ cảnh báo**, không chặn khởi động: deployment cũ còn đặt `CAI_MEETING_*` vẫn chạy, giờ họp theo thiết lập
   của tổ chức.

## Tiêu chí chấp nhận

1. Với `.env` chỉ có các biến `deployment` bắt buộc (không có sáu biến tinh chỉnh), `npm run dev:all` khởi động API và worker;
   một lượt hội thoại chạy được.
2. `test_env_registry.py` xanh; thêm một `os.environ.get("CAI_FOO")` vào code mà không thêm registry thì test đỏ; thêm dòng
   `CAI_FOO=` vào `.env.example` mà không phải `deployment` thì test đỏ.
3. Admin org A đặt múi giờ `Asia/Tokyo`, giờ 08:00–17:00, thứ Hai–thứ Bảy: tìm giờ họp của org A theo các giá trị này; org B
   không đổi; space của org A dùng giá trị của org A; người có múi giờ riêng vẫn thấy giờ theo múi giờ của mình.
4. Admin đặt hạn duyệt 2 giờ: đề xuất mới hết hạn sau 2 giờ; đề xuất ghi trước đó giữ hạn cũ.
5. Thành viên không có quyền: `PUT /settings/organization` → 403; mục "Tổ chức" không hiện. Lệch `expected_version` → 409;
   giờ bắt đầu sau giờ kết thúc → 422 `invalid_org_setting`.
6. `CAI_MEETING_TIMEZONE` còn đặt trong env: API khởi động, log một cảnh báo trỏ tới Cài đặt › Tổ chức, giá trị env bị bỏ qua.
7. Worker trên cấu hình `.railway/railway.ts` khởi động được (test của `railway.test.ts`).

## Test

- Unit: `test_env_registry.py` (mới, §2); `test_runtime_config.py` cập nhật cho mặc định từ registry và cảnh báo `REMOVED`;
  test của `meeting_settings`/`org_timezone` chuyển sang đọc thiết lập org; `test_history_compaction.py` không đổi.
- DB: `backend/tests/integration/test_org_settings.py` (mới): GET/PUT, quyền, version, 422, audit, space kế thừa, hạn duyệt
  của đề xuất mới. Test giờ họp hiện có (`test_meeting_flow.py`, unit `test_meeting_time.py`) chạy với thiết lập org thay cho env.
- Web: test của mục Tổ chức (hiện theo cờ, lưu, về mặc định, 409); `runtimeConfig` không còn đọc `import.meta.env` cho poll và
  stream.
- E2E: `tools/e2e/start-backend.mjs` chạy với ít biến hơn; toàn bộ suite như cũ. Thêm một ca hành trình: admin đổi múi giờ
  của tổ chức ở Cài đặt › Tổ chức và thấy giá trị mới sau khi tải lại.
- `.railway/railway.test.ts`: worker có đủ biến bắt buộc, không còn biến `REMOVED`.

## Việc của owner

Không có (owner tự cấu hình deployment sau khi kiểm app chạy tốt ở máy, như đã chốt).

## Ghi chú khi cài

Chỗ bản cài khác hoặc chi tiết hơn thiết kế ở trên:

- Quét tên biến (§2 test 1) bỏ qua `backend/scripts/db_bootstrap.py` (task tạo vai trò DB, env riêng), `backend/computer/sessiond.py`,
  `backend/computer/helper.py` và tên `CAI_SESSIOND_*` mà `computer/backends/ecs.py` ghi cho task desktop. Mẫu tên phải kết
  thúc bằng chữ hoặc số, nên tiền tố như `CAI_DB_` không bị tính là tên biến.
- `EnvVar` có thêm `required` (cột "Bắt buộc" của tài liệu; chỉ `CAI_DATABASE_URL`, `CAI_ENV`, `OPENAI_API_KEY`) và `group`
  (nhóm theo chủ đề trong tài liệu). Registry có 247 tên: 234 tên code backend đọc, cộng 13 biến mà Docker Compose, `npm run
  dev:all` hoặc tham chiếu `env:` của danh mục connector và Template đọc.
- Năm biến `CAI_STREAM_*` (không chỉ `CAI_STREAM_POLL_SECONDS`) đều đang bắt buộc; cả năm lấy mặc định bằng giá trị mẫu cũ
  (15 / 1 / 900 / 86400 / 200).
- `REMOVED` có thêm sáu `VITE_CAI_POLL_*`/`VITE_CAI_STREAM_*` (thành hằng số của web). Không liệt kê `GSM_DRIVE_*`: core
  không được chứa tên kịch bản (`test_core_isolation.py`) và code core chưa từng đọc các biến đó.
- Thiết lập của tổ chức đọc qua nguồn mà API (`api/deps.py`) và worker (`build_worker`) gắn lúc dựng service
  (`persistence/org_settings.install`), cache 30 giây mỗi process; lưu thiết lập xóa cache của process đó, process khác thấy
  giá trị mới sau tối đa 30 giây. Không có nguồn (unit test, lệnh quản trị) hoặc đọc lỗi → mặc định trong code.
- Quyền: kiểm org gốc trước (gọi từ space → 403 `org_settings_root_only`, như khóa API riêng), rồi quyền như thiết lập duyệt
  của tổ chức. Mục "Tổ chức" không hiện ở space.
- `CAI_ANSWER_STREAMING` mặc định chỉ bật ở local: E2E (`tools/e2e/start-backend.mjs`) và kiểm tải (`tools/load/run.py`) đặt
  `true` tường minh như trước (trước đó lấy từ `.env.example`).
- `MCP_SERVICEDESK_URL` (loại `test`) rời `.env.example`: `npm run template:seed-fixtures` cần thêm nó vào `.env`
  (`docs/development.md`).

## Hạn chế

- Giới hạn của deployment vẫn chỉ đổi được bằng env và restart; trang người vận hành để sau.
- Space chưa có thiết lập riêng (giờ làm việc theo chi nhánh); thêm được sau bằng một dòng `org_settings` của space.
- Deployment đã đổi `CAI_MEETING_*` hoặc `CAI_APPROVAL_TTL_HOURS` khỏi mặc định phải đặt lại ở Cài đặt › Tổ chức (cảnh báo lúc
  khởi động nhắc việc này).

## Phụ lục: phân loại 182 biến của `.env.example` (trên `e8ee634`)

**Ở lại env, `deployment` (55):** `ANTHROPIC_API_KEY`, `CAI_ADMIN_DATABASE_URL`, `CAI_ALLOWED_ORIGINS`, `CAI_APP_BASE_URL`,
`CAI_BRAVE_SEARCH_API_KEY`, `CAI_CONFIG_DIR`, `CAI_DATABASE_URL`, `CAI_DATA_DIR`, `CAI_DB_APP_PASSWORD`, `CAI_DB_NAME`,
`CAI_DB_PASSWORD`, `CAI_DB_PORT`, `CAI_DB_USER`, `CAI_DEV_IDENTITY`, `CAI_EMAIL_BACKEND`, `CAI_EMAIL_FILE_DIR`,
`CAI_EMAIL_FROM`, `CAI_EMAIL_SES_CONFIGURATION_SET`, `CAI_ENV`, `CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN`,
`CAI_GOOGLE_MCP_SHARED_TOKEN`, `CAI_GOOGLE_SIGNIN_CLIENT_ID`, `CAI_GOOGLE_SIGNIN_CLIENT_SECRET`,
`CAI_GOOGLE_SIGNIN_REDIRECT_URI`, `CAI_HELP_CENTER_URL`, `CAI_KMS_KEY_ID`, `CAI_LOCAL_ENVELOPE_KEY`, `CAI_MCP_DIRECTORY_FILE`,
`CAI_META_MCP_SHARED_TOKEN`, `CAI_MODEL_TPM_LIMITS`, `CAI_PUSH_ALLOWED_HOSTS`, `CAI_SANDBOX_AGENTCORE_INTERPRETER_ID`,
`CAI_SANDBOX_AGENTCORE_REGION`, `CAI_SANDBOX_BACKEND`, `CAI_SANDBOX_IMAGE`, `CAI_SANDBOX_WORKSPACE_DIR`, `CAI_SESSION_SECRET`,
`CAI_STATUS_PAGE_URL`, `CAI_TIKTOK_MCP_SHARED_TOKEN`, `CAI_TRACE_URL_TEMPLATE`, `CAI_TRACING_ENABLED`,
`CAI_TRACING_HIDE_INPUTS`, `CAI_TRACING_HIDE_OUTPUTS`, `CAI_TRUSTED_PROXY_HOPS`, `CAI_VAPID_PRIVATE_KEY`,
`CAI_VAPID_PUBLIC_KEY`, `CAI_VAPID_SUBJECT`, `CAI_WEB_MCP_SHARED_TOKEN`, `CAI_WORKER_COUNT`, `CAI_WORKER_PROCESSES`,
`LANGSMITH_API_KEY`, `LANGSMITH_ENDPOINT`, `LANGSMITH_PROJECT`, `LANGSMITH_WORKSPACE_ID`, `OPENAI_API_KEY`.

**Thành thiết lập của tổ chức, `REMOVED` (5):** `CAI_APPROVAL_TTL_HOURS`, `CAI_MEETING_TIMEZONE`, `CAI_MEETING_WORKDAYS`,
`CAI_MEETING_WORKDAY_END`, `CAI_MEETING_WORKDAY_START`.

**Giới hạn của deployment, `limit` (26):** `CAI_AGENT_MAX_MODEL_STEPS_CEILING`, `CAI_AGENT_MAX_SECONDS_CEILING`,
`CAI_AGENT_MAX_TOKENS_CEILING`, `CAI_COMPUTER_RUN_MAX_MODEL_STEPS`, `CAI_COMPUTER_RUN_MAX_TOKENS`,
`CAI_DISPATCH_MAX_CONCURRENCY`, `CAI_FREE_TIER_MONTHLY_CAP_USD`, `CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER`,
`CAI_MCP_MAX_OUTPUT_CHARS_CEILING`, `CAI_MCP_MAX_RESPONSE_BYTES_CEILING`, `CAI_MCP_TIMEOUT_SECONDS_CEILING`,
`CAI_ORG_DELETION_GRACE_DAYS`, `CAI_ORG_EXPORT_RETENTION_DAYS`, `CAI_ORG_REQUESTS_PER_HOUR`, `CAI_RUN_MAX_MODEL_STEPS`,
`CAI_RUN_MAX_TOKENS`, `CAI_RUN_TREE_MAX_MODEL_STEPS`, `CAI_RUN_TREE_MAX_SECONDS`, `CAI_RUN_TREE_MAX_TOKENS`,
`CAI_SESSION_IDLE_SECONDS`, `CAI_SIGNIN_START_PER_10_MIN`, `CAI_SIGNUP_DAILY_LIMIT`, `CAI_SIGNUP_PER_IP_PER_DAY`,
`CAI_UPLOAD_MAX_BYTES`, `CAI_UPLOAD_MAX_FILES_PER_MESSAGE`, `CAI_WRITES_PER_MINUTE`.

**Tinh chỉnh, `tuning` (65):** `CAI_ANSWER_STREAMING`, `CAI_BUDGET_CACHED_INPUT_WEIGHT`, `CAI_CONTEXT_CHILD_EVIDENCE_CHARS`,
`CAI_CONTEXT_CLEAR_TRIGGER_CHARS`, `CAI_CONTEXT_HISTORY_CHARS`, `CAI_CONTEXT_HISTORY_MESSAGES`, `CAI_CONTEXT_KEEP_TOOL_RESULTS`,
`CAI_DEBATE_MAX_ROUNDS`, `CAI_DELEGATION_MAX_DEPTH`, `CAI_DOCUMENT_TEXT_CONCURRENCY`, `CAI_DOCUMENT_TEXT_TIMEOUT_SECONDS`,
`CAI_HANDED_TASKS_LIMIT`, `CAI_MAX_MEMBER_QUESTIONS`, `CAI_MCP_MAX_OUTPUT_CHARS`, `CAI_MCP_MAX_RESPONSE_BYTES`,
`CAI_MCP_TIMEOUT_SECONDS`, `CAI_MODEL_BACKOFF_SCHEDULE_SECONDS`, `CAI_MODEL_MAX_OUTPUT_TOKENS`, `CAI_MODEL_PROTOCOL`,
`CAI_MODEL_TIMEOUT_SECONDS`, `CAI_MODEL_TRANSIENT_MAX_ATTEMPTS`, `CAI_MODEL_TRANSIENT_MAX_WAIT_SECONDS`,
`CAI_NOTIFY_EMAIL_DELAY_SECONDS`, `CAI_NOTIFY_INTERVAL_SECONDS`, `CAI_NOTIFY_MAX_PER_RUN`, `CAI_NOTIFY_PUSH_DELAY_SECONDS`,
`CAI_OUTBOX_DISPATCH_BATCH`, `CAI_PAGE_DEFAULT_LIMIT`, `CAI_PAGE_MAX_LIMIT`, `CAI_PROVIDER_KEY_CACHE_SECONDS`,
`CAI_REASONING_SUMMARY`, `CAI_REASONING_SUMMARY_MAX_CHARS`, `CAI_RUN_TREE_RESERVE_STEPS`, `CAI_RUN_TREE_RESERVE_TOKENS`,
`CAI_SANDBOX_AGENTCORE_SESSION_TIMEOUT_SECONDS`, `CAI_SANDBOX_CPU`, `CAI_SANDBOX_EXEC_TIMEOUT_SECONDS`,
`CAI_SANDBOX_FILE_RETENTION_HOURS`, `CAI_SANDBOX_IDLE_TTL_SECONDS`, `CAI_SANDBOX_MAX_FILES_PER_RUN`,
`CAI_SANDBOX_MAX_FILE_BYTES`, `CAI_SANDBOX_MAX_OUTPUT_CHARS`, `CAI_SANDBOX_MEMORY_MB`, `CAI_STREAM_BATCH_LIMIT`,
`CAI_STREAM_HEARTBEAT_SECONDS`, `CAI_STREAM_MAX_DURATION_SECONDS`, `CAI_STREAM_POLL_SECONDS`, `CAI_STREAM_RETENTION_SECONDS`,
`CAI_TASK_MESSAGES_PER_RUN`, `CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS`, `CAI_TEMPLATE_SHARED_INSTRUCTIONS_MAX_TOKENS`,
`CAI_TEMPLATE_SKILL_FILE_MAX_BYTES`, `CAI_TEMPLATE_SKILL_MAX_BYTES`, `CAI_TEMPLATE_SKILL_MAX_TOKENS`,
`CAI_UPLOAD_TABLE_PREVIEW_ROWS`, `CAI_WORKER_LEASE_SECONDS`, `CAI_WORKER_MAX_ATTEMPTS`, `CAI_WORKER_POLL_SECONDS`,
`CAI_WORKER_RETRY_BACKOFF_SECONDS`, `VITE_CAI_POLL_INTERVAL_MS`, `VITE_CAI_POLL_MAX_ATTEMPTS`,
`VITE_CAI_STREAM_IDLE_TIMEOUT_MS`, `VITE_CAI_STREAM_RECONNECT_ATTEMPTS`, `VITE_CAI_STREAM_RECONNECT_BASE_MS`,
`VITE_CAI_STREAM_RECONNECT_MAX_MS`.

**Rời `.env.example` (31):**
- Code thôi đọc, `REMOVED`: `GSM_DRIVE_BAO_CAO`, `GSM_DRIVE_CANH_BAO`, `GSM_DRIVE_DIEU_PHOI`, `GSM_DRIVE_DOI_XE`,
  `GSM_DRIVE_KE_HOACH`, `GSM_DRIVE_KY_THUAT`, `GSM_DRIVE_PHUONG_AN`, `GSM_DRIVE_QUY_DINH_CHUNG`, `GSM_DRIVE_ROOT`,
  `GSM_DRIVE_TRAM_SAC`, `CAI_FLEET_DB_MCP_SHARED_TOKEN`, `CAI_DEV_SEED` (Spec 178); `CAI_ORG_ID`.
- `legacy` (Spec 176): `CAI_CORPUS_AUTOLOAD_SECONDS`, `CAI_GOOGLE_CLIENT_ID`, `CAI_GOOGLE_CLIENT_SECRET`,
  `CAI_GOOGLE_INGESTION_REFRESH_TOKEN`, `CAI_OUTLINE_MAX_SECTIONS_PER_CALL`, `CAI_RERANK_CANDIDATES`, `CAI_RERANK_ENABLED`,
  `CAI_RERANK_MIN_SCORE`, `CAI_RERANK_MODEL`, `CAI_RERANK_TIMEOUT_SECONDS`, `CAI_RETRIEVAL_CANDIDATES`, `CAI_RETRIEVAL_MODE`,
  `CAI_RETRIEVAL_RRF_K`, `CAI_TEMPLATE_FULL_CONTEXT_MAX_TOKENS`.
- `test`: `CAI_PEOPLE_FILE` (people file của `npm run template:seed`), `MCP_SERVICEDESK_URL` (fixture test);
  `CAI_WEB_MCP_FAKE` (env riêng của `tools/mcp_web`).
- `tuning`: `CAI_HISTORY_COMPACTION` (công tắc Spec 055, mặc định bật).

105 tên code đọc mà `.env.example` chưa có được xếp loại theo bảng §1 trong PR làm registry; test §2 bảo đảm không sót tên nào.
