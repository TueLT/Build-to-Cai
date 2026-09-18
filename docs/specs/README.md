# Spec và contract tuần 1 — GSM

> Draft v0.1 · 18/09/2026 · review 22/09/2026. Đây là gói thiết kế để review, chưa phải code hoặc approval cho mọi lựa chọn bên dưới.

## Đọc theo thứ tự

| Tài liệu | Trả lời câu hỏi | Nhóm review |
| --- | --- | --- |
| [002 — Hero flow](002-gsm-week1.md) | Demo gì, human thấy gì, dừng ở đâu, kiểm thế nào? | Project Lead + tất cả leads |
| [003 — Execution và state](003-execution-state.md) | Task/run/conversation nối thế nào, checkpoint và delegation vận hành ra sao? | AI + BE |
| [004 — API và event](004-api-events.md) | FE/BE/AI truyền dữ liệu gì, lỗi và effect nào cần ghi nhận? | BE + FE + AI + DEVOPS |
| [005 — Policy framework](005-policy-framework.md) | Check ở đâu, trusted context gồm gì, approval do ai xử lý? | Project Lead + BE + AI |
| [006 — Source và dataset](006-demo-data.md) | SharePoint/KB cung cấp gì, schema và evidence nối ra sao? | Project Lead + DEVOPS + AI + TESTING |

**Nguồn quyết định:** [scope](../scope.md), [policy](../decisions/policy-framework-decisions.md), [demo](../decisions/week1-gsm-demo-reminders.md). Quyết định đã xác nhận không bị thay bằng proposal trong spec. [Spec 001](001-application-scaffold.md) chỉ chứng minh scaffold; chưa chứng minh flow này chạy.

## Những proposal phải review trước code phụ thuộc

| ID | Proposal cụ thể trong bộ spec | Ai chốt / phần bị chặn |
| --- | --- | --- |
| P01 | Run có `task_id` nullable; một run cho mỗi agent execution, child run cho delegation; một active top-level turn/conversation | Project Lead + BE/AI; schema và lifecycle |
| P02 | Bộ field/enum, HTTP paths, JSON event v1; frontend đọc snapshot/polling trước, không yêu cầu SSE/WS tuần 1. [Review P02.1/P02.3](../reviews/spec004-p02-review-2026-09-18.md) ghi gap G01–G09 (P02.1) và H04–H08 (P02.3) cần xử lý trong spec trước khi duyệt | BE + FE/AI, Project Lead review; contract client/server |
| P03 | `thread_id = run_id`, PostgreSQL checkpoint; durable pending dispatch, effect key và notification record | AI + BE; persistence, resume, idempotency |
| P04 | Fixture headline adapter; Web app làm kênh showcase tuần 1; thao tác kích routine để rehearsal dùng cùng execution path | Project Lead + FE/BE/DEVOPS; intake/UI demo. Teams vẫn trong scope platform |
| P05 | Policy evaluator interface v1 và một permission matrix chỉ cho các actor/tài nguyên demo | Project Lead + BE/DEVOPS; integration/context/approval. Không chọn OPA hay policy engine mới |
| P06 | Dataset metric theo ngày/khu vực, source schemas và split ingestion/retrieval; định nghĩa chỉ số do Project Lead cung cấp | Project Lead + AI/DEVOPS/TESTING; fixture, tính toán và expected answer |

**Thông tin vẫn cần cung cấp:** timezone/cách rehearsal 9h; tên tài khoản/site/connection; nghĩa chỉ số, baseline/ngưỡng; model và embedding/version, vector backend, SQL driver/migration, budget/timeouts và ngưỡng eval. Không bịa giá trị để đóng blocker. Quyền tiếp cận dữ liệu, SSO và credential setup phải có bằng chứng môi trường, không được thay bằng `authorized=true` từ frontend.

## Thứ tự bàn giao và thực hiện

1. Project Lead + leads review flow/acceptance, chốt P01–P06 theo phần cần triển khai; ghi người/ngày/PR phê duyệt. Không coi merge doc tự động duyệt mọi placeholder.
2. BE/AI thống nhất contract/state; DEVOPS chuẩn bị source/identity; FE làm UI theo cùng payload. Khi contract được duyệt, có thể dùng fixture response để phát triển độc lập nhưng phải ghi rõ mock.
3. Tích hợp nguồn thật, model và harness; TESTING kiểm từ UI đến durable effect, AI đánh giá prompt/team/harness. Không dùng health test hoặc output mẫu thay evidence.

**Mỗi task:** Fxx + spec/phiên bản + owner/reviewer + allowed paths + dependency + acceptance + lệnh kiểm chứng thực tế. Owner/module theo [Teams](../teams.md), [Folder map](../repository-layout.md). Không sửa database/schema của module khác để né contract.

Hai guide riêng AI + TESTING và DEVOPS không thuộc gói commit này theo yêu cầu. Bộ spec này tự đủ context, không phụ thuộc link tới file local chưa publish.
