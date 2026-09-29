# Tham số mô phỏng cho run\_scenario (giả định — chờ chốt D04, D05, D10)

Phiên bản: sim\_params\_v0.1 (seed)

sim\_params\_version: v0.1

km\_ngay\_theo\_loai\_xe:

  taxi: 250        \# giả định, D05

  xe\_may: 45       \# giả định

chuyen\_per\_xe\_gio:

  taxi: 1.2        \# giả định, D04

  xe\_may: 1.8      \# giả định

so\_vong\_dieu\_chinh\_toi\_da: 3   \# D10

ca:

  sang: "06:00-14:00"

  chieu: "14:00-22:00"

  dem: "22:00-06:00"

thoi\_gian\_bao\_duong\_gio:

  nguon: rules\_lich\_bao\_duong.gio\_xu\_ly

thoi\_gian\_sac:

  nguon: thong\_so\_model.phut\_sac\_10\_70

  soc\_muc\_tieu\_sau\_sac: 80

so\_xe\_toi\_thieu:

  nguon: ke\_hoach\_phan\_bo.so\_xe\_toi\_thieu   \# D04

he\_so\_nhu\_cau:

  nguon: rules\_he\_so\_nhu\_cau

Ghi chú:

- run\_scenario tự đọc dữ liệu mock theo scope và time\_window; A01 chỉ truyền phương án (ScenarioInput), không truyền dữ liệu.  
- Mọi thay đổi tham số phải tăng sim\_params\_version để kết quả tái lập được.