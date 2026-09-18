# Hướng dẫn cho AI coding agent

Repo cAI đang ở giai đoạn chuẩn bị; bộ tài liệu ban đầu chờ Project Lead duyệt. Không hiểu việc tồn tại một tài liệu hoặc template là đã được phép triển khai toàn bộ nội dung.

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

Project Lead đã đưa kịch bản GSM/VnExpress → coordinator → SharePoint + KB → human approval; chi tiết và acceptance còn mở. Trước khi làm dataset, prompt hoặc eval cho flow này, đọc [lưu ý demo](docs/decisions/week1-gsm-demo-reminders.md) và raise với Project Lead để phân biệt nghỉ việc/nghỉ làm/không hoạt động, cùng bằng chứng cho giả thuyết mưa lụt. Không tự biến số liệu không hoạt động thành số người nghỉ việc; không coi con số/citation minh họa là sự kiện thật. Đây là nhắc theo công việc, không định kỳ. Đã chốt dùng fixture, SharePoint cho số liệu và KB cho diễn giải/evidence; real connector và real RAG giữ nguyên. Demo dừng sau khi tạo task/notification nhân lực; chưa chốt spec/acceptance chi tiết.

## Policy framework — quyết định hiện hành

Đọc [policy decisions](docs/decisions/policy-framework-decisions.md) trước thiết kế authorization/approval. Quyền giới hạn bởi requester hiện tại, agent và task; delegation không tăng quyền; kiểm access trước context. Chỉ human approve; routing theo chuỗi giao việc về human trực tiếp giao task, chỉ escalate cấp trên khi human chủ động yêu cầu. Approval không tự cấp access. Tập trung framework, chưa mở rộng role matrix/edge case hoặc áp dụng system mode quyền độc lập từ POLICY.md cũ. Phân biệt quyết định đã xác nhận với contract/schema và policy chi tiết còn draft.

## Spec tuần 1 — context bắt buộc cho implementation

Đọc [index spec 002–006](docs/specs/README.md) và [flow showcase GSM](docs/specs/002-gsm-week1.md) trước khi viết spec task hoặc code hero flow. Mapping execution/state, API/event, policy và source schemas đã có proposal chung; không tự thiết kế mỗi nhóm một contract. P01–P06 còn chờ review, không biến nullable task, polling, thread mapping, fixture adapter hoặc schema mẫu thành quyết định đã duyệt. P02.1 đã có [review 18/09](docs/reviews/spec004-p02-review-2026-09-18.md) ghi gap G01–G09 và P02.3 ghi gap H04–H08 (dedupe duy nhất trên POST messages, digest canonical, vòng đời idempotency key, 409 phân biệt nguyên nhân, semantics `expected_version`/`proposal_revision`); cần xử lý trong Spec 004 và khóa enum cùng P03.3/P03.9 trước khi tick P02, không coi bộ route/field hiện tại là đã sạch để implement. Chỉ implement phần có approval/dependency sẵn sàng; phần khác ghi blocker. Lệnh/source hiện có chỉ chứng minh scaffold. Hai guide giao việc riêng vẫn ngoài commit theo yêu cầu; không dùng chúng làm dependency bắt buộc của doc public trong repo.
