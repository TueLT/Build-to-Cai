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

- [x] **6. Màn agent: thông báo "Đã gửi yêu cầu…" nằm ngoài khung nhìn** — code hiện tại đã hiện `notice` trong `StickyActionBar` (`AgentsView.tsx:384`); xem tiếp mục 16.
  - **Hiện tượng:** bấm "Gửi yêu cầu duyệt" ở thanh dưới (sticky), nhưng thông báo hiện ở đầu form (`apps/web/src/components/workspace/AgentsView.tsx:249`, đặt ở dòng 203 và 223). Form cuộn dài nên người dùng không thấy thông báo.
  - **Sửa:** hiện thông báo ngay trong `StickyActionBar` (thay dòng "Đã lưu, không có thay đổi"), hoặc cuộn lên thông báo.

- [x] **7. Hộp thoại xóa role ở chế độ gửi yêu cầu nói sai thời điểm** — đã sửa: `admin.roles.deleteProposeBody` khi `propose`.
  - **Hiện tượng:** vẫn ghi "Role biến khỏi Template ở version mới…", trong khi việc xóa chỉ xảy ra sau khi admin duyệt.
  - **Vị trí:** `apps/web/src/components/workspace/AdminView.tsx:788` (`admin.roles.deleteBody`, `vi.ts:646`).
  - **Sửa:** khi `propose` thì dùng chữ riêng: "Yêu cầu xóa role sẽ gửi admin duyệt; role chỉ bị xóa sau khi được duyệt."

## UX — người gửi phải tự mò cách gửi yêu cầu

Nguồn: lần thử trên trình duyệt ngày 07/10/2026 (web `:5173`, nhánh `hoangnm66`, commit `cc73bdb7`), vai `user-sample-manager` (Trưởng vận hành kho, chỉ có `template.propose`), màn Agent. Thử tới lúc bấm gửi nhưng không gửi thật; phần sau khi gửi đọc từ code. Các mục dưới chỉ sửa FE và chữ, không đổi API hay contract.

- [x] **11. Màn không cho biết đang ở chế độ "gửi yêu cầu" và phải làm gì**
  - **Hiện tượng:** form trông giống hệt màn sửa trực tiếp. Gợi ý duy nhất là một dòng chữ xám nhỏ (`agents.proposeOnly`) nói "Lưu hoặc bật/tắt sẽ gửi yêu cầu…", nhưng màn này không có nút "Lưu" (nút là "Gửi yêu cầu duyệt").
  - **Vị trí:** `AgentsView.tsx:311`; chữ `vi.ts:1347` (và `en.ts`).
  - **Sửa:** khi `propose`, thay dòng chữ xám bằng banner nổi bật, ghi 3 bước: "1. Sửa trực tiếp trong form → 2. Bấm Gửi yêu cầu duyệt → 3. Admin duyệt; theo dõi ở Yêu cầu của tôi". Bỏ chữ "Lưu" khỏi câu.
  - **Chấp nhận:** người chưa dùng lần nào mở màn agent là biết phải sửa form rồi bấm gửi, và biết theo dõi ở đâu.

- [x] **12. Nút "Gửi yêu cầu duyệt" bị khóa mà không nói lý do**
  - **Hiện tượng:** nút chỉ mở khi đã sửa một trường. Lý do duy nhất là dòng "Chưa có thay đổi nào để gửi" rất nhỏ ở góc trái thanh dưới.
  - **Vị trí:** `AgentsView.tsx:384`, `:387`.
  - **Sửa:** khi `propose` và chưa sửa gì, đổi chữ ở thanh dưới thành câu hướng dẫn ("Sửa một trường bên trên để tạo yêu cầu"), thêm `title`/tooltip cho nút bị khóa. Khi đang chờ yêu cầu trước (`openRequest`), tooltip nói rõ là đang chờ duyệt.

- [x] **13. Ô "Lý do" nằm cuối form, xa nút gửi, và không bắt buộc**
  - **Hiện tượng:** ô nằm sau phần Năng lực, ngay trên Memory, cách đầu trang khoảng 1,5 màn cuộn. Người gửi dễ không thấy và gửi yêu cầu không có lý do, admin không biết vì sao cần đổi.
  - **Vị trí:** `AgentsView.tsx:371-374`.
  - **Sửa:** chuyển ô Lý do vào hộp xác nhận ở mục 14. Bàn với người yêu cầu xem lý do có bắt buộc không (gợi ý: bắt buộc, giống ghi chú khi Từ chối).

- [x] **14. Gửi không có bước xác nhận: không thấy đổi gì, gửi cho ai**
  - **Hiện tượng:** bấm là gửi luôn. Người gửi không xem lại được các trường đã đổi, và chỉ biết tên người duyệt sau khi gửi (`sentNotice`).
  - **Vị trí:** `AgentsView.tsx:261-272` (`save` khi `propose`).
  - **Sửa:** khi `propose`, bấm "Gửi yêu cầu duyệt" mở `Modal` gồm: danh sách trường đã đổi (cũ → mới, so `draft` với `agentCommand(view)`; instructions dài thì rút gọn hoặc cho mở rộng), ô Lý do, nút Gửi / Quay lại sửa. Chỉ hiện người duyệt nếu có sẵn dữ liệu; không thêm API mới cho việc này.
  - **Chấp nhận:** test Vitest: sửa 2 trường → modal liệt kê đúng 2 trường; Hủy thì không gọi `createTemplateChange`; Gửi thì gửi kèm `summary` là lý do.

- [x] **15. "Tắt agent" / "Bật agent" gửi yêu cầu chỉ với một cú bấm**
  - **Hiện tượng:** ở chế độ gửi yêu cầu, bấm nút là tạo yêu cầu `agent.set_status` ngay: không hỏi lại, không có lý do.
  - **Vị trí:** `AgentsView.tsx:241-250` (`toggleStatus`), nút ở `:306`.
  - **Sửa:** dùng chung modal ở mục 14 ("Gửi yêu cầu tắt agent X?" + ô Lý do).

- [x] **16. Sau khi gửi, form quay về cấu hình cũ, dễ tưởng mất thay đổi**
  - **Hiện tượng:** `setDraft(agentCommand(view))` xóa các trường vừa sửa; thông báo chỉ là một dòng ở thanh dưới, mất khi sửa tiếp (`set()` xóa `notice`).
  - **Vị trí:** `AgentsView.tsx:270`, `:214`.
  - **Sửa:** sau khi gửi, hiện thông báo rõ (toast hoặc banner ở đầu form) "Đã gửi yêu cầu. Agent giữ cấu hình cũ cho tới khi admin duyệt", kèm link "Xem yêu cầu" mở tab Yêu cầu của tôi.

- [x] **17. Tab "Yêu cầu của tôi" chỉ hiện khi đã có ít nhất 1 yêu cầu**
  - **Hiện tượng:** lần đầu gửi, người dùng không biết chỗ theo dõi; tab chỉ hiện sau khi danh sách đọc lại.
  - **Vị trí:** `AgentsView.tsx:94` (`showTabs = myRequestCount > 0 && !creating`).
  - **Sửa:** hiện tab khi `can_propose` (kể cả 0 yêu cầu), panel rỗng ghi "Chưa có yêu cầu nào. Sửa agent rồi bấm Gửi yêu cầu duyệt."
  - **Lưu ý:** Spec 058 §12 (dòng 219) ghi tab "hiện khi người dùng có `template.propose`", nên đây là sửa code cho khớp spec. Comment ở `AgentsView.tsx:56-57` cũng phải sửa theo.

- [x] **18. Chữ lộ tên quyền kỹ thuật**
  - **Hiện tượng:** người dùng nghiệp vụ thấy `template.propose`, `agent.configure` trong câu hướng dẫn.
  - **Vị trí:** `vi.ts:849` (`admin.roles.proposeOnly`), `vi.ts:1260-1261` (`agents.saveForbidden`, `agents.readOnlyNotice`), và `en.ts`.
  - **Sửa:** viết lại bằng lời thường ("quyền gửi yêu cầu sửa", "quyền sửa agent"); tên quyền kỹ thuật chỉ giữ ở màn Role & quyền.

- [x] **19. Tab Role & quyền (người gửi): hộp xóa role không có ô lý do; key chữ không dùng**
  - **Vị trí:** `AdminView.tsx:753-792` (`RoleDeleteDialog` gửi `role.delete` không có `summary`); ô lý do của `RoleFormModal` ở `:736` không bắt buộc. Key `agents.requestSubmitted` (`vi.ts:1350`) không còn component nào dùng.
  - **Sửa:** thêm ô Lý do vào hộp xóa khi `propose` (đi cùng mục 7), áp cùng quy tắc bắt buộc của mục 13; xóa key không dùng ở cả `vi.ts` và `en.ts`.

**Kết quả (07/10/2026, chưa commit):** mục 11–19 và mục 7 đã sửa trên nhánh `hoangnm66`.
- Lý do bắt buộc ở mọi chỗ gửi yêu cầu (hộp xác nhận agent, form role, hộp xóa role).
- Hộp xác nhận chưa hiện tên người duyệt trước khi gửi (API chỉ trả người duyệt sau khi gửi); câu xác nhận sau khi gửi vẫn nêu tên.
- Thêm style cho `.btn:disabled` (`styles.css`): trước đây nút bị khóa trông y như nút bấm được, áp dụng cho mọi nút `.btn`.
- Kiểm chứng: Vitest (AgentsView, MyChangeRequests, TemplateChangesTab, AdminView, i18n) qua; xem trên trình duyệt với `user-sample-manager` tới bước hộp xác nhận, không gửi thật.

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
