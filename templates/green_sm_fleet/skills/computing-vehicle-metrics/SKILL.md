---
skill_id: computing-vehicle-metrics
name: Computing vehicle metrics
description: >-
  Dùng khi cần tỷ lệ sẵn sàng, phân rã nguyên nhân xe chưa sẵn sàng, khóa pháp lý, bảo dưỡng đến hạn hoặc pin của một phạm
  vi tại một mốc. Gọi tool chỉ số trước; export + sandbox_run khi tool không trả lời được.
required_tools: [fleet_get_readiness, fleet_list_unready_vehicles, fleet_export_vehicles, sandbox_run]
---
# Tính chỉ số tình trạng xe

Tính chỉ số tình trạng xe của một phạm vi tại mốc t.

## Khi nào dùng
- Cần tỷ lệ sẵn sàng, phân rã xe chưa sẵn sàng, khóa pháp lý, bảo dưỡng đến hạn hoặc pin của một phạm vi tại một mốc.
- Câu hỏi là các chỉ số tool chỉ số trả về → dùng kết quả tool (cite), không tính lại; câu hỏi khác → export và sandbox_run như bước 2–3.

## Cách làm
1. **Tool chỉ số — gọi trước:** `fleet_get_readiness` (tỷ lệ sẵn sàng, phân rã, so sánh mốc, theo điểm/`nhom_diem`), `fleet_list_unready_vehicles` (xe chưa sẵn sàng theo nhóm, lệnh sửa chữa, phụ tùng chờ, giao nhận) — theo Định nghĩa 1–5.
2. Cần export: lấy dữ liệu ở mục Dữ liệu cần export; chọn file và kiểm mốc theo skill `reading-fleet-data` (helper `f(name, moc=…)`; theo `args.time_to`/`meta.as_of`). CSV của `vehicle_status_asof` có cột `as_of` (mốc đã áp, sau khi kẹp theo `sim_now`) ở mọi dòng; rồi tính trong `sandbox_run` theo Định nghĩa và Pandas mẫu.

### Dữ liệu cần export

Mốc t = mốc được giao, theo `quy_uoc.mui_gio_du_lieu`; không có mốc thì dùng `sim_now` trong metadata và nói rõ.

- **Trạng thái tại mốc t** (số xe theo trạng thái, tỷ lệ sẵn sàng, phân rã): `vehicle_status_asof` với `time_to` = t (mốc có giờ; không cần `time_from`), `filters` theo `diem_id` của phạm vi. Mỗi xe một dòng = lần đổi trạng thái gần nhất ≤ t trên **toàn lịch sử** log, chỉ trong dữ liệu đã biết tới `sim_now` (dòng đến trễ chưa hiện là dữ liệu thiếu thật, không tự bù). Không dựng trạng thái tại mốc từ `vehicle_status_log` trong một khung ngắn (ví dụ 24 giờ trước t): xe đổi trạng thái lần cuối trước khung (sửa chữa, khóa pháp lý nhiều ngày) bị mất, mẫu số và số xe chưa sẵn sàng sai.
- So sánh hai mốc (ví dụ đầu ca hôm nay với đầu ca hôm trước): hai lần `vehicle_status_asof`, mỗi mốc một lần.
- `vehicle_status_log` với `time_from`/`time_to` chỉ khi cần diễn biến trong khoảng (xe nào vào/ra trạng thái, lúc nào).
- `lenh_sua_chua`, `bien_ban_giao_nhan`, `ton_kho_phu_tung` khi cần giải thích thêm xe đang sửa, chờ bàn giao, chờ phụ tùng (mã phụ tùng, xưởng, dự kiến xong). Phân rã nhóm sửa chữa không phụ thuộc các view này (xem Định nghĩa 4).
- `maintenance_due` khi hỏi xe đến hạn bảo dưỡng/đăng kiểm. `vehicle_live_snapshot` khi cần pin/odo/độ tươi dữ liệu (khung ngắn).
- Danh mục ổn định nêu trong `dictionary` của `fleet_describe_vehicles` (Sheet trên Drive, không qua fleet-db: điểm ↔ khu vực, xe, hồ sơ pháp lý — hồ sơ chỉ dùng phiên bản có `available_at` ≤ `sim_now`). Nội dung đọc từ Drive nằm trong context, không phải file trong sandbox: chép vào code đúng phần cần (ví dụ danh sách điểm của khu vực).

### Định nghĩa

Cùng quy tắc với bảng KPI chung `kpi_snapshot`: `ty_le_san_sang`, `so_xe_san_sang`; tài liệu định nghĩa trạng thái xe và KPI trong thư mục quy định chung trên Drive nói khác thì nêu khác biệt và số theo cả hai, không tự chọn.

1. Trạng thái của xe tại t = dòng của xe trong `vehicle_status_asof` (`trang_thai`, `trang_thai_con`).
2. Tử số — xe sẵn sàng: `trang_thai` thuộc `quy_uoc.trang_thai_san_sang` của `fleet_describe_vehicles` (cũng là `san_sang` trong định nghĩa mà `fleet_get_readiness` trả). **Mọi trạng thái không có trong danh sách đó là chưa sẵn sàng**, kể cả chờ sạc (CHO_SAC, xe đang xếp hàng chờ sạc) và trạng thái lạ (nêu tên). Không tính CHO_SAC vào sẵn sàng khi danh sách không có nó.
3. Mẫu số = mọi xe của phạm vi tại t (số dòng `vehicle_status_asof` sau khi lọc phạm vi). `ty_le_san_sang` = tử số / mẫu số × 100, làm tròn 2 chữ số. Có danh sách xe của phạm vi (Sheet xe) mà thiếu xe trong kết quả = xe chưa có dòng log nào ≤ t: tính vào mẫu số, không tính sẵn sàng, nêu số xe đó.
4. Phân rã xe chưa sẵn sàng: **luôn** theo cặp (`trang_thai`, `trang_thai_con`) của trạng thái tại t — nhóm SUA_CHUA luôn tách theo `trang_thai_con` (giá trị lấy từ dữ liệu, từ điển dữ liệu giải thích), không gộp thành một dòng. Mỗi xe thuộc đúng một nhóm; tỷ trọng = số xe nhóm / tổng xe chưa sẵn sàng × 100; tổng luôn 100% (kiểm lại trong code).
5. So sánh hai mốc: chênh lệch số xe theo từng nhóm của phân rã (nhóm nào tăng/giảm bao nhiêu xe).

### Pandas mẫu

Tên file lấy từ danh sách file / tóm tắt kết quả export; `f()` từ skill reading-fleet-data.

```python
tt = f("<file vehicle_status_asof của mốc t>", moc="<mốc t, ISO có offset như cột as_of>")
SAN_SANG = ...   # list, chép quy_uoc.trang_thai_san_sang của fleet_describe_vehicles; mọi trạng thái khác là chưa sẵn sàng
mau = len(tt)
tu = tt.trang_thai.isin(SAN_SANG).sum()
print("tỷ lệ sẵn sàng", tu, "/", mau, "=", round(100 * tu / mau, 2))
chua = tt[~tt.trang_thai.isin(SAN_SANG)].fillna({"trang_thai_con": "-"})
pr = chua.groupby(["trang_thai", "trang_thai_con"]).size()
print(pd.DataFrame({"so_xe": pr, "ty_trong": (100 * pr / pr.sum()).round(1)}), "tổng", round((100 * pr / pr.sum()).sum(), 1))
```

## Kết quả
- Báo cáo: tử số, mẫu số, tỷ lệ và công thức (nêu tập trạng thái sẵn sàng đã dùng); bảng phân rã theo (`trang_thai`, `trang_thai_con`) tổng 100%; số xe chưa rõ (nếu có).
- Mốc t (`as_of` của từng file), `sim_now` và `data_as_of` của từng file — so sánh hai mốc thì ghi rõ số nào thuộc mốc nào; `truncated` nếu có (khi đó số chưa đủ, phải thu hẹp và xuất lại).
