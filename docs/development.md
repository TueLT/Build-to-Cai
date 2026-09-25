# Chạy platform local

Core chạy theo **Template** (Spec 009): mỗi org là một Template dữ liệu trong `templates/<name>/`, seed vào PostgreSQL rồi DB là nguồn sự thật. `main` chỉ có hai Template mẫu dùng cho dev/E2E, `_sample` (org `org-sample`) và `_sample_b` (org `org-sample-b`); nội dung GSM v0 đã chuyển sang nhánh `legacy/full-scope`. Cách core hoạt động: [platform core](implementation/platform-core.md).

## Môi trường

- Node.js 24.14.1 (ghi trong `.node-version`), npm 11.x; đã kiểm tra với npm 11.11.0.
- Python 3.12; đã kiểm tra với 3.12.10. uv 0.9.26 đã dùng để tạo lockfile.
- `package-lock.json` tại root cho npm workspace; `backend/uv.lock` cho Python.
- Docker Desktop cho PostgreSQL 17 + pgvector local.

Đây là version khởi tạo để chạy cùng một scaffold, không phải quyết định không được nâng cấp. Thay đổi dependency và lockfile qua PR.

## Cài đặt

Chạy từ root repo:

```shell
npm ci
uv sync --directory backend --locked
copy .env.example .env      # rồi điền OPENAI_API_KEY (worker gọi model thật)
```

HTTPX là dependency test cho FastAPI TestClient; Uvicorn chạy ASGI server. `@testing-library/jest-dom` chỉ cung cấp matcher cho Vitest, không cài Jest runner. Không có ESLint, Prettier hoặc Ruff.

## Quick start với Template mẫu

```shell
npm run db:up                  # PostgreSQL 17 + pgvector ở cổng 5433 (database cai và cai_test)
npm run db:migrate             # migrate tới head (0016)
npm run template:seed-samples  # seed _sample → org-sample và _sample_b → org-sample-b
```

`template:seed-samples` gắn người demo tổng hợp trong `configs/environments/local/people.yaml` vào role và bỏ qua org đã có Template (`--skip-existing`): sau lần seed đầu, sửa agent qua config editor tạo Template version mới trong DB, không bị file ghi đè. Muốn chủ động tạo version mới từ file, hoặc ghi version hiện hành ra thư mục rỗng:

```shell
npm run template:seed -- templates/_sample --org org-sample --people configs/environments/local/people.yaml --force-new-version
npm run template:export -- --org org-sample out/sample
```

Corpus `service-handbook` (`indexed`) của `_sample_b` cần ingest trước khi truy xuất: `npm run google:ingest -- --org org-sample-b --corpus service-handbook` (nguồn `fixture_file` nằm trong Template, không cần Google; cần `OPENAI_API_KEY` để embed). Corpus `full_context` không cần ingest.

Ba terminal (các lệnh đọc `.env` qua `uv run --env-file`):

```shell
npm run dev:api      # FastAPI, http://127.0.0.1:8000 (Swagger /docs)
npm run dev:worker   # worker: queue, run, routine scheduler, outbox dispatcher
npm run dev:web      # Vite, http://127.0.0.1:5173
```

Gọi thử bằng nhận diện tạm (`X-Dev-User`, xem mục dưới), ví dụ trưởng vận hành của `_sample` chat với orchestrator:

```powershell
$h = @{ "X-Dev-User" = "user-sample-manager"; "Idempotency-Key" = [guid]::NewGuid().ToString() }
$c = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/conversations -Headers $h -ContentType application/json -Body '{"target_agent_id":"sample-orchestrator"}'
$h["Idempotency-Key"] = [guid]::NewGuid().ToString()
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/conversations/$($c.conversation_id)/messages" -Headers $h -ContentType application/json -Body '{"text":"Phân tích đơn xuất trễ ở kho-a tuần này.","target_agent_id":"sample-orchestrator"}'
```

Worker chạy orchestrator, giao song song hai specialist, rồi dừng ở `waiting_human` với proposal có ứng viên người nhận theo role. Đọc approval qua `GET /api/v1/approvals/{proposal_id}` (ID từ RunView/notification), duyệt bằng `POST .../decisions`; worker áp dụng effect tạo task + notification cho người được chọn. Với `_sample_b` (`user-b-desk-head` → `desk-orchestrator`), orchestrator hỏi "có điều tra không?" trước khi giao việc, và `triage-lead` có thể giao việc cho kỹ thuật viên; người nhận gửi kết quả qua `POST /api/v1/tasks/{id}/result`.

**Frontend chưa theo kịp:** màn đăng nhập/persona demo và một số màn của FE vẫn dùng principal GSM cũ (`user-van-hanh`, `agent-coordinator`...) không còn được seed, nên đăng nhập demo trên FE chưa dùng được với Template mẫu cho tới khi FE được nối lại (chờ mockup UI, ADR 009 §6 bước 6). API/worker dùng trực tiếp như trên.

## API và nhận diện tạm

Route của `/api/v1` đã nối persistence + policy sinh từ Template; danh sách route xem [Spec 009 §10](specs/009-platform-core.md) và `contracts/openapi.json`. Org chưa có Template hiện hành bị từ chối với HTTP 409 `template_not_configured`; không có policy/agent file-based.

`CAI_ENV` là **bắt buộc** (`local | test | demo | production`, không có mặc định): thiếu hoặc sai thì API (`create_app()`) và worker (`RunnerSettings.from_env()`) từ chối khởi động. `.env.example` đặt `local`; pytest đặt `test` qua `backend/tests/conftest.py`; Playwright đặt `test` cho API của E2E; compose production đặt `production` tường minh. API chạy bằng app factory: `uvicorn --factory api.main:create_app` (`npm run dev:api`, `Dockerfile.api`).

SSO chưa có (T05) nên local dùng **nhận diện tạm**: header `X-Dev-User`, chỉ hoạt động khi `CAI_DEV_IDENTITY=1` và `CAI_ENV` là `local`, `test` hoặc `demo`. Bật nhận diện tạm với `CAI_ENV=production` thì `create_app()` từ chối khởi động. Config editor (lưu trực tiếp) cũng chỉ chạy ở `local`/`test`/`demo`. `demo` dành cho deployment dùng thử có demo login: **bắt buộc đặt sau access gate** (Cloudflare Access hoặc basic auth), vì header `X-Dev-User` ai cũng tự khai được. Đây chỉ là bước authentication giả; authorize, approval, gate và audit phía sau vẫn chạy thật. **Xóa `backend/api/dev_identity.py` khi có SSO.**

`/api/health` chỉ xác nhận API process sống; không xác nhận PostgreSQL, OpenAI hoặc nguồn Google sẵn sàng. Vite proxy chuyển `/api` sang FastAPI nên chưa cần mở CORS; không đưa secret vào biến `VITE_*`.

- Model: `configs/models.json` (catalog model và pin embedding của platform).
- Agent, role, quyền, corpus, tool binding, effect, rule, trigger: file trong `templates/<name>/` (xem platform core).
- Người demo gắn vào role qua people file: local là `configs/environments/local/people.yaml`; môi trường thật đặt file ngoài git và trỏ `CAI_PEOPLE_FILE`.
- Thông số vận hành đọc từ `.env` (bảng đầy đủ trong platform core). `GET /api/v1/stream` là SSE; worker gán `delivery_seq` cho event đã commit mỗi lượt, nên **phải chạy worker thì stream mới có event**.

## Kiểm tra

```shell
npm run build
npm test
npm run test:api        # tests/unit, không cần DB
npm run test:db         # tests/integration trên cai_test (cần npm run db:up)
uv run --directory backend python -m api.export_contracts --check
npx playwright install chromium
npm run test:e2e
```

Build gồm TypeScript type check. Đổi contract API thì chạy `uv run --directory backend python -m api.export_contracts` rồi `npm run gen:types --workspace @cai/web`.

Playwright tự khởi động và dừng API cùng Vite; trước khi chạy E2E hãy dừng các terminal dev để cổng 8000/5173 còn trống. E2E hiện còn dùng persona GSM cũ và màn trạng thái API của FE cũ, nên chưa pass (chờ nối lại FE). Nếu mạng không tải được Chromium nhưng máy đã có Microsoft Edge, trên PowerShell:

```powershell
$env:PLAYWRIGHT_CHANNEL = 'msedge'
npm run test:e2e
Remove-Item Env:PLAYWRIGHT_CHANNEL
```

Test integration dùng model scripted và dữ liệu tổng hợp của hai Template mẫu; không chứng minh chất lượng model hay nguồn Google thật.

## PostgreSQL local

Stack theo [ADR 005](decisions/005-persistence-and-rag-stack.md): psycopg 3, SQLAlchemy 2.0 Core, Alembic, pgvector. Docker Compose tại `infra/environments/local/compose.yaml` chạy PostgreSQL 17 + pgvector ở cổng **5433** (tránh PostgreSQL cài sẵn trên máy ở 5432), tạo sẵn database `cai` cho dev và `cai_test` cho test. Mật khẩu trong compose chỉ dùng máy local.

```shell
npm run db:up          # bật PostgreSQL (cần Docker Desktop đang chạy)
npm run test:db        # test integration trên cai_test; tự xóa/dựng lại schema
npm run db:down        # tắt; dữ liệu giữ trong volume cai-pgdata
```

- Schema nằm ở `backend/persistence/schema.py`; migration ở `backend/migrations/versions/` (head `0016`). Không sửa migration cũ; migration mới viết SQL tường minh, không import bảng từ `persistence.schema`. `alembic check` phải sạch.
- Bảng checkpoint của LangGraph do `PostgresSaver.setup()` tự tạo, không thuộc migration platform.
- Dữ liệu demo GSM cũ trong DB local không được backfill: DB local có dữ liệu trước Spec 009 thì reset (`npm run db:down`, xóa volume `cai-pgdata`, `npm run db:up`, migrate, seed lại). Run tạo trước khi pin Template version không chạy tiếp được (`missing_run_configuration`); tạo request mới.
- `CAI_TEST_DATABASE_URL` đổi database test.

## Quyết định vận hành

Theo quyết định 21/09 và ADR 009: không đầu tư CI; CD/VPS tạm dừng. Workflow hiện có chưa bị xóa; vẫn chạy kiểm chứng cục bộ cho flow thay đổi.

## File đưa vào Git

Chỉ commit source, cấu hình, Template, test và manifest/lockfile. `node_modules/`, `.venv/`, `dist/` và test report bị loại bởi `.gitignore`. Không đưa người thật, secret hay dữ liệu công ty vào Template hoặc people file trong git.
