# SPEC 001 — Application scaffold

- Trạng thái: implementation để review; nối tiếp PR #2.
- Phạm vi đã được người dùng yêu cầu: scaffold repo với tooling đã chốt, trong lúc review cấu trúc folder.

## Mục tiêu và acceptance

Cài dependency bằng npm/uv từ lockfile; React/TypeScript/Vite build được; FastAPI khởi động local; UI gọi health endpoint thật. Vitest/RTL, pytest và Playwright có test chạy thật. LangGraph compile/invoke được mà không cần API key. CI chạy các check này, không lint/format.

## Ngoài phạm vi

Không chọn UI library/router, ORM/driver/migration hoặc deployment topology. Không triển khai hero flow, RBAC, DB schema, model call, RAG, real connector hoặc skill synthesis. Không sửa PR #2 hay tự merge.

## Phạm vi sửa

Root package/config, apps/web, backend/api và harness smoke, test files, CI và tài liệu tooling/local setup. Folder nghiệp vụ khác giữ chỗ.

## Verification

Các lệnh và giới hạn nằm trong docs/testing.md và docs/development.md. Kết quả thực tế ghi trong PR; approval của Project Lead và team lead thực hiện qua review.
