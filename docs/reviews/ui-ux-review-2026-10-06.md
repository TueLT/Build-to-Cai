# Đánh giá UI/UX web — 06/10/2026

Nguồn: critique Impeccable (hai đánh giá độc lập: review thiết kế trên app chạy thật desktop 1440 / mobile 375, và detector quét code + trình duyệt). Nhánh `hoangnm66`, commit `a947f92`, môi trường `local`. Bản lưu chi tiết: `.impeccable/critique/2026-10-06T10-45-14Z__apps-web-src.md`.

**Điểm Nielsen:** 21/40, mức "chấp nhận được". Nhóm yếu nhất: trạng thái hệ thống (1), ngôn ngữ (2), nhất quán (4), phòng lỗi (5), trợ giúp (10).

Ghi chú: các việc liên quan `ConversationView` (phòng và chat riêng) nằm ở [055-conversation-view-todo.md](../specs/055-conversation-view-todo.md).

## Đã sửa (chưa commit)

- [x] **Enter = Duyệt.** `ApprovalDialog` mở ra thì focus tiêu đề, không focus nút Duyệt.
- [x] **"Xong ✓" xanh dù câu trả lời là "chưa xác định được".**
  - Run gốc `succeeded` giờ dùng tone `answered`: ✓ màu xám và chữ "Đã trả lời", không còn ✓ xanh "Xong".
  - Đây chỉ là sửa FE. Tín hiệu kết quả thật (đủ / thiếu dữ liệu) vẫn mở, xem mục 1.
- [x] **Key i18n `connections.warning` không tồn tại.**
  - Key bị xóa có chủ ý ở commit `178e3508`; dòng dùng nó quay lại qua một lần merge.
  - Đã bỏ dòng đó. Cảnh báo tài khoản Google vẫn hiện trên thẻ connector.
- [x] **`Dropdown` có placeholder tiếng Anh cứng** (`'Select an option…'`). Đã đổi sang `common.selectPlaceholder`.
- [x] **Ngày giờ và số theo locale trình duyệt** ("10/6/2026, 11:53 AM").
  - Đã chuyển sang `lib/locale.ts` ở các file: AdminView, TemplateChangesTab, MyChangeRequests, SettingsView, ProviderStatus, TelegramLinkPanel, ConversationView, AgentTuningFields.
- [x] **Mascot chuyển động liên tục.** Khi bật `prefers-reduced-motion`, mascot đứng yên (`CaiMascot`).
- [x] **Chữ dưới 12px ở 3 chỗ detector và review chỉ ra:**
  - số đếm ở sidebar (9px và 10px);
  - chú thích của sơ đồ agent ở Home (10px).
- [x] **Heading ở `/admin/` nhảy từ h1 xuống h3.** Đã đổi h3 thành h2.
- [x] **aria-label tiếng Anh "Agents & conversations"** ở sidebar. Đã đổi sang `nav.conversations`.

## Cần quyết định hoặc spec trước khi code

- [ ] **1. Tín hiệu kết quả của agent (ưu tiên P1).**
  - Hiện trạng: FE chỉ biết run `succeeded`, không biết agent có trả lời được hay không.
  - Đề xuất: backend trả `outcome` (đủ / thiếu dữ liệu / thất bại nghiệp vụ), FE hiện tone vàng cho trường hợp thiếu dữ liệu.
  - Cần thống nhất một bộ từ trạng thái cho Home, Tasks, chat và TaskPanel. Hiện có ba cách nói: "Hoàn tất", "Xong", "Xong một phần".
  - Cần spec mới, Project Lead duyệt.
- [ ] **2. Admin duyệt yêu cầu sửa Template mà không thấy thay đổi (P1, Spec 058).**
  - `ChangesTable` trả `null` khi không có `changes` (`TemplateChangesTab.tsx:42`), nên yêu cầu sửa role chỉ còn nút Duyệt.
  - Cần backend trả diff cho `role.*` và `connector.*` (grant thêm/bớt, viết bằng ngôn ngữ người đọc được).
  - Cảnh báo "Template gốc vN cũ hơn bản hiện hành" cần version hiện hành trong `TemplateChangeView`. Việc này phụ thuộc mục 1 trong [058 TODO](../specs/058-template-change-requests-todo.md), nơi chốt cách xử lý yêu cầu dựa trên bản cũ.
  - Có khóa nút Duyệt khi chưa có diff không: cần quyết định.
- [ ] **3. Phiếu duyệt: hiện hạn duyệt và nói rõ thao tác có đảo ngược được không.** Cần dữ liệu "reversible" từ effect.
- [ ] **4. Màn trống và giao việc bằng `@` (P2).**
  - Màn trống giới thiệu agent: chuyên môn, mô tả, người phụ trách.
  - Starter chip lấy từ Template thay cho 4 chip cố định.
  - Gợi ý "gõ @ để giao việc".
  - Home vẫn dùng picker "Giao cho" trong khi chat dùng `@`. Cần chọn một mô hình.
  - Đổi UI nên cần duyệt.

## Không cần duyệt — đã sửa (chưa commit)

- [x] **5. Chữ dưới 12px.**
  - Mọi `text-[9px]`/`text-[10px]`/`text-[11px]` (khoảng 175 chỗ, 32 file) đổi sang `text-xs` (12px). Nhãn và mô tả của `Steps` (9px/8px) cũng lên 12px.
  - Bỏ rule `.chat-stream` nâng cỡ chữ 9–11px trong `styles.css`, vì không còn class nào dùng.
  - Còn giữ: số thứ tự trong vòng tròn 17px của `Steps` và `PlanCard` (8–9px, `aria-hidden`, nhãn bước đã có chữ 12px), và `.bell-count` 10px trong chấm 14px.
- [x] **6. Phân cấp chữ ở `/agents`.**
  - Tiêu đề mục của form agent lên 16px/600 (`sectionHeadingClass`, dùng chung với Settings). Control và nhãn giữ 12px theo thang chung.
  - Cột sửa agent tối đa 768px để dòng chữ không quá dài.
  - h1 ở Topbar (13px) là của mọi trang nên chưa đổi.
- [x] **7. Định danh nội bộ lộ ra người dùng.**
  - Sidebar: tooltip của agent là tên, không còn `agent_id`.
  - Thẻ yêu cầu sửa Template (admin và "Yêu cầu của tôi"): tiêu đề, đối tượng, người quyết định và mục "Gửi qua" dùng tên trong danh bạ. Câu "Gửi qua" giờ là "agent X trong cuộc trò chuyện", không còn lặp chữ "qua".
  - Home: thông báo có kind lạ dùng nhãn của Topbar (`notifications.kinds.*`), không hiện kind thô.
  - `ApprovalDialog`: hành động của bước (không phải giao việc) hiện mô tả bước và từng trường một dòng, không còn khối JSON.
  - `ApprovalPanel`: câu xác nhận hiện "Duyệt"/"Từ chối"/…, bỏ `processing_status` thô.
  - Test mới `i18n/keys.test.ts`: mọi key viết cứng trong code (`t('a.b')`, `i18nKey`) phải có trong locale vi. Key dựng động chưa kiểm được.
  - Còn lại: tiêu đề do backend dựng vẫn chứa id; FE thay id bằng tên khi có trong danh bạ, id role vẫn hiện nguyên.
- [x] **8. TaskPanel trùng nhãn.** Panel lấy tên theo tiêu đề "Luồng · <agent>". Vùng cuộn bên trong có nhãn riêng "Diễn biến của việc".
- [x] **9. Tóm tắt lượt.** Câu tóm tắt là mô tả của nút (`aria-describedby`), và hiện thành dòng đầu khi mở khối.
- [x] **10. Focus ring composer.** Khi focus, viền đổi sang `--ring` (xanh) cộng ring 2px nhạt, cùng kiểu với ô góp ý của `ApprovalDialog`.
- [x] **11. `side-tab` ở `TasksView`.** Bỏ viền trái 3px; trạng thái đã có badge ở cột cuối.
- [x] **12. Màu mascot.** `agentMascotColor(agentId)` băm `agent_id`, không theo vị trí. Bỏ `AgentColorProvider`. Bảng có 5 màu nên hai agent vẫn có thể trùng màu.
- [x] **13. Nhỏ:**
  - Topbar ở trang hội thoại hiện tên phòng, tiêu đề hội thoại hoặc tên agent. Tên phòng chỉ hiện ở trang hội thoại.
  - Widget "Cuộc trò chuyện gần đây" hiện đang tải trong lúc tải lần đầu.
  - Nút Tạm dừng có viền, không tô đen như nút Gửi.
  - Placeholder composer giữ một dòng (`placeholder:truncate`); đã thử trên Chromium với ô 220px.
  - Preview ở Settings › Giao diện chat dùng câu trung tính, không còn dữ liệu GSM.
  - Cột Role và Báo cáo cho ở admin không xuống dòng giữa chữ.

## Cần spec

- [ ] **14. Tab admin không ghi vào URL; không có tìm kiếm hay quick switcher hội thoại.** Đây là tính năng, cần spec.

## Test chập chờn có sẵn

- `App.test.tsx`: 2 test sau lỗi khi chạy cả bộ test nhưng qua khi chạy riêng file (`<main>` còn trống lúc tìm picker):
  - "nút "+" mở hội thoại mới trống…";
  - "composer Workspace hiện agent nhận việc…".
- Commit `a947f92` (chưa có thay đổi nào) cũng lỗi đúng 2 test này, nên lỗi không do lượt sửa này.
- Nguyên nhân có thể là timeout của `findByRole` khi máy tải nặng. Chưa xử lý.
