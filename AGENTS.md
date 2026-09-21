# Hướng dẫn cho AI coding agent

## Config agent cho tester — 21/09/2026

Implementation mới: docs/implementation/agent-config-editor.md. Migration 0008, FE/API lưu trực tiếp, DB effective registry và runtime snapshot đã có; không còn 501 cho config agent. Skill catalog hiện trống, model_ref seed cùng trỏ một model, direct tools chỉ hỗ trợ leaf specialist. Đọc doc này thay ghi chú config UI chưa xong ở các entry lịch sử; không coi các màn mock khác đã nối registry.

Project Lead xác nhận config agent từ FE để tester thử nhiều cấu hình thuộc deliverable tuần 1. Đọc bổ sung trong docs/specs/007-week1-configuration.md; không trì hoãn feature chỉ vì hero flow đã chạy. Đã chốt sửa agent có sẵn, không cần clone; instructions, model, role/delegation, skills và tools trong catalog được phép. Tester được lưu/apply trực tiếp config trong môi trường demo, không draft/approval config. Project Lead quản lý cấu hình chuẩn trên Google Sheet riêng; không tự tích hợp Sheet. Giữ validation/version/audit và quyền tool/source; approval nghiệp vụ không thay đổi. Đây là cập nhật scope, chưa phải bằng chứng UI/API đã triển khai.

## Ưu tiên delivery — 21/09/2026

Project Lead không yêu cầu đầu tư CI trong giai đoạn này; ưu tiên CD/redeploy khi update sau khi chốt deployment provider. Vẫn kiểm chứng trực tiếp flow thay đổi. Không tự thêm CI gate hoặc coi quyết định này là bỏ kiểm tra quyền/dữ liệu. PR #17/#18 đã được Project Lead yêu cầu merge; flow kế tiếp xem `docs/implementation/approval-handoff-flow.md`. Trạng thái implementation mới xem mục cuối file và docs/implementation/week1-code-completion.md; real SharePoint/RAG vẫn chưa hoàn tất.

Repo cAI đang ở giai đoạn chuẩn bị. Hướng kỹ thuật tuần 1 đã được Project Lead duyệt trong docs/decisions/004-week1-contract-alignment.md; phần ngoài quyết định và thông số còn mở vẫn chờ review. Không hiểu việc tồn tại một tài liệu hoặc template là đã được phép triển khai toàn bộ nội dung.

## Trước khi thực hiện task

Đọc [roadmap](roadmap.md) để xác định mã feature, milestone và câu hỏi mở; kiểm tra trạng thái duyệt trước khi thực hiện. Deadline tuần 1 là 22/09/2026; lịch và phân bổ tuần sau còn chờ xác nhận. Mỗi task cần mã feature/spec, allowed paths, dependency và acceptance; không coi roadmap là lệnh triển khai mọi feature.

Đọc [scope](docs/scope.md), [architecture](docs/architecture.md), [team ownership](docs/teams.md), [CONTRIBUTING](CONTRIBUTING.md) và các ADR liên quan. Phân biệt quyết định đã xác nhận, đề xuất và phần còn mở. Hỏi khi thiếu thông tin ảnh hưởng thiết kế hoặc phạm vi; không tự chốt.

Ba doc để review: [Scope](docs/scope.md) mô tả F01–F34; [Domain model](docs/domain-model.md) thống nhất thuật ngữ; [Module contracts](docs/module-contracts.md) nêu boundary/owner. Hành vi/contract mới trong bản draft chưa phải approval để implement. Các quyết định Q01–Q12 chưa có default; chỉ hỏi khi task phụ thuộc. Hai attachment API/database cũ có scope/constraint chưa khớp; xem [review](docs/reviews/api-database-review-2026-09-18.md), không tự sinh code từ chữ “doc-pinned” hoặc “resolved” trong proposal.

## Giới hạn công việc

- Chỉ sửa trong phạm vi task; không thêm feature, framework hoặc thay đổi contract ngoài phạm vi được duyệt.
- Không ghi đè thay đổi của người khác; giữ diff dễ review.
- Dùng task branch và PR. Không push trực tiếp vào main, không tự merge hoặc tự coi review của agent là approval của con người.
- Không đưa credential, token, dữ liệu công ty thật hoặc agent session log vào repo.
- Không thay real connector bằng fake adapter khi task yêu cầu integration thật. Demo SharePoint dùng tài liệu tổng hợp.
- Không khôi phục Shared VM, computer use hay teach-by-demo từ tài liệu cũ.
- Không sửa diagram khi chưa được yêu cầu.

## Lệnh và kiểm chứng

Scaffold: React + TypeScript + Vite + npm; Python + FastAPI + Pydantic + uv; LangGraph. Testing: Vitest + React Testing Library, pytest, Playwright. Không thêm ESLint/Prettier/Ruff hoặc lint/format gate.

Từ root: `npm ci`, `uv sync --directory backend --locked`; `npm run build`, `npm test`, `npm run test:api`, `npm run test:e2e`. E2E cần browser và cổng 8000/5173 trống. Xem docs/development.md. Không khẳng định check đã chạy nếu chưa chạy; không coi health/smoke graph là feature nghiệp vụ đã hoàn thành.

Báo cáo ngắn gọn: đã thay đổi gì, đã kiểm chứng gì và còn hạn chế nào. Tài liệu và trao đổi dự án dùng tiếng Việt; giữ nguyên thuật ngữ kỹ thuật, API, identifier và tên công nghệ.

## Hero flow GSM tuần 1 — lưu ý trước khi triển khai

Project Lead đã đưa kịch bản GSM/VnExpress → coordinator → SharePoint + KB → human approval; chi tiết và acceptance còn mở. Trước khi làm dataset, prompt hoặc eval cho flow này, đọc [lưu ý demo](docs/decisions/week1-gsm-demo-reminders.md) và raise với Project Lead để phân biệt nghỉ việc/nghỉ làm/không hoạt động, cùng bằng chứng cho giả thuyết mưa lụt. Không tự biến số liệu không hoạt động thành số người nghỉ việc; không coi con số/citation minh họa là sự kiện thật. Đây là nhắc theo công việc, không định kỳ. Đã chốt dùng fixture, SharePoint cho số liệu và KB cho diễn giải/evidence; real connector và real RAG giữ nguyên. Demo dừng sau khi tạo task/notification nhân lực; A01–A06 đã duyệt; metric, fixture cụ thể và thông số còn mở.

## Policy framework — quyết định hiện hành

Đọc [policy decisions](docs/decisions/policy-framework-decisions.md) trước thiết kế authorization/approval. Quyền giới hạn bởi requester hiện tại, agent và task; delegation không tăng quyền; kiểm access trước context. Chỉ human approve; routing theo chuỗi giao việc về human trực tiếp giao task, chỉ escalate cấp trên khi human chủ động yêu cầu. Approval không tự cấp access. Tập trung framework, chưa mở rộng role matrix/edge case hoặc áp dụng system mode quyền độc lập từ POLICY.md cũ. Phân biệt quyết định đã xác nhận với contract/schema và policy chi tiết còn draft.

## Spec tuần 1 — context bắt buộc cho implementation

Đọc [index spec 002–007](docs/specs/README.md) và [flow showcase GSM](docs/specs/002-gsm-week1.md) trước khi viết spec task hoặc code hero flow. Đọc [ADR 004](docs/decisions/004-week1-contract-alignment.md): queue FIFO thay conflict, SSE/outbox/replay, handoff status, caller/HR checks riêng, execution scope và config UI tuần 1 đã được Project Lead duyệt. Hai review 18/09 là lịch sử superseded. P01.6 còn command/rule chi tiết; T01–T10 và physical schema/field review chưa đóng. Không tự thiết kế contract khác hoặc dùng schema mẫu làm DDL đã duyệt. Chỉ implement phần có approval/dependency sẵn sàng; phần khác ghi blocker. Lệnh/source hiện có chỉ chứng minh scaffold. Hai guide giao việc riêng vẫn ngoài commit theo yêu cầu; không dùng chúng làm dependency bắt buộc của doc public trong repo.

## Config runtime/demo — 20/09/2026

Đọc ADR 007: T08 được cấu hình bằng environment có validation; pagination 50/max100. T04 users/grants demo nằm trong config, có negative account không grant. Không hardcode role/secret vào app. T05 và T01/T02 vẫn pending; không áp proposal metric/tenant/SSO. SSE FE, audit failure và queue/lease limits chưa được config task này hoàn tất.

## Flow cơ bản — 20/09/2026

Đọc `docs/implementation/basic-conversation-flows.md` trước sửa chat/human reply. API trả wait/proposal ID; FE không được suy ra proposal ID từ run ID. Reply dùng đúng wait/revision và resume cùng run, không tạo turn mới. Lịch sử model giới hạn theo các lượt trước cùng conversation/agent; không lấy queued message tương lai, không chuyển toàn history sang child. Chat và input flow đã kiểm browser với OpenAI thật; không suy ra SSE FE, audit DB, approver notification, routine hoặc SharePoint/RAG đã xong. PR vẫn cần human review.

## Routine và nested delegation — 21/09/2026

Đọc docs/implementation/demo-fixture-testing.md, routine-alert-flow.md và followup-delegation-flow.md trước sửa các flow này. Routine cần migration 0005 và seed headline agent/grants. Dữ liệu/model scripted trong tests không chứng minh business metric hoặc SharePoint/RAG thật. Không coi file policy demo là bộ policy doanh nghiệp đã chốt. Template metric T01/T02 và môi trường T05 vẫn pending. Approval thuộc coordinator con; root chờ children. Không copy proposal ID sang root hoặc đưa full history sang specialist.

## Hoàn thiện code hero flow — 21/09/2026

Đọc docs/implementation/week1-code-completion.md trước sửa code mới. SSE FE, HR payload/citation, access wait và audit DB đã có implementation trong branch hiện tại; không dựa vào ghi chú thiếu code ở đầu file để làm lại. Cần migration 0006/0007. Run mới pin config; legacy run thiếu snapshot phải tạo request mới, không backfill cấu hình hiện tại. Dataset giữ nguyên chờ Project Lead. Config UI lưu trực tiếp, SharePoint/RAG thật, SSO và deployment chưa hoàn tất. Config agent tuần 1 không còn cần draft/approval theo quyết định mới đầu file; không tự mở rộng quyền tool/source hoặc catalog.
