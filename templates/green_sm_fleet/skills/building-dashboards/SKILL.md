---
skill_id: building-dashboards
name: Building fleet dashboards
description: Dùng khi requester hoặc một routine cần dashboard / bảng điều khiển đội xe; dựng spec JSON từ số liệu agent chuyên môn, chạy script của skill trong sandbox_run rồi lưu HTML bằng files_save
required_tools: [sandbox_run, files_save]
---
# Dựng dashboard đội xe (HTML)

## Khi nào dùng

Requester (hoặc routine, vd mỗi sáng) cần "dashboard", "bảng điều khiển" tình hình đội xe. Web hiện file HTML ngay dưới
câu trả lời. Báo cáo Word/Excel thì dùng skill creating-docx / creating-xlsx.

## Luật bắt buộc

- **Không tự viết HTML/JS/CSS.** Chỉ dựng spec JSON; khung cố định nằm ở `assets/dashboard.html` của skill, script
  `build_dashboard.py` nhúng spec vào khung.
- Số chỉ từ kết quả agent chuyên môn trong yêu cầu này; không bịa, không ước lượng. Thiếu số thì bỏ ô/bảng đó và nêu ở
  câu trả lời.
- `data_as_of` = mốc dữ liệu (sim_now / data_as_of) trong kết quả tool chỉ số; mọi số trên một dashboard cùng một mốc.

## Cách làm

1. Lấy số: giao song song A02 (`fleet_get_readiness`), A03 (`fleet_get_station_metrics`), A04
   (`fleet_get_demand_fulfillment`) — cùng phạm vi và mốc, yêu cầu trả tử số, mẫu số, mốc dữ liệu. Biểu đồ xu hướng
   cần chuỗi thời gian thì nhờ agent đó export (`fleet_export_*`); file CSV của agent con có trong sandbox của bạn —
   đọc để đưa vào `charts`, không tự tính chỉ số mới.
2. Một lần `sandbox_run`:

```python
import sys; sys.path.insert(0, "/work/skills/building-dashboards/scripts")
from build_dashboard import build
spec = {
  "title": "Dashboard đội xe", "subtitle": "Toàn đội", "data_as_of": "2026-10-12T06:00:00+07:00",
  "kpis": [{"label": "Tỷ lệ sẵn sàng", "value": 87.5, "unit": "%", "decimals": 1,
            "compare": {"value": 89.0, "label": "cùng giờ hôm qua"},
            "thresholds": {"good": 90, "warn": 85, "higher_is_better": True}, "note": "350/400 xe"}],
  "charts": [{"title": "Tỷ lệ đáp ứng theo ca", "type": "bar", "labels": ["Sáng", "Chiều", "Tối"],
              "series": [{"name": "Đáp ứng", "values": [96.1, 92.4, None]}], "y_label": "%", "unit": "%"}],
  "tables": [{"title": "Trạm sạc", "columns": ["Trạm", {"label": "Cổng lỗi", "type": "number",
              "thresholds": {"good": 0, "warn": 1, "higher_is_better": False}}], "rows": [["Trạm A", 2]]}],
  "sources": ["A02 — Tỷ lệ sẵn sàng xe (fleet_get_readiness)"],
}
print(build(spec))   # /work/dashboard-doi-xe_2026-10-12.html
```

3. `files_save` file vừa tạo (`file_id` `rf_…` trong kết quả `sandbox_run`), tên `dashboard-doi-xe_<YYYY-MM-DD>.html`;
   mỗi lần chạy lưu một file mới.
4. Câu trả lời 3–5 dòng: điều đáng chú ý nhất kèm số và mốc (dashboard hiện bên dưới, không chép lại cả bảng).

## Schema spec

- Bắt buộc: `title`, `data_as_of` (ISO `2026-10-12` hoặc `2026-10-12T06:00:00+07:00`), `sources[]` (chuỗi), và ít nhất
  một trong `kpis`, `charts`, `tables`. Tùy chọn: `subtitle`.
- `kpis[]` (≤ 12): `label`, `value` (số), tùy chọn `unit`, `decimals` (0–4), `compare` {`value`, `label`} → ▲▼ chênh
  lệch, `thresholds` {`good`, `warn`, `higher_is_better` mặc định true} → xanh/vàng/đỏ, `note` (vd tử số/mẫu số).
- `charts[]` (≤ 8): `title`, `type` `line`|`bar`, `labels[]`, `series[]` {`name`, `values[]` cùng độ dài labels, thiếu =
  null}; tùy chọn `x_label`, `y_label`, `unit`.
- `tables[]` (≤ 6, ≤ 2000 dòng): `title`, `columns[]` (chuỗi = cột chữ, hoặc {`label`, `type`
  `text`|`number`|`percent`, `decimals`, `unit`, `thresholds`}), `rows[]` = danh sách ô theo thứ tự cột (ô trống
  null); tùy chọn `note`. Bảng có ô lọc và sắp xếp theo cột.
- Tỷ lệ ghi theo phần trăm (87.5, không 0.875). Số kiểu numpy/pandas nhận được; NaN ở ô bảng/điểm biểu đồ thành null.

Lỗi spec → `ValueError` nêu đúng trường (vd `spec.kpis[0].thresholds: …`): sửa spec rồi chạy lại. HTML vượt 2 MB bị
từ chối (web chỉ hiện inline file ≤ 2 MB): bớt dòng bảng.
