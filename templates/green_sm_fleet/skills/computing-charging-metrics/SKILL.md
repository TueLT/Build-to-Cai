---
skill_id: computing-charging-metrics
name: Computing charging metrics
description: >-
  Dùng khi cần năng lực trạm/cổng, cổng lỗi, lấp đầy, thời gian chờ, đỗ quá giờ, giờ nghẽn hoặc năng lực sạc kế hoạch
  của trạm trong một khung giờ. Bản nháp để team AI tinh chỉnh: định nghĩa chỉ số, tool chỉ số của miền + pandas mẫu trên
  file export của miền hạ tầng sạc.
required_tools: [fleet_get_station_metrics, fleet_export_charging, sandbox_run]
---

**Tool chỉ số — gọi trước:** `fleet_get_station_metrics(moc, tu, station_id)` trả theo trạm, tính theo Định nghĩa 1, 2, 4 bên
dưới: tại mốc t — cổng tổng/hoạt động/lỗi (từ khi nào), xe đang sạc, xe đang chờ (đã đến, chưa bắt đầu sạc) và thời gian
đã chờ, tỷ lệ sử dụng, nghẽn; trong khung [`tu`, t] (mặc định từ 00:00 ngày của t) — số phiên, chờ TB và P90, lấp đầy,
giờ nghẽn; trạm nghẽn/xếp hàng đứng trước. Cổng ↔ trạm tool suy từ phiên sạc (Sheet cổng trên Drive là danh mục chính
thức). Câu hỏi là các chỉ số này → dùng kết quả tool, cite kết quả tool, không export/sandbox để tính lại. Câu hỏi tool
không trả lời được (đỗ quá giờ, năng lực sạc kế hoạch các ngày tới, phép tính khác) → export và sandbox_run như dưới.

**Dữ liệu cần export** (khung giờ được giao, giờ VN; khung vượt `sim_now` thì phần sau `sim_now` chưa có):

- `cong_sac_status_log` (không bắt buộc khung) — tình trạng cổng theo thời gian.
- `phien_sac` với `time_from`/`time_to` = khung (lọc theo `ts_den`; lọc trạm bằng `filters` theo `station_id`). Phiên
  đang diễn ra có `ts_bat_dau`/`ts_ket_thuc`/`ts_roi_tram`/`kwh` trống: không tính vào chờ/đỗ quá giờ, nêu số phiên đang
  diễn ra (xe đã đến nhưng chưa bắt đầu sạc = đang xếp hàng).
- `summary_tram_theo_gio` với khung theo ngày (lọc theo `ngay`), chỉ có giờ đã kết thúc.
- `planning_capacity` khi cần năng lực sạc các ngày tới (kế hoạch, luôn thấy).
- Danh mục ổn định (Sheet trên Drive, không qua fleet-db): trạm (`raw__tram_sac`: khu vực, giờ mở), cổng
  (`raw__cong_sac`: trạm, công suất). Phạm vi: dùng mã trạm/khu vực đã xác nhận trong objective; chỉ khi objective thiếu mã
  trạm thì lấy trạm theo `khu_vuc_id` của Sheet trạm. Nội dung đọc từ
  Drive nằm trong context, không phải file trong sandbox: chép vào code đúng phần cần.

**Định nghĩa** (theo quy định vận hành trạm sạc trong thư mục trạm sạc trên Drive; team AI chốt lại nếu khác):

1. Tình trạng cổng tại t = dòng `cong_sac_status_log` gần nhất có `ts` ≤ t; cổng chưa có dòng nào = hoạt động. Cổng
   `loi` không tính vào năng lực.
2. `phut_cho` = `ts_bat_dau` − `ts_den`; trung bình và P90 (nearest-rank) theo trạm.
3. `phut_do_qua_gio` = max(0, `ts_roi_tram` − `ts_ket_thuc` − 10 phút).
4. Lấp đầy theo giờ: `ty_le_lap_day` của `summary_tram_theo_gio`. Giờ nghẽn = lấp đầy ≥ 90% và `so_xe_cho` > 0.
5. Trạm thiếu dòng summary của giờ trước = dữ liệu cũ (không coi là năng lực chắc chắn).

**Chọn file theo lời gọi, không theo thứ tự `glob`.** Danh sách file trong sandbox ghi lời gọi đã sinh ra mỗi file
(`export_…(time_from=…, time_to=…, view=…)`) và `meta`; cạnh mỗi file có `<tên>.meta.json` (tool, args, meta, source_id);
view có khung thời gian có cột `time_from`/`time_to` (khung đã áp) ở mọi dòng. Lấy file theo `args`/`meta`, in khung của
từng file và `assert` khớp khung được giao trước khi tính.

**Pandas mẫu** (tên file lấy từ danh sách file / tóm tắt kết quả export: `export-ha-tang-sac-<mã>.csv`):

```python
import glob, json, math, pandas as pd
def meta(name): return json.load(open(glob.glob(f"/work/*{name}.meta.json")[0], encoding="utf-8"))
def f(name, khung=None):
    """Đọc file theo tên trong danh sách file; `khung` = (time_from, time_to) đã áp → kiểm file đúng khung được giao."""
    df = pd.read_csv(glob.glob(f"/work/*{name}")[0])
    m = meta(name)
    print(name, m["args"], "time_filter:", m["meta"].get("time_filter"), "sim_now:", m["meta"].get("sim_now"))
    if khung is not None and {"time_from", "time_to"} <= set(df.columns):
        assert set(zip(df.time_from.fillna(""), df.time_to.fillna(""))) <= {khung}, (name, khung)
    return df
t = pd.Timestamp("<cuối khung ISO +07:00>")
tram = ["<mã trạm>"]                      # trạm của phạm vi (từ objective; thiếu thì Sheet trạm)
log = f("<file cong_sac_status_log>"); ps = f("<file phien_sac>")
log["ts"] = pd.to_datetime(log.ts, utc=True)
print("cổng lỗi tại t:", log[log.ts <= t].sort_values("ts").groupby("port_id").tail(1).query("trang_thai == 'loi'").port_id.tolist())
for c in ["ts_den", "ts_bat_dau", "ts_ket_thuc", "ts_roi_tram"]:
    ps[c] = pd.to_datetime(ps[c], utc=True)  # utc=True: cột toàn ô trống vẫn cùng kiểu
ps = ps[ps.station_id.isin(tram)]
print("đang xếp hàng (đã đến, chưa bắt đầu sạc):", ps.ts_bat_dau.isna().groupby(ps.station_id).sum().to_dict())
xong = ps.dropna(subset=["ts_bat_dau"]).copy()
xong["phut_cho"] = (xong.ts_bat_dau - xong.ts_den).dt.total_seconds() / 60
def p90(s):
    s = s.sort_values().tolist(); return s[math.ceil(0.9 * len(s)) - 1] if s else None
print(xong.groupby("station_id").phut_cho.agg(["count", "mean", p90]))
roi = xong.dropna(subset=["ts_roi_tram"])
qua = ((roi.ts_roi_tram - roi.ts_ket_thuc).dt.total_seconds() / 60 - 10).clip(lower=0)
print("đỗ quá giờ TB (phút):", round(qua.mean(), 1))
sm = f("<file summary_tram_theo_gio>")
print(sm[(sm.ty_le_lap_day >= 90) & (sm.so_xe_cho > 0)][["station_id", "ngay", "gio", "ty_le_lap_day"]])
```

**Báo cáo**: theo trạm — cổng lỗi, xe đang xếp hàng, chờ TB và P90 (kèm số phiên), đỗ quá giờ, giờ nghẽn; công thức;
`sim_now` và `data_as_of` của từng file; `truncated` nếu có. Không suy luận về mức pin hay nhu cầu. Khi có chạy code thì cite lần chạy
(`sandbox:`) và kết quả export; dùng tool chỉ số thì cite kết quả tool. Đây là phân tích thăm dò; thiếu dữ liệu thì
không coi là số chính thức.
