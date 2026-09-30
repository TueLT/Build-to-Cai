<!-- Từ điển dữ liệu dùng chung (A02–A04) của DB mock đội xe fleet_mock (Spec 028), soạn từ chú thích cột của
tools/fleet_db/schema/001_schema.sql (team AI). Dữ liệu tổng hợp. Bản nháp để team AI tinh chỉnh. -->

# Từ điển dữ liệu — dùng chung (tool export_shared)

| View | Cột thời gian (lọc) | Nội dung |
| --- | --- | --- |
| geo | — | 1 dòng = 1 điểm vận hành: `diem_id`, `ten_diem`, `khu_vuc_id`, `ten_khu_vuc`, `lat`, `lon` (3 khu vực × 4 điểm) |
| calendar | ngay (không bắt buộc) | 1 dòng = 1 ngày, cả ngày tương lai: `ngay`, `loai_ngay` (thuong \| cuoi_tuan \| le \| su_kien), `su_kien` (tên sự kiện giả lập, chỉ khi loai_ngay = su_kien) |

- Đổi khu vực → danh sách điểm bằng `geo`. Tọa độ dùng dấu chấm thập phân (tính km điều chuyển).
- Không có thời tiết trong dữ liệu (quyết định của team AI): không suy thời tiết từ dữ liệu.
- Dữ liệu tổng hợp, không có dữ liệu công ty, tài xế hay khách hàng thật.
