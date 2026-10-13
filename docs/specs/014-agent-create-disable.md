# SPEC 014 — Tạo và tắt agent qua platform

- Trạng thái: **Approved (thiết kế)** — 26/09/2026. Project Lead chốt Q1–Q10 trong trao đổi; văn bản chờ Project Lead review khi mở PR.
- Nhánh: chung một nhánh với Spec 014–017 (tên nhánh do Project Lead đặt khi push)
- Thực hiện: đã implement (commit `0e59300`, chưa review); chi tiết và giới hạn ở [platform core §17](../implementation/platform-core.md#17-tạo-và-tắtbật-agent-qua-platform-spec-014). Luật kiểm tool khi tạo agent đã đổi theo Spec 016 Q9e''.
- Quyết định nền: [ADR 009](../decisions/009-platform-first-scope-reset.md), [Spec 009](009-platform-core.md), [Spec 015](015-unified-agent-graph.md) (phải xong trước), [platform core §1, §4](../implementation/platform-core.md)

## Mục tiêu

- Role được cấp quyền tạo agent mới trong org từ UI, không phải sửa YAML/seed tay.
- Người có quyền cấu hình một agent tắt/bật lại được agent đó.
- Mọi thay đổi đi qua validator Template, tạo Template version mới, có audit; không tăng quyền của ai.

## Ngoài phạm vi

- Xóa agent (Q8). Sửa/xóa role, người, effect type, corpus, tool binding của Template.
- Bật ở `production` (giữ giới hạn `demo_configuration_only` như config editor).
- Debate có điều phối (spec riêng, Q10).

## 1. Quyền

- Action mới `agent.create` trên `org:<org_id>`, cấp qua `roles.yaml` (Q1).
- Template mẫu: `ops-manager` (`_sample`), `desk-manager` (`_sample_b`) có `agent.create`; `org-admin` không (Q9).
- Tắt/bật agent cần `agent.configure` trên agent đó (Q8a). Từ [Spec 058](058-template-change-requests.md) §12 người giám sát **không còn tự có** quyền này: chỉ role khai `agent.configure` trong `roles.yaml` (admin) tắt/bật trực tiếp, người giám sát gửi yêu cầu duyệt.
- Route mới có dòng trong `backend/tests/route_authorization.py`.

## 2. Tạo agent

- `POST /api/v1/agents` (tên cụ thể do implementation chốt, ghi contract): validate → Template version mới (member/role giữ như version gốc) → đặt hiện hành → audit `agent.created`; idempotency và kiểm tranh chấp version như config editor (Q2).
- Chỉ ở `local`/`test`/`demo`; `production` → `demo_configuration_only`.
- Trường: `member_id`, `display_name`, `position`, `responsibilities`, `instructions`, `model_ref` (chọn trong `configs/models.json`, mặc định `model-specialist`) (Q7), `tools`, `corpora`, `skills` (catalog Template), `delegates`, `effects`, `reports_to` (tùy chọn).
- **Người giám sát và quyền dùng** (Q3a):
  - `supervisor_role` bắt buộc là một role của người tạo (người có nhiều role thì chọn một trong số đó);
  - version mới thêm `agent.execute` trên agent mới vào role đó trong `roles.yaml`; người giám sát có sẵn `agent.read`; role quản trị (giữ `role.manage`) được thêm `agent.read` + `agent.configure` trên agent mới để lưu/duyệt cấu hình của nó (Spec 058 §12). Gắn dưới agent cha cần `agent.configure` trên cha nên người giám sát không tự gắn được.
  - Đây là ngoại lệ có chủ ý với nguyên tắc "sửa config không cấp agent.execute": chỉ áp cho agent vừa tạo và chỉ cho role của chính người tạo.
- **Không tăng quyền** (Q4, Q5'): người tạo chỉ gắn được thứ mình đang có:
  - tool: người tạo có `agent.execute` trên ít nhất một agent đang có tool đó (thay luật grant tool theo role, Spec 016 Q9e''); chỉ `connector.manage` đưa tool mới vào org;
  - corpus: người tạo có `knowledge.retrieve` trên corpus;
  - delegate X: người tạo có `agent.execute` trên X;
  - effect E: người tạo có `task.create`/`notification.create` trên role nhận của E;
  - `reports_to` / gắn dưới agent cha (thêm vào `delegates` của cha): cần `agent.configure` trên agent cha.
- Validator Template (sau Spec 015) áp nguyên: tham chiếu tồn tại, không vòng, độ sâu, skill đủ tool, cap `full_context`.

## 3. Tắt / bật agent

- Agent có trường `disabled: true|false` (mặc định false) trong file agent; tắt/bật tạo Template version mới, audit `agent.disabled` / `agent.enabled` (Q8).
- Áp cho mọi agent, kể cả agent do Template author viết (Q8b).
- Hệ quả (Q8c–e):
  - request mới tới agent bị tắt → từ chối `agent_disabled`;
  - run đang chạy tiếp tục (đã pin version);
  - trigger nhắm agent bị tắt → bỏ qua, ghi audit;
  - agent bị tắt vẫn nằm trong `delegates` của cha nhưng bị ẩn khỏi danh sách delegate lúc chạy; bật lại thì hiện lại;
  - không lan: tắt một agent không tắt các agent nó delegate.

## 4. FE

- Màn Tác tử (`/agents`; từ 13/10/2026 nằm trong trang Thành viên: nút ở đầu danh bạ, tắt/bật ở tab Cấu hình của hồ sơ agent, badge "Đã tắt" theo `MemberView.disabled`): nút "Tạo agent" chỉ hiện khi API cho phép; form theo §2, các lựa chọn tool/corpus/delegate/effect/role chỉ gồm thứ người dùng được gắn (API trả options).
- Nút tắt/bật trên agent có `agent.configure`; agent bị tắt hiển thị trạng thái rõ, không chat được.
- i18n vi/en.

## Phạm vi file/module

- `backend/governance/auth/actions.py`, `backend/template/` (model, validate, policy), `backend/task_services/` (service tạo/tắt, dùng chung phần lưu version của `agent_configuration.py`), `backend/api/` (route), `backend/harness/` chỉ phần lọc agent bị tắt và từ chối request, worker/trigger bỏ qua agent tắt
- `backend/tests/route_authorization.py` và test liên quan
- `apps/web/` màn Tác tử
- `templates/_sample`, `templates/_sample_b` (grant `agent.create`); `tools/e2e/`
- Docs: `docs/implementation/platform-core.md`, contract API

## Acceptance criteria

1. `ops-manager`/`desk-manager` tạo được agent; role khác và user không role → 403; org khác không thấy.
2. Tạo agent với tool/corpus/delegate/effect người tạo không có → 403 với lý do rõ; gắn dưới cha không có `agent.configure` → 403.
3. Agent mới: `supervisor_role` là role người tạo, role đó chat được với agent; role khác không (trừ khi Template cấp).
4. Tạo/tắt/bật tạo Template version mới, audit đúng action; tranh chấp version → 409; `production` → `demo_configuration_only`.
5. Agent bị tắt: request mới `agent_disabled`; run đang chạy xong bình thường; trigger bỏ qua + audit; cha không thấy delegate bị tắt; bật lại hoạt động như cũ.
6. FE: nút/form theo quyền; test Vitest + RTL; E2E thêm flow tạo agent → chat → tắt → chat bị từ chối.
7. Toàn bộ unit, integration, web, E2E, route-coverage xanh; tài liệu cập nhật.

## Verification

- Dự kiến: `npm run test:api`, `npm run test:db`, `npm test`, `npm run build`, `npm run test:e2e`.
- Chưa chạy gì cho spec này.

## Kết quả review

Chưa có.
