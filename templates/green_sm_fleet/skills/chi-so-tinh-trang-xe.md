---
skill_id: chi-so-tinh-trang-xe
name: Chỉ số tình trạng xe (tính trong sandbox)
description: >-
  Dùng khi cần tỷ lệ sẵn sàng, phân rã nguyên nhân xe chưa sẵn sàng, khóa pháp lý hoặc pin của một phạm vi tại một mốc.
  Bản nháp để team AI tinh chỉnh: định nghĩa chỉ số + pandas mẫu trên file export của miền tình trạng xe.
required_tools: [export_tinh_trang_xe, code_sandbox]
---

**Dữ liệu cần export** (mốc t = mốc được giao, giờ VN; không có mốc thì dùng `sim_now` trong metadata và nói rõ):

- `vehicle_master` (tĩnh) — xe và điểm gốc `diem_goc_id`.
- `vehicle_status_log` với `time_from` = t − 1 ngày, `time_to` = t (mốc có giờ, tính cả mốc). Log chỉ có dòng hệ thống
  đã biết tới `sim_now`; dòng đến trễ chưa hiện là dữ liệu thiếu thật, không tự bù.
- `ho_so_phap_ly` (phiên bản mới nhất mỗi xe). `vehicle_live_snapshot` khi cần pin/odo/độ tươi dữ liệu (khung ngắn).
- Phạm vi là khu vực: lấy `geo` bằng `export_shared` để đổi khu vực → danh sách điểm.

**Định nghĩa** (theo tài liệu định nghĩa trạng thái xe và KPI trong thư mục 00_chung trên Drive; team AI chốt lại nếu khác):

1. Trạng thái của xe tại t = dòng log gần nhất có `ts` ≤ t. Nhiều dòng cùng `ts` → lấy trạng thái ưu tiên cao nhất.
2. Thứ tự ưu tiên: NGUNG_KHAI_THAC(1) > KHOA_PHAP_LY(2) > SUA_CHUA(3) > BAO_DUONG(4) > CHO_SAC(5) > DANG_SAC(6) >
   DIEU_CHUYEN(7) > SAN_SANG/DANG_CHAY(8). Hồ sơ pháp lý có hạn (`han_dang_kiem`, `han_bh_tnds`, `han_phu_hieu`) trước
   ngày của t → KHOA_PHAP_LY, đè trạng thái ưu tiên thấp hơn.
3. Sẵn sàng = SAN_SANG, DANG_CHAY, DANG_SAC. Mẫu số = số xe trong phạm vi − NGUNG_KHAI_THAC. Xe không có dòng log nào
   trong khung = chưa rõ: tính vào mẫu số, không tính sẵn sàng, nêu số xe chưa rõ.
4. `ty_le_san_sang` = sẵn sàng / mẫu số × 100.
5. Phân rã nguyên nhân: mỗi xe chưa sẵn sàng thuộc đúng một nhóm (`trang_thai`, `trang_thai_con`) → tỷ trọng = số xe
   nhóm / tổng xe chưa sẵn sàng × 100; tổng luôn 100% (kiểm lại trong code).

**Pandas mẫu** (tên file lấy từ tóm tắt kết quả export: `export-tinh-trang-xe-<mã>.csv`):

```python
import glob, pandas as pd
def f(name): return pd.read_csv(glob.glob(f"/mnt/data/*{name}")[0])
t = pd.Timestamp("<mốc ISO +07:00>")
xe = f("<file vehicle_master>"); log = f("<file vehicle_status_log>"); pl = f("<file ho_so_phap_ly>")
diem = ["<mã điểm>"]                     # điểm của phạm vi
xe = xe[xe.diem_goc_id.isin(diem)]
uu_tien = {"NGUNG_KHAI_THAC": 1, "KHOA_PHAP_LY": 2, "SUA_CHUA": 3, "BAO_DUONG": 4, "CHO_SAC": 5,
           "DANG_SAC": 6, "DIEU_CHUYEN": 7, "SAN_SANG": 8, "DANG_CHAY": 8}
log["ts"] = pd.to_datetime(log.ts, utc=True); log = log[log.ts <= t]
log["p"] = log.trang_thai.map(uu_tien)
cuoi = (log.sort_values(["vehicle_id", "ts", "p"], ascending=[True, True, False])
           .groupby("vehicle_id").tail(1).set_index("vehicle_id"))
tt = xe[["vehicle_id"]].join(cuoi[["trang_thai", "trang_thai_con"]], on="vehicle_id")
ngay, pl = t.date().isoformat(), pl.set_index("vehicle_id")
con = pd.Series(None, index=pl.index, dtype=object)
for cot, ma in [("han_phu_hieu", "het_phu_hieu"), ("han_bh_tnds", "het_bao_hiem"), ("han_dang_kiem", "het_dang_kiem")]:
    con[pl[cot] < ngay] = ma
khoa = tt.vehicle_id.map(con).notna() & (tt.trang_thai.map(uu_tien).fillna(9) > 2)
tt.loc[khoa, "trang_thai"] = "KHOA_PHAP_LY"
tt.loc[khoa, "trang_thai_con"] = tt.vehicle_id.map(con)
tt["trang_thai"] = tt.trang_thai.fillna("CHUA_RO")
mau = (tt.trang_thai != "NGUNG_KHAI_THAC").sum()
san_sang = tt.trang_thai.isin(["SAN_SANG", "DANG_CHAY", "DANG_SAC"]).sum()
print("tỷ lệ sẵn sàng", san_sang, "/", mau, "=", round(100 * san_sang / mau, 1))
chua = tt[~tt.trang_thai.isin(["SAN_SANG", "DANG_CHAY", "DANG_SAC", "NGUNG_KHAI_THAC"])]
pr = chua.fillna({"trang_thai_con": "-"}).groupby(["trang_thai", "trang_thai_con"]).size()
print((100 * pr / pr.sum()).round(1), "tổng", round((100 * pr / pr.sum()).sum(), 1))
```

**Báo cáo**: tử số, mẫu số, tỷ lệ, bảng phân rã (tổng 100%), số xe chưa rõ; công thức đã dùng; `sim_now` và
`data_as_of` của từng file; `truncated` nếu có (khi đó số chưa đủ, phải thu hẹp và xuất lại). Cite lần chạy code
(`sandbox:`) và kết quả export. Đây là phân tích thăm dò trên dữ liệu export; thiếu dữ liệu thì không coi là số chính
thức.
