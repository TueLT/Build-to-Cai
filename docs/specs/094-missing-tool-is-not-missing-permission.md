# SPEC 094 — Agent thiếu tool khác người dùng thiếu quyền

- Trạng thái: **Approved** 20/10/2026. Owner duyệt hướng đề xuất ("yes to all") và yêu cầu triển khai, merge, deploy.
- Issue/PR: PR #231
- Owner và nhóm phối hợp: AI/BE (runtime, native protocol), FE (hội thoại)
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, 20/10/2026 (trong thread)
- Quyết định nền: [Spec 043](043-native-function-calling.md) (native protocol),
  [Spec 054](054-approval-modes-and-live-progress.md) §4 (câu trả lời và report),
  [Spec 065](065-tickets-and-admin-assistant.md) (ticket), PR #226 (agent nói rõ requester thiếu quyền dùng delegate).
- Nghiên cứu: `/mnt/project-files/specs/drafts/ux-r228-spec-notes.md` §3 (ChatGPT Enterprise, MCP spec, Drive/Slack/
  GitHub/Teams request flow, NN/g).

## Bối cảnh

UX test trên prod sau PR #228 (finding 3): A01 không còn tool Drive (bị gỡ khi ngắt Google) nên gọi control
`request_access`. Control này luôn có trong danh mục, bỏ đối số `reason` và không mang tài nguyên nào, nên run dừng ở wait
`access` với câu chung "thiếu quyền truy cập một nguồn" và nút "Gửi ticket xin quyền". Người dùng có đủ quyền; thứ thiếu
là tool của agent. Wait cũng không giúp được: run ghim cấu hình lúc tạo, tool thêm sau chỉ tới request mới (sau version
định nghĩa mới và nâng space).

Từ chối quyền thật (tool, corpus, delegate requester không dùng được) đã có câu riêng nêu nguồn và role cấp được
(`harness/runtime/access_needs.py`); phần đó giữ nguyên.

Sản phẩm khác tách "chưa có/admin chưa bật" khỏi "bạn không có quyền", nói đúng thứ thiếu và ai sửa, và cho gửi yêu cầu
một chạm tới đúng người.

## Mục tiêu

1. Agent biết mình thiếu tool hoặc nguồn thì trả câu trả lời (phần làm được + thứ còn thiếu), không dừng chờ.
2. Câu trả lời đó có nút "Đề xuất cho admin" mở ticket `new_capability` điền sẵn.
3. Wait `access` chỉ còn cho từ chối quyền do platform phát hiện (có tài nguyên cụ thể), giữ câu và nút hiện nay.

## Ngoài phạm vi

- Protocol `decision` (không mặc định): giữ wait `access` như cũ.
- Không đổi luồng từ chối quyền của platform, `access_needs`, hay cách cấp quyền.
- Không tự tạo ticket (người dùng bấm gửi).

## 1. Control native

- Bỏ control `request_access`; thêm `report_missing_tool` (outcome `final`):
  - Đối số: `missing` (tên thứ còn thiếu theo cách người dùng hiểu, ví dụ "đọc thư mục Drive"; không rỗng, tối đa 160 ký
    tự) và `summary` (câu trả lời cho requester: phần đã làm được, vì sao chưa làm được phần còn lại).
  - Outcome: `{"outcome_kind": "final", "summary": summary, "report": {..., "limitations": ["Agent chưa có: <missing>"],
    "missing_capability": missing}}`.
  - Mô tả cho model: dùng khi agent không có tool/nguồn cần cho việc (không có trong danh sách function hay context);
    không dùng khi platform báo requester thiếu quyền (platform tự xử lý); không tự cấp quyền.
- Chỉ dẫn native (`native_rules`), `guardrails.py` và mọi chỗ nhắc `request_access` đổi theo.
- Report (`harness/runtime/types.py`, report của outcome final) thêm `missing_capability: str | None` (bỏ qua khi null);
  validator evidence không coi field này là claim.

## 2. Tin và API

- `messages.report` giữ `missing_capability`; `MessageReportView` thêm `missing_capability` (null với tin khác).
- Tin kết quả của run con mang field này lên kết quả của con; câu trả lời của agent gốc chỉ mang field khi chính agent gốc
  gọi `report_missing_tool`.

## 3. Web

- Tin trả lời có `report.missing_capability` và người xem gửi được ticket: dưới câu trả lời có nút "Đề xuất cho admin".
  Bấm mở hộp thoại ticket (đường `onRequestAccessTicket` hiện có) với `type: 'new_capability'`, tiêu đề "Bổ sung cho
  {agent}: {missing}", mô tả = câu trả lời + link hội thoại.
- Người không gửi được ticket: không có nút; câu trả lời vẫn nói thứ còn thiếu.

## Phạm vi file/module

`backend/harness/runtime/native_protocol.py`, `backend/harness/runtime/types.py`, `backend/harness/runtime/guardrails.py`,
`backend/persistence/harness_stores.py` / chỗ dựng `messages.report` (nếu cần), `backend/api/schemas/views.py`,
`backend/api/mappers.py`, `contracts/openapi.json`, `apps/web/src/api/schema.d.ts` (sinh lại),
`apps/web/src/components/workspace/ConversationView.tsx` (hoặc component vẽ câu trả lời),
`apps/web/src/i18n/locales/vi.ts`, `en.ts`, test tương ứng.

## Dependency và contract

- Danh mục function native đổi (prompt cache của run mới đổi một lần). Run đang chờ `access` từ `request_access` cũ vẫn
  resume như trước (graph không đổi).
- `MessageReportView.missing_capability` (tùy chọn). Không migration (`messages.report` là JSON).

## Acceptance criteria

1. Model native gọi `report_missing_tool` → run `succeeded`, tin trả lời có summary, limitation "Agent chưa có: …" và
   `report.missing_capability`; không có wait `access`, không có thông báo `access.requested`.
2. Danh mục function native không còn `request_access`; có `report_missing_tool`.
3. Từ chối tool/corpus/delegate của platform vẫn ra wait `access` với câu nêu nguồn và role cấp được.
4. Web: tin có `missing_capability` hiện nút "Đề xuất cho admin"; bấm gọi `onRequestAccessTicket` với
   `type: 'new_capability'`.

## Verification

- Unit: `backend/tests/unit/test_native_protocol.py` (danh mục, đổi ngược outcome), test graph cho final có
  `missing_capability`, `test_access_wait.py` giữ nguyên các ca từ chối của platform; Vitest cho nút.
- Browser pass (Playwright, model scripted hoặc dữ liệu mẫu): tin trả lời có nút, hộp thoại ticket điền sẵn.

## Kết quả review

- Triển khai ở PR #231: control `report_missing_tool` (native), `Report.missing_capability`, `MessageReportView`,
  nút "Đề xuất cho admin" ở `ConversationView`. Protocol decision giữ wait `access`.
- Test: `test_native_protocol.py` (danh mục, đổi ngược outcome, run graph), `tests/integration/test_missing_tool_answer.py`
  (run gốc và run con trên PostgreSQL: không wait `access`, không thông báo `access.requested`), Vitest cho nút.
- Browser pass (model scripted): `/mnt/project-files/reviews/browser-pass-spec-094/README.md`.
- Chưa kiểm: model thật tự chọn `report_missing_tool`.
