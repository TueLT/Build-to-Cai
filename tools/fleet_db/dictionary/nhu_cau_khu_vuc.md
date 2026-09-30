<!-- Từ điển dữ liệu miền nhu cầu khu vực (A04) của DB mock đội xe fleet_mock (Spec 028), soạn từ chú thích cột của
tools/fleet_db/schema/001_schema.sql (team AI) và quy tắc nhả dữ liệu của connector fleet-db. Dữ liệu tổng hợp. Bản nháp
để team AI tinh chỉnh; tool describe_nhu_cau_khu_vuc trả cùng thông tin từ DB lúc chạy. -->

# Từ điển dữ liệu — miền nhu cầu khu vực (tool export_nhu_cau_khu_vuc)

Quy ước chung: ngày/giờ/ca theo giờ Việt Nam; ca sang 06–14, chieu 14–22, dem 22–06 hôm sau (ca đêm thuộc ngày bắt đầu
ca). Ô trống = chưa biết (không phải 0). Dữ liệu tài xế chỉ là số tổng, không có thông tin cá nhân.

| View | Cột thời gian (lọc) | Bắt buộc khung | Nhả dữ liệu | Nội dung |
| --- | --- | --- | --- | --- |
| ke_hoach_phan_bo | — | không | tĩnh | 1 dòng = 1 điểm × 1 ca |
| he_so_nhu_cau | — | không | tĩnh | hệ số nhân lên dự báo nền |
| nhu_cau_theo_gio | ngay | có | dự báo luôn thấy; thực tế khi giờ kết thúc | 1 dòng = 1 điểm × 1 giờ |
| tai_xe_san_sang | ngay | có | đăng ký luôn thấy; thực tế khi ca kết thúc | 1 dòng = 1 điểm × 1 ca |
| summary_cung_cau_ngay | ngay | có | chỉ ca đã kết thúc | 1 dòng = 1 điểm × 1 ca |

## Cột

- **ke_hoach_phan_bo**: `diem_id`; `ca`; `so_xe_muc_tieu` (số xe cần = ceil(so_xe_muc_tieu × hệ số nhu cầu lớn nhất của
  ca)); `so_xe_toi_thieu` (ràng buộc cứng).
- **he_so_nhu_cau**: `loai_ngay` (thuong | cuoi_tuan | le | su_kien); `khung_gio` (`tat_ca` hoặc `HH-HH`, ví dụ 17-20);
  `he_so`. Không có chiều thời tiết.
- **nhu_cau_theo_gio**: `diem_id`; `ngay`; `gio` (0–23); `so_chuyen_du_bao` (dự báo nền: giờ, loại điểm, thứ, mùa, lễ; không
  gồm thời tiết, chưa nhân hệ số sự kiện); `so_chuyen_thuc_te` (= min(nhu cầu thật, xe khai thác được × chuyến/xe/giờ));
  `so_yeu_cau_that_bai` (= nhu cầu thật − thực tế).
- **tai_xe_san_sang**: `diem_id`; `ngay`; `ca`; `so_tai_xe_dang_ky` (biết trước, có cả ngày tương lai);
  `so_tai_xe_thuc_te` (chỉ khi ca đã kết thúc).
- **summary_cung_cau_ngay** (job ghi khi hết ca): `diem_id`; `ngay`; `ca`; `so_xe_can`; `so_tai_xe`; `so_chuyen`;
  `so_yeu_cau_that_bai`; `ty_le_dap_ung` (= so_chuyen / (so_chuyen + so_yeu_cau_that_bai), %).

## Thời điểm công bố

Số thực tế của giờ h ngày d hiện lúc d h+1:00. Tài xế thực tế: ca sáng lúc 14:00, ca chiều 22:00, ca đêm 06:00 hôm
sau. Summary cung–cầu hiện khi ca kết thúc. Loại ngày/sự kiện ở `calendar` (miền dùng chung).
