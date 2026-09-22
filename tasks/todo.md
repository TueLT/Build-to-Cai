# Todo: UI/UX AgentsView (Agents & Fleet Templates)

Phạm vi: chỉ `apps/web/src/components/workspace/AgentsView.tsx`. Xem chi tiết tại `tasks/plan.md`.

- [x] Task 1 — Đổi avatar chữ viết tắt sang `PixelMascotAvatar` (frame/scheme/size=36)
- [x] Task 2 — Viết lại header/intro sang tiếng Việt dễ hiểu; dời `MockDataNotice` xuống cuối trang, rút gọn nội dung
- [x] Task 3 — Tinh giản card: description 2 dòng, gộp Scope+Routines 1 hàng, giới hạn 3 tool badge + "+N", rút gọn footer
- [x] Verify: `npm run build`/`typecheck` không lỗi
- [x] Verify: `npm run dev`, kiểm tra visual + search + click card trên trình duyệt

(Vòng trước đã xong — xem lịch sử hội thoại. Vòng mới bên dưới.)

## Vòng 2: Sửa avatar lệch tâm + giải thích tag Role/Skill/Tool

Chi tiết tại `tasks/plan.md`.

- [x] Task 1 — Sửa avatar mascot lệch tâm (`mascotSprites.ts` thêm `getFrameBBox`, `PixelMascotAvatar` dùng bbox để canh giữa)
- [x] Task 2 — Tạo `tagGlossary.ts` + thêm tooltip badge Skill/Tool (AgentsView, Inspector) + nút (?) giải thích Role/Skill/Tool trong Inspector
- [x] Verify: `npm run typecheck` không lỗi
- [ ] Verify: `npm run dev`, kiểm tra avatar cân giữa + tooltip + nút (?) trên trình duyệt (cần bạn tự xem bằng mắt trên trình duyệt)
