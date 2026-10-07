---
skill_id: chi-so-tinh-trang-xe
name: Chỉ số tình trạng xe (tool chỉ số hoặc sandbox)
description: >-
  Dùng khi cần tỷ lệ sẵn sàng, phân rã nguyên nhân xe chưa sẵn sàng, khóa pháp lý, bảo dưỡng đến hạn hoặc pin của một
  phạm vi tại một mốc. Bản nháp để team AI tinh chỉnh: định nghĩa chỉ số + pandas mẫu trên file export của miền tình
  trạng xe.
required_tools: [chi_so_san_sang_xe, xe_chua_san_sang, export_tinh_trang_xe, code_sandbox]
---

**Tool chỉ số — gọi trước:** `chi_so_san_sang_xe` (tỷ lệ sẵn sàng, phân rã, so sánh mốc, theo điểm/`nhom_diem`),
`xe_chua_san_sang` (xe chưa sẵn sàng theo nhóm, lệnh sửa chữa, phụ tùng chờ, giao nhận) — theo Định nghĩa 1–5. Câu hỏi
là các chỉ số này → dùng kết quả tool (cite), không tính lại; câu hỏi khác → export và code_sandbox.

**Dữ liệu cần export** (mốc t = mốc được giao, giờ VN; không có mốc thì dùng `sim_now` trong metadata và nói rõ):

- **Trạng thái tại mốc t** (số xe theo trạng thái, tỷ lệ sẵn sàng, phân rã): `vehicle_status_asof` với `time_to` = t
  (mốc có giờ; không cần `time_from`), `filters` theo `diem_id` của phạm vi. Mỗi xe một dòng = lần đổi trạng thái gần nhất
  ≤ t trên **toàn lịch sử** log, chỉ trong dữ liệu đã biết tới `sim_now` (dòng đến trễ chưa hiện là dữ liệu thiếu thật,
  không tự bù). Không dựng trạng thái tại mốc từ `vehicle_status_log` trong một khung ngắn (ví dụ 24 giờ trước t): xe đổi
  trạng thái lần cuối trước khung (sửa chữa, khóa pháp lý nhiều ngày) bị mất, mẫu số và số xe chưa sẵn sàng sai.
- So sánh hai mốc (ví dụ đầu ca hôm nay với đầu ca hôm trước): hai lần `vehicle_status_asof`, mỗi mốc một lần.
- `vehicle_status_log` với `time_from`/`time_to` chỉ khi cần diễn biến trong khoảng (xe nào vào/ra trạng thái, lúc nào).
- `lenh_sua_chua`, `bien_ban_giao_nhan`, `ton_kho_phu_tung` khi cần giải thích thêm xe đang sửa, chờ bàn giao, chờ phụ
  tùng (mã phụ tùng, xưởng, dự kiến xong). Phân rã nhóm sửa chữa không phụ thuộc các view này (xem Định nghĩa 4).
- `maintenance_due` khi hỏi xe đến hạn bảo dưỡng/đăng kiểm. `vehicle_live_snapshot` khi cần pin/odo/độ tươi dữ liệu
  (khung ngắn).
- Danh mục ổn định (Sheet trên Drive, không qua fleet-db): điểm ↔ khu vực (`raw__geo`), xe (`raw__vehicle_master`), hồ
  sơ pháp lý (`raw__ho_so_phap_ly`: chỉ dùng phiên bản có `available_at` ≤ `sim_now`). Nội dung đọc từ Drive nằm trong
  context, không phải file trong sandbox: chép vào code đúng phần cần (ví dụ danh sách điểm của khu vực).

**Định nghĩa** (cùng quy tắc với bảng KPI chung `kpi_snapshot`: `ty_le_san_sang`, `so_xe_san_sang`; tài liệu định nghĩa
trạng thái xe và KPI trong thư mục quy định chung trên Drive nói khác thì nêu khác biệt và số theo cả hai, không tự chọn):

1. Trạng thái của xe tại t = dòng của xe trong `vehicle_status_asof` (`trang_thai`, `trang_thai_con`).
2. Tử số — xe sẵn sàng: `trang_thai` ∈ {SAN_SANG, DANG_CHAY, DANG_SAC}. **Mọi trạng thái khác là chưa sẵn sàng**, gồm
   CHO_SAC (kể cả đang xếp hàng chờ sạc), SUA_CHUA, BAO_DUONG, KHOA_PHAP_LY, DIEU_CHUYEN, NGUNG_KHAI_THAC và trạng thái lạ
   (nêu tên). Không tính CHO_SAC vào sẵn sàng.
3. Mẫu số = mọi xe của phạm vi tại t (số dòng `vehicle_status_asof` sau khi lọc phạm vi). `ty_le_san_sang` = tử số /
   mẫu số × 100, làm tròn 2 chữ số. Có danh sách xe của phạm vi (Sheet xe) mà thiếu xe trong kết quả = xe chưa có dòng
   log nào ≤ t: tính vào mẫu số, không tính sẵn sàng, nêu số xe đó.
4. Phân rã xe chưa sẵn sàng: **luôn** theo cặp (`trang_thai`, `trang_thai_con`) của trạng thái tại t — nhóm SUA_CHUA
   luôn tách theo `trang_thai_con` (giá trị lấy từ dữ liệu, từ điển dữ liệu giải thích), không gộp thành một dòng. Mỗi xe
   thuộc đúng một nhóm; tỷ trọng = số xe nhóm / tổng xe chưa sẵn sàng × 100; tổng luôn 100% (kiểm lại trong code).
5. So sánh hai mốc: chênh lệch số xe theo từng nhóm của phân rã (nhóm nào tăng/giảm bao nhiêu xe).

**Chọn file theo lời gọi, không theo thứ tự `glob`.** Danh sách file trong sandbox ghi lời gọi đã sinh ra mỗi file
(`export_tinh_trang_xe(time_to=…, view=…)`) và `meta`; cạnh mỗi file có `<tên>.meta.json` (tool, args, meta, source_id);
CSV của `vehicle_status_asof` có cột `as_of` (mốc đã áp, sau khi kẹp theo `sim_now`) ở mọi dòng, view có khung thời gian
có cột `time_from`/`time_to`. Hai mốc = hai file khác tên: lấy file theo `args.time_to`/`meta.as_of`, in mốc của từng
file và `assert` khớp mốc được giao trước khi tính.

**Pandas mẫu** (tên file lấy từ danh sách file / tóm tắt kết quả export: `export-tinh-trang-xe-<mã>.csv`):

```python
import glob, json, pandas as pd
def meta(name): return json.load(open(glob.glob(f"/mnt/data/*{name}.meta.json")[0], encoding="utf-8"))
def f(name, moc=None):
    """Đọc file theo tên trong danh sách file; `moc` (ISO +07:00) → kiểm file đúng mốc được giao."""
    df = pd.read_csv(glob.glob(f"/mnt/data/*{name}")[0])
    m = meta(name)
    print(name, m["args"], "as_of:", m["meta"].get("as_of"), "sim_now:", m["meta"].get("sim_now"))
    if moc is not None:
        assert set(df.as_of) == {moc} == {m["meta"]["as_of"]}, (name, set(df.as_of), moc)
    return df
tt = f("<file vehicle_status_asof của mốc t>", moc="<t ISO, ví dụ 2026-09-29T06:00:00+07:00>")
SAN_SANG = ["SAN_SANG", "DANG_CHAY", "DANG_SAC"]   # mọi trạng thái khác (gồm CHO_SAC) là chưa sẵn sàng
mau = len(tt)
tu = tt.trang_thai.isin(SAN_SANG).sum()
print("tỷ lệ sẵn sàng", tu, "/", mau, "=", round(100 * tu / mau, 2))
chua = tt[~tt.trang_thai.isin(SAN_SANG)].fillna({"trang_thai_con": "-"})
pr = chua.groupby(["trang_thai", "trang_thai_con"]).size()
print(pd.DataFrame({"so_xe": pr, "ty_trong": (100 * pr / pr.sum()).round(1)}), "tổng", round((100 * pr / pr.sum()).sum(), 1))
```

**Báo cáo**: tử số, mẫu số, tỷ lệ và công thức (nêu tập trạng thái sẵn sàng đã dùng); bảng phân rã theo (`trang_thai`,
`trang_thai_con`) tổng 100%; số xe chưa rõ (nếu có); mốc t (`as_of` của từng file), `sim_now` và `data_as_of` của
từng file — so sánh hai mốc thì ghi rõ số nào thuộc mốc nào; `truncated` nếu có
(khi đó số chưa đủ, phải thu hẹp và xuất lại). Khi có chạy code thì cite lần chạy (`sandbox:`) và kết quả export. Đây là
phân tích thăm dò trên dữ liệu export; thiếu dữ liệu thì không coi là số chính thức.
