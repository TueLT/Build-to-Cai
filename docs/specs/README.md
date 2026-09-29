# Spec và contract tuần 1 — GSM

## Spec đề xuất đang chờ lựa chọn

| Spec | Nội dung | Trạng thái |
| --- | --- | --- |
| [024](024-web-search-options.md) | F21 — Các lựa chọn tích hợp tìm kiếm và đọc web; kiến trúc, provider, phạm vi thử nghiệm và quyết định cần duyệt | Draft; chưa chọn phương án hoặc cho phép triển khai |

> **Cập nhật 24/09/2026** theo [ADR 009](../decisions/009-platform-first-scope-reset.md): Spec 002 và 006 (nội dung GSM v0) thành tài liệu tham khảo cho GSM Template v1. Spec 003/004/005/007 vẫn là contract nền tảng cho phần không đổi; spec bước 4 (Template, member, assignment) sẽ cập nhật phần handoff/approval.

> Cập nhật 19/09/2026 · review demo 22/09/2026. Project Lead đã duyệt các hướng sửa qua yêu cầu cập nhật/approve PR #6. Approval thiết kế không chứng minh code đã chạy; field/parameter còn mở phải được owner chốt trước implementation phụ thuộc.

| Spec | Nội dung | Owner phối hợp |
| --- | --- | --- |
| [002](002-gsm-week1.md) | Hero flow GSM, A01–A06, điểm dừng HR | Project Lead + leads |
| [003](003-execution-state.md) | Nullable task, queue FIFO, run/assignment, checkpoint, effect/outbox | BE + AI |
| [004](004-api-events.md) | API/schema, queue/human reply, full approval payload, handoff status, SSE/replay | BE + FE + AI/DEVOPS |
| [005](005-policy-framework.md) | Caller/recipient checks, execution scope, approval và derived-content access | Project Lead + BE/AI/DEVOPS |
| [006](006-demo-data.md) | Source/result schemas, SharePoint compute và KB ingest/retrieve | AI + DEVOPS + BE/TESTING |
| [007](007-week1-configuration.md) | Agent/delegation/routine configuration UI/API và C01–C04 | FE + BE + AI/DEVOPS/TESTING |

## Spec UI demo

Không thuộc bộ contract tuần 1 ở trên. Đây là spec giao diện chạy trên dữ liệu/danh tính demo, phải
được thay thế khi task nền tảng tương ứng hoàn thành.

| Spec | Nội dung | Phụ thuộc chưa đóng |
| --- | --- | --- |
| [008](008-man-dang-nhap-demo.md) | Màn đăng nhập demo, UI-only trên danh tính demo | F24 / T05 (SSO) |

## Quyết định hiện hành

[ADR 004](../decisions/004-week1-contract-alignment.md) giải quyết xung đột PR #6; [file P01/P03/P04/P06](../decisions/p01-p03-p04-p06-decisions.md) giữ bằng chứng 18/09; [todo](../../todo.md) theo dõi phần còn mở. Hai review ngày 18/09 chỉ là lịch sử; đoạn chưa duyệt/polling/live-only/seed-only trong lịch sử không áp dụng thay spec hiện hành.

| Nhóm | Đã duyệt hướng | Phần chưa đóng |
| --- | --- | --- |
| P01 | Nullable task, shared investigation task, child run, HR task riêng, FIFO | P01.6: backend phân loại đã chọn, command grammar/rule/ambiguity detail còn review |
| P02 | Pydantic source, idempotency, discovery/mark-read, handoff API, SSE outbox/replay | Final schema/enum, cursor ordering, event typegen và T08 |
| P03 | thread_id=run_id, PostgreSQL checkpoints, state/effect/receipt | BE/AI rà physical fields/constraints/worker/migration |
| P04 | Web app/fixture adapter, A01–A06, config UI + routine tuần 1 | Field validation/timezone/catch-up; task contract Spec 007 |
| P05 | Python framework in-process, current execution scope, human approval, caller/HR checks riêng | Matrix values, read audit failure, expiry/limits; không enterprise role catalog |
| P06 | Aggregate ngày/khu vực/metric, source schemas, compute/RAG thật, corpus demo giới hạn | Metric/window/baseline/evidence, fixture list, parser/model/vector |

## Thực hiện

1. Giao task có Fxx + spec/version + owner/reviewer + allowed paths + dependency + acceptance. Finalize schema/enum/serializer của contract trước khi FE/BE/AI viết các bản riêng.
2. BE/AI làm persistence/state; FE dùng generated types; DEVOPS chuẩn bị identity/source; TESTING chuẩn bị evidence. UI mock được ghi rõ, không thay real connector/RAG trong acceptance.
3. Các T01–T10 chưa có giá trị không được đóng bằng default bịa. Raise nghĩa nghỉ việc/nghỉ làm/không hoạt động và bằng chứng mưa lụt trước dataset/prompt/eval. Không đóng toàn Q01–Q12 chỉ vì phần hero flow đã có hướng.

[Spec 001](001-application-scaffold.md) chỉ là scaffold; các spec trên mô tả đích. Hai guide riêng AI+TESTING và DEVOPS vẫn không thuộc lần publish này và không là dependency để đọc bộ spec.
