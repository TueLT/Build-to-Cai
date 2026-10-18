<!-- Từ điển dữ liệu miền nhu cầu khu vực (A04) của DB mock đội xe fleet_mock (Spec 028, bộ sinh v3 — Spec 035), soạn
từ tools/fleet_db/schema/001_schema.sql và quy tắc nhả dữ liệu ở 011_platform_access.sql. Dữ liệu tổng hợp. Bản nháp để
team AI tinh chỉnh; tool fleet_describe_demand trả cùng thông tin từ DB lúc chạy. -->

# Từ điển dữ liệu — miền nhu cầu khu vực (tool fleet_export_demand)

Quy ước tính toán (ca, ngưỡng, trạng thái sẵn sàng, phút miễn trừ…) nằm ở `quy_uoc` của kết quả describe, không lặp lại trong skill.

Quy ước chung: ngày/giờ/ca theo giờ Việt Nam; ca sang 06–14, chieu 14–22, dem 22–06 hôm sau (ca đêm thuộc ngày bắt đầu
ca). Ô trống = chưa biết (không phải 0). Dữ liệu tài xế chỉ là số tổng, không có thông tin cá nhân. Ngày tương lai (so với
`sim_now`) có sẵn số dự báo, số tài xế đăng ký và số xe cần; số thực tế hiện dần khi giờ/ca kết thúc.

Miền này chỉ có **dữ liệu động**. Danh mục ổn định liên quan là Google Sheet trên Drive (đọc bằng tool Drive, không qua
fleet-db): `raw__geo` (điểm ↔ khu vực), `raw__calendar` (loại ngày, sự kiện), `raw__he_so_nhu_cau` (hệ số theo loại ngày ×
khung giờ).

| View | Cột thời gian (lọc) | Bắt buộc khung | Nhả dữ liệu | Nội dung |
| --- | --- | --- | --- | --- |
| nhu_cau_theo_gio | ngay | có | dự báo luôn thấy; thực tế khi giờ kết thúc | 1 dòng = 1 điểm × 1 giờ × loại xe |
| tai_xe_san_sang | ngay | có | đăng ký luôn thấy; thực tế khi ca kết thúc | 1 dòng = 1 điểm × 1 ca × loại xe |
| ke_hoach_phan_bo | — | không | tĩnh | 1 dòng = 1 điểm × 1 ca × loại xe |
| summary_cung_cau_ngay | ngay | có | so_xe_can luôn thấy; số thực tế khi ca kết thúc | 1 dòng = 1 điểm × 1 ca |

## Cột

- **nhu_cau_theo_gio**: `diem_id`; `ngay`; `gio` (0–23); `loai_xe` (taxi); `so_chuyen_du_bao`; `so_chuyen_thuc_te` (chuyến
  phục vụ được); `so_yeu_cau_that_bai`.
- **tai_xe_san_sang**: `diem_id`; `ngay`; `ca`; `loai_xe`; `so_tai_xe_dang_ky` (biết trước, có cả ngày tương lai);
  `so_tai_xe_thuc_te` (chỉ khi ca đã kết thúc).
- **ke_hoach_phan_bo**: `diem_id`; `ca`; `loai_xe`; `so_xe_muc_tieu`; `so_xe_toi_thieu` (ràng buộc cứng).
- **summary_cung_cau_ngay**: `diem_id`; `ngay`; `ca`; `so_xe_can` (từ dự báo); `so_tai_xe`; `so_chuyen`;
  `so_yeu_cau_that_bai`; `ty_le_dap_ung` (= so_chuyen / (so_chuyen + so_yeu_cau_that_bai), %).

## Thời điểm công bố

Số thực tế của giờ h ngày d hiện lúc d h+1:00. Tài xế thực tế và số thực tế của summary: ca sáng lúc 14:00, ca chiều
22:00, ca đêm 06:00 hôm sau. Dự báo, số đăng ký và `so_xe_can` biết trước.
