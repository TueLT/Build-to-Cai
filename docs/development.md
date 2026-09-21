# Chạy scaffold local

Config agent FE mới cần migration **0008** và restart API/worker cùng bản FE; xem [hướng dẫn config editor](implementation/agent-config-editor.md). Không sửa file seed để ghi đè config đã lưu trong PostgreSQL.

Hiện có React nối API task/chat/approval, worker LangGraph và PostgreSQL. Flow chat nhiều lượt và human input/reply đã được nối xuyên suốt; xem [flow cơ bản](implementation/basic-conversation-flows.md). Routine và nested delegation xem [hướng dẫn test fixture](implementation/demo-fixture-testing.md). Hero flow với SharePoint/RAG thật và toàn platform vẫn chưa hoàn chỉnh.

## Môi trường

- Node.js 24.14.1 (ghi trong `.node-version`), npm 11.x; đã kiểm tra với npm 11.11.0.
- Python 3.12; đã kiểm tra với 3.12.10. uv 0.9.26 đã dùng để tạo lockfile.
- `package-lock.json` tại root cho npm workspace; `backend/uv.lock` cho Python.

Đây là version khởi tạo để chạy cùng một scaffold, không phải quyết định không được nâng cấp. Thay đổi dependency và lockfile qua PR.

## Cài đặt

Chạy từ root repo:

```shell
npm ci
uv sync --directory backend --locked
```

HTTPX là dependency test cho FastAPI TestClient; Uvicorn chạy ASGI server. `@testing-library/jest-dom` chỉ cung cấp matcher cho Vitest, không cài Jest runner. Không có ESLint, Prettier hoặc Ruff.

## Chạy ứng dụng

Terminal 1:

```shell
npm run dev:api
```

Terminal 2:

```shell
npm run dev:web
```

- UI: http://127.0.0.1:5173
- API health: http://127.0.0.1:8000/api/health
- OpenAPI/Swagger: http://127.0.0.1:8000/docs

Vite proxy chuyển `/api` sang FastAPI nên chưa cần mở CORS. Có thể tạo `apps/web/.env.local` từ `.env.example` nếu cần đổi proxy target. Không đưa secret vào biến `VITE_*`. Dev/preview proxy không thay cấu hình routing của deployment thật.

`/api/health` chỉ xác nhận API process sống; không xác nhận PostgreSQL, OpenAI, SharePoint hoặc RAG sẵn sàng. Health check không cần API key; worker xử lý chat cần OPENAI_API_KEY. Các endpoint nghiệp vụ cần PostgreSQL, policy và danh tính local/test; server local bind vào loopback.

## Kiểm tra

```shell
npm run build
npm test
npm run test:api
npx playwright install chromium
npm run test:e2e
```

Build gồm TypeScript type check. Có thể chạy riêng `npm run typecheck` hoặc watch UI test bằng `npm run test:watch --workspace @cai/web`.

Playwright tự khởi động và dừng API cùng Vite; trước khi chạy E2E hãy dừng hai terminal dev để cổng 8000/5173 còn trống. Không dùng `reuseExistingServer` để tránh test nhầm một server khác.

Nếu mạng không tải được Chromium nhưng máy đã có Microsoft Edge, trên PowerShell:

```powershell
$env:PLAYWRIGHT_CHANNEL = 'msedge'
npm run test:e2e
Remove-Item Env:PLAYWRIGHT_CHANNEL
```

E2E dùng backend thật, không intercept/mock API. Test component có mock HTTP cục bộ để kiểm tra nhánh lỗi; điều này không thay yêu cầu real connector của demo. LangGraph smoke graph chạy một node local để kiểm chứng dependency và execution, không mô phỏng model/approval/persistence đã hoàn thành.

## PostgreSQL local

Stack theo [ADR 005](decisions/005-persistence-and-rag-stack.md): psycopg 3, SQLAlchemy 2.0 Core, Alembic, pgvector. Docker Compose tại `infra/environments/local/compose.yaml` chạy PostgreSQL 17 + pgvector ở cổng **5433** (tránh PostgreSQL cài sẵn trên máy ở 5432), tạo sẵn database `cai` cho dev và `cai_test` cho test. Mật khẩu trong compose chỉ dùng máy local.

```shell
npm run db:up          # bật PostgreSQL (cần Docker Desktop đang chạy)
npm run test:db        # test integration trên cai_test; tự xóa/dựng lại schema
npm run db:down        # tắt; dữ liệu giữ trong volume cai-pgdata
```

Migration cho database dev cần `CAI_DATABASE_URL` (ứng dụng không có URL mặc định):

```powershell
$env:CAI_DATABASE_URL = 'postgresql://cai:cai-local-only@127.0.0.1:5433/cai'
npm run db:migrate
```

- Schema nằm ở `backend/persistence/schema.py`; migration ở `backend/migrations/versions/`. Sửa schema rồi sinh migration bằng `uv run --directory backend alembic revision --autogenerate -m "..."`; `alembic check` phải sạch.
- Bảng checkpoint của LangGraph do `PostgresSaver.setup()` tự tạo, không thuộc migration platform.
- `npm run test:api` (và CI) chỉ chạy `tests/unit`, không cần DB. Test integration chạy local theo quyết định Project Lead 19/09; `CAI_TEST_DATABASE_URL` đổi database test.

## API nghiệp vụ và nhận diện tạm

Route của `/api/v1` đã nối persistence + policy: conversation/message/request/run/task, approval và
decision, handoff, notification, stream SSE, agent configuration và routine. **Không còn route nào
trả 501**; `NotImplementedRoute` trong `backend/api/v1.py` chỉ còn là khai báo class và handler.

SSO chưa có (T05) nên local dùng **nhận diện tạm**: header `X-Dev-User`, chỉ hoạt động khi
`CAI_DEV_IDENTITY=1` và `CAI_ENV` là `local` hoặc `test`. Ngoài hai môi trường đó, `create_app()`
từ chối khởi động. Đây chỉ là bước authentication giả; authorize, approval, gate và audit phía sau
vẫn chạy thật. **Xóa `backend/api/dev_identity.py` khi có SSO.**

```powershell
$env:CAI_DATABASE_URL = 'postgresql://cai:cai-local-only@127.0.0.1:5433/cai'
$env:CAI_DEV_IDENTITY = '1'
$env:CAI_POLICY_DIR = 'configs/policies'   # mặc định đã là thư mục này
npm run dev:api
```

Policy của org demo nằm ở `configs/policies/org-cai-demo.json`; org nào không có file tương ứng thì
API từ chối mọi request. Quy ước resource nằm trong README của thư mục đó. Worker chạy nền bằng
`npm run dev:worker` (`harness/coordination/runner.py`), gọi model thật và đồng thời chạy scheduler
routine cùng outbox dispatcher.

## Chạy demo với model thật

Kịch bản trình diễn tuần 1, checklist chuẩn bị và phần phải nói rõ về giới hạn nằm ở
[demo tuần 1](guides/demo-week1.md); rehearse bằng `npm run demo:rehearse`
(`tools/demo/run_hero_flow.py`). Mặc định là `--mode direct` (nhắn thẳng coordinator);
`--mode routine` đi từ đầu kịch bản: tạo routine → chạy thử → alert → hỏi tiếp trong cùng
conversation. Thêm `--trace` để in chuỗi message của cả cây run.

```powershell
copy .env.example .env      # rồi điền OPENAI_API_KEY
npm run db:up
npm run db:migrate
npm run seed:demo           # tạo principal demo cho org trong CAI_ORG_ID
```

Ba terminal: `npm run dev:api`, `npm run dev:worker`, `npm run dev:web`. Các lệnh này đọc `.env`
qua `uv run --env-file`, nên không cần set biến thủ công.

- Model: `configs/models.json` (pin theo T06). Agent: `configs/agents/*.json` (seed để chạy demo,
  sẽ thay bằng cấu hình trên UI theo Spec 007).
- Grant: `configs/policies/<org>.json`. Tài khoản demo trong `tools/setup/seed_demo.py` là giá trị
  tạm chờ T04.
- Số liệu và tài liệu đến từ `configs/fixtures/` với `provider="fixture"`, `synthetic=true`. **Đây
  không phải SharePoint/RAG thật** (T05), và không thay được acceptance A03.
- Thông số trong `.env` (`CAI_WORKER_POLL_SECONDS`, `CAI_MODEL_TIMEOUT_SECONDS`,
  `CAI_MODEL_MAX_OUTPUT_TOKENS`, `CAI_APPROVAL_TTL_HOURS`, và nhóm `CAI_STREAM_*` +
  `CAI_OUTBOX_DISPATCH_BATCH`) là **giá trị tạm chưa được duyệt (T08)**; code không có default.
  Thiếu biến `CAI_STREAM_*` thì `GET /api/v1/stream` trả 503; thiếu `CAI_OUTBOX_DISPATCH_BATCH`
  thì worker không khởi động.
- `GET /api/v1/stream` là SSE fetch-based: subscribe không cursor thì bắt đầu ở head; reconnect gửi
  `Last-Event-ID` để replay rồi chuyển live. Worker gán `delivery_seq` cho event đã commit mỗi lượt,
  nên **phải chạy worker thì stream mới có event**.

Gọi thử bằng nhận diện tạm:

```powershell
$h = @{ "X-Dev-User" = "user-van-hanh"; "Idempotency-Key" = [guid]::NewGuid().ToString() }
$c = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/conversations -Headers $h -ContentType application/json -Body '{"target_agent_id":"agent-coordinator"}'
$h["Idempotency-Key"] = [guid]::NewGuid().ToString()
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/conversations/$($c.conversation_id)/messages" -Headers $h -ContentType application/json -Body '{"text":"Số tài xế không hoạt động tuần này thế nào?","target_agent_id":"agent-coordinator"}'
```

Worker sẽ chạy coordinator, giao việc hai specialist, rồi dừng ở `waiting_human`. Đọc approval qua
`GET /api/v1/approvals/{proposal_id}` với ID từ RunView/notification, duyệt bằng `POST .../decisions`, sau đó worker tạo task
và notification cho `user-nhan-luc`.

## Phần chưa triển khai

FE đã nối chat/history, human reply/resume, approval, task và notification. Backend có PostgreSQL,
queue FIFO, outbox dispatcher, SSE server, checkpoint, policy, worker và **gọi model thật**.
Xem [chat/human input](implementation/basic-conversation-flows.md) và [approval/handoff](implementation/approval-handoff-flow.md).
Chưa hoàn tất: SSO thật, SSE FE, audit DB, routine/headline, SharePoint connector và RAG thật,
skill synthesis, UI cấu hình agent/routine và bộ eval đầy đủ.

Theo quyết định 21/09: ưu tiên CD/redeploy, không đầu tư thêm CI ở giai đoạn này. Workflow hiện có chưa bị xóa; vẫn chạy kiểm chứng cục bộ cho flow thay đổi. CD chờ chốt provider/môi trường, chưa tự cấu hình deployment.

## File đưa vào Git

Chỉ commit source, cấu hình, test và manifest/lockfile. `node_modules/`, `.venv/`, `dist/` và test report bị loại bởi `.gitignore`. Build dùng để xác nhận code compile được; không đưa thư viện đã tải hoặc build output vào repo. Mỗi máy cài dependency bằng `npm ci` và `uv sync --directory backend --locked`.

## Config T08/T04 — cập nhật 20/09

Xem [ADR 007](decisions/007-runtime-demo-config.md) và `.env.example`. Không cần sửa source để đổi page limit/SSE/worker settings. Nếu đã có `.env`, bổ sung `CAI_PAGE_DEFAULT_LIMIT=50`, `CAI_PAGE_MAX_LIMIT=100`; cập nhật worker poll thành 1 giây nếu muốn dùng giá trị mới. Không ghi đè key/setting cá nhân bằng thao tác copy cả file.

Restart API/worker sau khi đổi environment hoặc policy (policy được cache). `VITE_CAI_POLL_INTERVAL_MS`/`VITE_CAI_POLL_MAX_ATTEMPTS` đọc từ `.env` ở root repo; restart Vite/rebuild FE. Không đưa secret vào `VITE_*`. FE dùng SSE (`apps/web/src/api/useWorkspaceStream.ts`); polling chỉ là fallback khi stream lỗi.

`npm run seed:demo` đọc users từ `configs/demo-users.json`; grant nằm trong `configs/policies/org-cai-demo.json`. Negative user tồn tại nhưng không có quyền. T04 config demo không thay việc kiểm membership/policy trong từng route. T05 và T01/T02 tiếp tục chờ quyết định.

## Bổ sung hero flow — 21/09/2026

Sau khi cập nhật branch: chạy `npm run db:migrate` đến migration `0008`, rồi restart API và worker. Không xóa DB/checkpoint để nâng cấp. Run cũ thiếu snapshot/context contract không được tự khôi phục bằng cấu hình mới; tạo request mới. FE cần worker/outbox dispatcher để nhận SSE; xem config stream trong `.env.example`. Thử demo trên desktop.

Phạm vi code và giới hạn hiện hành: [week1-code-completion](implementation/week1-code-completion.md). Dataset do Project Lead cung cấp sau; không tự chỉnh fixtures để làm test nghiệp vụ pass.
