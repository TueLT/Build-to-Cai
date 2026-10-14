# ADR 015 — Font UI theo hệ điều hành (thay một phần ADR 008)

Trạng thái: Đã duyệt 14/10/2026 (D7 trong [plan UI/UX](../ux/plan.md)).

## Quyết định

- Font UI (sans) là font hệ thống của từng OS: SF Pro trên macOS/iOS (qua `-apple-system`, không nhúng file), Segoe UI
  Variable Text trên Windows 11, Segoe UI trên Windows 10. Inter tự host (`@fontsource-variable/inter`) chỉ còn là
  fallback cho máy không có các font trên.
- Danh sách chung cho `--font-sans` (`apps/web/src/styles.css`), `fontFamily.sans` (`apps/web/tailwind.config.ts`) và
  font của thẻ HTML (`HtmlCard.tsx`).
- Font mono giữ nguyên theo ADR 008 (JetBrains Mono).

## Lý do

Ưu tiên cảm giác native của từng OS hơn sự giống hệt nhau giữa hai OS (lý do chọn Inter của ADR 008). Segoe UI hinting
tốt cho ClearType ở cỡ 12–14px; không vướng giấy phép vì không nhúng SF Pro hay Segoe UI.

## Hệ quả

Segoe UI hẹp hơn và x-height thấp hơn SF/Inter: điểm cắt chữ ở sidebar, badge, cột bảng có thể khác giữa hai OS.
