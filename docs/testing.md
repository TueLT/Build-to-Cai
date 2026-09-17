# Kiểm thử và evaluation

## Tooling đã xác nhận

- FE: Vitest + React Testing Library; matcher từ `@testing-library/jest-dom`.
- BE: pytest; HTTPX phục vụ FastAPI TestClient.
- End-to-end: Playwright.
- Không dùng lint/formatter. TypeScript type check nằm trong build.

## Kiểm chứng đã có trong scaffold

| Lệnh từ root | Phạm vi |
| --- | --- |
| `npm run build` | TypeScript type check và Vite production build |
| `npm test` | UI loading/success/error-retry và response sai contract |
| `npm run test:api` | API health không cần credential, từ chối POST vào health; LangGraph smoke invocation không lẫn request state |
| `npm run test:e2e` | Browser → Vite proxy → FastAPI thật; không mock API |

Xem [Development](development.md) để cài browser, chạy server và xử lý cổng đang sử dụng. Script không có `passWithNoTests`; lỗi test/build phải trả exit code khác 0.

## Mức kiểm chứng cần bổ sung khi có feature

| Mức | Nội dung |
| --- | --- |
| Unit | Validation, state transition, context selection và policy decision |
| Contract/integration | API/event/tool schema và real connector |
| End-to-end | Task, kết quả, approval, delegation và failure theo spec |
| Harness evaluation | Tool use, delegation, pause/resume, checkpoint, retry/recovery và giới hạn execution |
| Template evaluation | Prompt và agent/team template có version |
| RAG evaluation | Retrieval đúng nội dung, grounded answer, source và access scope |
| Skill validation | Draft từ trace, validation/human review và regression của skill có sẵn |

Smoke test không thay các bài kiểm chứng trên. Developer kiểm tra phần thay đổi của mình; TESTING xác nhận flow; AI phụ trách benchmark/evaluation. Không tự đặt dataset size hoặc pass threshold.

## Điều kiện hoàn thành đã xác nhận

Đạt acceptance criteria; check liên quan pass; cả Project Lead và team lead approve; tài liệu bị ảnh hưởng cập nhật. Evidence phải ghi lệnh/kết quả thực tế và giới hạn; không ghi raw credential.

Demo SharePoint dùng dữ liệu tổng hợp trên site thật. Unit mock không thay integration test thật. Workflow CI có trong repo; việc bắt buộc các check để merge cần cấu hình GitHub riêng.
