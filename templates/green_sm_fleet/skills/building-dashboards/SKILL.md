---
skill_id: building-dashboards
name: Building fleet dashboards
description: Dùng khi requester hoặc một routine cần dashboard / bảng điều khiển đội xe; gọi fleet_get_dashboard một lần (spec dựng sẵn từ KPI đầu ca 06:00), chạy script của skill trong một sandbox_run rồi lưu HTML bằng files_save — không lập kế hoạch, không giao việc
required_tools: [fleet_get_dashboard, sandbox_run, files_save]
---
# Dựng dashboard đội xe (HTML)

## Khi nào dùng

Requester (hoặc routine, vd mỗi sáng) cần "dashboard", "bảng điều khiển" tình hình đội xe. Web hiện file HTML ngay dưới
câu trả lời. Báo cáo Word/Excel thì dùng skill creating-docx / creating-xlsx.

## Luật bắt buộc

- Đúng ba lời gọi: `fleet_get_dashboard` → `sandbox_run` → `files_save`. **Không** gọi `plan_update`, **không** giao
  việc cho agent chuyên môn, không export thêm.
- **Không tự viết HTML/JS/CSS, không tự dựng hay sửa spec.** Spec (ô KPI, biểu đồ, bảng, nguồn, `data_as_of`) do tool
  dựng sẵn từ bảng KPI tính sẵn; sandbox đọc nguyên văn file đó — không gõ lại số vào code.
- `fleet_get_dashboard` lỗi hoặc `build` báo lỗi → nói rõ lỗi với requester rồi dừng; không chuyển sang giao việc hay
  tự tính số để thay.
- Requester cần thêm chỉ số ngoài dashboard (trạm sạc, danh sách xe, nguyên nhân…) → vẫn dựng dashboard như trên, rồi
  nói phần đó không có trong dashboard và hỏi có cần phân tích riêng không.

## Cách làm

1. `fleet_get_dashboard` một lần; `ngay` (YYYY-MM-DD) chỉ khi requester nêu ngày, trống = ngày của dữ liệu hiện tại.
   Kết quả là file của yêu cầu (`name` dạng `fleet-get-dashboard-….json`, bạn không thấy nội dung) kèm `meta`: mốc
   snapshot (`snapshot`, `snapshot_so_sanh`), số chính toàn đội (`toan_doi`, `toan_doi_so_sanh`), theo khu vực
   (`khu_vuc`), `limitations`.
2. Một lần `sandbox_run`, thay `<name>` bằng đúng `name` trong kết quả bước 1:

```python
import glob, json, sys; sys.path.insert(0, "/work/skills/building-dashboards/scripts")
from build_dashboard import build
spec = json.load(open(glob.glob("/work/*<name>")[0], encoding="utf-8"))
print(build(spec))   # /work/dashboard-doi-xe_<ngày của snapshot>.html
```

3. `files_save` file HTML vừa tạo (`file_id` `rf_…` trong kết quả `sandbox_run`), tên
   `dashboard-doi-xe_<YYYY-MM-DD>.html` (ngày của snapshot); mỗi lần chạy lưu một file mới.
4. Câu trả lời 3–5 dòng lấy số từ `meta` của bước 1: điều đáng chú ý nhất kèm số và mốc ("số liệu tính đến 06:00 ngày
   …"), chênh lệch so với hôm trước; `limitations` chỉ khi làm đổi cách đọc. Dashboard hiện bên dưới, không chép lại
   bảng.

## Script

`scripts/build_dashboard.py` kiểm schema spec (`title`, `data_as_of`, `sources[]`, `kpis[]`, `charts[]` line/bar,
`tables[]`), nhúng spec vào khung cố định `assets/dashboard.html` qua một khối JSON và ghi `/work/<tên>.html`; HTML
trên 2 MB bị từ chối. Tool đã trả đúng schema: lỗi `ValueError` là lỗi của tool/skill, báo requester, không tự sửa spec.
