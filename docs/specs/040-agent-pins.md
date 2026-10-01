# SPEC 040 — Agent ghim của người dùng

- Trạng thái: **Đã hiện thực**. Phạm vi và ba quyết định ở §2 do Project Lead duyệt (chuyển qua thành viên team).
- Nhánh: `hoangnm66`.
- Quyết định nền: [policy decisions](../decisions/policy-framework-decisions.md) (mọi route qua
  `PlatformServices.authorize`, owner rule S2), Spec 027 / ADR 012 (tiền lệ action owner `identity.*`).

## 1. Vấn đề

Khi mở hội thoại mới, người dùng phải mở dropdown "Agent đích" và tìm agent trong toàn bộ danh bạ. Người dùng hay làm việc
với vài agent cố định cần chọn nhanh, và lựa chọn đó phải đi theo tài khoản (dùng được trên mọi máy), không chỉ trong một
trình duyệt.

## 2. Quyết định (Project Lead)

1. Ghim **theo người dùng** (principal), không theo org hay theo máy.
2. Tối đa **5** agent mỗi người.
3. Agent người dùng không còn dùng được (mất `agent.execute`: đổi role, agent bị tắt/gỡ khỏi Template) **bị bỏ khỏi danh
   sách ghim**.

## 3. Dữ liệu (migration 0032)

Bảng `agent_pins(org_id, principal_id, agent_id, position, created_at)`:

- PK `(org_id, principal_id, agent_id)`; unique `(org_id, principal_id, position)`; `position` 0..4 (CHECK) là thứ tự hiển thị.
- FK `(org_id, principal_id)` → `principals`. Không FK tới agent vì agent sống trong Template version.
- Lưu đè cả danh sách mỗi lần lưu, không lịch sử. Lưu khóa dòng principal (`FOR UPDATE`) để hai lần lưu đồng thời của
  cùng người chạy nối tiếp.

## 4. API

| Route | Quyền | Kết quả |
|---|---|---|
| `GET /api/v1/agent-pins` | `preference.read` trên resource = principal của mình (owner rule S2) | `AgentPinsView { agent_ids, max_pins }` theo thứ tự hiển thị |
| `PUT /api/v1/agent-pins` | `preference.write` (bind digest của danh sách) + `agent.execute` trên **từng** agent | Lưu đè; trả `AgentPinsView` |

- `UpdateAgentPinsCommand { agent_ids }`: tối đa 5, không trùng (422); `[]` bỏ hết. Cần `Idempotency-Key` như mọi
  mutation; lưu đè vốn idempotent nên không có bảng replay.
- PUT: một agent không qua `agent.execute` → 403, không lưu gì (kể cả agent hợp lệ đi kèm).
- GET: agent không qua `agent.execute` bị bỏ khỏi kết quả **và xóa khỏi DB** (quyết định 3). Mỗi lần kiểm đều có decision
  được audit; ghim chỉ cần quyền dùng agent, approval rule (nếu có) áp lúc chạy chứ không lúc ghim.
- `preference.read` / `preference.write` (resource type `preference`) là action owner mới trong `OWNER_ACTIONS`, cùng cách
  `identity.*` của Spec 027: người dùng nào cũng có trên chính mình, Template không khai.
- Route authorization (`tests/route_authorization.py`): member không role → GET 200 (danh sách rỗng của chính mình),
  PUT 403 (không có `agent.execute`).

## 5. Giao diện

Một trạng thái ghim chung cho cả workspace (`PinnedAgentsContext` dựng ở `App`), nên ghim ở chỗ nào cũng thấy ngay ở chỗ
kia. Bấm liên tiếp: các lần lưu chạy nối tiếp, lần lưu đã có lần bấm mới hơn thì bỏ qua — server luôn giữ lần bấm cuối.

**Sidebar** (mục "Tác tử & hội thoại"): rê chuột lên một agent trong danh sách hiện nút ghim ở mép phải. Agent đã ghim rời
danh sách, thành **lưới thẻ** ở đầu mục theo thứ tự ghim (3 thẻ một hàng): mỗi thẻ chỉ có mascot và tên dưới chân, số hội
thoại ở góc; bấm thẻ mở danh sách hội thoại của agent ngay dưới lưới (mỗi lúc một thẻ); rê chuột lên thẻ hiện nút bỏ ghim
ở góc. Đường kẻ ngăn lưới thẻ với danh sách; màu mascot giữ theo vị trí trong danh bạ.

Màn **Hội thoại mới**: nút ghim cạnh dropdown "Agent đích" ghim/bỏ ghim agent đang chọn; agent đã ghim hiện thành hàng chip
(bấm để chọn làm agent đích) và đứng đầu dropdown với nhãn "Đã ghim". Đủ 5 thì nút ghim bị khóa kèm lời nhắc. Bấm ghim cập
nhật ngay trên màn hình rồi lưu; lưu lỗi thì quay về danh sách của server và báo lỗi. Hội thoại đã có không hiện chip.
Bản thử trước lưu trong `localStorage` (`cai.pinnedAgents.<user>`); FE dọn khóa đó khi mở màn.

## 6. Kiểm chứng

- Integration `tests/integration/test_agent_pins.py`: thứ tự và tách theo người; tối đa 5 / không trùng / thiếu
  Idempotency-Key (422); ghim agent không có `agent.execute` (403, không lưu gì); đọc bỏ ghim của agent không còn dùng
  được và xóa khỏi DB.
- `test_migration_matches_schema_metadata`, route-coverage, `test_openapi_has_exactly_spec_routes`, owner rule trong
  `test_template_policy.py`.
- FE `ConversationView.test.tsx`: ghim/bỏ ghim qua API, đọc từ server, giới hạn, lưu lỗi quay về bản server.
