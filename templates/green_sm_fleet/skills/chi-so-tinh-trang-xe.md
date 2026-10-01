---
skill_id: chi-so-tinh-trang-xe
name: Chỉ số tình trạng xe (tính trong sandbox)
description: >-
  Dùng khi cần tỷ lệ sẵn sàng, phân rã nguyên nhân xe chưa sẵn sàng, khóa pháp lý, bảo dưỡng đến hạn hoặc pin của một
  phạm vi tại một mốc. Bản nháp để team AI tinh chỉnh: định nghĩa chỉ số + pandas mẫu trên file export của miền tình
  trạng xe.
required_tools: [export_tinh_trang_xe, code_sandbox]
---

**Dữ liệu cần export** (mốc t = mốc được giao, giờ VN; không có mốc thì dùng `sim_now` trong metadata và nói rõ):

- `vehicle_status_log` với `time_from` = t − 1 ngày, `time_to` = t (mốc có giờ, tính cả mốc). Log chỉ có dòng hệ thống
  đã biết tới `sim_now`; dòng đến trễ chưa hiện là dữ liệu thiếu thật, không tự bù. Mỗi dòng có `diem_id` (điểm của xe
  lúc đổi trạng thái): phạm vi theo điểm lấy từ dòng log gần nhất của xe.
- `lenh_sua_chua`, `bien_ban_giao_nhan`, `ton_kho_phu_tung` khi cần giải thích xe đang sửa, chờ bàn giao, chờ phụ tùng.
- `maintenance_due` khi hỏi xe đến hạn bảo dưỡng/đăng kiểm. `vehicle_live_snapshot` khi cần pin/odo/độ tươi dữ liệu
  (khung ngắn).
- Danh mục ổn định (Sheet trên Drive, không qua fleet-db): điểm ↔ khu vực (`raw__geo`), xe (`raw__vehicle_master`), hồ
  sơ pháp lý (`raw__ho_so_phap_ly`: chỉ dùng phiên bản có `available_at` ≤ `sim_now`). Nội dung đọc từ Drive nằm trong
  context, không phải file trong sandbox: chép vào code đúng phần cần (ví dụ danh sách điểm của khu vực).

**Định nghĩa** (theo tài liệu định nghĩa trạng thái xe và KPI trong thư mục quy định chung trên Drive; team AI chốt lại nếu khác):

1. Trạng thái của xe tại t = dòng log gần nhất có `ts` ≤ t. Nhiều dòng cùng `ts` → lấy trạng thái ưu tiên cao nhất.
2. Thứ tự ưu tiên: NGUNG_KHAI_THAC(1) > KHOA_PHAP_LY(2) > SUA_CHUA(3) > BAO_DUONG(4) > CHO_SAC(5) > DANG_SAC(6) >
   DIEU_CHUYEN(7) > SAN_SANG/DANG_CHAY(8).
3. Sẵn sàng = SAN_SANG, DANG_CHAY, DANG_SAC. Mẫu số = số xe trong phạm vi − NGUNG_KHAI_THAC. Xe không có dòng log nào
   trong khung = chưa rõ: tính vào mẫu số (khi có danh sách xe của phạm vi), không tính sẵn sàng, nêu số xe chưa rõ.
4. `ty_le_san_sang` = sẵn sàng / mẫu số × 100.
5. Phân rã nguyên nhân: mỗi xe chưa sẵn sàng thuộc đúng một nhóm (`trang_thai`, `trang_thai_con`) → tỷ trọng = số xe
   nhóm / tổng xe chưa sẵn sàng × 100; tổng luôn 100% (kiểm lại trong code).

**Pandas mẫu** (tên file lấy từ tóm tắt kết quả export: `export-tinh-trang-xe-<mã>.csv`):

```python
import glob, pandas as pd
def f(name): return pd.read_csv(glob.glob(f"/mnt/data/*{name}")[0])
t = pd.Timestamp("<mốc ISO +07:00>")
log = f("<file vehicle_status_log>")
diem = ["<mã điểm>"]                     # điểm của phạm vi (từ objective; thiếu thì Sheet geo)
uu_tien = {"NGUNG_KHAI_THAC": 1, "KHOA_PHAP_LY": 2, "SUA_CHUA": 3, "BAO_DUONG": 4, "CHO_SAC": 5,
           "DANG_SAC": 6, "DIEU_CHUYEN": 7, "SAN_SANG": 8, "DANG_CHAY": 8}
log["ts"] = pd.to_datetime(log.ts, utc=True); log = log[log.ts <= t]
log["p"] = log.trang_thai.map(uu_tien)
tt = (log.sort_values(["vehicle_id", "ts", "p"], ascending=[True, True, False])
         .groupby("vehicle_id").tail(1))
tt = tt[tt.diem_id.isin(diem)]
mau = (tt.trang_thai != "NGUNG_KHAI_THAC").sum()
san_sang = tt.trang_thai.isin(["SAN_SANG", "DANG_CHAY", "DANG_SAC"]).sum()
print("tỷ lệ sẵn sàng", san_sang, "/", mau, "=", round(100 * san_sang / mau, 1))
chua = tt[~tt.trang_thai.isin(["SAN_SANG", "DANG_CHAY", "DANG_SAC", "NGUNG_KHAI_THAC"])]
pr = chua.fillna({"trang_thai_con": "-"}).groupby(["trang_thai", "trang_thai_con"]).size()
print((100 * pr / pr.sum()).round(1), "tổng", round((100 * pr / pr.sum()).sum(), 1))
```

**Báo cáo**: tử số, mẫu số, tỷ lệ, bảng phân rã (tổng 100%), số xe chưa rõ; công thức đã dùng; `sim_now` và
`data_as_of` của từng file; `truncated` nếu có (khi đó số chưa đủ, phải thu hẹp và xuất lại). Khi có chạy code thì cite lần chạy
(`sandbox:`) và kết quả export. Đây là phân tích thăm dò trên dữ liệu export; thiếu dữ liệu thì không coi là số chính
thức.
