---
skill_id: chi-so-nhu-cau
name: Chỉ số cung–cầu khu vực (tool chỉ số hoặc sandbox)
description: >-
  Dùng khi cần tỷ lệ đáp ứng nhu cầu, yêu cầu thất bại, số xe cần hoặc tài xế đăng ký/thực tế theo điểm × ca, kể cả các
  ngày dự báo. Bản nháp để team AI tinh chỉnh: định nghĩa chỉ số, tool chỉ số của miền + pandas mẫu trên file export của
  miền nhu cầu khu vực.
required_tools: [chi_so_dap_ung_nhu_cau, export_nhu_cau_khu_vuc, code_sandbox]
---

**Tool chỉ số — gọi trước:** `chi_so_dap_ung_nhu_cau(ngay, ca, diem_id, nhom_diem, he_so, theo_diem)` trả theo ca của
một ngày, tính theo Định nghĩa 1–3 bên dưới: số xe cần (`he_so` lấy từ Sheet hệ số nhu cầu → số xe cần sau hệ số, nêu là
giả định), số xe mục tiêu/tối thiểu, tài xế đăng ký/thực tế, chuyến, yêu cầu thất bại, tỷ lệ đáp ứng (tử số, mẫu số, số
giờ đã có / số giờ của ca), đối chiếu `summary_cung_cau_ngay` khi ca đã kết thúc; `nhom_diem` = khu vực → danh sách điểm
để có số theo từng khu vực trong cùng lời gọi. Câu hỏi là các chỉ số này → dùng kết quả tool, cite kết quả tool, không
export/sandbox để tính lại. Câu hỏi tool không trả lời được (theo từng giờ, nhiều ngày, so sánh dự báo với thực tế…) →
export và code_sandbox như dưới.

**Dữ liệu cần export** (khung ngày được giao, giờ VN):

- `nhu_cau_theo_gio` với `time_from`/`time_to` theo ngày (lọc theo `ngay`). Dự báo luôn có (cả các ngày tới); số thực tế
  và số thất bại chỉ có khi giờ đã kết thúc — ô trống là **chưa biết**, không phải 0.
- `tai_xe_san_sang` theo ngày: số đăng ký luôn có; số thực tế chỉ có khi ca đã kết thúc (ca đêm kết thúc 06:00 hôm sau).
- `summary_cung_cau_ngay` theo ngày: `so_xe_can` luôn có (cả ngày tới); số thực tế, `ty_le_dap_ung` khi ca đã kết thúc.
- `ke_hoach_phan_bo` (tĩnh): số xe mục tiêu/tối thiểu theo điểm × ca.
- Danh mục ổn định (Sheet trên Drive, không qua fleet-db): điểm ↔ khu vực (`raw__geo`), lịch ngày (`raw__calendar`: loại
  ngày, sự kiện), hệ số nhu cầu (`raw__he_so_nhu_cau`: loại ngày × khung giờ). Nội dung đọc từ Drive nằm trong context,
  không phải file trong sandbox: chép vào code đúng phần cần.

**Định nghĩa** (theo tài liệu định nghĩa KPI trong thư mục quy định chung và quy định điều phối trên Drive; team AI chốt lại nếu khác):

1. Ca: sang 06–14, chieu 14–22, dem 22–06 hôm sau (ca đêm thuộc ngày bắt đầu ca).
2. `ty_le_dap_ung` = Σ `so_chuyen_thuc_te` / Σ (`so_chuyen_thuc_te` + `so_yeu_cau_that_bai`) × 100, chỉ trên giờ đã có
   số thực tế; nêu số giờ đã có / số giờ của ca. Cấp khu vực tính lại từ tử số, mẫu số (không lấy trung bình tỷ lệ điểm).
   Ca đã kết thúc: đối chiếu với `ty_le_dap_ung` của `summary_cung_cau_ngay`.
3. Số xe cần của ca: `so_xe_can` của `summary_cung_cau_ngay`; tối thiểu = `so_xe_toi_thieu` của `ke_hoach_phan_bo`. Khi
   cần điều chỉnh theo loại ngày/sự kiện: nhân với hệ số của Sheet hệ số nhu cầu và nêu là giả định.
4. Xe sẵn sàng khác xe khai thác được: tỷ lệ sẵn sàng cao nhưng đáp ứng thấp → xem tài xế thực tế so với đăng ký.

**Chọn file theo lời gọi, không theo thứ tự `glob`.** Danh sách file trong sandbox ghi lời gọi đã sinh ra mỗi file
(`export_…(time_from=…, time_to=…, view=…)`) và `meta`; cạnh mỗi file có `<tên>.meta.json` (tool, args, meta, source_id);
view có khung thời gian có cột `time_from`/`time_to` (khung đã áp) ở mọi dòng. Lấy file theo `args`/`meta`, in khung của
từng file và `assert` khớp khung được giao trước khi tính.

**Pandas mẫu** (tên file lấy từ danh sách file / tóm tắt kết quả export: `export-nhu-cau-khu-vuc-<mã>.csv`):

```python
import glob, json, pandas as pd
def meta(name): return json.load(open(glob.glob(f"/mnt/data/*{name}.meta.json")[0], encoding="utf-8"))
def f(name, khung=None):
    """Đọc file theo tên trong danh sách file; `khung` = (time_from, time_to) đã áp → kiểm file đúng khung được giao."""
    df = pd.read_csv(glob.glob(f"/mnt/data/*{name}")[0])
    m = meta(name)
    print(name, m["args"], "time_filter:", m["meta"].get("time_filter"), "sim_now:", m["meta"].get("sim_now"))
    if khung is not None and {"time_from", "time_to"} <= set(df.columns):
        assert set(zip(df.time_from.fillna(""), df.time_to.fillna(""))) <= {khung}, (name, khung)
    return df
nc = f("<file nhu_cau_theo_gio>"); tx = f("<file tai_xe_san_sang>"); cc = f("<file summary_cung_cau_ngay>")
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
print(cc[["diem_id", "ngay", "ca", "so_xe_can", "so_tai_xe", "ty_le_dap_ung"]])
```

**Báo cáo**: theo điểm × ca — chuyến, thất bại, tỷ lệ đáp ứng (tử số, mẫu số, số giờ đã có), tài xế đăng ký/thực tế, số
xe cần và tối thiểu; công thức; `sim_now`, `data_as_of`; `truncated` nếu có. Không tạo số dự báo mới (dự báo = số có
sẵn, điều chỉnh bằng hệ số thì nêu giả định). Khi có chạy code thì cite lần chạy (`sandbox:`) và kết quả export; dùng
tool chỉ số thì cite kết quả tool. Phân tích thăm dò; thiếu
dữ liệu thì không coi là số chính thức.
