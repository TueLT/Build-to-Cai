<!-- Bản chụp từ mock data Green SM (orchestrator/sim_tham_so_mo_phong.md trên Drive); dữ liệu tổng hợp. Cập nhật tay khi tài liệu gốc đổi. -->

# Tham số giả định khi so sánh phương án (giả định — chờ chốt D04, D05, D10)

Từ Spec 028 không còn tool run_scenario: A01 so sánh phương án trong sandbox trên bảng số các agent chuyên môn trả về; các tham số dưới đây là giả định nêu rõ trong báo cáo.

Phiên bản: sim_params_v0.1 (seed)

sim_params_version: v0.1

km_ngay_theo_loai_xe:

  taxi: 250        # giả định, D05

  xe_may: 45       # giả định

chuyen_per_xe_gio:

  taxi: 1.2        # giả định, D04

  xe_may: 1.8      # giả định

so_vong_dieu_chinh_toi_da: 3   # D10

ca:

  sang: "06:00-14:00"

  chieu: "14:00-22:00"

  dem: "22:00-06:00"

thoi_gian_bao_duong_gio:

  nguon: rules_lich_bao_duong.gio_xu_ly

thoi_gian_sac:

  nguon: thong_so_model.phut_sac_10_70

  soc_muc_tieu_sau_sac: 80

so_xe_toi_thieu:

  nguon: ke_hoach_phan_bo.so_xe_toi_thieu   # D04

he_so_nhu_cau:

  nguon: rules_he_so_nhu_cau

Ghi chú:

- A01 không đọc dữ liệu gốc: số liệu đầu vào lấy từ kết quả của agent chuyên môn (tính trong sandbox của họ).  
- Mọi thay đổi tham số phải tăng sim_params_version để kết quả so sánh tái lập được.
