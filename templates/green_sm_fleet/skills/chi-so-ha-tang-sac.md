---
skill_id: chi-so-ha-tang-sac
name: Chỉ số hạ tầng sạc (tính trong sandbox)
description: >-
  Dùng khi cần năng lực trạm/cổng, cổng lỗi, lấp đầy, thời gian chờ, đỗ quá giờ hoặc giờ nghẽn của trạm trong một khung
  giờ. Bản nháp để team AI tinh chỉnh: định nghĩa chỉ số + pandas mẫu trên file export của miền hạ tầng sạc.
required_tools: [export_ha_tang_sac, code_sandbox]
---

**Dữ liệu cần export** (khung giờ được giao, giờ VN; khung vượt `sim_now` thì phần sau `sim_now` chưa có):

- `tram_sac`, `cong_sac` (tĩnh) — trạm, khu vực, giờ mở; cổng và công suất.
- `cong_sac_status_log` (không bắt buộc khung) — trạng thái cổng theo thời gian.
- `phien_sac` với `time_from`/`time_to` = khung (lọc theo `ts_den`). Phiên đang diễn ra có `ts_bat_dau`/`ts_ket_thuc`/
  `ts_roi_tram` trống: không tính vào chờ/đỗ quá giờ, nêu số phiên đang diễn ra.
- `summary_tram_theo_gio` với khung theo ngày (lọc theo `ngay`), chỉ có giờ đã kết thúc.
- Phạm vi là khu vực: lọc trạm theo `khu_vuc_id` của `tram_sac`.

**Định nghĩa** (theo tài liệu thư mục ha_tang_sac trên Drive; team AI chốt lại nếu khác):

1. Trạng thái cổng tại t = dòng `cong_sac_status_log` gần nhất có `ts` ≤ t; cổng chưa có dòng nào = hoạt động. Cổng
   `loi` không tính vào năng lực.
2. `phut_cho` = `ts_bat_dau` − `ts_den`; trung bình và P90 (nearest-rank) theo trạm.
3. `phut_do_qua_gio` = max(0, `ts_roi_tram` − `ts_ket_thuc` − 10 phút).
4. Lấp đầy theo giờ: `ty_le_lap_day` của `summary_tram_theo_gio`. Giờ nghẽn = lấp đầy ≥ 90% và `so_xe_cho` > 0.
5. Trạm thiếu dòng summary của giờ trước = dữ liệu cũ (không coi là năng lực chắc chắn).

**Pandas mẫu** (tên file lấy từ tóm tắt kết quả export: `export-ha-tang-sac-<mã>.csv`):

```python
import glob, math, pandas as pd
def f(name): return pd.read_csv(glob.glob(f"/mnt/data/*{name}")[0])
t = pd.Timestamp("<cuối khung ISO +07:00>")
cong = f("<file cong_sac>"); log = f("<file cong_sac_status_log>"); ps = f("<file phien_sac>")
log["ts"] = pd.to_datetime(log.ts, utc=True)
cuoi = log[log.ts <= t].sort_values("ts").groupby("port_id").tail(1).set_index("port_id").trang_thai
cong["trang_thai"] = cong.port_id.map(cuoi).fillna("hoat_dong")
print(cong.groupby(["station_id", "trang_thai"]).size().unstack(fill_value=0))
for c in ["ts_den", "ts_bat_dau", "ts_ket_thuc", "ts_roi_tram"]:
    ps[c] = pd.to_datetime(ps[c], utc=True)  # utc=True: cột toàn ô trống vẫn cùng kiểu
xong = ps.dropna(subset=["ts_bat_dau"]).merge(cong[["port_id", "station_id"]], on="port_id")
xong["phut_cho"] = (xong.ts_bat_dau - xong.ts_den).dt.total_seconds() / 60
def p90(s):
    s = s.sort_values().tolist(); return s[math.ceil(0.9 * len(s)) - 1] if s else None
print(xong.groupby("station_id").phut_cho.agg(["count", "mean", p90]))
roi = xong.dropna(subset=["ts_roi_tram"])
qua = ((roi.ts_roi_tram - roi.ts_ket_thuc).dt.total_seconds() / 60 - 10).clip(lower=0)
print("đỗ quá giờ TB (phút):", round(qua.mean(), 1), "; phiên đang diễn ra:", ps.ts_roi_tram.isna().sum())
sm = f("<file summary_tram_theo_gio>")
print(sm[(sm.ty_le_lap_day >= 90) & (sm.so_xe_cho > 0)][["station_id", "ngay", "gio", "ty_le_lap_day"]])
```

**Báo cáo**: theo trạm — cổng tổng/hoạt động/lỗi, chờ TB và P90 (kèm số phiên), đỗ quá giờ, giờ nghẽn; công thức; `sim_now`
và `data_as_of` của từng file; `truncated` nếu có. Không suy luận về xe, mức pin hay nhu cầu. Cite lần chạy code
(`sandbox:`) và kết quả export. Đây là phân tích thăm dò; thiếu dữ liệu thì không coi là số chính thức.
