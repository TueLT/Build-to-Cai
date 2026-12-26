---
skill_id: computing-demand-metrics
name: Computing demand metrics
description: >-
  Dùng khi cần tỷ lệ đáp ứng nhu cầu, yêu cầu thất bại, số xe cần hoặc tài xế đăng ký/thực tế theo điểm × ca, kể cả các
  ngày dự báo. Gọi tool chỉ số trước; export + sandbox_run khi tool không trả lời được.
required_tools: [fleet_get_demand_fulfillment, fleet_export_demand, sandbox_run]
---
# Tính chỉ số nhu cầu khu vực

Tính chỉ số nhu cầu theo điểm × ca.

## Khi nào dùng
- Cần tỷ lệ đáp ứng, yêu cầu thất bại, số xe cần hoặc tài xế đăng ký/thực tế theo điểm × ca, kể cả ngày dự báo.
- Câu hỏi là các chỉ số tool chỉ số trả về → dùng kết quả tool, cite kết quả tool, không export/sandbox để tính lại.
- Câu hỏi tool không trả lời được (theo từng giờ, nhiều ngày, so sánh dự báo với thực tế…) → export và sandbox_run như bước 2–3.

## Cách làm
1. **Tool chỉ số — gọi trước:** `fleet_get_demand_fulfillment(ngay, ca, diem_id, nhom_diem, he_so, theo_diem)` trả theo ca của một ngày, tính theo Định nghĩa 1–3 bên dưới: số xe cần (`he_so` lấy từ Sheet hệ số nhu cầu → số xe cần sau hệ số, nêu là giả định), số xe mục tiêu/tối thiểu, tài xế đăng ký/thực tế, chuyến, yêu cầu thất bại, tỷ lệ đáp ứng (tử số, mẫu số, số giờ đã có / số giờ của ca), đối chiếu `summary_cung_cau_ngay` khi ca đã kết thúc; `nhom_diem` = khu vực → danh sách điểm để có số theo từng khu vực trong cùng lời gọi.
2. Cần export: lấy dữ liệu ở mục Dữ liệu cần export; chọn file và kiểm khung theo skill `reading-fleet-data` (helper `f(name, khung=(…))`); rồi tính trong `sandbox_run` theo Định nghĩa và Pandas mẫu.

### Dữ liệu cần export

Khung ngày được giao, theo `quy_uoc.mui_gio_du_lieu`; giờ các ca theo `quy_uoc.ca` của `fleet_describe_demand`.

- `nhu_cau_theo_gio` với `time_from`/`time_to` theo ngày (lọc theo `ngay`). Dự báo luôn có (cả các ngày tới); số thực tế và số thất bại chỉ có khi giờ đã kết thúc — ô trống là **chưa biết**, không phải 0.
- `tai_xe_san_sang` theo ngày: số đăng ký luôn có; số thực tế chỉ có khi ca đã kết thúc (ca có `sang_ngay_hom_sau` kết thúc vào ngày hôm sau).
- `summary_cung_cau_ngay` theo ngày: `so_xe_can` luôn có (cả ngày tới); số thực tế, `ty_le_dap_ung` khi ca đã kết thúc.
- `ke_hoach_phan_bo` (tĩnh): số xe mục tiêu/tối thiểu theo điểm × ca.
- Danh mục ổn định nêu trong `dictionary` của `fleet_describe_demand` (Sheet trên Drive, không qua fleet-db: điểm ↔ khu vực, lịch ngày với loại ngày và sự kiện, hệ số nhu cầu theo loại ngày × khung giờ). Nội dung đọc từ Drive nằm trong context, không phải file trong sandbox: chép vào code đúng phần cần.

### Định nghĩa

Theo tài liệu định nghĩa KPI đã đọc trực tiếp từ thư mục quy định chung và quy định điều phối trên Drive.

1. Ca: theo `quy_uoc.ca` (tên ca, giờ bắt đầu/kết thúc); ca có `sang_ngay_hom_sau` thuộc ngày bắt đầu ca.
2. `ty_le_dap_ung` = Σ `so_chuyen_thuc_te` / Σ (`so_chuyen_thuc_te` + `so_yeu_cau_that_bai`) × 100, chỉ trên giờ đã có số thực tế; nêu số giờ đã có / số giờ của ca. Cấp khu vực tính lại từ tử số, mẫu số (không lấy trung bình tỷ lệ điểm). Ca đã kết thúc: đối chiếu với `ty_le_dap_ung` của `summary_cung_cau_ngay`.
3. Số xe cần của ca: `so_xe_can` của `summary_cung_cau_ngay`; tối thiểu = `so_xe_toi_thieu` của `ke_hoach_phan_bo`. Khi cần điều chỉnh theo loại ngày/sự kiện: nhân với hệ số của Sheet hệ số nhu cầu và nêu là giả định.
4. Xe sẵn sàng khác xe khai thác được: tỷ lệ sẵn sàng cao nhưng đáp ứng thấp → xem tài xế thực tế so với đăng ký.

### Pandas mẫu

Tên file lấy từ danh sách file / tóm tắt kết quả export; `f()` từ skill reading-fleet-data.

```python
import pandas as pd
nc = f("<file nhu_cau_theo_gio>", khung=("<from>", "<to>")); tx = f("<file tai_xe_san_sang>"); cc = f("<file summary_cung_cau_ngay>")
CA = ...   # từ quy_uoc.ca của fleet_describe_demand: [(ca, giờ bắt đầu, giờ kết thúc)], giờ nguyên của "HH:MM"
def ca_cua(g):          # → (ca, 1 nếu giờ sau nửa đêm của ca kéo sang hôm sau: thuộc ngày bắt đầu ca)
    for ten, bd, kt in CA:
        if bd < kt and bd <= g < kt: return ten, 0
        if bd >= kt and (g >= bd or g < kt): return ten, int(g < kt)
nc[["ca", "lui_ngay"]] = pd.DataFrame(nc.gio.map(ca_cua).tolist(), index=nc.index)
nc["ngay_ca"] = pd.to_datetime(nc.ngay) - pd.to_timedelta(nc.lui_ngay, unit="D")
co = nc.dropna(subset=["so_chuyen_thuc_te"])
g = co.groupby(["diem_id", "ngay_ca", "ca"])[["so_chuyen_thuc_te", "so_yeu_cau_that_bai"]].sum()
g["ty_le_dap_ung"] = (100 * g.so_chuyen_thuc_te / (g.so_chuyen_thuc_te + g.so_yeu_cau_that_bai)).round(1)
g["gio_da_co"] = co.groupby(["diem_id", "ngay_ca", "ca"]).size()
print(g)
tx["thieu"] = tx.so_tai_xe_dang_ky - tx.so_tai_xe_thuc_te
print(tx[["diem_id", "ngay", "ca", "so_tai_xe_dang_ky", "so_tai_xe_thuc_te", "thieu"]])
print(cc[["diem_id", "ngay", "ca", "so_xe_can", "so_tai_xe", "ty_le_dap_ung"]])
```

## Luật
- Không tạo số dự báo mới (dự báo = số có sẵn, điều chỉnh bằng hệ số thì nêu giả định).

## Kết quả
- Báo cáo theo điểm × ca — chuyến, thất bại, tỷ lệ đáp ứng (tử số, mẫu số, số giờ đã có), tài xế đăng ký/thực tế, số xe cần và tối thiểu; công thức; `sim_now`, `data_as_of`; `truncated` nếu có.
- Dùng tool chỉ số thì cite kết quả tool.
