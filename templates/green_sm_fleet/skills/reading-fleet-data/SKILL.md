---
skill_id: reading-fleet-data
name: Reading fleet data
description: >-
  Đọc trước lần gọi fleet_describe_*/fleet_export_* đầu tiên của yêu cầu và trước khi tính trên file export dữ liệu đội
  xe trong sandbox: đồng hồ dữ liệu sim_now, quy ước tính toán (quy_uoc) và từ điển dữ liệu của describe, cột từng view,
  export bị cắt, helper đọc file export.
required_tools: [sandbox_run]
---
# Đọc dữ liệu đội xe (`fleet_describe_*`, `fleet_export_*`)

## Đồng hồ và quy ước
- **Đồng hồ của dữ liệu:** dữ liệu là mô phỏng. "Hiện tại", "hôm nay", "ca này", "hôm qua"… tính theo `sim_now` của dữ
  liệu (có trong kết quả describe/export), không theo giờ hệ thống hay ngày bạn nghĩ là hôm nay. Không được giao mốc thì
  dùng `sim_now` (hoặc ngày của `sim_now`) và nói rõ; ngày không ghi năm lấy theo năm của `sim_now`.
- **Quy ước tính toán ở `quy_uoc` của describe** — nguồn duy nhất, không tự nhớ hay đoán số: `mui_gio_du_lieu` (mọi
  giờ trong export và kết quả tool theo múi này), `ca` (tên ca, giờ bắt đầu/kết thúc, ca kéo sang hôm sau), `gio_moi_ca`
  và quy ước riêng của miền (trạng thái sẵn sàng, ngưỡng nghẽn, phút miễn trừ, giờ snapshot…). Skill chỉ số nêu khóa cần
  dùng; trong code, chép giá trị từ `quy_uoc` vào biến.
- **Từ điển dữ liệu (`dictionary` của describe):** view, cột, nhãn cho người đọc và danh mục ổn định (Sheet trên Drive,
  nêu tên Sheet).

## Describe và export
- **Describe trước export:** mỗi view có cột riêng. Trước lần export đầu tiên của **từng view** phải thấy danh sách cột
  của view đó (describe không tham số liệt kê cột mọi view; describe(view=...) cho ý nghĩa từng cột). Không đoán tên cột.
- **Export:** bạn chỉ thấy tóm tắt (file_id, tên, cột, số dòng) và meta (`sim_now`, `data_as_of`, rows, `truncated`).
  Export đúng khung cần, chỉ các cột dùng để tính, lọc bằng filters khi được. `truncated = true` → thu hẹp rồi xuất lại,
  không tính trên file bị cắt như thể đủ. Export lỗi (unknown_column, unknown_view…): limitations có lời giải thích của
  server; sửa đối số rồi gọi lại, không bỏ nhánh phân tích vì một lần lỗi.
- Ưu tiên view tổng hợp sẵn (view trạng thái tại mốc, view summary, bảng KPI chung); log/phiên chi tiết chỉ khi view
  tổng hợp thiếu chỉ số cần. Thông tin đã có trong export (trạng thái xe, vị trí, hồ sơ đã áp vào trạng thái…) lấy từ
  export, không đọc lại cả Sheet thô để tìm vài xe.
- Danh mục ổn định (điểm ↔ khu vực, xe, trạm…) là Sheet trên Drive, tên Sheet ở `dictionary`. Mã phạm vi đã xác nhận
  trong objective thì dùng thẳng; chỉ đọc danh mục khi thiếu mã hoặc cần trường không có trong objective. Nội dung đọc
  từ Drive nằm trong context, không phải file trong sandbox: chép vào code đúng phần cần.
- Tỷ lệ trong report kèm `sim_now` và `data_as_of`; chữ cho người đọc ghi "số liệu tính đến <giờ> ngày <ngày>", không
  viết `sim_now`, `data_as_of`, `quality_flag`, `truncated`. Trạng thái ghi bằng nhãn của từ điển dữ liệu (ví dụ "Sửa
  chữa – chờ phụ tùng").
- "Xấu đi nhiều nhất" = chênh lệch lớn nhất giữa hai mốc, không phải mức thấp nhất.

## Đọc file export trong sandbox
Chọn file theo lời gọi như skill analyzing-data; với file export đội xe, kiểm mốc/khung bằng helper này (dùng thay vì tự
viết lại) rồi mới tính:

```python
import glob, json, pandas as pd
def meta(name):
    return json.load(open(glob.glob(f"/work/*{name}.meta.json")[0], encoding="utf-8"))
def f(name, moc=None, khung=None):
    """`moc` (ISO có offset, như cột `as_of`) → kiểm cột `as_of`; `khung` = (time_from, time_to) → kiểm cột khung."""
    df = pd.read_csv(glob.glob(f"/work/*{name}")[0])
    m = meta(name)
    print(name, m["args"], "as_of:", m["meta"].get("as_of"), "time_filter:", m["meta"].get("time_filter"),
          "sim_now:", m["meta"].get("sim_now"))
    if moc is not None:
        assert set(df.as_of) == {moc} == {m["meta"]["as_of"]}, (name, set(df.as_of), moc)
    if khung is not None and {"time_from", "time_to"} <= set(df.columns):
        assert set(zip(df.time_from.fillna(""), df.time_to.fillna(""))) <= {khung}, (name, khung)
    return df
```
