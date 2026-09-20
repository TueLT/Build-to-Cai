# ADR 006 — UI stack cho frontend

- Trạng thái: Accepted
- Ngày soạn: 20/09/2026
- Decision owner: Project Lead; FE triển khai
- Người/ngày phê duyệt: Project Lead, 20/09/2026, khi duyệt PR #7 (UI mockup)
- Spec liên quan: [Spec 007](../specs/007-week1-configuration.md), [Teams](../teams.md)

## Bối cảnh

ADR 001 để mở UI library và router. PR #7 dựng mockup giao diện workspace và kéo theo lựa chọn
thực tế: Tailwind CSS cho styling, lucide cho icon, i18next cho song ngữ vi/en, recharts cho biểu đồ.
Cần ghi lại để các PR sau không mỗi nơi một kiểu.

## Phương án

Chưa so sánh có hệ thống giữa Tailwind và các lựa chọn khác (CSS Modules, component library như MUI
hay shadcn/ui). Quyết định dựa trên việc mockup đã dựng xong bằng Tailwind và chạy được, không dựa
trên đánh giá kỹ thuật riêng. Ghi rõ điều này để không trình bày như một kết luận đã được đo đạc.

## Quyết định

| Mảng | Lựa chọn |
| --- | --- |
| Styling | Tailwind CSS 3 + PostCSS + autoprefixer, kèm `clsx` và `tailwind-merge` |
| Icon | `lucide-react` (và `lucide`, `morphicons` cho hiệu ứng của mockup) |
| Đa ngôn ngữ | `i18next` + `react-i18next`, tiếng Việt là mặc định |
| Biểu đồ | `recharts` |
| Router | **Vẫn chưa chọn.** Mockup điều hướng bằng React state; cần quyết định khi có deep link |
| Version | Pin cố định trong `apps/web/package.json`, không dùng dải `^` |

## Lý do và hệ quả

- Mockup đã hoàn chỉnh bằng Tailwind; làm lại bằng stack khác tốn công mà không rõ lợi ích, trong khi
  mốc review đang gấp.
- Tailwind giữ style cạnh markup nên không phát sinh quy ước đặt tên CSS riêng cần thống nhất thêm.
- Đổi lại, class trong JSX dài và khó đọc; khi một component lặp lại nhiều nơi thì tách component,
  không sao chép chuỗi class.
- `recharts`, `i18next` và `morphicons` hiện chỉ phục vụ mockup; nếu màn hình chính thức không dùng
  thì gỡ để giảm bundle (Project Lead quyết định giữ lại ngày 20/09).
- Repo không có lint/formatter nên không có công cụ tự chặn class trùng lặp; đây là việc của review.

## Quan hệ với quyết định khác

Bổ sung phần còn mở của [ADR 001](001-core-stack.md) về UI library; router vẫn nằm ở
[Q06](../scope.md) và todo. Không thay đổi quyết định nào khác.
