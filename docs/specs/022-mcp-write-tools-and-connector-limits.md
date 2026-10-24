# SPEC 022 — Tool MCP ghi qua effect và giới hạn theo connector

- Trạng thái: **Approved (thiết kế)** — 28/09/2026. Project Lead chọn: tool ghi chạy qua effect (người duyệt đúng payload, platform gọi một lần); giới hạn output/timeout theo từng connector. Văn bản chờ Project Lead review khi mở PR.
- Nhánh: chưa tạo
- Thực hiện: đã code trong worktree (chưa commit, chờ review); chi tiết [platform core §22](../implementation/platform-core.md#22-tool-mcp-ghi-qua-effect-và-giới-hạn-theo-connector-spec-022). Lệch so với phạm vi file: thêm migration `0023` (trạng thái effect `executing`/`unconfirmed`, receipt của tool) vì `receipts` bắt buộc task + notification.
- Quyết định nền: [ADR 011](../decisions/011-tool-platform-and-connector-framework.md) (D5: ghi ra ngoài đi qua effect; M1 chỉ đọc), [Spec 012](012-mcp-m1.md), [Spec 016](016-google-workspace-mcp-and-connector-directory.md), [Spec 017](017-harness-reliability.md) (`effect_outcome_unconfirmed`)
- Bối cảnh: Template Green SM Fleet Intelligence cần tool đọc trả contract lớn hơn 8000 ký tự và các Template sau cần ghi ra hệ thống ngoài.

## Mục tiêu

1. Template bind được tool MCP **ghi** (tier `W`, `X`); tool ghi **chỉ chạy sau khi con người duyệt đúng payload**, platform gọi đúng một lần và lưu receipt.
2. Mỗi connector trong danh mục đặt được giới hạn riêng (output, kích thước response, timeout) thay giá trị chung.

## Ngoài phạm vi

- Agent gọi tool ghi trực tiếp trong vòng lặp (không qua effect).
- Tự động thử lại lời gọi ghi khi kết quả không rõ.
- Thông báo không cần duyệt và trigger routine từ bên ngoài (chờ Project Lead quyết định riêng).
- OAuth theo người dùng.
- Tool ghi của Google: tách sang [Spec 023](023-google-workspace-write-tools.md).

## 1. Tier và danh mục

- `risk_tier` của binding nhận thêm `W` (ghi có thể hoàn tác) và `X` (ghi không hoàn tác / tác động lớn).
- Mục danh mục connector (Spec 016) thêm `allow_write` (mặc định `false`): connector không cho ghi thì bind/seed/bật tool W/X bị từ chối. Đây là trần của deployment, Template không vượt được.
- Annotation của server không cấp hay hạ tier (giữ Spec 012); tool server tự khai `readOnlyHint: false`/`destructiveHint: true` mà Template bind R/RX vẫn bị từ chối như hiện tại.

## 2. Tool ghi = effect loại tool

- `effects.yaml` khai effect gắn tool:
  ```yaml
  effects:
    - effect_type: close_ticket
      kind: tool
      tool: close_ticket            # tool_id trong tools.yaml, tier W hoặc X
      requires_approval: true       # bắt buộc true
      description: Đóng ticket sau khi xử lý xong
  ```
  `payload_schema` lấy từ `input_schema` của manifest đã pin (không khai tay); validator từ chối effect `kind: tool` trỏ tới tool R/RX, tool không tồn tại, hoặc `requires_approval: false`.
- Tool W/X **không** xuất hiện trong danh sách tool agent gọi trực tiếp; agent chỉ dùng được qua effect đã khai trong `effects` của agent.
- Luồng:
  1. Agent đề xuất effect với payload (qua luồng đề xuất effect hiện có); payload validate theo schema pin.
  2. Evidence rule và approval rule áp như effect khác; người duyệt (con người) thấy connector, tool, tier, payload đầy đủ. Phiếu duyệt không có địa chỉ máy chủ connector (`server_origin`): người duyệt không cần, và địa chỉ nội bộ chỉ hiện ở tab Kết nối của trang quản trị (bổ sung 22/10/2026, bước 3 của plan production, theo phê duyệt thường trực của owner ngày 21/10).
  3. Sau khi duyệt, platform ghi trạng thái effect `executing` rồi gọi tool qua gate `tool.execute` (quyền: requester có `agent.execute` trên agent đề xuất + tool bind cho agent; egress, drift của manifest pin, audit `tool_call`).
  4. Thành công → receipt (`status`, digest kết quả, `call_id`, thời điểm) và kết quả cho agent tiếp tục; lỗi có cấu trúc → effect thất bại, agent được báo.
  5. Crash/timeout sau khi đã gửi lời gọi mà chưa có kết quả → `effect_outcome_unconfirmed` (Spec 017), **không tự gọi lại**; hiển thị rõ để con người kiểm tra.
- Mỗi effect có `effect_key`; gửi kèm cho server như idempotency key (qua `_meta` của MCP request nếu SDK hỗ trợ, ghi rõ trong docs) để server tự chống trùng nếu muốn.
- Payload đã duyệt là bất biến: sửa payload = revision mới, phải duyệt lại (giữ quy tắc proposal hiện có).

## 3. Giới hạn theo connector

- Mục danh mục nhận tùy chọn `max_output_chars`, `max_response_bytes`, `timeout_seconds`; không khai thì dùng env hiện có (`CAI_MCP_MAX_OUTPUT_CHARS`, `CAI_MCP_MAX_RESPONSE_BYTES`, `CAI_MCP_TIMEOUT_SECONDS`).
- Trần cứng của platform qua env mới (ví dụ `CAI_MCP_MAX_OUTPUT_CHARS_CEILING`, `…_RESPONSE_BYTES_CEILING`, `…_TIMEOUT_CEILING`), validate theo ADR 007; giá trị danh mục vượt trần → lỗi lúc load danh mục.
- Trang Kết nối và dashboard admin hiển thị giới hạn đang áp.

## 4. Fixture và mẫu

- Fixture MCP servicedesk (`tools/mcp_fixture`) có tool ghi tổng hợp (ví dụ `close_ticket` / `update_ticket_status`) chạy trên dữ liệu trong bộ nhớ; danh mục local bật `allow_write` cho fixture.
- `_sample_b` thêm một effect tool ghi dùng cho test/E2E (không đổi các flow hiện có).

## Phạm vi file/module

`backend/template/` (model, connectors, validate), `backend/integrations/mcp_*`, `backend/harness/` (effect apply), `backend/persistence/effect.py`, `backend/task_services/` + `backend/api/` (hiển thị proposal/receipt, connectors), `backend/tests/route_authorization.py` nếu có route mới, `apps/web/` (thẻ duyệt, trang Kết nối), `tools/mcp_fixture/`, `configs/environments/local/mcp-directory.yaml`, `templates/_sample_b/`, `.env.example`, `docs/` (platform-core, template-guide, ADR 011 ghi chú D5 đã thực hiện).

## Acceptance criteria

1. Validator: tool W/X trên connector không `allow_write` → lỗi; effect `kind: tool` trỏ tool R/RX / không tồn tại / `requires_approval: false` → lỗi; tool W/X không vào danh sách tool gọi trực tiếp.
2. Luồng đầy đủ với fixture: agent đề xuất → người duyệt thấy payload → gọi tool đúng một lần → receipt lưu, audit `tool_call` + effect; agent nhận kết quả.
3. Từ chối/hết hạn → không gọi tool. Sửa payload → revision mới, duyệt lại.
4. Lỗi server → effect thất bại có cấu trúc; timeout/crash sau khi gửi → `effect_outcome_unconfirmed`, không gọi lại (test crash giữa lúc gọi).
5. Drift manifest → không gọi, fail closed.
6. Giới hạn theo connector áp đúng (connector A 20.000 ký tự, connector B mặc định); vượt trần → lỗi load danh mục.
7. Quyền: requester không có `agent.execute` → không đề xuất/thực thi được.
8. Toàn bộ unit, integration, web, E2E, route-coverage xanh; tài liệu cập nhật.

## Verification

- Đã chạy trên DB riêng của worktree, không gọi hệ thống ngoài thật (fixture MCP + model scripted):
  - `npm run test:api`: 925 passed, 3 skipped (chạy trước khi sửa hai file test integration bên dưới).
  - `npm run test:db`: 382 passed (sau khi sửa `test_admin_dashboard.py` cho binding ghi mới và dọn request `failed` trong `test_mcp_write_effect.py`).
  - `npm test`: 22 file, 106 test passed. `npm run build`: thành công.
  - `npm run test:e2e` (cổng thay thế): 15 passed, gồm `mcp-write.spec.ts`.

## Kết quả review

Chưa có.
