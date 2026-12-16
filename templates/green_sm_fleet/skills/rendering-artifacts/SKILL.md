---
skill_id: rendering-artifacts
name: Rendering artifacts
description: >-
  Đọc trước khi gọi artifact_render. Chỉ dùng khi người dùng gọi skill này (/rendering-artifacts) hoặc nói rõ muốn kết quả
  trực quan, tương tác: artifact, widget, thẻ, biểu đồ, bảng lọc được, công cụ tính, thẻ để ghim. Người dùng không yêu cầu thì
  không dựng thẻ, kể cả khi câu trả lời có nhiều con số.
required_tools: [artifact_render]
---
# Dựng artifact (artifact_render)

Artifact (thẻ) là một đoạn HTML nhỏ hiện dưới câu trả lời; người dùng bấm được nút trong thẻ và ghim thẻ vào workspace. Thẻ chạy
trong khung cô lập: không mạng, không đọc được gì ngoài chính nó.

## Khi nào dựng

Chỉ hai trường hợp:

- Tin nhắn bắt đầu bằng `/rendering-artifacts`: luôn dựng một thẻ, kể cả câu hỏi ngắn. Lấy số liệu trước; không lấy
  được phần nào thì thẻ vẫn dựng và ghi "chưa có số liệu" ngay ô đó.
- Người dùng nói rõ muốn kết quả trực quan hoặc tương tác: "artifact", "widget", "thẻ", "tương tác", "biểu đồ", "bảng lọc được",
  "công cụ tính", "ghim vào workspace".

Ngoài hai trường hợp trên: không dựng thẻ, trả lời bằng chữ, kể cả khi câu trả lời có nhiều con số hay so sánh.

- Một yêu cầu một thẻ.
- Dựng **sau** khi đã có kết quả của các agent chuyên môn, ngay trước câu trả lời cuối.

## Thẻ số liệu: dùng component

Thẻ số liệu dựng bằng component có sẵn; không viết CSS hay script vẽ. `bind` là đường dẫn trong số liệu `data` của thẻ
(`readiness.moc.ty_le_san_sang`); Làm mới chạy lại tool rồi vẽ lại, bố cục giữ nguyên.

| Component | Dùng cho | Thuộc tính |
| --- | --- | --- |
| `k-stats` > `k-stat` | 2–4 số chính | `label`, `bind` (hoặc `value` gõ tay), `unit`, `decimals`, `of` (tổng), `compare` + `compare-label`, `better` (up hoặc down: tô màu ▲/▼), `sub` (mẫu `{đường.dẫn}`) |
| `k-bars` | So sánh mục cùng loại, ≤ 8 | `bind` (mảng), `label`, `value`, `unit`, `decimals`, `max`, `flag` (min hoặc max), `sub` |
| `k-breakdown` | Các phần của một tổng, ≤ 6 | `bind`, `label`, `value`, `unit` |
| `k-trend` > `k-series` | Xu hướng theo thời gian, ≤ 4 chuỗi | `labels`, `unit`, `decimals`, `height`; `k-series`: `name` (hoặc `name-bind`), `bind` |
| `k-table` > `k-col` | Vài dòng nhiều trường, ≤ 6 dòng × 5 cột | `bind`; `k-col`: `key`, `label`, `num`, `unit`, `decimals`, `text`, `chips` (`giá trị:good\|warn\|bad`), `names` (`mã:Tên hiện`) |
| `k-section title`, `k-cols` | Tiêu đề phần; hai cột tự xuống dòng | |

1. Chọn **mẫu bố cục đã duyệt** gần nhất, đọc bằng `skill_load("rendering-artifacts", "references/<mẫu>.html")`; chỉ đổi
   nhãn và `bind` theo JSON thật của tool: `mau-chi-so-so-sanh` (chỉ số + so sánh các mục), `mau-chi-so-phan-ra` (chỉ số +
   phân rã), `mau-chi-so-bang` (chỉ số + bảng ngắn), `mau-chi-so-xu-huong` (chỉ số + xu hướng). Một dòng chỉ số rồi tối
   đa hai khối. Dashboard cả đội: skill building-dashboards, không tự dựng.
2. Số lấy trong **chính lượt này** từ tool chỉ số trả JSON (của bạn hoặc của agent bạn giao việc), gắn `data: [{key, source_id}]` rồi `bind`
   theo `key`; không lấy số từ câu trả lời trước, export CSV hay `sandbox_run`. Để trống tham số mốc khi muốn Làm mới ra
   mốc mới nhất (ví dụ tham số `moc` rỗng); hỏi đúng một mốc cũ thì giữ mốc đó. Chi tiết: `references/live-data.md`.
3. Chữ ít: `title` 2–6 từ; nhãn không lặp đơn vị ("Sửa chữa", không "Xe sửa chữa"); tiêu đề phần không lặp tiêu đề thẻ
   ("Theo khu vực"); một nhãn so sánh cho cả thẻ ("hôm qua"); tổng đặt cạnh số bằng `of`, không viết "trên <tổng> xe".
4. Thẻ gồm: con số chính, so sánh, danh sách hoặc bảng ngắn, mốc dữ liệu. **Không** ghi chú khuyên việc (`.k-note`),
   **không** nút giao việc (`data-cai-action`), trừ khi người dùng yêu cầu rõ; kết luận và đề xuất viết ở câu trả lời.
   Thiếu số liệu thì ghi "chưa có số liệu" ngay ô đó (`<span class="k-hint">`), câu trả lời nói rõ thiếu gì.

## HTML tự do (chỉ khi component không đủ)

Thẻ checklist, công cụ tính, giải thích khái niệm. Chỉ đoạn nội dung, không `<html>`, `<head>`, `<body>`; không tải hay
gửi gì qua mạng (không `<link>`, ảnh URL, font ngoài), không `localStorage`; hình vẽ thì SVG inline. Platform từ chối thẻ
vi phạm và trả lỗi để bạn sửa. Màu qua biến CSS (`--fg`, `--muted`, `--surface`, `--line`, `--green`, `--amber`, `--red`),
không mã màu cứng.

- Class có sẵn: `.k-grid`, `.k-row`, `.k-stat` > `.k-label`/`.k-value`/`.k-hint`, `.k-title`, `.k-progress`, `ul.k-list`,
  `.k-chip`, `table.k-table`, `.k-btn`; sắc thái `good`/`warn`/`bad`/`info`. Được thêm `<style>`, `<script>` ngắn.
- Tương tác cần nhớ (việc đã tick, bộ lọc): đọc `window.caiCard.state` (null nếu chưa có), gọi
  `window.caiCard.saveState(obj)` khi người dùng đổi gì đó (JSON ≤ 20 000 ký tự); lưu theo từng người xem khi thẻ đã ghim.
- Nút giao việc, chỉ khi người dùng yêu cầu: `<button class="k-btn" data-cai-action="<câu giao việc đầy đủ>">Nhãn</button>`
  (câu rõ đối tượng, phạm vi, mốc; vẫn qua duyệt).
- Số có nguồn trong HTML tự do **phải** vẽ từ `caiCard.data` trong `caiCard.onData` (gán `textContent`), không gõ vào HTML.

```html
<k-stats>
  <k-stat label="Hàng chờ" bind="stations.tong.dang_cho" unit="xe"></k-stat>
</k-stats>
```
