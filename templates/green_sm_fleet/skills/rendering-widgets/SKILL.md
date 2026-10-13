---
skill_id: rendering-widgets
name: Rendering widget cards
description: >-
  Đọc trước khi gọi widget_render. Dùng khi câu trả lời có vài con số chính, so sánh giữa trạm/điểm/nhóm xe hoặc danh
  sách việc cần làm mà người dùng sẽ muốn liếc lại (hoặc người dùng xin widget/thẻ/bảng tóm tắt để ghim). Câu hỏi đơn
  giản, trả lời một câu, hoặc chưa có số liệu: không dựng thẻ.
required_tools: [widget_render]
---
# Dựng thẻ widget (widget_render)

Thẻ là một đoạn HTML nhỏ hiện dưới câu trả lời; người dùng bấm được nút trong thẻ và ghim thẻ vào workspace. Thẻ chạy
trong khung cô lập: không mạng, không đọc được gì ngoài chính nó.

## Khi nào dựng

- Có từ 2 con số chính trở lên, hoặc một so sánh (trạm, điểm, nhóm xe, ca), hoặc danh sách việc cần làm có người phụ
  trách/mốc giờ.
- Người dùng nói "widget", "thẻ", "tóm tắt để ghim", "bảng nhanh".
- Một yêu cầu thường một thẻ. Không dựng thẻ cho câu hỏi đơn giản hay khi chưa có số liệu.
- Dựng **sau** khi đã có kết quả của các agent chuyên môn, ngay trước câu trả lời cuối.

## Nội dung

- Chỉ số liệu đã có trong yêu cầu này (kết quả tool/agent chuyên môn). Không bịa, không suy số mới, không làm tròn khác.
- Ghi mốc dữ liệu (sim_now / data_as_of) ở `.k-hint` của con số đầu hoặc một `.k-note`.
- Thiếu dữ liệu cho phần người dùng hỏi → `.k-note.warn` nói rõ thiếu gì.
- Đọc được trong vài giây: 2–4 con số chính, một so sánh hoặc danh sách, cảnh báo nếu có, tối đa 3 nút hành động.
- Chữ tiếng Việt, ngắn. `title` 2–6 từ; không lặp lại tiêu đề trong `html`.
- Câu trả lời cuối vẫn nêu kết luận chính bằng chữ và nhắc người dùng xem thẻ; không chép lại cả thẻ.

## HTML

- Chỉ đoạn nội dung, không `<html>`, `<head>`, `<body>`. Khung rộng 320–1100px: bố cục tự co giãn bằng `.k-grid`,
  `.k-row`; không đặt bề rộng cố định.
- Không tải hay gửi gì qua mạng (không `<link>`, ảnh URL, font ngoài, `fetch`), không `localStorage`. Hình vẽ thì dùng SVG
  inline. Platform từ chối thẻ vi phạm và trả lỗi để bạn sửa.
- Dùng bộ class có sẵn, màu qua biến CSS (không mã màu cứng):

| Class | Dùng cho |
| --- | --- |
| `.k-grid` | Lưới ô tự xuống dòng (đặt các `.k-stat` vào trong) |
| `.k-row` | Hàng ngang (nút, chip, thanh tiến độ cạnh chip) |
| `.k-stat` > `.k-label`, `.k-value`, `.k-hint` | Một con số chính |
| `.k-title` | Tiêu đề nhỏ của một phần |
| `.k-bars` > `.k-bar` | So sánh: `<div class="k-bar bad">Trạm A<i style="--v:100%"></i><b>12 xe</b></div>` (`--v` = % so với mục lớn nhất) |
| `.k-progress` | Tỉ lệ: `<div class="k-progress good"><i style="--v:72.75%"></i></div>` |
| `ul.k-list` > `li` | Danh sách việc; mô tả phụ trong `<small>` |
| `.k-note` | Ghi chú, cảnh báo |
| `.k-chip` | Nhãn nhỏ |
| `table.k-table` | Bảng ngắn (≤ 6 dòng) |
| `.k-btn` (+ `.primary`) | Nút |

- Sắc thái: thêm `good` (đạt), `warn` (cần chú ý), `bad` (lỗi, nghẽn, vượt ngưỡng), `info` (nổi bật trung tính) vào
  `.k-value`, `.k-bar`, `.k-progress`, `li`, `.k-note`, `.k-chip`.
- Biến CSS: `--fg`, `--muted`, `--surface`, `--line`, `--blue`, `--green`, `--amber`, `--red`, `--purple` và bản `-soft`.
- Được thêm `<style>` ngắn cho chi tiết riêng và `<script>` ngắn cho tương tác tại chỗ (đổi tab, lọc, bật/tắt).
- Tương tác cần nhớ (việc đã tick, việc thêm, bộ lọc): đọc `window.caiCard.state` khi thẻ mở (null nếu chưa có) và gọi
  `window.caiCard.saveState(obj)` khi người dùng đổi gì đó (JSON, tối đa 20 000 ký tự). Platform lưu theo từng người xem
  khi thẻ đã ghim vào workspace; dựng lại thẻ thì trạng thái bắt đầu lại từ đầu.
- Nút giao việc tiếp: `<button class="k-btn" data-cai-action="<câu giao việc đầy đủ>">Nhãn</button>` — người dùng bấm
  thì câu đó được giao cho agent như gõ ở ô soạn (vẫn qua duyệt). Viết câu giao việc rõ đối tượng, phạm vi, mốc.

## Ví dụ ngắn

```html
<div class="k-grid">
  <div class="k-stat"><div class="k-label">Hàng chờ trạm A</div><div class="k-value bad">12 xe</div><div class="k-hint">mốc dữ liệu (sim_now)</div></div>
  <div class="k-stat"><div class="k-label">Cổng hoạt động</div><div class="k-value warn">5/8</div><div class="k-hint">3 cổng lỗi</div></div>
</div>
<div class="k-note warn">Không đưa thêm xe cần sạc về trạm A tới khi khôi phục các cổng lỗi.</div>
<div class="k-row"><button class="k-btn primary" data-cai-action="Kiểm tra và khôi phục các cổng lỗi tại trạm A, rồi báo lại số cổng hoạt động.">Khôi phục cổng lỗi</button></div>
```
