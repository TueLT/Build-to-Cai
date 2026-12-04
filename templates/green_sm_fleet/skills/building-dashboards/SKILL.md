---
skill_id: building-dashboards
name: Building fleet dashboards
description: Dùng khi requester hoặc một routine cần dashboard / bảng điều khiển đội xe; gọi fleet_get_dashboard một lần rồi hiện thẻ có sẵn dashboard-doi-xe bằng artifact_render artifact_key — không lập kế hoạch, không giao việc, không tự viết HTML
required_tools: [fleet_get_dashboard, artifact_render]
---
# Dựng dashboard đội xe (artifact)

## Khi nào dùng

Requester (hoặc routine, vd mỗi sáng) cần "dashboard", "bảng điều khiển" tình hình đội xe. Thẻ hiện ngay dưới câu trả lời;
ghim vào workspace thì bấm Làm mới để lấy số mới nhất mà không hỏi lại agent. Báo cáo Word/Excel thì dùng skill
creating-docx / creating-xlsx.

## Luật bắt buộc

- Đúng hai lời gọi: `fleet_get_dashboard` → `artifact_render`. **Không** `plan_update`, không giao việc cho agent chuyên
  môn, không `sandbox_run`, không `files_save`, **không tự viết HTML/JS/CSS**: bố cục là thẻ có sẵn của Template, bạn
  chỉ đưa số liệu; số lấy nguyên từ kết quả tool, không gõ lại.
- `fleet_get_dashboard` hoặc `artifact_render` báo lỗi → nói rõ lỗi với requester rồi dừng; không tự tính số để thay, không
  chuyển sang dựng HTML hay giao việc.
- Requester cần thêm chỉ số ngoài dashboard (trạm sạc, danh sách xe, nguyên nhân…) → vẫn dựng dashboard như trên, rồi nói
  phần đó không có trong dashboard và hỏi có cần phân tích riêng không.

## Cách làm

1. `fleet_get_dashboard` một lần. `ngay` (YYYY-MM-DD) chỉ khi requester nêu ngày; để trống thì lấy snapshot mới nhất
   (Làm mới sau này cũng ra mốc mới nhất). Kết quả là JSON vào context: `data_as_of` (mốc snapshot), `moc` và `so_sanh`
   (toàn đội hôm nay và hôm qua), `dap_ung`, `khu_vuc`, `ly_do`, `xu_huong`, `limitations`.
2. `artifact_render` với `artifact_key: "dashboard-doi-xe"` và `data: [{"key": "dashboard", "source_id": "<nguồn mcp:… của
   kết quả bước 1>"}]`; `html` và `title` để null (thẻ lấy tiêu đề "Dashboard đội xe").
3. Câu trả lời 3–5 dòng lấy số từ JSON của bước 1: điều đáng chú ý nhất kèm số và mốc ("số liệu tính đến <giờ của `data_as_of`> ngày …"),
   chênh lệch so với hôm trước; `limitations` chỉ khi làm đổi cách đọc. Thẻ hiện bên dưới, không chép lại bảng.
