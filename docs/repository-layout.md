# Cấu trúc thư mục dự án

> Cấu trúc để review cho toàn bộ platform. Application scaffold hiện chạy được ở apps/web, backend/api và harness smoke; các folder nghiệp vụ còn lại vẫn giữ chỗ.

## Cây thư mục mới

Các folder trống có `.gitkeep` để Git lưu lại. Cây dưới đây chỉ liệt kê folder bổ sung; giữ nguyên những tài liệu đang có tại root và trong `docs/`.

```text
├── apps/
│   └── web/
├── backend/
│   ├── api/
│   ├── task_services/
│   ├── agents/
│   ├── harness/
│   │   ├── coordination/
│   │   └── runtime/
│   ├── integrations/
│   │   └── sharepoint/
│   ├── gateways/
│   │   └── teams/
│   ├── knowledge/
│   │   ├── ingestion/
│   │   └── retrieval/
│   ├── memory/
│   ├── skills/
│   ├── governance/
│   │   ├── auth/
│   │   ├── approvals/
│   │   ├── audit/
│   │   └── credentials/
│   ├── observability/
│   ├── persistence/
│   ├── migrations/
│   └── tests/
│       └── unit/
├── contracts/
│   ├── api/
│   ├── events/
│   └── tools/
├── configs/
│   ├── prompts/
│   ├── agents/
│   ├── teams/
│   └── skills/
├── evals/
│   ├── datasets/
│   ├── harness/
│   ├── prompts/
│   ├── templates/
│   ├── rag/
│   ├── skills/
│   ├── graders/
│   └── runners/
├── tests/
│   ├── integration/
│   ├── e2e/
│   └── fixtures/
│       └── sharepoint/
├── infra/
│   ├── environments/
│   ├── deployment/
│   └── observability/
├── tools/
│   ├── setup/
│   ├── checks/
│   └── demo/
├── docs/
│   ├── architecture/
│   ├── ux/
│   ├── deployment/
│   └── test-plans/
└── .github/
    ├── workflows/
    └── ISSUE_TEMPLATE/
```

## Trách nhiệm và ranh giới

| Đường dẫn | Mục đích |
| --- | --- |
| `apps/web/` | React + TypeScript + Vite do FE phụ trách, dùng npm workspace. Chưa chọn router hoặc UI library. |
| `backend/api/` | API boundary cho FastAPI; validation và chuyển request tới module phụ trách. |
| `backend/task_services/` | Task, conversation/session, routine và human reply/approval intake. |
| `backend/agents/` | Quản lý agent registry, cấu hình và team template ở tầng platform. |
| `backend/harness/coordination/` | Admission, dispatch, vòng đời run, checkpoint, delegation và resume/wait. |
| `backend/harness/runtime/` | Context Builder, Model Call, Check/Record/Route Output; chạy coordinator và specialist. |
| `backend/integrations/` | Real connector/tool adapter do DEVOPS phụ trách với BE hỗ trợ; SharePoint là connector đầu tiên đã xác nhận. |
| `backend/gateways/teams/` | Kênh prompt/reply qua Teams; không chứa chức năng theo dõi group chat. |
| `backend/knowledge/` | Ingestion/index và retrieval cho RAG; chưa chọn embedding model hoặc vector storage. |
| `backend/memory/` | Đọc/ghi persistent facts, lessons và preferences theo scope. |
| `backend/skills/` | Đọc/quản lý skill, synthesis từ trace và vòng đời validation/review/publication. |
| `backend/governance/` | Framework dùng chung cho authorization, approval, audit và credential boundary; các module khác gọi framework này. |
| `backend/observability/` | Instrumentation trong ứng dụng; tách khỏi cấu hình hạ tầng thu thập telemetry. |
| `backend/persistence/`, `backend/migrations/` | Truy cập dữ liệu (SQLAlchemy Core, psycopg 3) và migration Alembic theo ADR 005. |
| `backend/domain/` | Kiểu dữ liệu và hàm thuần dùng chung (canonical digest, trạng thái proposal); không import module backend khác. |
| `backend/tests/unit/` | pytest cho backend; Vitest + React Testing Library đặt cạnh source trong apps/web/src. |
| `contracts/` | Nơi tổ chức contract API/event/tool. Trước khi thêm schema, BE và nhóm sử dụng phải chọn nguồn chính; không sửa tay nhiều bản schema trùng nhau. |
| `configs/` | Prompt, agent/team template và skill configuration cần version trong repo; không thay database lưu trạng thái runtime. |
| `evals/` | Dataset, case, grader và runner cho harness, prompt, team template, RAG và skill; chưa chọn evaluation framework. |
| `tests/integration/`, `tests/e2e/` | Kiểm chứng liên module và flow hoàn chỉnh; không trộn với benchmark chất lượng agent. |
| `tests/fixtures/sharepoint/` | Tài liệu/dữ liệu tổng hợp chuẩn bị cho demo; phải đưa lên SharePoint thật khi kiểm chứng real connector. Không thay connector bằng fake adapter. |
| `infra/` | Môi trường, deployment và observability infrastructure. Chưa thêm Docker, Terraform hoặc cloud-specific config. |
| `tools/` | Script setup, kiểm tra và chuẩn bị/reset demo khi được triển khai. |
| `docs/architecture/`, `docs/ux/`, `docs/deployment/`, `docs/test-plans/` | Tài liệu chi tiết sau này; overview hiện có trong các file `docs/*.md` vẫn giữ nguyên. |
| `.github/workflows/`, `.github/ISSUE_TEMPLATE/` | CI build/test trong workflows/ci.yml; ISSUE_TEMPLATE vẫn giữ chỗ. |

## Quy tắc sử dụng

Folder là ranh giới trách nhiệm logic, không khẳng định mỗi folder là service/process hoặc Python package riêng. Đã có dependency manifest, lockfile, application entrypoint và lệnh run/test trong [Development](development.md). Chưa có database connection hoặc migration.

BE phụ trách skeleton/API; AI phụ trách harness và evaluation; DEVOPS phụ trách integration và deployment; FE phụ trách frontend. Project Lead vẫn là primary owner của governance, RAG và memory/skills. Vị trí code trong `backend/` không chuyển ownership từ AI/DEVOPS sang BE. Xem [Teams](teams.md).

Tài liệu thiết kế chi tiết phải liên kết từ [Architecture](architecture.md), tránh nhiều bản overview cùng tự nhận là nguồn chính thức. Chưa thay đổi các ADR hoặc scope đã có.

`configs/skills/` giữ cấu hình/nội dung skill có version; `backend/skills/` giữ logic xử lý. `evals/datasets/` có thể tham chiếu fixture dùng chung; không cần sao chép cùng dataset sang nhiều nơi.

Khi folder có file thật, có thể bỏ `.gitkeep` tương ứng trong cùng PR. Không thêm Shared VM, computer use hoặc teach-by-demo. Không lưu credential, nội dung công ty thật, runtime checkpoint hoặc log thô trong các folder giữ chỗ.
