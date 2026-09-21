# ADR 004 — Đồng bộ contract tuần 1

> Accepted về hướng thiết kế · 19/09/2026 · Project Lead duyệt qua yêu cầu “update and approve pr”, sau đề xuất xử lý tám nhóm vấn đề của PR #6. Không ghi nhận thay approval của team lead; chưa phải bằng chứng implementation.

## Bối cảnh và thứ tự áp dụng

File [quyết định P01/P03/P04/P06](p01-p03-p04-p06-decisions.md) ghi nhận quyết định ngày 18/09. PR #6 bổ sung P02/P05 nhưng còn mâu thuẫn về queue, cấu hình tuần 1, actor khi authorize và delivery SSE. ADR này ghi hướng sửa đã được Project Lead duyệt ngày 19/09. Phần khác giữ nguyên; thông số chưa chọn vẫn mở.

Khi đọc: ADR này → Spec 002–007 hiện hành → checklist todo. Hai review ngày 18/09 là lịch sử, không phải contract hiện hành. Bản attachment được giữ nguyên để truy vết; đoạn nói chưa đồng bộ spec đã được lần cập nhật này thay thế.

## Quyết định

| Mã | Hướng đã duyệt | Thay thế / hệ quả |
| --- | --- | --- |
| D01 | Dispatch HR kiểm binding, quyền requester/agent trong execution scope, rồi quyền nhận nội dung của HR riêng | Không dùng context HR để cấp quyền create cho caller; approval không cấp access |
| D02 | SSE fetch-based + PostgreSQL transactional outbox, retained delivery/replay, cursor riêng stream; subscribe ready → buffer → snapshot → reconcile | Thay live-only, snapshot trước subscribe và không replay; thêm bảng/dispatcher, không thêm broker |
| D03 | Handoff status bền `pending|waiting_access|succeeded|failed`, đọc theo proposal/revision và event báo thay đổi | UI không chờ notification riêng HR; correlation chỉ truy vết, không là effect identity |
| D04 | FIFO bền theo conversation; wait vẫn giữ slot; human reply/approval phục vụ run hiện tại không vào queue mới | Thay active-turn conflict. Terminal success/failure/cancel giải phóng slot. Cho hủy queued request; sửa bằng hủy/gửi mới |
| D05 | UI cấu hình agent, delegation và routine phục vụ showcase tuần 1; config version pin khi run bắt đầu | Thay seed-only. Không cấp thêm quyền qua UI; áp dụng config theo policy approval |
| D06 | Backend/runtime phân loại work từ command hoặc prompt thường; hỏi lại khi mơ hồ, FE không quyết `chat|work` | Hướng P01.6 được duyệt; command grammar/rule phân loại cụ thể còn phải review. Tool call không tự tạo task |
| D07 | Approval API trả canonical payload đầy đủ, recipient, revision, digest, hạn và effect ref | Summary chỉ dành feed; thay recipient/nội dung phải duyệt revision mới |
| D08 | ExecutionContext dùng `execution_scope_ref` cho run; human read có context không run/task | Thay mandatory task scope; scope chưa resolve không có nghĩa toàn quyền |
| D09 | Thiếu quyền HR trước handoff chặn toàn bộ; khi đọc lại phải kiểm cả nội dung dẫn xuất và evidence | Không chỉ ẩn link trong khi vẫn lộ summary; source_task_id chỉ provenance |
| D10 | Dedupe POST bằng Idempotency-Key, bỏ client_message_id; API discovery conversation/task và mark-read notification | Không hardcode conversation ID; API routes/field cụ thể ở Spec 004 |
| D11 | REST xuất FastAPI OpenAPI; SSE event xuất Pydantic JSON Schema riêng; FE generate types | Không dùng app.webhooks cho SSE. Công cụ event typegen cụ thể chưa chọn |

## Cập nhật D05 — 21/09/2026

Project Lead cho tester sửa config agent có sẵn và lưu/apply trực tiếp trong môi trường demo tuần 1; không draft/approval config. Cấu hình chuẩn quản lý trên Google Sheet riêng, không yêu cầu integration/sync. Thay phần approval config của D05; giữ version pinning, validation, audit, quyền tool/source và human approval nghiệp vụ. Xem Spec 007.

## Ranh giới và phần mở

- Chấp nhận thêm outbox/replay và API handoff vào tuần 1; không thêm event sourcing toàn hệ thống, Kafka/Redis hoặc service mới.
- P03.2: logical model đã duyệt, BE/AI vẫn rà physical fields, constraints và migration trước database. Contract bổ sung trong spec phải được owner kiểm schema/test trước implementation; không coi tài liệu Markdown là generated schema.
- T01–T10: metric/fixture/bằng chứng, timezone/catch-up, matrix/accounts/SSO, model/embedding/vector, SQL/worker/artifact, budgets/limits/retention và eval thresholds còn mở theo [todo](../../todo.md). Read-path audit failure và revoke approval chủ động chưa được chọn thêm.
- P01.6: chưa chọn danh sách command, cú pháp và rule phân loại cụ thể. Không thêm tạo ảnh từ ví dụ trải nghiệm.
- Acceptance A01–A06 đã duyệt; bổ sung kiểm UI config/queue/stream/handoff trong Spec 002/007. Đây là tiêu chí cần chứng minh, không phải test đã chạy.

## Owner, validation và rollout tài liệu

BE giữ API/persistence/governance; AI giữ harness/context; FE tích hợp schema/SSE/config; DEVOPS giữ identity/source/môi trường; TESTING kiểm flow. Trước code phần phụ thuộc, owner chốt field/enum, serializer/cursor và parameter còn mở trong task spec. Chưa đổi source runtime hay dependencies.

Kiểm bắt buộc: quyền caller bị thu hồi sau approve; HR thiếu quyền trước/sau handoff; duplicate approval; crash commit-trước-publish; disconnect tại completion; queued request khi run đang chờ human; sửa config lúc run đang chạy. CI scaffold pass không thay evidence các case này.

## Căn cứ kỹ thuật

- [OWASP authorization](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html): kiểm quyền tại request/action, default deny.
- [Transactional outbox](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/transactional-outbox.html): lưu mutation và event cùng transaction, chấp nhận duplicate delivery.
- [SSE standard](https://html.spec.whatwg.org/multipage/server-sent-events.html): stream/reconnect không tự tạo durable event store.
- [FastAPI webhooks](https://fastapi.tiangolo.com/advanced/openapi-webhooks/): mô tả HTTP webhook; SSE schemas được xuất riêng.
