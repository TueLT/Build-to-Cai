# TODO — Spec 058: Yêu cầu sửa Template

Nguồn: lần test trên trình duyệt ngày 05/10/2026, môi trường dev thật (web `:5173`, API `:8000`, DB `cai_try`, nhánh `feat/template-change-tickets`, commit `10783ec`). Vai test: `user-sample-director` (người gửi) và `user-sample-admin` (người duyệt). Spec: [058-template-change-requests.md](058-template-change-requests.md).

Ghi chú: mục 1 đổi hành vi đã ghi trong Spec 058 §2 và §9, nên cần người yêu cầu đồng ý (và cập nhật spec) trước khi code. Các mục 2–8 chỉ là sửa chữ và UI, không đổi contract.

## Ưu tiên cao

- [ ] **1. Các yêu cầu đang chờ làm hỏng lẫn nhau**
  - **Hiện tượng:** người gửi gửi 4 yêu cầu trên Template v2. Admin duyệt 1 yêu cầu → Template lên v3 → mọi yêu cầu còn lại mang `expected_template_version = 2` đều "Áp thất bại (template_changed)". Điều này xảy ra cả khi chúng sửa role/agent khác nhau. Thực tế mỗi lúc chỉ áp được 1 yêu cầu.
  - **Vị trí:** service ghi trực tiếp so cả version Template (`backend/task_services/role_config.py:170`, `agent_lifecycle.py:276`, `connectors.py:510`); bước áp map lỗi tại `backend/task_services/template_changes.py:457-458`.
  - **Đề xuất:**
    - Lúc gửi, lưu thêm fingerprint (digest) của chính mục bị sửa (role / agent / connector binding) tại `base_template_version`.
    - Lúc áp: nếu fingerprint trên version hiện hành vẫn trùng thì thay `expected_template_version` bằng version hiện hành rồi áp; lệch thì mới báo `template_changed`.
    - Riêng `agent.configure` đã dùng revision của agent nên không bị lỗi này.
  - **Chấp nhận:** test integration gửi 2 yêu cầu sửa 2 role khác nhau, duyệt cả hai → cả hai "Đã áp". Hai yêu cầu cùng sửa một role → cái duyệt sau "Áp thất bại".
  - **Cập nhật spec:** Spec 058 §2 (bullet `expected_template_version`) và §9 (hạn chế "mọi thay đổi sau lúc gửi đều làm yêu cầu thất bại").

## UX — tab "Yêu cầu sửa Template" (admin)

- [x] **2. Tiêu đề "Bật/tắt agent" không nói rõ là bật hay tắt** — đã sửa: tiêu đề sinh theo `body.disabled` ("Tắt agent X" / "Bật agent X") cho yêu cầu mới.
  - **Vị trí:** `backend/task_services/template_changes.py:125` (`"Bật/tắt agent {target}"`).
  - **Sửa:** sinh tiêu đề theo `body.disabled`: "Tắt agent X" / "Bật agent X".
  - **Chấp nhận:** hai thẻ tắt và bật cùng một agent phân biệt được mà không cần mở "Nội dung thay đổi".

- [ ] **3. Sau khi Từ chối vẫn báo "worker sẽ áp thay đổi"**
  - **Vị trí:** `apps/web/src/components/workspace/TemplateChangesTab.tsx:132` (`setDecided(true)` dùng chung cho mọi lựa chọn); chữ ở `apps/web/src/i18n/locales/vi.ts:680` (và `en.ts`).
  - **Sửa:** tách 2 thông báo: duyệt → "Đã duyệt; thay đổi sẽ được áp trong giây lát"; từ chối → "Đã từ chối; không có gì thay đổi".

- [ ] **4. Lỗi `template_changed` hiện câu dành cho người lưu**
  - **Hiện tượng:** thẻ hiện "Template đã có version mới. Tải lại trước khi lưu để tránh ghi đè.", trong khi admin không phải là người cần tải lại.
  - **Vị trí:** message lấy nguyên từ `Conflict` của service (`template_changes.py:457`), hiển thị qua `admin.changes.failed` (`vi.ts:674`).
  - **Sửa:** với `template_changed`, ghi message riêng: "Template đã thay đổi sau khi gửi yêu cầu; người gửi cần gửi lại."
  - **Chấp nhận:** test integration kiểm message mới.

- [ ] **5. Bộ lọc mặc định "Chờ duyệt" làm thẻ vừa quyết định biến mất**
  - **Vị trí:** `TemplateChangesTab.tsx:121`.
  - **Sửa (chọn một):**
    - giữ thẻ vừa quyết định trong danh sách tới lần tải sau, có badge "Đã duyệt, đang áp" rồi "Đã áp";
    - hoặc sau khi quyết định thì tự tải lại vài lần để thẻ chuyển trạng thái.
  - **Chấp nhận:** admin bấm Duyệt rồi thấy thẻ chuyển sang "Đã áp" mà không cần đổi bộ lọc.

## UX — phía người gửi

- [ ] **6. Màn agent: thông báo "Đã gửi yêu cầu…" nằm ngoài khung nhìn**
  - **Hiện tượng:** bấm "Gửi yêu cầu duyệt" ở thanh dưới (sticky), nhưng thông báo hiện ở đầu form (`apps/web/src/components/workspace/AgentsView.tsx:249`, đặt ở dòng 203 và 223). Form cuộn dài nên người dùng không thấy thông báo.
  - **Sửa:** hiện thông báo ngay trong `StickyActionBar` (thay dòng "Đã lưu, không có thay đổi"), hoặc cuộn lên thông báo.

- [ ] **7. Hộp thoại xóa role ở chế độ gửi yêu cầu nói sai thời điểm**
  - **Hiện tượng:** vẫn ghi "Role biến khỏi Template ở version mới…", trong khi việc xóa chỉ xảy ra sau khi admin duyệt.
  - **Vị trí:** `apps/web/src/components/workspace/AdminView.tsx:788` (`admin.roles.deleteBody`, `vi.ts:646`).
  - **Sửa:** khi `propose` thì dùng chữ riêng: "Yêu cầu xóa role sẽ gửi admin duyệt; role chỉ bị xóa sau khi được duyệt."

## UI — màn hẹp

- [x] **8a. Hàng tab trang Quản trị làm tràn ngang cả trang ở 375px** (`main` 518/370px)
  - Đã sửa: bọc tablist trong vùng `overflow-x-auto` (`AdminView.tsx:901`). **Chưa commit.** Lỗi đã có từ trước (7 tab cũ cũng tràn); tab mới làm nặng thêm.
- [ ] **8b. Tab đang chọn có thể nằm ngoài khung nhìn của hàng tab** khi màn hẹp
  - **Sửa:** `scrollIntoView({ inline: 'nearest' })` cho tab active khi đổi tab hoặc khi mount.

## Agent tạo yêu cầu (§8)

- [ ] **9. Thẻ trạng thái yêu cầu trong hội thoại.** Hiện chỉ có câu trả lời của agent và dòng hoạt động `template_change`. Nên có thẻ "Yêu cầu sửa Template: Chờ duyệt / Đã áp / Bị từ chối" (theo `proposal_id` trong kết quả tool), kèm link sang tab admin.
- [ ] **10. Chạy thử với model thật.** Kiểm tra agent điền đúng phần thay đổi (quyền thêm/gỡ, tool thêm/gỡ) và không nói "đã sửa xong". Test hiện dùng model scripted.

## Dọn dữ liệu test (DB dev `cai_try`, không phải code)

- [ ] Mô tả agent `sample-orchestrator` đang có đuôi "(đã sửa qua yêu cầu)" do test luồng 3. Trả lại mô tả cũ: "Phân rã yêu cầu, giao specialist, tổng hợp đề xuất giao việc rà soát".
- [ ] `org-sample` đang ở Template v7 và còn 8 yêu cầu thử trong lịch sử. Không cần xóa, nhưng nếu muốn sạch thì seed lại `_sample` bằng `--force-new-version`.

## Đã kiểm tra, không có lỗi

- Từ chối bắt buộc ghi chú; ghi chú hiện cho người gửi.
- Người gửi không thấy nút Duyệt trên yêu cầu của mình ("Yêu cầu của bạn: người khác phải duyệt").
- Duyệt áp đúng với: sửa cấu hình agent, tạo role, xóa role, tắt agent, bật agent. Mỗi lần duyệt ra đúng 1 Template version mới.
- Yêu cầu trên version cũ thì áp thất bại, không ghi đè.
- Dark mode đọc rõ: badge, màu lỗi và khối JSON.
