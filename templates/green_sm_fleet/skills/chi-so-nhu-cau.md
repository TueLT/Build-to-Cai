---
skill_id: chi-so-nhu-cau
name: Chỉ số cung–cầu khu vực (tính trong sandbox)
description: >-
  Dùng khi cần tỷ lệ đáp ứng nhu cầu, yêu cầu thất bại, số xe cần sau hệ số hoặc tài xế đăng ký/thực tế theo điểm × ca.
  Bản nháp để team AI tinh chỉnh: định nghĩa chỉ số + pandas mẫu trên file export của miền nhu cầu khu vực.
required_tools: [export_nhu_cau_khu_vuc, code_sandbox]
---

**Dữ liệu cần export** (khung ngày được giao, giờ VN):

- `nhu_cau_theo_gio` với `time_from`/`time_to` theo ngày (lọc theo `ngay`). Dự báo luôn có; số thực tế và số thất bại
  chỉ có khi giờ đã kết thúc — ô trống là **chưa biết**, không phải 0.
- `tai_xe_san_sang` theo ngày: số đăng ký luôn có; số thực tế chỉ có khi ca đã kết thúc (ca đêm kết thúc 06:00 hôm sau).
- `ke_hoach_phan_bo`, `he_so_nhu_cau` (tĩnh); `calendar` (loại ngày, sự kiện) và `geo` (điểm ↔ khu vực) bằng
  `export_shared`.

**Định nghĩa** (theo tài liệu định nghĩa KPI trong thư mục 00_chung trên Drive; team AI chốt lại nếu khác):

1. Ca: sang 06–14, chieu 14–22, dem 22–06 hôm sau (ca đêm thuộc ngày bắt đầu ca).
2. `ty_le_dap_ung` = Σ `so_chuyen_thuc_te` / Σ (`so_chuyen_thuc_te` + `so_yeu_cau_that_bai`) × 100, chỉ trên giờ đã có
   số thực tế; nêu số giờ đã có / số giờ của ca. Cấp khu vực tính lại từ tử số, mẫu số (không lấy trung bình tỷ lệ điểm).
3. Hệ số của một giờ = hệ số `he_so_nhu_cau` theo `loai_ngay` của ngày với `khung_gio` chứa giờ đó, không có thì
   `tat_ca`. Số xe cần của ca = ceil(`so_xe_muc_tieu` × hệ số lớn nhất trong các giờ của ca); tối thiểu =
   `so_xe_toi_thieu`.
4. Xe sẵn sàng khác xe khai thác được: tỷ lệ sẵn sàng cao nhưng đáp ứng thấp → xem tài xế thực tế so với đăng ký.

**Pandas mẫu** (tên file lấy từ tóm tắt kết quả export: `export-nhu-cau-khu-vuc-<mã>.csv`):

```python
import glob, math, pandas as pd
def f(name): return pd.read_csv(glob.glob(f"/mnt/data/*{name}")[0])
nc = f("<file nhu_cau_theo_gio>"); tx = f("<file tai_xe_san_sang>")
ca = lambda g: "sang" if 6 <= g < 14 else ("chieu" if 14 <= g < 22 else "dem")
nc["ca"] = nc.gio.map(ca)
nc["ngay_ca"] = pd.to_datetime(nc.ngay) - pd.to_timedelta((nc.gio < 6).astype(int), unit="D")  # 0–5h thuộc ca đêm hôm trước
co = nc.dropna(subset=["so_chuyen_thuc_te"])
g = co.groupby(["diem_id", "ngay_ca", "ca"])[["so_chuyen_thuc_te", "so_yeu_cau_that_bai"]].sum()
g["ty_le_dap_ung"] = (100 * g.so_chuyen_thuc_te / (g.so_chuyen_thuc_te + g.so_yeu_cau_that_bai)).round(1)
g["gio_da_co"] = co.groupby(["diem_id", "ngay_ca", "ca"]).size()
print(g)
tx["thieu"] = tx.so_tai_xe_dang_ky - tx.so_tai_xe_thuc_te
print(tx[["diem_id", "ngay", "ca", "so_tai_xe_dang_ky", "so_tai_xe_thuc_te", "thieu"]])
kh = f("<file ke_hoach_phan_bo>"); hs = f("<file he_so_nhu_cau>"); lich = f("<file calendar>")
def he_so(loai, gio):
    r = hs[hs.loai_ngay == loai]
    for _, x in r[r.khung_gio != "tat_ca"].iterrows():
        a, b = map(int, x.khung_gio.split("-"))
        if a <= gio < b: return x.he_so
    tc = r[r.khung_gio == "tat_ca"].he_so
    return tc.iloc[0] if len(tc) else 1.0
```

Số xe cần: với mỗi ngày, `loai = lich.set_index("ngay").loai_ngay[ngay]`, hệ số ca = max(he_so(loai, g)) trên các giờ
của ca, rồi `math.ceil(so_xe_muc_tieu * hệ số)` (dùng dòng `ke_hoach_phan_bo` của điểm × ca).

**Báo cáo**: theo điểm × ca — chuyến, thất bại, tỷ lệ đáp ứng (tử số, mẫu số, số giờ đã có), tài xế đăng ký/thực tế, xe
cần sau hệ số và tối thiểu; công thức; `sim_now`, `data_as_of`; `truncated` nếu có. Không tạo số dự báo mới (dự báo =
số có sẵn × hệ số). Cite lần chạy code (`sandbox:`) và kết quả export. Phân tích thăm dò; thiếu dữ liệu thì không coi là
số chính thức.
