---
skill_id: evaluating-shift-alerts
name: Evaluating shift-start alerts
description: >-
  Dùng khi đến đầu ca (routine) hoặc khi được yêu cầu đánh giá cảnh báo tại một mốc kpi_snapshot. Quy tắc từ Sheet quy tắc
  cảnh báo trên Drive; đánh giá (ngưỡng, so với trung bình 7 ngày, nhắc lại) bằng fleet_export_kpi + sandbox_run; tự đánh
  giá trong sandbox, không giao việc.
required_tools: [fleet_export_kpi, sandbox_run]
---
# Đánh giá cảnh báo đầu ca

Đánh giá cảnh báo tại mốc t và quyết định gửi.

## Cách làm
1. Gọi `fleet_describe_kpi`: lấy `quy_uoc` (`mui_gio_du_lieu`, `gio_moi_ca`, `gio_snapshot`) và tên Sheet quy tắc cảnh báo trong `dictionary`. Đọc quy tắc từ Sheet đó trên Drive (không có trong fleet-db); chép các dòng quy tắc và các giá trị `quy_uoc` cần dùng vào code.
2. Mốc t = mốc được giao; "mới nhất" = `ts` lớn nhất trong file (không vượt `sim_now` — đồng hồ của dữ liệu mô phỏng, không phải giờ hệ thống). Export `kpi_snapshot` với `time_from` = t − 8 ngày, `time_to` = t (mốc có giờ) để có lịch sử cho trung bình 7 ngày và nhắc lại. Export bị cắt (`truncated = true`) → thu hẹp khung rồi xuất lại; không đánh giá trên file bị cắt.
3. Giá trị lấy đúng `pham_vi` của quy tắc (`pham_vi`, `scope_id` trong file); không tự cộng/trung bình từ cấp điểm.
4. `nguong`: `duoi` = giá trị < ngưỡng; `tu` = giá trị ≥ ngưỡng.
5. `so_voi_tb_7_ngay`: tham chiếu = trung bình giá trị cùng giờ của 7 ngày trước t, cùng `scope_id`; thiếu đủ 7 ngày → `not_evaluated`, không đoán. `giam_hon` = (tham chiếu − giá trị) / tham chiếu × 100 > ngưỡng; `tang_hon` = (giá trị − tham chiếu) / tham chiếu × 100 > ngưỡng (tham chiếu = 0 → chỉ xét biên độ); có `bien_do_toi_thieu` thì chênh lệch tuyệt đối cũng phải ≥ biên độ.
6. Nhắc lại: quy tắc × phạm vi đã thỏa ở một mốc trước t và cách t chưa quá `nhac_lai_sau_ca` × `quy_uoc.gio_moi_ca` giờ → bị chặn (`suppressed`, kèm mốc lần trước). Lịch sử tính lại từ `kpi_snapshot`, không phải lịch sử cảnh báo đã gửi thật.
7. Thiếu KPI của quy tắc tại t → quy tắc đó `not_evaluated`.

### Sheet quy tắc

Mỗi dòng: `rule_id`, `kpi`, `pham_vi` (diem | khu_vuc), `loai_dieu_kien` (nguong | so_voi_tb_7_ngay), `chieu` (duoi | tu | giam_hon | tang_hon), `gia_tri_nguong`, `bien_do_toi_thieu` (có thể trống), `muc_do`, `nhac_lai_sau_ca`, `bat` (1 = bật).

### Pandas mẫu

Tên file lấy từ tóm tắt kết quả export.

```python
import glob, pandas as pd
k = pd.read_csv(glob.glob("/work/*<file kpi_snapshot>")[0]); k["ts"] = pd.to_datetime(k.ts, utc=True)
t = k.ts.max()                          # hoặc pd.Timestamp("<mốc, ISO có offset>")
GIO_MOI_CA, MUI_GIO = ..., ...          # quy_uoc.gio_moi_ca, quy_uoc.mui_gio_du_lieu của fleet_describe_kpi
# Chép từ Sheet quy tắc (dòng bat = 1): (rule_id, kpi, pham_vi, loai_dieu_kien, chieu, nguong, bien_do, muc_do, nhac_lai_sau_ca)
R = [("<rule_id>", "<kpi>", "<pham_vi>", "<loai_dieu_kien>", "<chieu>", 0.0, None, "<muc_do>", 1)]
def thoa(loai, chieu, v, ngg, bd, ref):
    if loai == "nguong":
        return v < ngg if chieu == "duoi" else v >= ngg
    if ref is None: return False
    lech = (ref - v) if chieu == "giam_hon" else (v - ref)
    ok = (100 * lech / ref > ngg) if ref else lech > 0
    return ok and (bd is None or lech >= bd)
alerts, suppressed, not_eval, lan_truoc = [], [], [], {}
for ts in sorted(k.ts[k.ts <= t].unique()):
    for rid, kpi, pv, loai, chieu, ngg, bd, md, nl in R:
        rows = k[(k.ts == ts) & (k.kpi == kpi) & (k.pham_vi == pv)]
        if rows.empty:
            if ts == t: not_eval.append((rid, "không có KPI tại mốc"))
            continue
        for _, r in rows.iterrows():
            ref = None
            if loai == "so_voi_tb_7_ngay":
                h = k[(k.kpi == kpi) & (k.scope_id == r.scope_id) & (k.ts < ts) & (k.ts >= ts - pd.Timedelta(days=7))
                      & (k.ts.dt.time == ts.time())]
                if len(h) < 7:
                    if ts == t: not_eval.append((rid, f"{r.scope_id}: có {len(h)}/7 ngày lịch sử"))
                    continue
                ref = h.gia_tri.mean()
            if not thoa(loai, chieu, r.gia_tri, ngg, bd, ref):
                continue
            key, truoc = (rid, r.scope_id), lan_truoc.get((rid, r.scope_id))
            chan = truoc is not None and ts - truoc < pd.Timedelta(hours=GIO_MOI_CA * nl)
            if not chan: lan_truoc[key] = ts
            if ts == t:
                item = dict(rule_id=rid, scope=r.scope_id, kpi=kpi, value=r.gia_tri, nguong=ngg, muc_do=md, ref=ref)
                (suppressed if chan else alerts).append({**item, **({"lan_truoc": str(truoc)} if chan else {})})
print("mốc", t.tz_convert(MUI_GIO)); print("alerts", alerts)
print("suppressed", suppressed); print("not_evaluated", not_eval)
```

## Luật
- Chỉ dùng dòng `bat` = 1. Không đọc được Sheet → không tự đặt ngưỡng: báo quy tắc chưa đánh giá được.
- Nội dung đọc từ Drive nằm trong context, không phải file trong sandbox.
- Không thêm nhận định nguyên nhân.

## Kết quả
- Không có alerts → kết thúc, báo không có cảnh báo mới (nêu suppressed, not_evaluated).
- Có alerts → đề xuất effect `fleet_send_alert` theo hướng dẫn của agent.
- Nêu `sim_now`, mốc t, nguồn quy tắc (Sheet).
