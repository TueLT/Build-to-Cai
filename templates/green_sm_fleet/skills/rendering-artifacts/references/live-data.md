# Số liệu làm mới được của thẻ

Thẻ mang số lấy thẳng từ kết quả tool để người dùng bấm "Làm mới" sau khi ghim vào workspace: platform gọi lại đúng tool với
đúng đối số, theo quyền của **người xem** (không gọi model, bố cục và trạng thái thẻ giữ nguyên). Thẻ không tự gọi tool.

## Khai nguồn (`data` của `artifact_render`)

- `data: [{"key": "readiness", "source_id": "mcp:<tool_id>:<call_id>"}]`, tối đa 8 nguồn; `key` là chữ thường, số, gạch dưới,
  bắt đầu bằng chữ, không trùng.
- `source_id` là nguồn bạn đã thấy trong yêu cầu này: kết quả tool của chính bạn, hoặc nguồn mà agent chuyên môn đã cite
  trong kết quả trả về. Nguồn phải là kết quả tool chỉ số trả **JSON** (object hoặc mảng), không bị cắt, gọi thành công.
- Không gắn cho số tính trong `sandbox_run`, số từ export CSV (`result: file`) hay tool ghi: những số đó không làm mới được.
- Nguồn không hợp lệ thì `artifact_render` trả lỗi `artifact_data_invalid` nêu nguồn nào và vì sao, chưa dựng thẻ: sửa `data`
  rồi gọi lại.

## Mốc thời gian

Để trống tham số mốc khi gọi tool nếu muốn làm mới ra mốc mới nhất (tool GSM: `moc` rỗng = mốc hiện tại của dữ liệu).
Người dùng hỏi đúng một mốc cũ thì vẫn ghi mốc đó; làm mới sẽ ra lại đúng mốc ấy.

## Vẽ số từ `caiCard.data`

Thẻ dùng component (`k-stats`, `k-bars`, `k-breakdown`, `k-trend`, `k-table`): chỉ cần `bind` theo `key` của `data` (vd
`readiness.moc.ty_le_san_sang`), component tự vẽ lại sau mỗi lần Làm mới — không viết script.

HTML tự do (checklist, công cụ tính…) có số có nguồn thì **phải** vẽ từ `caiCard.data` trong `caiCard.onData` (gán
`textContent`), không gõ vào HTML. `caiCard.onData(function (data, meta) { … })` được gọi ngay khi thẻ mở nếu đã có số, và
sau mỗi lần làm mới: `data` theo `key` (đúng JSON tool trả), `meta.dataAsOf` là mốc lấy số, `meta.errors` là lỗi của nguồn ở
lần làm mới gần nhất. Thẻ vẽ lại từng lần trong `onData`, không dựng lại cả thẻ; trạng thái `caiCard.state` giữ nguyên.
Chữ không phải số (nhãn, câu khuyến nghị) vẫn viết trong HTML.

```html
<div class="k-stat"><div class="k-label">Xe sẵn sàng</div><div class="k-value" id="ready">—</div><div class="k-hint" id="rate"></div></div>
<script>
window.caiCard.onData(function (data) {
  var m = data.readiness.moc;
  document.getElementById('ready').textContent = m.so_xe_san_sang + '/' + m.tong_xe;
  document.getElementById('rate').textContent = m.ty_le_san_sang + '% toàn đội';
});
</script>
```
