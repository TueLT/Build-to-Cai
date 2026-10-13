/**
 * Câu gợi ý ở form "Tạo widget bằng prompt" — CHỈ CHO BẢN THỬ trên Template green_sm_fleet. Core không được chứa câu chữ
 * của kịch bản: trước khi merge, gợi ý phải lấy từ Template (hoặc bỏ). Widget được dựng bằng agent thật (`widgetRuns.ts`).
 */
export const PROMPT_SUGGESTIONS = [
  'Tình trạng sẵn sàng của đội xe cho ca chiều',
  'Trạm sạc nào đang nghẽn?',
  'Nhu cầu xe theo khu vực ca chiều',
  'Danh sách việc cần làm trước giao ca',
];

/**
 * Thẻ HTML mẫu để thử khung thẻ (HtmlCard) mà không gọi model — CHỈ CHO BẢN THỬ, cùng điều kiện gỡ như trên.
 * Số liệu từ câu trả lời thật của A01 trên DB mock đội xe (Template green_sm_fleet).
 */
export interface SampleCard { title: string; prompt: string; note: string; html: string }

export const SAMPLE_CARDS: SampleCard[] = [
  {
    "title": "Nghẽn tại ST03",
    "prompt": "Trạm sạc nào đang nghẽn?",
    "note": "Do gpt-5.6-luna viết từ câu trả lời thật của A01 (13/10/2026)",
    "html": "<div class=\"k-grid\">\n  <div class=\"k-stat bad\"><div class=\"k-label\">Trạm nghẽn</div><div class=\"k-value\">ST03</div><div class=\"k-hint\">06:10 · 29/09/2026</div></div>\n  <div class=\"k-stat bad\"><div class=\"k-label\">Hàng chờ</div><div class=\"k-value\">27 xe</div><div class=\"k-hint\">27/5 cổng hoạt động</div></div>\n  <div class=\"k-stat warn\"><div class=\"k-label\">Cổng hoạt động</div><div class=\"k-value\">5/8</div><div class=\"k-hint\">62,5% · 3 cổng lỗi</div></div>\n  <div class=\"k-stat warn\"><div class=\"k-label\">Chờ trung bình</div><div class=\"k-value\">63,3 phút</div><div class=\"k-hint\">Lâu nhất 70 phút</div></div>\n</div>\n\n<div class=\"k-title\">Chi tiết nghẽn</div>\n<div class=\"k-row\">\n  <div class=\"k-progress bad\" style=\"--v:62.5%\"><i></i></div>\n  <span class=\"k-chip bad\">P17–P19 lỗi</span>\n</div>\n<ul class=\"k-list\">\n  <li class=\"bad\">Không có xe đang sạc tại mốc 06:10</li>\n  <li class=\"warn\">05:00: hàng chờ cao nhất 18 xe</li>\n  <li class=\"info\">05:00: lấp đầy cao nhất 100%</li>\n</ul>\n\n<div class=\"k-note warn\">Ưu tiên khôi phục P17–P19, sau đó xác nhận lại số cổng hoạt động và hàng chờ trước khi điều phối thêm xe đến ST03.</div>\n<div class=\"k-row\">\n  <button class=\"k-btn primary\" data-cai-action=\"Kiểm tra và khôi phục ba cổng lỗi P17–P19 tại ST03, rồi xác nhận lại số cổng hoạt động và hàng chờ.\">Khôi phục P17–P19</button>\n  <button class=\"k-btn\" data-cai-action=\"Xác nhận lại số cổng hoạt động và hàng chờ tại ST03 sau khi khôi phục P17–P19.\">Xác nhận ST03</button>\n</div>"
  },
  {
    "title": "Sẵn sàng đội xe ca chiều",
    "prompt": "Tình trạng sẵn sàng của đội xe cho ca chiều",
    "note": "Viết tay để thử tab tương tác và nút giao việc",
    "html": "<div class=\"k-row\" role=\"tablist\">\n  <button class=\"k-btn primary\" data-tab=\"now\">Hiện tại</button>\n  <button class=\"k-btn\" data-tab=\"why\">Lý do chưa sẵn sàng</button>\n</div>\n<section data-panel=\"now\">\n  <div class=\"k-grid\">\n    <div class=\"k-stat\"><div class=\"k-label\">Xe sẵn sàng</div><div class=\"k-value good\">291/400</div><div class=\"k-hint\">72,75% toàn đội</div></div>\n    <div class=\"k-stat\"><div class=\"k-label\">Nhu cầu dự báo</div><div class=\"k-value\">174</div><div class=\"k-hint\">ca 14:00–22:00</div></div>\n    <div class=\"k-stat\"><div class=\"k-label\">Chưa sẵn sàng</div><div class=\"k-value warn\">109</div><div class=\"k-hint\">cần xử lý</div></div>\n  </div>\n  <div class=\"k-title\" style=\"margin-top:12px\">Tỉ lệ sẵn sàng</div>\n  <div class=\"k-progress good\" style=\"--v:72.75%\"><i></i></div>\n</section>\n<section data-panel=\"why\" hidden>\n  <div class=\"k-bars\">\n    <div class=\"k-bar warn\">Sửa/chờ phụ tùng<i style=\"--v:100%\"></i><b>65 xe</b></div>\n    <div class=\"k-bar info\">Chờ sạc<i style=\"--v:52%\"></i><b>34 xe</b></div>\n    <div class=\"k-bar bad\">Hết đăng kiểm<i style=\"--v:15%\"></i><b>10 xe</b></div>\n  </div>\n</section>\n<div class=\"k-row\">\n  <button class=\"k-btn\" data-cai-action=\"Giao cho Trưởng xưởng kỹ thuật ưu tiên khôi phục xe có thể bàn giao trong ca chiều.\">Giao xưởng khôi phục xe</button>\n</div>\n<script>\ndocument.querySelectorAll('[data-tab]').forEach(function (tab) {\n  tab.addEventListener('click', function () {\n    document.querySelectorAll('[data-tab]').forEach(function (t) { t.classList.toggle('primary', t === tab); });\n    document.querySelectorAll('[data-panel]').forEach(function (p) { p.hidden = p.getAttribute('data-panel') !== tab.getAttribute('data-tab'); });\n  });\n});\n</script>"
  }
];
