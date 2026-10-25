# Chạy platform local

Core chạy theo **Template** (Spec 009): mỗi org là một Template dữ liệu trong `templates/<name>/`, seed vào PostgreSQL rồi DB là nguồn sự thật. `templates/` chứa Template thật `green_sm_fleet` (org `org-green-sm`, người demo tổng hợp ở `configs/environments/local/people-green-sm.yaml`) và Template khởi đầu `starter` của org mới (Spec 089, xem mục "Org mới" bên dưới). Các Template mẫu `_sample` (org `org-sample`), `_sample_b` (org `org-sample-b`), `_sample_debate`, `_sample_files`, `_sample_sandbox` là fixture test của platform ở `backend/tests/fixtures/templates/` (người tổng hợp ở `backend/tests/fixtures/people/people.yaml`), dùng cho pytest và E2E; nội dung GSM v0 đã chuyển sang nhánh `legacy/full-scope`. Cách core hoạt động: [platform core](implementation/platform-core.md).

## Môi trường

- Node.js 24.22.1 (ghi trong `.node-version`), npm 11.x (từ 11.10); đã kiểm tra với npm 11.19.1.
- Python 3.12; đã kiểm tra với 3.12.10. uv 0.13.5 (tối thiểu 0.9.17; đã kiểm tra 0.9.26 và 0.13.5).
- `package-lock.json` tại root cho npm workspace; `backend/uv.lock` cho Python.
- Docker Desktop cho PostgreSQL 17 + pgvector local.

Đây là version khởi tạo để chạy cùng một scaffold, không phải quyết định không được nâng cấp. Thay đổi dependency và lockfile qua PR.

### Cập nhật dependency (chặn rủi ro chuỗi cung ứng)

- Cooldown 7 ngày: npm đọc `min-release-age=7` trong `.npmrc`, uv đọc `exclude-newer = "7 days"` trong `backend/pyproject.toml`, sandbox sinh `infra/sandbox/requirements.txt` với `--exclude-newer "7 days"`. Bản mới hơn 7 ngày bị bỏ qua khi resolve; worm npm/PyPI thường bị phát hiện và gỡ trong khoảng đó.
- Cần bản mới hơn (bản vá bảo mật): kiểm tra advisory và người phát hành rồi thêm ngoại lệ có ngày cụ thể: npm `min-release-age-exclude[]=<tên gói>` trong `.npmrc`, uv `exclude-newer-package` trong `backend/pyproject.toml`. Xoá ngoại lệ khi bản đó đã quá 7 ngày.
- `.npmrc` đặt `ignore-scripts=true`: npm không chạy script install/postinstall của dependency (đường lây của worm Shai-Hulud). `npm run <script>` vẫn chạy; repo không có hook `pre*`/`post*`.
- Cập nhật hàng loạt: `npm update` (giữ major), `uv lock --upgrade --directory backend` sau khi sửa pin trong `pyproject.toml`; chạy `npm audit` và `pip-audit` trước và sau. Lên major tách PR riêng.

## Cài đặt

Chạy từ root repo:

```shell
npm ci
uv sync --directory backend --locked
copy .env.example .env      # rồi điền OPENAI_API_KEY (worker gọi model thật)
```

HTTPX là dependency test cho FastAPI TestClient; Uvicorn chạy ASGI server. `@testing-library/jest-dom` chỉ cung cấp matcher cho Vitest, không cài Jest runner. Không có ESLint, Prettier hoặc Ruff.

## Quick start

```shell
npm run db:up                  # PostgreSQL 17 + pgvector ở cổng 5433 (database cai và cai_test)
npm run db:migrate             # migrate tới head (0021)
npm run dev:all                # org gốc org-green-sm (Template quản trị) + định nghĩa green_sm_fleet + space, rồi chạy cả platform
```

`npm run dev:all` chuẩn bị org gốc `org-green-sm` theo Spec 087 §11 (sửa 19/10/2026): org gốc chỉ chạy Template quản trị (`templates/starter`) với people file `CAI_PEOPLE_FILE` (`.env.example`: `configs/environments/local/people-green-sm.yaml`), bằng `npm run org:create -- --org org-green-sm --name "Green SM" --people <file> --skip-existing --replace-template green_sm_fleet` (org gốc cũ đang chạy GSM được chuyển một lần, GSM ở lại làm định nghĩa; không xóa dữ liệu). Rồi nó seed `templates/green_sm_fleet` làm định nghĩa của org gốc (`--definition-only`) khi file Template đổi. Seed tay (cần `mcp:fleet-db` và DB mock đội xe, xem đoạn Green SM bên dưới): `npm run template:seed -- templates/green_sm_fleet --org org-green-sm --definition-only`.

Sau đó `dev:all` mở space "Ban Quản lý đội xe" (`org-green-sm-ban-quan-ly-doi-xe`) của org-green-sm từ `configs/environments/local/spaces-green-sm.yaml` một lần (`npm run space:open -- <file> --skip-existing`, thêm `--upgrade` khi vừa seed version GSM mới; tắt bằng `CAI_DEV_SPACES=off`, khi đó GSM không chạy ở đâu): mọi việc đội xe chạy trong space. Tổng giám đốc, Quản lý đội xe và Trưởng xưởng không giữ role ở org gốc nên đăng nhập là vào thẳng space; admin ở org gốc quản lý space ở tab Spaces và sửa GSM qua trình sửa Template (bộ chọn Template) hoặc Admin assistant (`template_id`). Space ghim version Template lúc mở: sửa xong admin bấm "Nâng lên vN". Seed bỏ qua org đã có Template khi có `--skip-existing`: sau lần seed đầu, sửa agent qua config editor tạo Template version mới trong DB, không bị file ghi đè. Muốn chủ động tạo version mới từ file (`--force-new-version`), hoặc ghi version hiện hành ra thư mục rỗng:

```shell
npm run template:export -- --org org-green-sm out/green-sm
```

Org gốc còn sở hữu được Template mà chính nó không dùng, để mở space (Spec 087 §5): `npm run template:seed -- <dir> --org
org-green-sm --definition-only` chỉ ghi định nghĩa (không ghim, không dựng, không cần `--people`/`--slots`); tab Spaces
chọn được nó khi mở space, và màn Template sửa nó qua bộ chọn Template ở đầu trang (lưu = version định nghĩa mới, space
đang dùng chỉ đổi khi admin nâng version). Export định nghĩa đó: `npm run template:export -- --org org-green-sm --template
<template_id> <dir>`.

### Org mới từ Template khởi đầu (Spec 089)

Org mới bắt đầu từ `templates/starter`: chỉ có role `org-admin`, admin đầu tiên và trợ lý quản trị (`admin-assistant`, skill
`setting-up-org` dựng Template từ đầu bằng trò chuyện, đọc tài liệu trên Drive bằng tài khoản Google của chính admin). Tạo org
(cần `mcp:google` đang chạy để discover tool `personal_drive_*`, và mục `google-personal` trong danh mục connector):

```shell
npm run org:create -- --org org-acme --name "Acme" --admin user-acme-admin --admin-name "Quản trị Acme" --admin-email admin@acme.example
```

`--admin-email` liên kết email Google của admin để admin đăng nhập bằng Google được ngay. Org đã có Template thì lệnh báo lỗi
(`--skip-existing`: exit 0); lệnh không bao giờ seed đè Template admin đã dựng. Ở `CAI_ENV=local`, `npm run dev:all` tự tạo
org trống `org-new` một lần (admin `user-new-admin` ở `configs/environments/local/people-new-org.yaml`, có ở màn đăng nhập);
tắt bằng `CAI_DEV_NEW_ORG=off`. Đến khi Spec 087 giai đoạn 2 đổi khóa `principals` sang `(org_id, principal_id)`, mỗi
deployment chỉ tạo được một org từ Template khởi đầu (id agent `admin-assistant` là toàn cục); org thứ hai báo lỗi rõ.

Tự đăng ký trên web (Spec 098): khi đăng nhập Google đã cấu hình, tài khoản Google chưa thuộc org nào được đưa tới
`/signup` để tạo org mới từ cùng Template khởi đầu và làm admin (email và `sub` Google liên kết luôn). Tối đa
`CAI_SIGNUP_DAILY_LIMIT` org tự đăng ký mỗi ngày (mặc định 20, giờ Việt Nam, cả deployment; `0` tắt); org tạo bằng
`org:create` không tính. Người dùng cuối vẫn do admin thêm.

Giới hạn tần suất (Spec 112 §7, `0` tắt từng giới hạn): `CAI_SIGNIN_START_PER_10_MIN` (30 lần bắt đầu đăng nhập Google mỗi
10 phút mỗi IP rút gọn), `CAI_SIGNUP_PER_IP_PER_DAY` (3 org tự đăng ký mỗi ngày mỗi IP rút gọn), `CAI_ORG_REQUESTS_PER_HOUR`
(600 request mới mỗi tenant trong 60 phút), `CAI_WRITES_PER_MINUTE` (120 mutation mỗi phút mỗi người, mỗi instance). Test
integration tắt cả bốn mặc định (`tests/integration/conftest.py`); `test_rate_limits.py` bật lại từng cái. E2E giữ mặc định.

Trang Trợ giúp `/help` (Spec 140 §7): `CAI_STATUS_PAGE_URL` (trang trạng thái hệ thống) và `CAI_HELP_CENTER_URL` (trung tâm
trợ giúp ngoài) là tùy chọn, không đặt thì link ẩn; URL tuyệt đối, ngoài local/test phải https. Phiên bản web hiện ở trang
này lấy từ `CAI_BUILD_SHA` lúc build (không có thì `git rev-parse`).

### Template fixture test (`_sample*`) trên DB local

Các Template fixture chỉ dành cho test, nhưng có thể seed vào DB local để thử tính năng platform chưa có trong Template thật:

```shell
npm run mcp:fixture              # terminal riêng: fixture MCP server cho _sample_b (xem mục dưới)
npm run template:seed-fixtures   # seed _sample → org-sample và _sample_b → org-sample-b (people file fixture)
```

`_sample_b` bind một tool MCP (`ticket_lookup`, Spec 012) nên seed/validate cần MCP server truy cập được: `.env.example` đặt `MCP_SERVICEDESK_URL` trỏ fixture MCP server ở cổng 8765 và `CAI_MCP_DIRECTORY_FILE` trỏ danh mục connector local (`configs/environments/local/mcp-directory.yaml`, allowlist server — Spec 016); worker cũng gọi server này khi agent dùng tool. Màn đăng nhập của sản phẩm chỉ liệt kê người GSM; đăng nhập người fixture (`user-sample-*`, `user-b-*`) bằng `X-Dev-User` qua API, hoặc chạy web với `VITE_CAI_TEST_PERSONAS=1` (như E2E) để danh sách có thêm người fixture.

Corpus `service-handbook` (`indexed`) của `_sample_b` cần ingest trước khi truy xuất: `npm run google:ingest -- --org org-sample-b --corpus service-handbook` (nguồn `fixture_file` nằm trong Template, không cần Google; cần `OPENAI_API_KEY` để embed). Corpus `full_context` không cần ingest.

Ba terminal (các lệnh đọc `.env` qua `uv run --env-file`):

```shell
npm run dev:all      # một lệnh: mcp:fixture + mcp:google (khi có CAI_GOOGLE_MCP_SHARED_TOKEN và một chế độ: CAI_GOOGLE_MCP_CLIENT_ID / CAI_GOOGLE_SA_KEY_FILE / CAI_GOOGLE_MCP_FAKE=1) + dev:api + CAI_WORKER_COUNT × dev:worker (Spec 029; mặc định 2 ở CAI_ENV=local, log [worker-1], [worker-2]…) + dev:web; Ctrl+C dừng tất cả (`-- --no-mcp`, `-- --no-google` để bỏ). Trước khi chạy, dev:all tự chuẩn bị (mỗi bước nhanh khi không có gì để làm): dừng tiến trình dev còn sót của phiên trước (chỉ tiến trình có command line của repo: uvicorn API, Vite, MCP server của repo, worker), `db:up` + `db:migrate`, dựng DB mock đội xe lần đầu nếu chưa có, và seed Template trong `CAI_DEV_SEED` khi file Template đổi so với lần dev:all seed trước (`.local/dev/seeded.json`; org đã có Template thì tạo version mới — sửa trên UI được giữ tới khi file Template đổi). `-- --dry-run` in việc sẽ làm mà không làm; `-- --no-prepare`, `-- --no-cleanup`, `-- --no-seed` để bỏ từng phần
# hoặc chạy từng tiến trình trong terminal riêng:
npm run dev:api      # FastAPI, http://127.0.0.1:8000 (Swagger /docs)
npm run dev:worker   # một worker: queue, run, routine scheduler, outbox dispatcher (chạy thêm terminal để có nhiều worker)
npm run dev:web      # Vite, http://127.0.0.1:5173
```

Telegram gateway (Spec 027) là legacy từ 16/10/2026: đã tháo khỏi app (không route API, không trang web, không script dev), code còn ở `backend/gateways/telegram/` để tham khảo.

Agent Green SM lấy dữ liệu động qua connector `fleet-db` (`mcp:fleet-db`, Spec 028/033) từ DB mock đội xe — dựng một lần bằng `npm run fleet:db:setup && npm run fleet:db:verify` (xem [tools/fleet_db/README.md](../tools/fleet_db/README.md)), đặt `CAI_FLEET_DB_MCP_SHARED_TOKEN` (`npm run dev:all` tự dâng server này khi có token); cron `npm run fleet:db:shift-cron` tự dời ngày tình huống về hôm nay mỗi ngày (03:30 giờ VN, đổi bằng `CAI_FLEET_DB_SHIFT_AT`); Template bind `sandbox_run` nên cần sandbox bật (mặc định ở `CAI_ENV=local`).

Gọi thử bằng nhận diện tạm (`X-Dev-User`, xem mục dưới), ví dụ trưởng vận hành của Template fixture `_sample` (đã seed bằng `template:seed-fixtures`) chat với orchestrator:

```powershell
$h = @{ "X-Dev-User" = "user-sample-manager"; "Idempotency-Key" = [guid]::NewGuid().ToString() }
$c = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/conversations -Headers $h -ContentType application/json -Body '{"target_agent_id":"sample-orchestrator"}'
$h["Idempotency-Key"] = [guid]::NewGuid().ToString()
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/conversations/$($c.conversation_id)/messages" -Headers $h -ContentType application/json -Body '{"text":"Phân tích đơn xuất trễ ở kho-a tuần này.","target_agent_id":"sample-orchestrator"}'
```

Worker chạy orchestrator, giao song song hai specialist, rồi dừng ở `waiting_human` với proposal có ứng viên người nhận theo role. Đọc approval qua `GET /api/v1/approvals/{proposal_id}` (ID từ RunView/notification), duyệt bằng `POST .../decisions`; worker áp dụng effect tạo task + notification cho người được chọn. Với `_sample_b` (`user-b-desk-head` → `desk-orchestrator`), orchestrator hỏi "có điều tra không?" trước khi giao việc, và `triage-lead` có thể giao việc cho kỹ thuật viên; người nhận gửi kết quả qua `POST /api/v1/tasks/{id}/result`.

**Frontend (Spec 011):** màn đăng nhập liệt kê người mẫu của `configs/environments/local/people-green-sm.yaml` (`user-fleet-*`, `apps/web/src/api/identities.ts`); người của Template fixture test (`backend/tests/fixtures/people/people.yaml`, gồm tài khoản không role `user-sample-no-role`, `user-b-no-role`) chỉ thêm vào khi chạy Vitest hoặc E2E (`VITE_CAI_TEST_PERSONAS=1`, `apps/web/src/api/testPersonas.ts`); các trang Không gian làm việc, Nhiệm vụ, Thành viên (gồm hồ sơ và cấu hình agent) đọc API thật. Chi tiết: [platform-core §13](implementation/platform-core.md#13-frontend-spec-011).

## Fixture MCP server (Spec 012)

`tools/mcp_fixture/servicedesk_server.py` là MCP server tất định (Streamable HTTP, dữ liệu bàn dịch vụ tổng hợp, chỉ lắng nghe loopback) dùng cho `_sample_b`, test và E2E:

```shell
npm run mcp:fixture    # = uv run --directory backend python ../tools/mcp_fixture/servicedesk_server.py --port 8765
```

Endpoint `http://127.0.0.1:8765/mcp`. Tool: `lookup_ticket`, `search_tickets` (chỉ đọc), `close_ticket` (tự khai `destructiveHint`, để test bind bị từ chối), `slow_lookup`/`bulk_export` (test timeout và trần kích thước), tool ghi `update_ticket_status`/`slow_update_ticket` (Spec 022, dữ liệu trong bộ nhớ; `_sample_b` gọi qua effect đã duyệt, mục danh mục `servicedesk` cần `allow_write: true`). Biến liên quan trong `.env.example`: `CAI_MCP_DIRECTORY_FILE` (danh mục connector = allowlist origin; không đặt = không server nào; thay `CAI_MCP_ALLOWED_SERVERS` cũ), `MCP_SERVICEDESK_URL` (URL mà `_sample_b` tham chiếu bằng `env:`), `CAI_MCP_TIMEOUT_SECONDS`, `CAI_MCP_MAX_RESPONSE_BYTES`, `CAI_MCP_MAX_OUTPUT_CHARS` (và trần `CAI_MCP_*_CEILING` cho giới hạn theo mục danh mục, Spec 022). `http://` chỉ được nhận cho localhost khi `CAI_ENV=local|test`. Kiểm Template mà không ghi DB: `npm run template:validate -- backend/tests/fixtures/templates/_sample_b`. pytest tự chạy fixture trên cổng trống (`backend/tests/conftest.py`), không cần lệnh trên; E2E tự chạy ở cổng `CAI_E2E_MCP_PORT` (mặc định 8765). Chi tiết gate: [platform-core §14](implementation/platform-core.md#14-tool-connector-mcp-chỉ-đọc-spec-012-m1).

## MCP server Google Drive/Sheets và trang Kết nối (Spec 016, Spec 018)

`tools/mcp_google/server.py`: MCP server chỉ đọc (`drive_search`, `drive_read`, `sheets_read`), Streamable HTTP, chỉ loopback, cổng 8766. Mọi request phải có bearer token chia sẻ `CAI_GOOGLE_MCP_SHARED_TOKEN` (cùng giá trị ở `.env` của cAI, danh mục local khai `auth_ref: env:CAI_GOOGLE_MCP_SHARED_TOKEN`); cAI gửi org trong header `X-Cai-Org-Id`.

```shell
npm run mcp:google -- --fake   # dữ liệu tổng hợp + OAuth giả (trang "đồng ý" của chính server), không gọi Google
npm run mcp:google             # mặc định OAuth của org: cần OAuth client + khóa mã hóa (xem guide); hoặc service account nếu chỉ đặt CAI_GOOGLE_SA_KEY_FILE
```

Biến của server (`CAI_GOOGLE_MCP_AUTH`, `CAI_GOOGLE_MCP_CLIENT_ID`, `CAI_GOOGLE_MCP_CLIENT_SECRET`, `CAI_GOOGLE_MCP_STORE_KEY`, `CAI_GOOGLE_MCP_REDIRECT_URI`, `CAI_GOOGLE_MCP_RETURN_URL`, `CAI_GOOGLE_MCP_STORE_FILE`, `CAI_GOOGLE_SA_KEY_FILE`, `CAI_GOOGLE_MCP_FAKE`) đặt trong shell hoặc file env riêng của server `.local/mcp_google/server.env` (gitignored, server tự đọc); server không đọc `.env` của cAI để client secret/khóa không đi qua cAI. `npm run dev:all` lấy token chia sẻ từ shell, file đó hoặc `.env`. Tạo OAuth client (External, Testing): [google-drive-mcp-setup](guides/google-drive-mcp-setup.md).

Kết nối: đăng nhập `user-fleet-admin` (`org-admin` của org-green-sm, có `connector.manage`; E2E/fixture: `user-b-admin`, `user-sample-admin`) → mục **Kết nối** → **Google Drive và Sheets** → **Kết nối** → đọc cảnh báo tài khoản dùng chung → **Tiếp tục đăng nhập** → màn đăng nhập Google (chế độ fake: trang "Cho phép" của server) → quay về trang Kết nối, "Đã kết nối với <email>" → xác nhận danh sách tool. Người giám sát agent gắn tool ở **Thành viên** → hồ sơ agent → tab **Cấu hình**. Chỉ `local`/`test`/`demo`. Chi tiết: [platform core §18](implementation/platform-core.md#18-google-drivesheets-qua-mcp-và-danh-mục-connector-spec-016). pytest tự chạy server fake trên cổng trống (token chia sẻ ngẫu nhiên của phiên test); E2E chạy ở cổng `CAI_E2E_GOOGLE_PORT` (mặc định 8766), token ngẫu nhiên mỗi lần chạy, trang trả về theo `CAI_E2E_WEB_PORT`.

Corpus Drive chưa nạp tự nạp trong worker (Spec 093 §3): worker leader mỗi `CAI_CORPUS_AUTOLOAD_SECONDS` giây (mặc định `60`, `0` = tắt) nạp corpus mới (mở/nâng space, version Template mới) và corpus lỗi vì Google chưa kết nối khi tài khoản Google của org gốc đã `connected` (lỗi khác thử lại sau 15 phút). Corpus đã sẵn sàng không đồng bộ lại; bản sửa trên Drive vẫn cần **Làm mới corpus**. Trạng thái tài liệu của space hiện ở **Quản trị › Spaces** (ô **Tài liệu**) và mục **Cần chú ý** của **Tổng quan**.

## MCP server tìm và đọc web (Spec 124)

`tools/mcp_web/server.py`: `web_search` (Brave Search API) và `web_fetch` (đọc trang/PDF công khai, chặn địa chỉ nội bộ kể cả qua chuyển hướng, trần 2 MB và 15 giây), chỉ đọc, cổng 8773, bearer chia sẻ `CAI_WEB_MCP_SHARED_TOKEN` (danh mục local: mục `web`).

```shell
npm run mcp:web -- --fake   # kết quả tìm và trang tổng hợp (tools/mcp_web/fixtures/web.json), không gọi mạng
npm run mcp:web             # Brave thật khi có CAI_BRAVE_SEARCH_API_KEY; không có khóa thì web_search báo thiếu khóa
```

Có `CAI_WEB_MCP_SHARED_TOKEN` trong `.env` thì `npm run dev:all` chạy thêm server này (`CAI_WEB_MCP_FAKE=1` cho dữ liệu tổng hợp). Bật: admin → Cài đặt › Kết nối → **Tìm và đọc web** → **Kết nối** → xác nhận hai tool; gắn tool cho agent ở cấu hình agent. E2E chạy server fake ở cổng `CAI_E2E_WEB_MCP_PORT` (mặc định 8773).

## API và nhận diện tạm

Route của `/api/v1` đã nối persistence + policy sinh từ Template; danh sách route xem [Spec 009 §10](specs/009-platform-core.md) và `contracts/openapi.json`. Org chưa có Template hiện hành bị từ chối với HTTP 409 `template_not_configured`; không có policy/agent file-based.

`CAI_ENV` là **bắt buộc** (`local | test | demo | production`, không có mặc định): thiếu hoặc sai thì API (`create_app()`) và worker (`RunnerSettings.from_env()`) từ chối khởi động. `.env.example` đặt `local`; pytest đặt `test` qua `backend/tests/conftest.py`; E2E (`tools/e2e/start-backend.mjs`) đặt `test` cho API và worker; compose production đặt `production` tường minh. API chạy bằng app factory: `uvicorn --factory api.main:create_app` (`npm run dev:api`, `Dockerfile.api`).

SSO chưa có (T05) nên local dùng **nhận diện tạm**: header `X-Dev-User`, chỉ hoạt động khi `CAI_DEV_IDENTITY=1` và `CAI_ENV` là `local`, `test` hoặc `demo`. Bật nhận diện tạm với `CAI_ENV=production` thì `create_app()` từ chối khởi động. Config editor (lưu trực tiếp) cũng chỉ chạy ở `local`/`test`/`demo`. `demo` dành cho deployment dùng thử có demo login: **bắt buộc đặt sau access gate** (Cloudflare Access hoặc basic auth), vì header `X-Dev-User` ai cũng tự khai được. Đây chỉ là bước authentication giả; authorize, approval, gate và audit phía sau vẫn chạy thật. **Xóa `backend/api/dev_identity.py` khi có SSO.**

`/api/health` chỉ xác nhận API process sống; không xác nhận PostgreSQL, OpenAI hoặc nguồn Google sẵn sàng. Vite proxy chuyển `/api` sang FastAPI nên chưa cần mở CORS; không đưa secret vào biến `VITE_*`.

- Model: `configs/models.json` (catalog model và pin embedding của platform).
- Agent, role, quyền, corpus, tool binding, effect, rule, trigger: file trong `templates/<name>/` (xem platform core).
- Người demo gắn vào role qua people file: local là `configs/environments/local/people-green-sm.yaml` (người của org-green-sm); Template fixture test dùng `backend/tests/fixtures/people/people.yaml`; môi trường thật đặt file ngoài git và trỏ `CAI_PEOPLE_FILE`.
- Thông số vận hành đọc từ `.env` (bảng đầy đủ trong platform core). `GET /api/v1/stream` là SSE; worker gán `delivery_seq` cho event đã commit mỗi lượt, nên **phải chạy worker thì stream mới có event**.

## Tracing LangSmith (Spec 038)

Mặc định tắt (`CAI_TRACING_ENABLED=false`): không gửi gì ra ngoài. Bật ở máy local (chỉ `CAI_ENV` `local`/`test`/`demo`, dữ liệu mock):

1. Tạo API key trong LangSmith (region US) rồi đặt vào `.env`. Không commit, không in ra:

   ```shell
   CAI_TRACING_ENABLED=true
   LANGSMITH_API_KEY=<key>
   # tùy chọn: LANGSMITH_PROJECT (mặc định cai-local), LANGSMITH_ENDPOINT (mặc định https://api.smith.langchain.com)
   # link "Mở trace" trên dashboard Quản trị (org/project id lấy từ URL project trên LangSmith):
   CAI_TRACE_URL_TEMPLATE=https://smith.langchain.com/o/<org-id>/projects/p/<project-id>/r/{trace_id}?poll=true
   ```

2. Khởi động lại API và worker (`npm run dev:all`). Thiếu key thì cả hai từ chối khởi động. Mỗi yêu cầu chat là một trace trong project `cai-local`; agent con nằm dưới span `delegation:<key>`.
3. Khi tracing bật, nhật ký gọi tool của fleet-db (`.local/observations/fleet_db_calls.jsonl`) tự tắt; args/kết quả tool xem trong trace.

Lỗi gửi trace chỉ log ở worker (`cai.tracing`), không làm hỏng run. Chi tiết: [platform core §31](implementation/platform-core.md#31-tracing-cây-run-lên-langsmith-spec-038).

## Kiểm tra

```shell
npm run build
npm test
npm run test:api        # tests/unit, không cần DB; song song bằng pytest-xdist
npm run test:db         # tests/integration trên cai_test_gw0… (mỗi worker xdist một DB; cần npm run db:up)
uv run --directory backend python -m api.export_contracts --check
npx playwright install chromium
npm run test:e2e
npm run test:e2e:all   # E2E thường (chia theo file) + bốn project hành trình, song song trên nhiều stack E2E
npm run test:full      # full suite trước merge: build, Vitest, unit, DB, rồi test:e2e:all; bảng thời gian ở cuối
npm run goal:check     # chỉ các test gắn mã check của plan production, rồi gộp scorecard
npm run test:load      # kiểm tải A7 (Spec 150); cần PostgreSQL max_connections ≥ 300
```

### Goal check (plan production 21/10/2026)

Test chứng minh một check của scorecard production gắn mã check: pytest `@pytest.mark.goal("B1")` (`backend/tests/goal_plugin.py`), Playwright tag `@goal:J1` trong tên test hoặc `{ tag: '@goal:J1' }`. Danh mục mã ở `tools/goal/checks.json`; mã lạ làm runner exit 1. Tính năng north star "this round" (check H2) gắn thêm tag `@ns:<ID>` vào test trình duyệt của nó (ví dụ `{ tag: ['@goal:H2', '@ns:RT-2'] }`); danh sách ID và quyết định ở `tools/goal/north-star.json` (bản sao của bản đồ north star), H2 xanh khi mọi tính năng "this round" có test pass, và scorecard có bảng riêng theo từng tính năng. `npm run goal:check` chạy các test đó (E2E gồm cả bộ failover `playwright.failover.config.ts`) rồi ghi `.local/goal/report.json` và `.local/goal/scorecard.md` (`-- --suites pytest` chỉ pytest, `-- --strict` exit 1 khi có check đỏ). CI không chạy lại test: các bước test ghi report (`--goal-report=<file>` cho pytest, reporter `json` cho Playwright) rồi `node tools/goal/run.mjs --from-reports --strict` gộp lại.

`test:api`/`test:db` chạy `pytest -n auto --dist loadfile` (Spec 030): số worker theo số CPU, tối đa 8 cho unit và 6 cho integration (`backend/tests/conftest.py`; integration đỉnh chừng 8 kết nối PostgreSQL mỗi worker); đặt `PYTEST_XDIST_AUTO_NUM_WORKERS` để đổi, thêm `-n 0` để chạy một process (ví dụ `npm run test:db -- -n 0`). Integration dùng một database riêng mỗi worker, tên `<database của CAI_TEST_DATABASE_URL>_gw0`, `_gw1`…, tự tạo nếu chưa có và dựng lại schema mỗi phiên; chạy một process thì dùng đúng database của URL. Chạy một file khi đang sửa: `uv run --directory backend pytest tests/integration/test_queue.py`. Tìm test chậm: thêm `--durations=30` (ví dụ `npm run test:db -- --durations=30`).

### Kiểm tải A7 (Spec 150)

`npm run test:load` dựng DB `cai_load` (migrate head, seed N org từ Template fixture `_sample`), chạy API (uvicorn
`--api-processes` process) và worker như production (supervisor, `CAI_WORKER_PROCESSES`), rồi tạo tải như N org đang mở app
cùng lúc với R yêu cầu agent đang chạy: lời gọi của mỗi trang ghi bằng trình duyệt trên bản build production, mỗi người
một client HTTP như một trình duyệt, theo SSE như web app. Kết quả ở `.local/load/report.md` và `report.json`, log
API/worker ở `.local/load/*.log`; exit 1 khi không đạt. Mặc định `--orgs 100 --runs 20 --duration 300 --warmup 60
--api-processes 2`; model scripted giữ runner `--turn-seconds` giây mỗi lượt (không gọi model thật). DB qua
`CAI_LOAD_DATABASE_URL` (tên DB phải kết thúc bằng `_load`, mặc định `cai_load` trên cổng 5433). 100 org với 20 run dùng
khoảng 150–230 kết nối PostgreSQL nên cần `max_connections` ≥ 300 (PostgreSQL compose dev mặc định 100). Báo cáo có tiêu
chí "số đo tin được" (độ trễ vòng sự kiện của chính bộ tạo tải): không đạt thì số đo không dùng được, không phải API chậm.
Máy local chạy chung PostgreSQL, API, worker và bộ tạo tải nên kết quả bi quan hơn AWS; kết quả và cỡ AWS ở Spec 150 §7.

Lời gọi của mỗi trang (`PAGES`, `WATCH`, `AFTER_RUN` trong `tools/load/run.py`) phải khớp web app: ghi lại sau mỗi thay đổi
cách web gọi API, rồi sửa các bộ đó theo số in ra.

```shell
npm run test:load -- --orgs 3 --serve                # DB + API :8100 + worker, giữ tới Ctrl-C
VITE_CAI_TEST_PERSONAS=1 npm run build && CAI_API_PROXY=http://127.0.0.1:8100 npm run preview -w apps/web
node tools/load/record-pages.mjs                     # lời gọi theo trang → .local/load/pages.json
```

### Eval agent (Spec 123)

```shell
npm run eval                                         # 14 ca, model scripted, stack eval riêng; mọi ca phải đạt
npm run eval -- --suite injection                    # một bộ; --case <bộ>/<ca> cho một ca
npm run eval -- --live --provider anthropic          # model thật: cần OPENAI_API_KEY (worker, judge) và ANTHROPIC_API_KEY
npm run eval:compare -- .local/evals/latest-live-model-specialist.json .local/evals/latest-live-model-claude-sonnet.json
```

Bộ ca ở `evals/suites/`, cấu hình (judge ghim, số lần chạy, dung sai) ở `evals/config.json`. Stack eval là backend E2E
trên DB `cai_eval_e2e` và cổng lệch 100 (API 8100), nên chạy cùng lúc với E2E được; log ở `.local/evals/stack/backend.log`,
kết quả ở `.local/evals/latest-<chế độ>.json`. Chi tiết, định dạng ca và cổng: [Spec 123](specs/123-agent-evals.md).

### Báo cáo usage để đặt ngân sách (Spec 036)

```shell
npm run usage:report -- --org org-sample                     # bảng theo agent và theo cây
npm run usage:report -- --org org-sample --since 2026-01-01 --json
```

Chỉ đọc (`CAI_DATABASE_URL` trong `.env`). In p50/p95/max của lượt model, token (vào + ra) và thời gian chạy theo agent
(một run) và theo cây, số run hết ngân sách / kết quả một phần / `failed`, và trần gợi ý = max(⌈1,5 × p95⌉, max của run
thành công đầy đủ). Operator tự đặt `CAI_RUN_*` trong `.env`, thiết lập org (trang Cài đặt) hoặc `budget` của agent trong
Template. Run tạo trước migration 0030 không có số liệu.

Build gồm TypeScript type check. Đổi contract API thì chạy `uv run --directory backend python -m api.export_contracts` rồi `npm run gen:types --workspace @cai/web`.

### E2E (Spec 011 §5)

`npm run test:e2e` chạy Playwright với hai `webServer` trong `playwright.config.ts`, tự bật và tự dừng khi xong:

1. `node tools/e2e/start-backend.mjs`: chạy fixture MCP server (cổng `CAI_E2E_MCP_PORT`, mặc định **8765**; `_sample_b` bind tool MCP nên seed cần server) MCP server Google chế độ fake (cổng `CAI_E2E_GOOGLE_PORT`, mặc định **8766**) và Google giả cho đăng nhập bằng Google (`tools/e2e/fake_google_signin.py`, cổng `CAI_E2E_SIGNIN_PORT`, mặc định **8768**; API đặt `CAI_GOOGLE_SIGNIN_FAKE_URL`, chỉ nhận khi `CAI_ENV=test` và địa chỉ loopback, nên nút "Đăng nhập bằng Google" chạy đúng luồng Spec 057/098 mà không gọi Google; client secret và session secret ngẫu nhiên mỗi lần chạy), ghi danh mục connector của E2E ra `.local/e2e/mcp-directory.yaml`, dựng database **riêng** cho E2E (`tools/e2e/prepare_db.py`: tạo DB nếu chưa có, xóa sạch schema `public`, migrate head, seed Template fixture test `_sample` + `_sample_b` + `_sample_debate` từ `backend/tests/fixtures/templates/` với people file fixture `backend/tests/fixtures/people/people.yaml`), rồi chạy API (cổng `CAI_E2E_API_PORT`, mặc định **8000**) và worker. Mỗi lần chạy DB được dựng lại từ đầu. Script từ chối database có tên không kết thúc bằng `_e2e` để không bao giờ xóa DB dev/test.
2. Vite của `apps/web` ở cổng `CAI_E2E_WEB_PORT` (mặc định **5173**, `--strictPort`), proxy `/api` sang cổng API E2E qua `CAI_API_PROXY` (`playwright.config.ts` đặt, `vite.config.ts` đọc); `VITE_CAI_TEST_PERSONAS=1` để màn đăng nhập có người của Template fixture test.

Cổng đổi được qua env khi cần chạy E2E song song với môi trường dev đang giữ cổng mặc định (mặc định giữ nguyên): `CAI_E2E_API_PORT` (8000), `CAI_E2E_WEB_PORT` (5173), `CAI_E2E_MCP_PORT` (8765), `CAI_E2E_GOOGLE_PORT` (8766), `CAI_E2E_SIGNIN_PORT` (8768); DB qua `CAI_E2E_DATABASE_URL` (tên phải kết thúc bằng `_e2e`). `tests/e2e/support/workspace.ts` gọi API trực tiếp theo cùng `CAI_E2E_API_PORT`. Ví dụ khi các cổng mặc định đang bận (PowerShell): `$env:CAI_E2E_API_PORT='8100'; $env:CAI_E2E_WEB_PORT='5273'; $env:CAI_E2E_MCP_PORT='8865'; $env:CAI_E2E_GOOGLE_PORT='8866'; $env:CAI_E2E_SIGNIN_PORT='8868'; npm run test:e2e`.

`npm run test:e2e:failover` (Spec 120 §6, `playwright.failover.config.ts`, test trong `tests/e2e-failover/`): cùng backend
nhưng worker dùng model thật trỏ provider giả trên loopback (`tools/e2e/fake_providers.py`, cổng `CAI_E2E_PROVIDER_PORT`,
mặc định **8767**): OpenAI từ chối khóa (`CAI_E2E_FAKE_OPENAI=down`: trả 503), Anthropic trả lời, nên mọi lượt chạy trên
model dự phòng. Cùng bộ chạy test khóa API riêng của org (Spec 121, `provider-keys.spec.ts`): provider giả nhận
khóa `sk-fixture-good…`/`sk-ant-fixture-good…`, từ chối khóa khác và ghi 4 ký tự cuối của khóa mỗi request; API
và worker dùng chung một `CAI_LOCAL_ENVELOPE_KEY` ngẫu nhiên. Chromium cài sẵn khác phiên bản Playwright (container cloud): đặt
`PLAYWRIGHT_CHROMIUM_EXECUTABLE=/opt/pw-browsers/chromium`.

`npm run test:e2e:perf` (Spec 140 D16, check E5, `playwright.perf.config.ts`, test trong `tests/e2e-perf/`): cùng backend,
nhưng web là bản build production (`npm run build --workspace @cai/web` rồi `vite preview` ở cổng `CAI_E2E_PREVIEW_PORT`,
mặc định **4173**, proxy `/api` như dev server). Kiểm ngân sách JS (ban đầu ≤ 300 KB gzip, mỗi chunk tải muộn ≤ 120 KB)
và Core Web Vitals p75 (LCP ≤ 2,5 s, INP ≤ 200 ms, CLS ≤ 0,1) với CPU chậm như điện thoại tầm trung: hệ số tính theo
máy chạy test (BenchmarkIndex của Lighthouse / 475, tối đa 4× như desktop mạnh, nhỏ hơn trên máy yếu hơn; Spec 140 §10),
`CAI_PERF_CPU_SLOWDOWN` ghi đè; `CAI_PERF_RUNS` đổi số lần mở mỗi trang (mặc định 5). Bộ này chạy vài phút; số đo và
hệ số đã dùng in ra log và nằm trong annotation của report. Chạy riêng, không song song với test khác.

`npm run test:e2e:journeys` (check E2 của plan production, `tools/e2e/journeys.mjs`, `playwright.journeys.config.ts`):
chạy các test hành trình gắn `@goal:J<n>` ở bốn project, tiếng Việt và tiếng Anh trên desktop (Desktop Chrome) và điện
thoại (Pixel 7, 412 px, thanh bên là drawer): `vi-desktop`, `en-desktop`, `vi-phone`, `en-phone`. Mỗi project một lần
Playwright riêng, nên mỗi lần dựng DB E2E mới (hành trình ghi dữ liệu và đếm số lần gọi tool). Report JSON ở
`.local/journeys/playwright-journeys-<project>.json`, log từng project ở `.local/journeys/journeys-<project>.log`, trace và
ảnh của test hỏng ở `.local/journeys/results-journeys-<project>/`. Các project chạy song song, mỗi project một stack E2E
riêng (xem "E2E song song" bên dưới); `-- --jobs 1` chạy lần lượt.
`-- --projects en-desktop,vi-phone` chạy một số project; `-- tests/e2e/mcp-tool.spec.ts` chỉ một file; sửa một spec
thì chạy thẳng `npx playwright test -c playwright.journeys.config.ts --project=en-phone tests/e2e/mcp-tool.spec.ts`.
Spec hành trình import `test`, `expect` từ `tests/e2e/support/journey.ts` thay cho `@playwright/test`:

- chữ giao diện viết bằng tiếng Việt đúng như trong `apps/web/src/i18n/locales/vi.ts`, bọc trong `t('Đăng xuất')`
  (`t('Tài khoản: {{name}}', { name })` thế giá trị; có `count` thì chọn số ít/số nhiều). Project tiếng Anh tra ra chữ
  của `en.ts` (chữ màn Template tra `templateEditor/en.ts`); chữ có nhiều bản tiếng Anh thì dùng `tKey('admin.spaces.open')`,
  chữ có phần thay đổi thì `tPattern('Đã nhập Template {{name}} v{{version}}.', { version: 1 })`. Chữ không có trong
  catalog làm test hỏng ngay, nên chữ cứng trong component (chưa dịch) lộ ra ở project tiếng Anh. Dữ liệu (tên agent,
  tin của model scripted, tên Template) giữ nguyên; dữ liệu có bản theo ngôn ngữ thì `inLanguage({ vi, en })`;
- trước khi bấm mục của thanh bên (điều hướng, agent, nút tài khoản) gọi `openNav(page)`: trên điện thoại mở drawer,
  desktop không làm gì; `closeNav(page)` đóng lại. Helper chung (`support/workspace.ts`, `support/ux.ts`) đã làm vậy;
- trang tạo tay từ `browser.newContext()` không qua fixture: gọi `applyLanguage(page)` trước khi mở trang;
- hành trình có bản riêng cho một cỡ màn hình (luồng chuột và panel cạnh hội thoại, hay luồng chạm tự đặt viewport điện
  thoại): tag `@desktop-only` hoặc `@phone-only`, project cỡ kia bỏ qua test đó.

Project mặc định của `playwright.config.ts` không đặt ngôn ngữ, nên cùng spec chạy trong `npm run test:e2e` như cũ
(tiếng Việt, desktop). `npm run goal:check` chạy cả bộ này (suite `journeys`) và chấm E2 theo từng ô hành trình ×
project: xanh khi mọi ô có test pass.

**E2E song song** (`tools/e2e/pool.mjs`, dùng bởi `test:e2e:journeys` và `test:e2e:all`): mỗi lần Playwright chạy trên
một stack E2E riêng như `npm run test:e2e` một mình (một worker, DB dựng lại, backend và web do `webServer` bật rồi
tắt), chỉ khác chỗ: DB `cai_s<n>_e2e`, khối cổng từ 21000 (mọi biến `CAI_E2E_*_PORT`, kể cả `CAI_E2E_COMPUTER_SITE_PORT`
của site fixture máy tính agent; kịch bản model được chép với cổng đó), thư mục trạng thái `<out>/stack-<lần chạy>` (log
backend, khóa phiên, kho file `data/`) và cache Vite riêng (`CAI_VITE_CACHE_DIR`, `.local/e2e-pool/vite-s<n>`). Số stack
cùng lúc mặc định một stack mỗi 3 luồng CPU, tối đa 4 (`--jobs N`). `npm run test:e2e:all` chia các file của E2E thường
thành `--shards N` phần (mặc định bằng số stack) theo thời gian từng file ở `tools/e2e/durations.json` (file mới ước
theo số test; `-- --write-durations` ghi lại từ lần chạy vừa xong, `-- --dry-run` in cách chia), rồi chạy các phần đó
trước, bốn project hành trình sau, cùng một hàng chờ. Report ở `.local/e2e-all/`: `playwright-e2e-<n>.json` và
`playwright-journeys-<project>.json`; cuối lần chạy in kết quả và test hỏng của từng phần. Một stack dùng chừng 2–3
luồng CPU và 15 kết nối Postgres khi chạy. Spec gọi API hay server fake phải lấy cổng từ biến `CAI_E2E_*_PORT`: cổng
viết cứng (`'http://127.0.0.1:8000…'`) trên pool sẽ trúng app dev local thay vì stack, nên pool dừng trước khi chạy nếu
thấy URL loopback có cổng viết cứng trong `tests/e2e`.

Yêu cầu: PostgreSQL compose local đang chạy (`npm run db:up`), cổng 8000/5173/8765/8766/8768 (thêm 8767 khi chạy `test:e2e:failover`; hoặc cổng đã đổi) trống (dừng cả `mcp:fixture`/`mcp:google` nếu đang chạy) (dừng các terminal `dev:api`/`dev:worker`/`dev:web` trước), Chromium của Playwright (`npx playwright install chromium`). Không cần `.env` hay `OPENAI_API_KEY`.

| Biến (do `start-backend.mjs` đặt) | Giá trị E2E |
| --- | --- |
| `CAI_ENV` | `test` |
| `CAI_DEV_IDENTITY` | `1` (đăng nhập bằng người mẫu, header `X-Dev-User`) |
| `CAI_DATABASE_URL` | `CAI_E2E_DATABASE_URL` nếu có, mặc định `postgresql://cai:cai-local-only@127.0.0.1:5433/cai_e2e` |
| `CAI_MODEL_PROVIDER` / `CAI_MODEL_SCRIPT` | `scripted` / `tests/e2e/model-scripts` |
| `CAI_WORKER_POLL_SECONDS` | `0.2` (`CAI_E2E_WORKER_POLL_SECONDS` để đổi) |
| `MCP_SERVICEDESK_URL` | fixture MCP server của E2E: `http://127.0.0.1:<CAI_E2E_MCP_PORT>/mcp` |
| `CAI_MCP_DIRECTORY_FILE` | `.local/e2e/mcp-directory.yaml` do script ghi: `servicedesk` (cổng MCP E2E) và `google-workspace` (cổng Google E2E, server fake `CAI_GOOGLE_MCP_AUTH=fake` với OAuth giả, `auth_ref: env:CAI_GOOGLE_MCP_SHARED_TOKEN` + `org_oauth: true`; token ngẫu nhiên mỗi lần chạy) |
| `CAI_SESSION_SECRET` | ngẫu nhiên mỗi lần chạy, ghi `.local/e2e/session-secret` để `tools/e2e/seed_session.py` chèn phiên Google cho test phiên đăng nhập (Spec 112, E2E không có đăng nhập Google thật) |
| Thông số vận hành khác | giá trị khởi điểm trong `.env.example`; `OPENAI_API_KEY` bị xóa khỏi môi trường API/worker |

**Model scripted** (`backend/harness/runtime/scripted_model.py`) thay `OpenAIModelPort` ở seam ModelPort của runner, chỉ khi `CAI_MODEL_PROVIDER=scripted` **và** `CAI_ENV=test` (môi trường khác, thiếu hoặc sai kịch bản → worker từ chối khởi động). Kịch bản là JSON theo agent/phase (`tests/e2e/model-scripts/*.json`, nối theo tên file: `agent-lifecycle.json`, `google-sample-b.json`, `mcp-sample-b.json`, `sample-b.json`, `sample.json`): rule đầu tiên khớp `agent`, `phase`, `objective_contains` (objective chứa chuỗi), `when`/`unless` (field context khác rỗng/rỗng) trả outcome (kể cả `tool_call` gọi tool MCP); ứng viên effect, người nhận human task (`task_candidate`), source_id của `metrics_query` (`$metric_source_ids`) và của evidence tool MCP (`$tool_source_ids`) lấy từ context do harness dựng, không ghi cứng. Không rule nào khớp → run `failed` với `script_no_match`. Model scripted không có embedding: corpus `indexed` báo lỗi, nên kịch bản không truy xuất sổ tay của `_sample_b`.

Spec: `login.spec.ts` (đăng nhập người mẫu, chuyển persona, người không role), `chat-approval-task.spec.ts` (flow 1), `agent-human-task.spec.ts` (flow 2), `configuration-skill.spec.ts` (flow 3; bỏ skill `stock-review` của `stock-analyst` qua API trước để bước UI là thêm skill), `agent-lifecycle.spec.ts` (Spec 014: ops-manager tạo agent → chat → tắt → chat bị từ chối `agent_disabled`), `mcp-tool.spec.ts` (Spec 012: triage-lead giao kb-researcher gọi tool MCP `ticket_lookup` qua gate, report cite kết quả, mở kết quả tool qua source viewer, tab Template liệt kê tool + risk tier), `connections.spec.ts` (Spec 016 + 018: org-admin kết nối Google qua OAuth giả của server fake → quay về trang Kết nối "đã kết nối với <email>" → bật tool → người giám sát gắn `drive_search` cho kb-researcher → chat → kết luận cite kết quả tool → ngắt kết nối, thu hồi tài khoản). Log API/worker ghi vào `.local/e2e/backend.log` (ngoài git). Nếu mạng không tải được Chromium nhưng máy đã có Microsoft Edge, trên PowerShell:

```powershell
$env:PLAYWRIGHT_CHANNEL = 'msedge'
npm run test:e2e
Remove-Item Env:PLAYWRIGHT_CHANNEL
```

Test integration và E2E dùng model scripted và dữ liệu tổng hợp của hai Template mẫu; không chứng minh chất lượng model hay nguồn Google thật.

## PostgreSQL local

Stack theo [ADR 005](decisions/005-persistence-and-rag-stack.md): psycopg 3, SQLAlchemy 2.0 Core, Alembic, pgvector. Docker Compose tại `infra/environments/local/compose.yaml` chạy PostgreSQL 17 + pgvector ở cổng **5433** (tránh PostgreSQL cài sẵn trên máy ở 5432), tạo sẵn database `cai` cho dev và `cai_test` cho test. Mật khẩu trong compose chỉ dùng máy local.

```shell
npm run db:up          # bật PostgreSQL (cần Docker Desktop đang chạy)
npm run test:db        # test integration trên cai_test; tự xóa/dựng lại schema
npm run db:down        # tắt; dữ liệu giữ trong volume cai-pgdata
```

- Schema nằm ở `backend/persistence/schema.py`; migration ở `backend/migrations/versions/` (head `0030`). Không sửa migration cũ; migration mới viết SQL tường minh, không import bảng từ `persistence.schema`. `alembic check` phải sạch.
- Bảng checkpoint của LangGraph do `PostgresSaver.setup()` tạo, không thuộc migration platform: `npm run db:migrate` chạy `python -m persistence.checkpoint setup` bằng vai trò migration; worker không có quyền DDL thì báo lỗi kèm gợi ý chạy migrate.
- **Row-level security theo tenant** ([Spec 110](specs/110-row-level-security-and-tenant-isolation.md), [ADR 020](decisions/020-postgres-row-level-security.md)): mọi bảng có `org_id` chỉ cho thấy dòng của tenant (org gốc + space) đặt ở đầu mỗi transaction; không có phạm vi thì không thấy gì.
  - Hai vai trò: `CAI_DATABASE_URL` cho API/worker (thành viên `cai_app_rw`, không sở hữu bảng), `CAI_ADMIN_DATABASE_URL` cho migration, checkpoint và lệnh vận hành (thiếu thì dùng URL của app). `npm run db:migrate` tạo vai trò app từ user/mật khẩu của `CAI_DATABASE_URL` (`python -m persistence.app_role ensure`). Một vai trò cho cả hai thì app đi qua RLS: chỉ cảnh báo ở local, production từ chối khởi động.
  - Code mới chạy ngoài request (worker, scheduler, thread) phải chọn phạm vi: `acting_in_org`/`tenant_scope` cho việc của một org; việc đi qua mọi tenant dùng `system_scope("lý do")`/`@system_entry` và thêm dòng vào `backend/tests/rls_system_scopes.py`. Thread mới không mang phạm vi: dùng `in_current_scope`/`start_thread` và khai trong `backend/tests/unit/test_rls_thread_sites.py`.
  - Bảng mới có cột org: migration gọi `persistence.rls.enable_org_rls(table)`; `test_rls_policies.py` đỏ khi thiếu policy.
  - Test integration chạy bằng vai trò app `cai_app_test` dưới RLS; fixture `owner_engine` cho việc cần quyền chủ bảng.
- Dữ liệu demo GSM cũ trong DB local không được backfill: DB local có dữ liệu trước Spec 009 thì reset (`npm run db:down`, xóa volume `cai-pgdata`, `npm run db:up`, migrate, seed lại). Run tạo trước khi pin Template version không chạy tiếp được (`missing_run_configuration`); tạo request mới.
- Template version seed trước Spec 015 (`format_version: 1`, khối `delegation`) không đọc được nữa: reset DB như trên rồi seed lại. Run đang mở pin phiên bản graph cũ được worker kết thúc với `graph_version_retired`; tạo request mới ([platform core §16](implementation/platform-core.md#16-graph-agent-hợp-nhất-spec-015)).
- `CAI_TEST_DATABASE_URL` đổi database test (chạy song song: thêm hậu tố `_gw0`, `_gw1`… theo worker xdist).

## Kho file (Spec 064)

Byte của file (tải lên, export của tool, file code sinh ra, file agent lưu) nằm ngoài PostgreSQL, trong `CAI_DATA_DIR`;
PostgreSQL giữ metadata. Chi tiết: [Spec 064](specs/064-storage-refactor.md).

- `CAI_DATA_DIR` không đặt → `backend/var/data` (thư mục làm việc của `dev:api`/`dev:worker`, gitignore). Bên trong:
  `blobs/<org>/<sha[:2]>/<sha>` và `sandbox/<root_run_id>` (run files area của sandbox docker, trừ khi đặt
  `CAI_SANDBOX_WORKSPACE_DIR`). API và worker phải dùng cùng thư mục. Compose (`docker-compose.container-local.yml`,
  `infra/environments/production/compose.yaml`) mount named volume `cai-data` vào `/data` cho api + worker.
- Sau khi kéo thay đổi này: `npm run db:migrate` (0059), rồi tùy chọn `npm run storage:migrate-blobs` để chuyển byte cũ
  ra kho (`-- --dry-run` để đếm trước, `-- --vacuum` để trả dung lượng cho PostgreSQL — dừng `dev:all` trước). Chưa chạy
  script thì dòng cũ vẫn đọc từ PostgreSQL. Thư mục cũ `backend/var/sandbox-workspace` không còn dùng (trừ khi `.env` đặt
  `CAI_SANDBOX_WORKSPACE_DIR` tới đó): xóa tay được khi không còn container `cai-sbx-*` nào mount vào nó
  (`docker ps -a --filter label=cai.sandbox=1`).
- Backup = dump PostgreSQL **và** `CAI_DATA_DIR` (volume `cai-data`): thiếu kho thì file tải về trả 410
  `file_content_missing`; thiếu dump thì blob thành mồ côi và bị GC xóa.
- `npm run dev:clear-chats -- … --yes` xóa cả blob chỉ thuộc hội thoại đã xóa và thư mục/container sandbox của cây run đã
  xóa. Worker (leader) còn dọn định kỳ blob mồ côi cũ hơn 1 giờ và sandbox của cây run không còn trong DB.
- Test dùng thư mục tạm riêng mỗi process (`backend/tests/conftest.py` ghi đè `CAI_DATA_DIR`), không đụng `var/data`.
- Spec 063 §3: `npm run db:migrate` tới 0062 (`template_blobs`, `routines.weekdays/deleted_at`, memory `owner_id` — path cũ
  chuyển vào `/memories/shared/`). Seed lại Template (khởi động lại `dev:all` khi file Template đổi) để skill thành thư
  mục và byte `scripts/`/`assets/` vào kho blob của org; backup kho blob giờ gồm cả file skill. File skill trong sandbox
  docker nằm ở `<CAI_SANDBOX_WORKSPACE_DIR>/.skills/<root_run_id>/` (dọn cùng container). Test chạy script của skill văn
  phòng trong image sandbox thật: `uv run --directory backend pytest tests/integration/test_office_skills_sandbox.py`
  (tự bỏ qua khi không có Docker/image `cai-sandbox-python:latest`).

## Quyết định vận hành

Hướng 21/10/2026 (AGENTS.md) thay quyết định 21/09 và ADR 009 về CI: CI là cổng merge. `.github/workflows/ci.yml` chạy build FE, Vitest, `test:api`, `test:db` (PostgreSQL service container, `CAI_TEST_DATABASE_URL`), E2E và scorecard goal check. Job deploy lên VPS trong `cd.yml` chỉ chạy khi biến repository `VPS_DEPLOY_ENABLED = 'true'` (VPS đóng băng, Spec 104 §6); deploy mới đi qua AWS (`docs/deployment/aws/`). Vẫn chạy kiểm chứng cục bộ cho flow thay đổi.

## File đưa vào Git

Chỉ commit source, cấu hình, Template, test và manifest/lockfile. `node_modules/`, `.venv/`, `dist/` và test report bị loại bởi `.gitignore`. Không đưa người thật, secret hay dữ liệu công ty vào Template hoặc people file trong git.
