# SPEC 007 — Cấu hình agent và routine phục vụ showcase

> v0.1 · 19/09/2026 · phạm vi/hướng được Project Lead duyệt theo [ADR 004](../decisions/004-week1-contract-alignment.md). FE/BE/AI phải cụ thể hóa field validation, UI và schema trước code; không bao gồm toàn bộ Agent Studio/F01–F34 tuần 1.

## 1. Phạm vi và owner

| Phần | Hành vi cần demo | Owner |
| --- | --- | --- |
| Agent | Xem/sửa tên, mô tả, role, instructions, `model_ref`, skills và tools được phép. `model_ref` chỉ chọn từ model catalog có pin snapshot trong `configs/`; đổi model tạo config version mới (Project Lead duyệt 19/09) | FE UI; BE registry; AI validate runtime config |
| Delegation | Cấu hình coordinator/specialist hợp lệ; specialist không gọi ngang | FE/BE/AI + Governance |
| Routine | Tạo/sửa lịch, timezone, nội dung task, agent; bật/tắt và chạy thử | FE/BE; DEVOPS môi trường |
| Quan sát | Cấu hình đã lưu, version applied/pending, lần chạy trước/tiếp theo và kết quả | FE/BE; TESTING xác minh |

Seed hỗ trợ chuẩn bị nhưng không thay thao tác lưu/sử dụng config trên UI. Không thêm quyền qua role/title hoặc cho chọn tool ngoài grant. Không yêu cầu hoàn thiện drag-and-drop Studio, template editor hay mọi config toàn platform chỉ từ spec này.

## 2. Version và approval

Agent config sửa thành draft version; apply theo policy human approval đã chốt. Lưu draft khác đang có hiệu lực; UI phải thể hiện rõ. Không tự cho người sửa quyền tự duyệt nếu chưa có trong matrix. Configuration approval có payload/revision/recipient-target rõ, dùng chung framework, không tạo approval logic riêng cho config.

Run đang chạy tiếp tục config_version đã pin; run mới pin version effective khi bắt đầu/dequeue. Permission/credential hiện hành luôn kiểm lại dù config cũ. Thay delegation graph cũng tạo config version, không làm biến đổi âm thầm assignment đã dispatch.

Routine lưu creator, agent ref, nội dung, schedule/timezone, enabled, version, last occurrence/run và next scheduled time. Các field vật lý/cadence validation cụ thể do BE/FE review; chưa tự chọn cron grammar, timezone hoặc missed-occurrence behavior. Nếu task phụ thuộc các giá trị này thì đánh blocker T03.

Chạy thử dùng cùng admission/context/policy path, có trigger identity riêng để không giả scheduled occurrence. Scheduler dedupe occurrence bền theo routine/time. Authorization theo creator tại thời điểm chạy; đổi enabled/schedule cần expected_version và quyền quản lý. Việc sửa routine có cần approval bổ sung theo action phải thể hiện trong matrix, không suy từ việc có quyền mở UI.

## 3. API cần cụ thể hóa cùng Spec 004

| Nhóm route đề xuất trong task contract | Nội dung |
| --- | --- |
| GET /agents; GET /agents/{id}/configuration | Discovery/config view theo quyền; chỉ catalog tool/skill được phép |
| POST /agents/{id}/configuration-revisions | Tạo draft version từ expected_version; validate tools/skills/role/delegation |
| POST /agents/{id}/configuration-revisions/{revision}/apply | Xin/kiểm approval theo policy; accepted khác applied; không bypass approval |
| GET /routines; GET /routines/{id} | Lịch/version/status, last run, next occurrence |
| POST /routines; PATCH /routines/{id} | Tạo/sửa schedule/timezone/task/agent/enabled trong quyền |
| POST /routines/{id}/trigger | Rehearsal qua cùng execution path → request/run receipt |

Các route này là decomposition để BE/FE hoàn thiện contract, không khẳng định Pydantic models đã sinh. Dùng chung Idempotency-Key, version, error shape, authorization và outbox của Spec 004. Event resource-changed + GET versioned view cho cấu hình; không đổi schema riêng ở FE. Payload field names, command grammar và enum cuối phải review trong task triển khai.

## 4. Acceptance và giới hạn

- C01: user có quyền lưu routine trên UI, đọc lại được sau refresh; đúng timezone/schedule đã được xác nhận; quan sát occurrence/run thật và policy/dedupe.
- C02: cấu hình draft, approval cần thiết và applied version phân biệt; run mới dùng config applied, run cũ không tự đổi; tool/scope trái grant bị reject.
- C03: cấu hình delegation hợp lệ chạy đúng coordinator→specialist; chỉnh sai quan hệ bị validate; request khi conversation bận vào queue.
- C04: bật/tắt/chạy thử có receipt và trạng thái cuối; invalid input/quyền thiếu không chỉ lỗi frontend. Missed schedule/cancel race tests theo rule được chốt T03/T08.

Chưa seed metric/dataset, mở crawler live, tự cấp quyền hoặc thêm feature tạo ảnh. Team report blocked cho timezone/matrix/API field chưa chốt, không dùng fixture response như bằng chứng feature đã chạy.
