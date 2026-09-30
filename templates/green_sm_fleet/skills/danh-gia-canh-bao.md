---
skill_id: danh-gia-canh-bao
name: Đánh giá quy tắc cảnh báo đầu ca (tính trong sandbox)
description: >-
  Dùng mỗi đầu ca (routine) hoặc khi được yêu cầu đánh giá cảnh báo tại một mốc kpi_snapshot. Bản nháp để team AI tinh
  chỉnh: bảng quy tắc (ngưỡng, chiều, cooldown, mức độ) + pandas mẫu; A05 tự đánh giá trong sandbox.
required_tools: [export_kpi, code_sandbox]
---

**Quy tắc** (bản chép từ `quy_tac_canh_bao` của mock data cũ; team AI sửa bảng này khi đổi quy tắc):

| rule_id | kpi | pham_vi | điều kiện | ngưỡng | mức độ | cooldown (phút) |
| --- | --- | --- | --- | --- | --- | --- |
| R01 | ty_le_san_sang | diem | giá trị < ngưỡng | 60 | canh_bao | 1440 |
| R02 | ty_le_san_sang | khu_vuc | TB 7 ngày trước cùng giờ − giá trị > ngưỡng | 15 | khan | 360 |
| R03 | so_xe_cho_sac | diem | giá trị ≥ ngưỡng | 2 | canh_bao | 120 |
| R04 | ty_le_dap_ung_nhu_cau | diem | giá trị < ngưỡng | 75 | canh_bao | 180 |
| R05 | so_xe_cho_phu_tung | khu_vuc | giá trị ≥ ngưỡng | 3 | thong_tin | 1440 |

**Cách đánh giá**

1. Mốc t = mốc được giao; "mới nhất" = `ts` lớn nhất trong file (không vượt `sim_now`). Export `kpi_snapshot` với
   `time_from` = t − 8 ngày, `time_to` = t (mốc có giờ) để có lịch sử cho cooldown và trung bình 7 ngày.
2. Giá trị lấy đúng `pham_vi` của quy tắc (`pham_vi`, `scope_id` trong file); không tự cộng/trung bình từ cấp điểm.
3. R02: tham chiếu = trung bình giá trị cùng giờ của 7 ngày trước t cùng `scope_id`; thiếu đủ 7 ngày → không đánh giá
   (`not_evaluated`), không đoán.
4. Cooldown (chống gửi lặp): duyệt các mốc theo thời gian; quy tắc × phạm vi đã thỏa ở một mốc trước t và cách t chưa
   quá cooldown → bị chặn (`suppressed`, kèm mốc lần trước). Lịch sử tính lại từ `kpi_snapshot`, không phải lịch sử cảnh
   báo đã gửi thật.
5. Thiếu KPI của quy tắc tại t → quy tắc đó `not_evaluated`.

**Pandas mẫu** (tên file lấy từ tóm tắt kết quả export: `export-kpi-<mã>.csv`):

```python
import glob, pandas as pd
k = pd.read_csv(glob.glob("/mnt/data/*<file kpi_snapshot>")[0]); k["ts"] = pd.to_datetime(k.ts, utc=True)
t = k.ts.max()                          # hoặc pd.Timestamp("<mốc ISO +07:00>")
R = [("R01", "ty_le_san_sang", "diem", "duoi", 60, "canh_bao", 1440),
     ("R02", "ty_le_san_sang", "khu_vuc", "tb7", 15, "khan", 360),
     ("R03", "so_xe_cho_sac", "diem", "tu", 2, "canh_bao", 120),
     ("R04", "ty_le_dap_ung_nhu_cau", "diem", "duoi", 75, "canh_bao", 180),
     ("R05", "so_xe_cho_phu_tung", "khu_vuc", "tu", 3, "thong_tin", 1440)]
def thoa(dk, v, ngg, ref):
    return (ref is not None and ref - v > ngg) if dk == "tb7" else (v < ngg if dk == "duoi" else v >= ngg)
alerts, suppressed, not_eval, lan_truoc = [], [], [], {}
for ts in sorted(k.ts[k.ts <= t].unique()):
    for rid, kpi, pv, dk, ngg, md, cd in R:
        rows = k[(k.ts == ts) & (k.kpi == kpi) & (k.pham_vi == pv)]
        if rows.empty:
            if ts == t: not_eval.append((rid, "không có KPI tại mốc"))
            continue
        for _, r in rows.iterrows():
            ref = None
            if dk == "tb7":
                h = k[(k.kpi == kpi) & (k.scope_id == r.scope_id) & (k.ts < ts) & (k.ts >= ts - pd.Timedelta(days=7))
                      & (k.ts.dt.time == ts.time())]
                if len(h) < 7:
                    if ts == t: not_eval.append((rid, f"{r.scope_id}: có {len(h)}/7 ngày lịch sử"))
                    continue
                ref = h.gia_tri.mean()
            if not thoa(dk, r.gia_tri, ngg, ref):
                continue
            key, truoc = (rid, r.scope_id), lan_truoc.get((rid, r.scope_id))
            chan = truoc is not None and ts - truoc < pd.Timedelta(minutes=cd)
            if not chan: lan_truoc[key] = ts
            if ts == t:
                item = dict(rule_id=rid, scope=r.scope_id, kpi=kpi, value=r.gia_tri, nguong=ngg, muc_do=md, ref=ref)
                (suppressed if chan else alerts).append({**item, **({"lan_truoc": str(truoc)} if chan else {})})
print("mốc", t.tz_convert("Asia/Ho_Chi_Minh")); print("alerts", alerts)
print("suppressed", suppressed); print("not_evaluated", not_eval)
```

**Kết quả**: không có alerts → kết thúc, báo không có cảnh báo mới (nêu suppressed, not_evaluated). Có alerts → đề xuất
effect `canh_bao_doi_xe` theo hướng dẫn của agent. Nêu `sim_now`, mốc t và cite lần chạy code (`sandbox:`) + kết quả
export. Không thêm nhận định nguyên nhân.
