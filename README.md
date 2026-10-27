# cAI — Nền tảng cộng tác đa agent

> Giai đoạn platform (ADR 009): core chạy theo Template dữ liệu, có PostgreSQL, gọi model thật, policy/RBAC sinh từ Template; `templates/` chỉ chứa Template khởi đầu `starter` (Template GSM đã xóa, Spec 178), các Template mẫu `_sample*` là fixture test (`backend/tests/fixtures/templates/`). Chưa có vertical nghiệp vụ (GSM v1), SSO hay CD. Các lựa chọn đã xác nhận được phân biệt với đề xuất trong từng tài liệu.

cAI giúp các nhóm trong doanh nghiệp giao việc cho AI agent, phối hợp giữa coordinator và specialist, sử dụng dữ liệu được phép truy cập, yêu cầu con người phê duyệt và theo dõi kết quả cùng nguồn dẫn chứng. Người dùng có thể trò chuyện với một agent hoặc giao một công việc cho nhóm agent.

## Phạm vi và thứ tự triển khai

Theo [ADR 009](docs/decisions/009-platform-first-scope-reset.md) và [Scope v1.0](docs/scope.md): làm platform trước, vertical sau. Một use case được mô tả hoàn toàn bằng một Template trong `templates/<name>/` (agent, role, quyền, corpus, tool binding, effect, rule, trigger); con người và agent là member cùng loại, giao và nhận việc qua một cơ chế assignment. Core đã tách khỏi kịch bản GSM ([Spec 009](docs/specs/009-platform-core.md)); nội dung GSM v0 nằm ở nhánh `legacy/full-scope` và sẽ được xây lại thành Template GSM v1 ở giai đoạn vertical. Cách core hoạt động: [platform core](docs/implementation/platform-core.md).

## Đọc từ đâu

| Nội dung | Tài liệu |
| --- | --- |
| Roadmap đến demo cuối, danh mục feature và deadline tuần 1 | [Roadmap](roadmap.md) |
| Phạm vi tính năng và phần loại trừ | [Scope](docs/scope.md) |
| Thuật ngữ và dữ liệu nền tảng — draft | [Domain model](docs/domain-model.md) |
| Ranh giới module và contract chung — draft | [Module contracts](docs/module-contracts.md) |
| Review hai proposal API/database ngày 18/09 | [Review](docs/reviews/api-database-review-2026-09-18.md) |
| Trách nhiệm module và luồng chính | [Architecture](docs/architecture.md) |
| Trách nhiệm các nhóm | [Teams](docs/teams.md) |
| Branch, PR, review và điều kiện hoàn thành | [CONTRIBUTING](CONTRIBUTING.md) |
| Kiểm thử và evaluation | [Testing](docs/testing.md) |
| Quy ước cần thống nhất | [Conventions](docs/conventions.md) |
| Các quyết định kỹ thuật | [ADR](docs/decisions/README.md) |
| Quyết định policy framework đã xác nhận | [Policy framework](docs/decisions/policy-framework-decisions.md) |
| Core platform: Template, member, assignment (approved) | [Spec 009](docs/specs/009-platform-core.md), [Platform core](docs/implementation/platform-core.md) |
| Lưu ý GSM (tham khảo cho GSM v1) | [Demo tuần 1](docs/decisions/week1-gsm-demo-reminders.md) |
| Spec tuần 1 và contract nền — tham khảo | [Spec 002–008](docs/specs/README.md) |
| Mẫu mô tả công việc | [Spec template](docs/specs/template.md) |
| Trạng thái duyệt và xử lý tài liệu cũ | [Document review](docs/document-review.md) |

## Tech stack đã xác nhận

React cho FE; Python + FastAPI + Pydantic cho BE; LangGraph cho harness; PostgreSQL cho dữ liệu nền tảng; OpenAI cho model provider. FE dùng TypeScript + Vite + npm; BE dùng uv. Testing: Vitest + React Testing Library, pytest và Playwright; không lint/formatter. Version thư viện được pin trong manifest/lockfile. Persistence/RAG stack: psycopg 3, SQLAlchemy Core, Alembic, pgvector ([ADR 005](docs/decisions/005-persistence-and-rag-stack.md)); chưa chọn tên model/embedding cụ thể.

## Setup môi trường trước khi code

Repo phải giữ private theo chính sách công ty. Làm các bước dưới đây một lần trên mỗi máy. Lệnh chạy được trên PowerShell và bash; chạy từ root repo trừ khi ghi khác.

### 1. Cài công cụ

| Công cụ | Version | Cách cài / kiểm tra |
| --- | --- | --- |
| Git | bất kỳ bản gần đây | `git --version` |
| Node.js | 24.22.1 (ghi trong `.node-version`; bản vá bảo mật 20/10/2026) | Cài qua nodejs.org hoặc trình quản lý version (fnm, nvm-windows); `node -v` |
| npm | 11.x, từ 11.10 (đọc `min-release-age` trong `.npmrc`) | Đi kèm Node; `npm -v` |
| uv | 0.13.5 (tối thiểu 0.9.17 để đọc `exclude-newer` tương đối; đã kiểm tra 0.9.26 và 0.13.5) | Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/0.13.5/install.ps1 \| iex"`; macOS/Linux: `curl -LsSf https://astral.sh/uv/0.13.5/install.sh \| sh`; đã cài thì `uv self update 0.13.5`; `uv --version` |
| Python | 3.12 (ghi trong `backend/.python-version`) | Không cần cài riêng: `uv python install 3.12` |

Không tự tạo venv bằng `python -m venv` và không cài package bằng `pip`: uv tự tạo và quản lý `backend/.venv`.

### 2. Clone và cài dependency

```shell
git clone https://github.com/HoangPhong210703/vsf-cAI-prj.git
cd vsf-cAI-prj
uv sync --directory backend --locked
npm ci
```

- `uv sync … --locked` tạo `backend/.venv` và cài đúng version trong `backend/uv.lock`; báo lỗi nếu lockfile không khớp `pyproject.toml` thay vì tự đổi version.
- `npm ci` tạo `node_modules/` đúng theo `package-lock.json`.
- `uv.lock` và `package-lock.json` là file, không phải lệnh; không chạy trực tiếp. `.venv/` và `node_modules/` đã nằm trong `.gitignore`.

### 3. Kiểm tra môi trường chạy được

```shell
npm run test:api
npm test
npm run build
```

Cả ba phải pass trước khi bắt đầu code. E2E cần thêm browser và cổng 8000/5173 trống:

```shell
npx playwright install chromium
npm run test:e2e
```

### 4. PostgreSQL local và Template

Cần Docker Desktop đang chạy.

```shell
copy .env.example .env         # rồi điền OPENAI_API_KEY
npm run db:up                  # PostgreSQL + pgvector, cổng 5433
npm run db:migrate             # tới head (0016)
# Org trống org-new từ Template khởi đầu: npm run dev:all tự tạo (mục 5)
npm run test:db                # test integration trên DB thật
```

Chi tiết, ví dụ gọi API và ingest corpus: [hướng dẫn local](docs/development.md#quick-start).

### 5. Chạy ứng dụng

Chạy `npm run dev:all` (fixture MCP server, API, worker và web trong một lệnh; Ctrl+C dừng tất cả), hoặc mở từng terminal: `npm run mcp:fixture`, `npm run dev:api`, `npm run dev:worker`, `npm run dev:web`. UI tại http://127.0.0.1:5173, API docs tại http://127.0.0.1:8000/docs. Đăng nhập demo chọn người mẫu của people file local (ví dụ `user-new-admin`, admin của org trống `org-new`).

### 6. Quy tắc khi code hằng ngày

- **Không cần activate venv.** Chạy Python qua `uv run`, ví dụ `uv run --directory backend pytest` hoặc `npm run test:api`.
- **Sau khi pull code mới:** chạy lại `uv sync --directory backend --locked` và `npm ci` nếu lockfile thay đổi.
- **Thêm dependency Python phải pin version cố định:** `uv add --directory backend "ten-package==x.y.z"`. Không bỏ `==` (uv mặc định ghi `>=`). Commit cả `backend/pyproject.toml` và `backend/uv.lock` trong cùng PR.
- **Thêm dependency npm cũng pin cố định:** `npm install --save-exact ten-package@x.y.z --workspace @cai/web`; commit `package.json` và `package-lock.json`.
- Không commit `.venv/`, `node_modules/`, file `.env` hay secret.

### 7. IDE (VS Code)

Code Python nằm trong `backend/` nên IDE mở từ root sẽ báo "Import could not be resolved" dù test vẫn chạy. Sửa bằng cách chọn interpreter `backend/.venv` (`Python: Select Interpreter`; trên Windows là `backend\.venv\Scripts\python.exe`) và thêm vào `.vscode/settings.json` trên máy mình (không commit):

```json
{ "python.analysis.extraPaths": ["backend"] }
```

Xem [hướng dẫn local](docs/development.md) cho environment, proxy và cách chạy E2E bằng Edge khi không tải được Chromium.

Hiện có: React/TypeScript/Vite, FastAPI/Pydantic, worker LangGraph, PostgreSQL + pgvector (migration tới 0016), gọi OpenAI thật, policy/RBAC sinh từ Template (fail-closed), approval/effect/human task, SSE và nguồn Google Drive/Sheets qua binding của Template. Chưa có: SSO thật (T05, local dùng nhận diện tạm), vertical GSM v1, CD, và FE nối với member/assignment mới. [Folder map](docs/repository-layout.md) là bản đồ cũ, còn liệt kê vài thư mục đã chuyển sang legacy.
