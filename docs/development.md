# Chạy scaffold local

Scaffold hiện có trang React kiểm tra FastAPI, health endpoint và LangGraph smoke graph. Đây là nền tảng phát triển, chưa phải hero flow hoặc platform hoàn chỉnh.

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

`/api/health` chỉ xác nhận API process sống; không xác nhận PostgreSQL, OpenAI, SharePoint hoặc RAG sẵn sàng. Scaffold không cần API key và không tự gọi dịch vụ bên ngoài. Chưa có endpoint nghiệp vụ; server local bind vào loopback.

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

## Phần chưa triển khai

UI library/router, ORM/PostgreSQL driver và migration tool chưa chọn. Chưa có DB schema, SSO/RBAC, task API, checkpoint bền vững, OpenAI call, real connector, SharePoint RAG hoặc skill synthesis. Các folder tương ứng được giữ lại cho team; không thêm implementation giả.

CI chạy build và test, không lint/format. Required checks/branch protection là cấu hình riêng trên GitHub, chưa được tự bật bởi file workflow.

## File đưa vào Git

Chỉ commit source, cấu hình, test và manifest/lockfile. `node_modules/`, `.venv/`, `dist/` và test report bị loại bởi `.gitignore`. Build dùng để xác nhận code compile được; không đưa thư viện đã tải hoặc build output vào repo. Mỗi máy cài dependency bằng `npm ci` và `uv sync --directory backend --locked`.
