# SPEC 013 — Admin dashboard (chỉ đọc) và chỗ nối LangSmith

- Trạng thái: **Approved** — 26/09/2026. Project Lead chốt: admin theo role của từng org; sáu tab; chỉ đọc; chuẩn bị chỗ nối LangSmith, tracing tắt mặc định.
- Nhánh: `feat/admin-dashboard` (xếp trên `feat/mcp-m1`)
- Thực hiện: đã implement trên `feat/admin-dashboard` ngày 26/09/2026 (migration 0020, `DERIVATION_VERSION` 6); chi tiết và giới hạn ở [platform core §15](../implementation/platform-core.md#15-dashboard-quản-trị-chỉ-đọc-spec-013). Chưa review.
- Quyết định bổ sung (Project Lead, 26/09/2026): (1) Tổng quan đếm run đang chạy/chờ và phê duyệt đang chờ theo trạng thái hiện tại, không lọc thời điểm tạo; cửa sổ 24 giờ chỉ áp cho số liệu sự kiện (run lỗi, dead letter, phê duyệt hết hạn, lỗi tool call) — thay mô tả "24 giờ gần nhất" của dòng Tổng quan ở §2; (2) `CAI_TRACING_ENABLED=true` bị từ chối lúc khởi động cho tới khi có tích hợp LangSmith; (3) kiểm tra connector timeout 5 s, cache 30 s, là hằng số (không env).
- Quyết định nền: [ADR 009](../decisions/009-platform-first-scope-reset.md), [ADR 011](../decisions/011-tool-platform-and-connector-framework.md), [Spec 012](012-mcp-m1.md), [platform core](../implementation/platform-core.md)

## Mục tiêu

- Admin của một org xem được sức khỏe và hoạt động của platform trong org đó:
  - run và hàng đợi;
  - phê duyệt;
  - kết nối MCP;
  - audit;
  - lịch sử Template.
- Có sẵn chỗ để nối LangSmith về sau mà không phải sửa lại thiết kế.

## Ngoài phạm vi

- Mọi thao tác quản trị: retry dead letter, hủy run, kiểm tra lại connector, sửa allowlist.
- Super-admin toàn deployment; thêm/sửa MCP server từ UI.
- Bật tracing gửi dữ liệu ra LangSmith: cần quyết định chính sách dữ liệu riêng.
- Đo usage/chi phí model (sẽ đến từ LangSmith hoặc spec riêng).

## 1. Quyền

- Action mới `admin.view` trên resource `org:<org_id>` (hoặc resource tương đương phù hợp registry). Chỉ đọc, fail closed.
- Template cấp qua `roles.yaml`. Hai Template mẫu thêm role `org-admin` và một người mẫu giữ role đó trong `configs/environments/local/people.yaml`:
  - `user-sample-admin`
  - `user-b-admin`
- Mọi route admin có dòng trong `backend/tests/route_authorization.py`:
  - user không role và user thường → 403;
  - admin org khác → 403 hoặc 404, không lộ dữ liệu org khác.
- Dữ liệu chỉ lấy trong org của người xem.
- Admin **không** tự có quyền đọc nội dung hội thoại, output hay evidence. Dashboard chỉ hiển thị metadata (ID, trạng thái, thời gian, người, lý do, mã lỗi). Nội dung vẫn theo quyền thường.

## 2. Tab

| Tab | Nội dung | Nguồn |
| --- | --- | --- |
| Tổng quan | Số run đang chạy / chờ và phê duyệt đang chờ (trạng thái hiện tại); run lỗi, phê duyệt hết hạn, request dead-letter, lỗi tool call (24 giờ gần nhất) | runs, turn_requests, proposals, audit |
| Runs & hàng đợi | Run theo trạng thái; request đang active kèm lease, attempts, `next_attempt_at`; dead letter kèm `failure_code`. Lọc theo trạng thái, thời gian, agent | runs, turn_requests |
| Phê duyệt | Proposal: kind (effect / assignment / step), trạng thái, revision, người duyệt, thời điểm quyết định, hạn | proposals, decisions |
| Kết nối (MCP) | Mỗi server origin: có trong allowlist không, truy cập được không (kiểm tra khi mở tab, có timeout, không cache lâu). Mỗi tool: risk tier, remote tool, digest schema đã pin, trạng thái drift, agent đang bind. Lời gọi gần đây từ audit `tool_call` (thời gian, requester, agent, kết quả, thời lượng) | Template version hiện hành, cấu hình allowlist, audit |
| Audit | Tìm theo action, actor, kết quả (allow/deny), thời gian; phân trang | audit_events |
| Template | Danh sách version: ai tạo, lúc nào, digest; diff giữa hai version (theo file/trường) | template_versions |

- Phân trang theo quy ước hiện có (mặc định 50, tối đa 100).
- Sắp xếp theo sequence, không theo `created_at`.

## 3. API

- Route mới dưới `/api/v1/admin/...`, chỉ GET. Tên cụ thể do implementation chọn, ghi vào contract.
- Kiểm tra reachability MCP là lời gọi ra ngoài: đi qua cùng egress guard của Spec 012 §4 (allowlist, HTTPS, chặn IP nội bộ); chỉ `initialize` + `tools/list`, không gọi tool.

## 4. Chỗ nối LangSmith

- Mỗi run có `trace_id` ổn định: dùng `run_id` hoặc lưu kèm run, không cần bảng mới nếu tránh được.
- Cấu hình:
  - `CAI_TRACE_URL_TEMPLATE` (ví dụ `https://smith.langchain.com/.../{trace_id}`), mặc định rỗng: khi có giá trị, dashboard hiện link "Mở trace" cho từng run;
  - `CAI_TRACING_ENABLED`, mặc định `false`.
- Khi `false`, không gửi gì ra ngoài. Khi bật về sau mới cấu hình LangGraph/LangSmith theo tài liệu chính thức (spec riêng).
- Không thêm dependency LangSmith trong spec này.

## 5. FE

- Mục sidebar "Quản trị" (`/admin`), chỉ hiện khi API cho phép (thử gọi endpoint tổng quan; 403 thì ẩn).
- Sáu tab theo §2, dùng khung và component hiện có (bảng, bộ lọc, Inspector nếu cần). i18n vi/en.

## Acceptance criteria

1. **Quyền:**
   - `user-sample-admin` và `user-b-admin` xem được dashboard của org mình;
   - user thường và user không role → 403;
   - admin org này không thấy dữ liệu org kia;
   - route-coverage test xanh.
2. **Sáu tab:** hiển thị dữ liệu thật; có test cho mỗi endpoint (unit/integration) và cho các trang FE (Vitest + RTL).
3. **Kết nối:**
   - server có trong allowlist và chạy → "truy cập được";
   - server tắt → "không truy cập được", không làm hỏng trang;
   - drift → hiển thị rõ.
4. **Trace:** có `CAI_TRACE_URL_TEMPLATE` → link hiện; không có → không có link; tracing mặc định tắt.
5. **Kiểm thử:** E2E thêm một flow admin (đăng nhập admin → tổng quan → kết nối → audit). Toàn bộ test backend, FE, E2E, contract check xanh.
6. **Tài liệu:**
   - `docs/implementation/platform-core.md` có mục admin;
   - `.env.example` có biến mới;
   - Scope/ADR ghi F28 (observability) quay lại dưới dạng dashboard chỉ đọc, LangSmith sau.

## Kết quả review

Chưa có.
