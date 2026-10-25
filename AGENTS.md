# Hướng dẫn cho AI coding agent

## Hướng hiện hành — 21/10/2026: production (đọc trước nhất)

Owner (Project Lead) chốt ngày 21/10/2026: demo đã xong, cAI chuyển sang làm sản phẩm production. Mục tiêu là một platform dùng được như sản phẩm thương mại, chạy trên AWS; plan sống và scorecard do owner giữ ngoài repo. Các điểm dưới đây thay phần tương ứng ở các mục sau; phần còn lại vẫn hiệu lực.

- **Use case đầu tiên:** đội agent digital marketing cho doanh nghiệp nhỏ (một người) tại Việt Nam, làm dưới dạng Template sau khi platform xong. Kênh đầu tiên: Meta, TikTok, Google.
- **Hạ tầng:** AWS (ap-southeast-1) dựng bằng Terraform. VPS cũ đóng băng; workflow deploy lên VPS (`.github/workflows/cd.yml`) là legacy, chỉ deploy khi `VPS_DEPLOY_ENABLED = 'true'`.
- **Cổng merge là full suite chạy tại máy (owner, 22/10):** build, Vitest, pytest (unit và DB), Playwright E2E (cả `npm run test:e2e:journeys`) và eval phải xanh trước khi merge, chạy trên laptop của owner; laptop offline thì PR chờ. Không chạy GitHub Actions: mọi commit push và tiêu đề merge commit có `[skip ci]`, không chạy lại hay kích workflow; PR ghi rõ test đã chạy tại máy. Workflow trong `.github/workflows/` giữ lại cho sau này (thay câu "Không đầu tư CI" ở mục Lệnh).
- **Model:** nhiều provider (OpenAI, Anthropic, endpoint OpenAI-compatible), key riêng theo org (BYOK), đo usage và trần chi phí theo org.
- **Eval:** eval runner và eval suite thuộc scope platform (thay câu "Eval runner do team AI làm, ngoài scope platform").
- **Computer use:** agent được dùng trình duyệt và desktop trong máy ảo riêng của từng agent, có live view, take over và duyệt hành động hệ trọng. Thay quy tắc cấm computer use và teach-by-demo ở mục Giới hạn; Shared VM vẫn không khôi phục.
- **Multi-tenant:** row-level security theo org cho mọi bảng thuộc org; route mới vẫn cần dòng trong `backend/tests/route_authorization.py`.
- **Merge:** trong round 1 của plan production, các thread của plan được owner cho phép tự merge PR của mình khi full suite và browser pass xanh. Ngoài plan này giữ quy tắc "không tự merge".
- **Lịch:** vẫn không tự đặt ngày hay lịch.

## Hướng trước đó — 24/09/2026

Project Lead đã reset scope. Hai nguồn hiện hành là [ADR 009](docs/decisions/009-platform-first-scope-reset.md) và [Scope v1.0](docs/scope.md); knowledge theo [ADR 010](docs/decisions/010-knowledge-retrieval-strategies.md).

- **Nguyên tắc:** con người và agent là đồng nghiệp. cAI là platform áp dụng được mọi use case mà không sửa core. Làm platform trước, vertical sau.
- **Template:** mỗi use case/org có một Template, là profile của org/use case. Template chỉ chứa cấu hình; nội dung ở nguồn (Drive, connector) — Spec 032. Template nằm trong `templates/<name>/`. Core không được chứa code riêng của một kịch bản. Ngoại lệ duy nhất cho việc sửa core là thêm một loại connector mới.
- **GSM:** GSM v0 (hero flow tuần 1) chuyển sang nhánh legacy. GSM Template v1 chỉ bắt đầu sau khi qua cổng platform (Scope §5). Không thêm logic GSM hay HR vào core.
- **Feature legacy:** không tự khôi phục F07, F08, F16, F18, SharePoint scaffold, F23, Settings mock, F28, F30–F32 hoặc màn mock nếu task không yêu cầu rõ. Telegram gateway (Spec 027, ADR 012) là legacy từ 16/10/2026: đã tháo khỏi app (không route API, không trang web, không script dev), code còn ở `backend/gateways/telegram/`; không nối lại hay làm thêm cho Telegram nếu task không yêu cầu rõ. F17 (skill) đã quay lại dưới dạng skill trong Template (bổ sung ADR 009, 25/09/2026).
- **Thứ tự việc:** theo Scope §5. Bước 4 (Template, member, assignment) cần spec đã duyệt trước khi code.
- **Lịch:** do Project Lead quản lý. Không tự đặt ngày hay lịch trong tài liệu, plan hoặc ticket.
- **Integrations:** một thành viên team phụ trách; từ 21/10 connector Meta, TikTok và Google thuộc plan production (phối hợp, không làm đè). Eval runner thuộc scope platform (Hướng 21/10).

## Trước khi thực hiện task

- Đọc Scope v1.0 để biết Fxx hoặc bước, trạng thái (Core / Legacy / Hoãn) và câu hỏi mở. Mỗi task cần có mã F hoặc bước, allowed paths, dependency và acceptance.
- Đọc [architecture](docs/architecture.md), [domain model](docs/domain-model.md), [module contracts](docs/module-contracts.md), [team ownership](docs/teams.md), [CONTRIBUTING](CONTRIBUTING.md) và các ADR liên quan.
- Phân biệt quyết định đã xác nhận, đề xuất và phần còn mở. Hỏi khi thiếu thông tin ảnh hưởng đến thiết kế hoặc scope; không tự chốt.
- `roadmap.md`, `todo.md` và [review 18/09](docs/reviews/api-database-review-2026-09-18.md) chỉ còn là lịch sử. Không sinh code từ chữ "doc-pinned" hay "resolved" trong proposal cũ.

## Giới hạn công việc

- Chỉ sửa trong phạm vi task. Không thêm feature, framework hoặc thay đổi contract ngoài phạm vi đã duyệt.
- Không ghi đè thay đổi của người khác; giữ diff dễ review.
- Dùng task branch và PR. Không push trực tiếp vào main, không tự merge, không coi review của agent là approval của con người.
- Không đưa credential, token, dữ liệu công ty thật, người thật hoặc agent session log vào repo. Template chỉ chứa role và người demo tổng hợp.
- Không thay real connector bằng fake adapter khi task yêu cầu integration thật. Dữ liệu demo dùng tài liệu tổng hợp.
- Không khôi phục Shared VM. Computer use và teach-by-demo quay lại theo Hướng 21/10 (mỗi agent một máy riêng).
- Không sửa diagram khi chưa được yêu cầu.

## Lệnh và kiểm chứng

**Stack:**

- Frontend: React + TypeScript + Vite + npm.
- Backend: Python + FastAPI + Pydantic + uv, LangGraph.
- Test: Vitest + React Testing Library, pytest, Playwright.
- Không thêm ESLint, Prettier, Ruff hay gate lint/format. Cổng merge là full suite chạy tại máy (Hướng 21/10, sửa 22/10). CD lên VPS đã dừng hẳn; deploy mới đi qua AWS và không tự chạy deploy production.

**Lệnh (chạy từ root):**

- Cài đặt: `npm ci`, `uv sync --directory backend --locked`.
- Kiểm tra: `npm run build`, `npm test`, `npm run test:api`, `npm run test:db` (integration, cần `npm run db:up`), `npm run test:e2e`, `npm run test:e2e:journeys` (hành trình J1–J8 ở tiếng Việt và tiếng Anh, desktop và điện thoại; test gắn `@goal:J<n>` viết chữ giao diện qua `t()`/`tKey()`/`tPattern()` của `tests/e2e/support/journey.ts`, xem docs/development.md).
- Full suite trước merge: `npm run test:full` (build, Vitest, unit, DB lần lượt, rồi `npm run test:e2e:all`: E2E thường chia theo file cùng bốn project hành trình, chạy song song trên tối đa 4 stack E2E riêng; bảng thời gian và kết quả ở cuối, log ở `.local/test-full/`). PR chỉ sửa web: `npm run test:full -- --skip unit,db`.
- DB cần migrate tới head: `npm run db:migrate`. Migration mới: ngay trước khi mở PR, xem migration mới nhất của main và đặt `down_revision` theo nó (các thread song song hay lấy trùng số Alembic). `templates/` chứa Template thật `green_sm_fleet` (định nghĩa của org gốc org-green-sm, người demo ở `configs/environments/local/people-green-sm.yaml`, cũng là danh sách người mẫu ở màn đăng nhập FE; Spec 087 §11, sửa 19/10/2026: org gốc chỉ chạy Template quản trị `starter`, GSM chạy trong space "Ban Quản lý đội xe" mở từ `configs/environments/local/spaces-green-sm.yaml` với thư mục Drive ở `configs/environments/local/slots-green-sm.yaml`; `npm run dev:all` tự chuẩn bị cả ba) và Template khởi đầu `starter` của org mới (Spec 089): `npm run org:create -- --org <org> --name "<tên>" --admin <id> --admin-name "<tên>" [--admin-email <email>]` tạo org chỉ có admin và trợ lý quản trị; `dev:all` tự tạo org trống `org-new` (admin `user-new-admin`, `configs/environments/local/people-new-org.yaml`) một lần, không seed lại. Các Template mẫu `_sample*` là fixture test ở `backend/tests/fixtures/templates/` (người ở `backend/tests/fixtures/people/people.yaml`), chỉ dùng cho pytest/E2E; cần thì seed `_sample` + `_sample_b` vào DB local bằng `npm run template:seed-fixtures`. Seed/export từng Template bằng `npm run template:seed -- <dir> --org <org> [--slots <file>]` và `npm run template:export -- --org <org> <dir>`. Org chưa có Template bị từ chối (`template_not_configured`); không còn `seed:demo`/cấu hình file.
- E2E cần browser và cổng 8000/5173 còn trống; hiện còn dùng persona GSM cũ của FE. Worker chạy bằng `npm run dev:worker`; thiếu worker thì run không được xử lý. Xem thêm docs/development.md.

**Báo cáo:**

- Không khẳng định một check đã chạy nếu chưa chạy.
- Không coi health/smoke graph hoặc dữ liệu/model scripted trong test là bằng chứng feature nghiệp vụ, số liệu hay RAG thật đã xong.
- Báo cáo ngắn gọn: đã thay đổi gì, đã kiểm chứng gì, còn hạn chế nào.
- Tài liệu và trao đổi dự án dùng tiếng Việt; giữ nguyên thuật ngữ kỹ thuật, API, identifier và tên công nghệ.

## Governance — quyết định hiện hành

Đọc [policy decisions](docs/decisions/policy-framework-decisions.md) trước khi thiết kế authorization hoặc approval.

**Quy tắc:**

- Quyền của một run = requester ∩ agent ∩ task. Delegation không tăng quyền. Kiểm access trước khi dựng context.
- Quyền dùng tool (mọi tool, kể cả built-in) = requester có `agent.execute` trên agent của run (và chuỗi delegate) + tool bind cho agent; không khai grant tool theo role (`tool.execute` trong `roles.yaml` bị từ chối). Corpus giữ `readers`. Chỉ `connector.manage` đưa tool connector mới vào org, chọn trong danh mục connector của deployment (Spec 016).
- Chỉ con người phê duyệt, trừ một ngoại lệ: ở chế độ duyệt Tự động, bộ duyệt tự động được duyệt effect thay requester ([ADR 014](docs/decisions/014-approval-classifier-auto-mode.md)); effect luôn cần người duyệt và approval rule của Template vẫn do người duyệt. Approval không tự cấp access. Agent không tự escalate; chỉ escalate lên cấp trên khi con người yêu cầu.
- Mọi route API phải gọi authorization qua `PlatformServices.authorize` để quyết định được ghi audit.
- Grant sinh từ role do Template khai báo; người thật được gắn vào role lúc chạy. Allowlist MCP server là danh mục connector (`CAI_MCP_DIRECTORY_FILE`), không nhận URL từ người dùng.
- Sửa role/quyền trong org chỉ qua tab Role config trong `/admin/` (Spec 056, `role.manage` trên `org:<org_id>`, lưu = Template version mới, chỉ `local`/`test`/`demo`) và đang chờ Project Lead duyệt spec; gắn người vào role vẫn bằng seed people file.
- Người không có quyền ghi Template gửi **ticket** mô tả vấn đề/nhu cầu (Spec 065, draft chờ duyệt; thay Spec 058 — UI 058 đã tháo, code 058 xóa ở đợt sau): `ticket.create` / `ticket.manage` trên `org:<org_id>`, agent làm thay qua built-in `ticket_*` với quyền = requester ∩ agent bind tool. Admin quyết định thay đổi; trợ lý quản trị của Template đề xuất bằng `template_update`, **luôn chờ con người duyệt thẻ diff** (kể cả chế độ Tự động, không qua bộ duyệt tự động) và áp bằng đúng service của `PUT /admin/template-config` dưới quyền người duyệt. Thay đổi Template chỉ áp sau khi con người duyệt; không dựng luồng duyệt riêng.
- Route mới phải có dòng trong `backend/tests/route_authorization.py`; thiếu thì route-coverage test fail.
- `CAI_ENV` bắt buộc (`local`/`test`/`demo`/`production`); dev identity và config editor chỉ chạy ở `local`/`test`/`demo`; `demo` phải nằm sau access gate.

Năm governance gaps phát hiện ngày 24/09 đã đóng ở bước 5 (nhánh `feat/platform-core`); chi tiết trong `docs/implementation/platform-core.md`.

## Quy tắc kỹ thuật vẫn hiệu lực

Chi tiết trong `docs/implementation/`. Các doc đó mô tả code hiện có; phần gắn GSM trong đó chỉ còn là tham khảo.

**Chat và human reply** (`basic-conversation-flows.md`):

- API trả về wait ID và proposal ID; FE không được suy ra proposal ID từ run ID.
- Reply dùng đúng wait/revision và resume cùng run, không tạo turn mới.
- Lịch sử đưa vào model chỉ gồm các lượt trước trong cùng conversation và cùng agent; không lấy queued message tương lai, không chuyển toàn bộ history sang child.

**Delegation lồng nhau** (`followup-delegation-flow.md`):

- Approval thuộc coordinator con; root chờ các children.
- Không copy proposal ID lên root.

**Pin cấu hình** (`run-config-pinning.md`, `agent-config-editor.md`):

- Run mới pin snapshot cấu hình (migration 0007) và đọc effective registry từ DB (migration 0008).
- Run cũ thiếu snapshot phải tạo request mới, không backfill.
- Config agent lưu trực tiếp, không qua draft/approval, nhưng vẫn giữ validation, version và audit.

**Runtime config** (ADR 007):

- T08 lấy từ environment, có validation; pagination mặc định 50, tối đa 100.
- Không hardcode role hay secret vào app.

**SSE:** FE dùng stream có `Last-Event-ID`, có fallback polling khi stream lỗi.

**Knowledge** (ADR 010):

- Chiến lược truy xuất do Template chọn theo từng corpus; quyền cấp theo corpus.
- Số liệu đi qua tool, không qua RAG.
- Mọi thay đổi truy xuất phải vượt baseline trên retrieval eval.
