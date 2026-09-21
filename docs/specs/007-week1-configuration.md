# SPEC 007 — Cấu hình agent và routine phục vụ showcase

Implementation editor và các giới hạn catalog/runtime: [agent-config-editor.md](../implementation/agent-config-editor.md). Feature không tạo/clone agent; chỉnh config không cấp thêm quyền nguồn/tool.

> v0.1 · 19/09/2026 · phạm vi/hướng được Project Lead duyệt theo [ADR 004](../decisions/004-week1-contract-alignment.md). FE/BE/AI phải cụ thể hóa field validation, UI và schema trước code; không bao gồm toàn bộ Agent Studio/F01–F34 tuần 1.

## 1. Phạm vi và owner

### Bổ sung tuần 1 — xác nhận 21/09/2026

Project Lead yêu cầu config agent từ FE để tester thử nhiều cấu hình. Đây là deliverable tuần 1, không chỉ seed/file config. Project Lead quản lý cấu hình chuẩn trên Google Sheet riêng; không yêu cầu tích hợp hoặc đồng bộ Sheet. Quyết định mới bỏ draft/approval cho chỉnh config agent trong môi trường demo tuần 1, thay yêu cầu approval config trước đây.

- **Flow cần đạt:** mở cấu hình → sửa → lưu và áp dụng trực tiếp → chạy thử → xem kết quả cùng config version thực tế. Refresh/restart không mất cấu hình; run cũ giữ snapshot, run mới dùng version effective.
- **Lát cắt đã chốt:** tester sửa agent có sẵn, không cần clone. Project Lead đồng ý sửa instructions, model, role/delegation, skills và tools trong catalog được phép; tên/mô tả giữ theo phạm vi đã duyệt bên dưới. Không tự thêm grant, credential hoặc endpoint tùy ý qua form. Lưu cạnh tranh phải kiểm expected_version để không âm thầm ghi đè cấu hình của tester khác.
- **Quyền chỉnh config:** tester được sửa và áp dụng trực tiếp config agent có sẵn trong môi trường demo, không cần approver. Không mở API công khai/anonymous; giữ identity, validation và audit. Quyền dữ liệu/tool và approval nghiệp vụ (ví dụ chuyển HR) không thay đổi.
- **Kiểm chứng đề xuất C05:** chạy cùng input với hai config version, truy ra version của từng run; test sửa trong lúc run đang wait, config không hợp lệ, hai người lưu cạnh tranh và request chưa xác thực. Không yêu cầu hai câu trả lời phải khác nhau mới coi config đã áp dụng.

Phân công: FE form/trạng thái và liên kết chạy thử; BE API/version/validation/persistence; AI nạp config vào runtime; TESTING kiểm C02/C03/C05. Dataset nghiệp vụ tiếp tục chờ Project Lead, không tạo dataset mới để đóng feature này.

| Phần | Hành vi cần demo | Owner |
| --- | --- | --- |
| Agent | Xem/sửa tên, mô tả, role, instructions, `model_ref`, skills và tools được phép. `model_ref` chỉ chọn từ model catalog có pin snapshot trong `configs/`; đổi model tạo config version mới (Project Lead duyệt 19/09) | FE UI; BE registry; AI validate runtime config |
| Delegation | Cấu hình coordinator/specialist hợp lệ; specialist không gọi ngang | FE/BE/AI + Governance |
| Routine | Tạo/sửa lịch, timezone, nội dung task, agent; bật/tắt và chạy thử | FE/BE; DEVOPS môi trường |
| Quan sát | Cấu hình đã lưu, version hiện hành và lịch sử thay đổi, lần chạy trước/tiếp theo và kết quả | FE/BE; TESTING xác minh |

Seed hỗ trợ chuẩn bị nhưng không thay thao tác lưu/sử dụng config trên UI. Không thêm quyền qua role/title hoặc cho chọn tool ngoài grant. Không yêu cầu hoàn thiện drag-and-drop Studio, template editor hay mọi config toàn platform chỉ từ spec này.

## 2. Version và lưu trực tiếp

Lưu config hợp lệ tạo version mới và áp dụng trực tiếp, không tạo draft hoặc approval request. Ghi người sửa, thời điểm và version; kiểm expected_version để phát hiện sửa cạnh tranh. Lưu lỗi phải giữ nguyên cấu hình hiện hành. Google Sheet do Project Lead quản lý bên ngoài; runtime dùng config đã lưu trong platform, không tự đọc Sheet.

Run đang chạy tiếp tục config_version đã pin; run mới pin version effective khi bắt đầu/dequeue. Permission/credential hiện hành luôn kiểm lại dù config cũ. Thay delegation graph cũng tạo config version, không làm biến đổi âm thầm assignment đã dispatch.

Routine lưu creator, agent ref, nội dung, schedule/timezone, enabled, version, last occurrence/run và next scheduled time. Các field vật lý/cadence validation cụ thể do BE/FE review; chưa tự chọn cron grammar, timezone hoặc missed-occurrence behavior. Nếu task phụ thuộc các giá trị này thì đánh blocker T03.

Chạy thử dùng cùng admission/context/policy path, có trigger identity riêng để không giả scheduled occurrence. Scheduler dedupe occurrence bền theo routine/time. Authorization theo creator tại thời điểm chạy; đổi enabled/schedule cần expected_version và quyền quản lý. Việc sửa routine có cần approval bổ sung theo action phải thể hiện trong matrix, không suy từ việc có quyền mở UI.

## 3. API cần cụ thể hóa cùng Spec 004

| Nhóm route đề xuất trong task contract | Nội dung |
| --- | --- |
| GET /agents; GET /agents/{id}/configuration | Discovery/config view theo quyền; chỉ catalog tool/skill được phép |
| POST /agents/{id}/configuration-revisions | Hướng contract cập nhật: validate và lưu/apply version mới atomically từ expected_version; không tạo draft |
| Route apply riêng trong contract cũ | Không cần cho flow tuần 1 mới; BE đồng bộ hoặc deprecate cùng generated contract khi implement, không giữ approval ngầm |
| GET /routines; GET /routines/{id} | Lịch/version/status, last run, next occurrence |
| POST /routines; PATCH /routines/{id} | Tạo/sửa schedule/timezone/task/agent/enabled trong quyền |
| POST /routines/{id}/trigger | Rehearsal qua cùng execution path → request/run receipt |

Các route này là decomposition để BE/FE hoàn thiện contract, không khẳng định Pydantic models đã sinh. Dùng chung Idempotency-Key, version, error shape, authorization và outbox của Spec 004. Event resource-changed + GET versioned view cho cấu hình; không đổi schema riêng ở FE. Payload field names, command grammar và enum cuối phải review trong task triển khai.

## 4. Acceptance và giới hạn

- C01: user có quyền lưu routine trên UI, đọc lại được sau refresh; đúng timezone/schedule đã được xác nhận; quan sát occurrence/run thật và policy/dedupe.
- C02: lưu từ FE áp dụng trực tiếp, refresh vẫn thấy version; không phát sinh approval config. Run mới dùng config mới, run cũ không tự đổi; validation và quyền thực thi tool/source vẫn được kiểm. Có audit người sửa/version.
- C03: cấu hình delegation hợp lệ chạy đúng coordinator→specialist; chỉnh sai quan hệ bị validate; request khi conversation bận vào queue.
- C04: bật/tắt/chạy thử có receipt và trạng thái cuối; invalid input/quyền thiếu không chỉ lỗi frontend. Missed schedule/cancel race tests theo rule được chốt T03/T08.

Chưa seed metric/dataset, mở crawler live, tự cấp quyền hoặc thêm feature tạo ảnh. Team report blocked cho timezone/matrix/API field chưa chốt, không dùng fixture response như bằng chứng feature đã chạy.
