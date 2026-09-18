# cAI — Nền tảng cộng tác đa agent

> Bản nháp chờ Project Lead phê duyệt. Các lựa chọn đã xác nhận được phân biệt với đề xuất trong từng tài liệu. Đã có development scaffold tối thiểu; chưa triển khai nghiệp vụ.

cAI giúp các nhóm trong doanh nghiệp giao việc cho AI agent, phối hợp giữa coordinator và specialist, sử dụng dữ liệu được phép truy cập, yêu cầu con người phê duyệt và theo dõi kết quả cùng nguồn dẫn chứng. Người dùng có thể trò chuyện với một agent hoặc giao một công việc cho nhóm agent.

## Phạm vi và thứ tự triển khai

Final PoC hướng đến toàn bộ nền tảng với các tính năng được duyệt. Tuần đầu ưu tiên một hero flow end-to-end để review ở iteration đầu; đây là thứ tự triển khai, không phải cắt giảm phạm vi cuối cùng. Hero flow sẽ được lựa chọn riêng.

## Đọc từ đâu

| Nội dung | Tài liệu |
| --- | --- |
| Roadmap đến demo cuối, danh mục feature và deadline tuần 1 | [Roadmap](roadmap.md) |
| Phạm vi tính năng và phần loại trừ | [Scope](docs/scope.md) |
| Trách nhiệm module và luồng chính | [Architecture](docs/architecture.md) |
| Trách nhiệm các nhóm | [Teams](docs/teams.md) |
| Branch, PR, review và điều kiện hoàn thành | [CONTRIBUTING](CONTRIBUTING.md) |
| Kiểm thử và evaluation | [Testing](docs/testing.md) |
| Quy ước cần thống nhất | [Conventions](docs/conventions.md) |
| Các quyết định kỹ thuật | [ADR](docs/decisions/README.md) |
| Mẫu mô tả công việc | [Spec template](docs/specs/template.md) |
| Trạng thái duyệt và xử lý tài liệu cũ | [Document review](docs/document-review.md) |

## Tech stack đã xác nhận

React cho FE; Python + FastAPI + Pydantic cho BE; LangGraph cho harness; PostgreSQL cho dữ liệu nền tảng; OpenAI cho model provider. FE dùng TypeScript + Vite + npm; BE dùng uv. Testing: Vitest + React Testing Library, pytest và Playwright; không lint/formatter. Version thư viện được pin trong manifest/lockfile của scaffold; chưa chọn model cụ thể, embedding model hoặc vector storage.

## Chạy scaffold

Repo phải giữ private theo chính sách công ty. Sau khi có access:

```shell
git clone https://github.com/HoangPhong210703/vsf-cAI-prj.git
cd vsf-cAI-prj
npm ci
uv sync --directory backend --locked
```

Mở hai terminal: `npm run dev:api` và `npm run dev:web`. UI tại http://127.0.0.1:5173 kiểm tra health của FastAPI thật. Xem [hướng dẫn local](docs/development.md) cho version, environment và test.

```shell
npm run build
npm test
npm run test:api
npx playwright install chromium
npm run test:e2e
```

Scaffold có React/TypeScript/Vite, FastAPI/Pydantic, LangGraph smoke graph, npm/uv lockfile và CI build/test. Chưa có nghiệp vụ, DB connection, OpenAI call, SSO/RBAC hoặc SharePoint RAG. [Folder map](docs/repository-layout.md) vẫn bao phủ toàn bộ platform.
