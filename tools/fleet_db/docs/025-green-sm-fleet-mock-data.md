# SPEC 025 — Mock data Green SM Fleet trên PostgreSQL, nhả dữ liệu theo thời gian thật

- Trạng thái: Draft
- Issue/PR: bổ sung liên kết
- Owner và nhóm phối hợp: team AI (BA/dữ liệu), BE (MCP fleet), DEVOPS (PostgreSQL, lịch job)
- Người/ngày phê duyệt: chưa có
- Liên quan: spec v3 `GREEN_SM_FLEET_INTELLIGENCE_AGENT_SPEC_v3.md` (mục 5, 7); [ghi nhận quyết định](../decisions/green-sm-fleet-data-decisions.md); `templates/green_sm_fleet/eval/README.md`

## Mục tiêu

Thay nguồn dữ liệu Google Drive/CSV của MCP server fleet bằng PostgreSQL chứa sẵn dữ liệu mock của **khoảng 13 tháng quá khứ và 3 tháng tương lai**. Dữ liệu được "nhả" dần qua view theo **giờ thật (1:1)**, nên tool và agent thấy dữ liệu chảy vào liên tục mà không cần gọi LLM hay chạy job đẩy dữ liệu. Test tự động đóng băng đồng hồ để kết quả tái lập được.

Các quyết định nền (chi tiết trong file ghi nhận quyết định):
- Dữ liệu dùng cho **testing**; chỉ có **taxi điện**, không có xe máy.
- Ngày trong dữ liệu **trùng ngày thật**: backfill kết thúc đúng ngày chạy sinh dữ liệu.
- Dữ liệu sinh bằng **simulator theo quy tắc** (Python, seed cố định). LLM chỉ dùng **một lần, offline**, để soạn thư viện câu mô tả; nhóm duyệt trước khi dùng.
- Một kho dữ liệu duy nhất, không có bảng tạm, không copy dữ liệu. Đồng hồ `sim_now()` = `frozen_at` nếu có, ngược lại là `now()`.

## Ngoài phạm vi

- Không đổi 10 tool, contract hay cách chấm điểm của spec v3; tool chỉ đổi lớp đọc dữ liệu.
- Không dùng dữ liệu thật của Green SM (D02).
- Không làm chế độ tua nhanh thời gian.
- Corpus, skill, role của Template không thuộc spec này.

## Phạm vi file/module

Đường dẫn đề xuất, cần thống nhất trước khi sửa:

| Đường dẫn | Nội dung |
|---|---|
| `tools/mcp_fleet/sim/` (mới) | Simulator: sinh dữ liệu, gia hạn hằng ngày, manifest kịch bản |
| `tools/mcp_fleet/sim/sim_quy_tac_sinh.yaml` (mới) | Tham số quy tắc sinh dữ liệu (mục 11), có version |
| `tools/mcp_fleet/sim/thu_vien_mo_ta.yaml` (mới) | Thư viện câu mô tả lỗi và công việc (LLM soạn một lần, nhóm duyệt) |
| `tools/mcp_fleet/db/` (mới) | `001_schema.sql` (schema `raw`, `api_*`, `sim`, `derived`; view; role và quyền; index) và `002_smoke_test.sql` |
| `tools/mcp_fleet/fleet_data.py` | Thêm nguồn `CAI_FLEET_DATA_SOURCE=postgres` (đọc view), giữ nguyên ngữ nghĩa `dataset.version` |
| `tools/mcp_fleet/kpi_job.py` | Đọc qua view; ghi `kpi_snapshot` hai cấp |
| `templates/green_sm_fleet/triggers.yaml` | Dời trigger A05 sang 06:05, 14:05, 22:05 |
| `docker-compose.dev.yml` | Database riêng `fleet_mock` (tách khỏi database của platform) và service lịch job |

## Dependency và contract

- MCP server fleet đọc **chỉ** các view trong schema `api_*`, bằng role riêng cho từng agent.
- Contract của tool giữ nguyên. `dataset` trong mọi contract ghi `{"source": "postgres", "version": <template_version>, "as_of": <sim_now>}`.
- Mỗi yêu cầu của A01 cố định một mốc `as_of` (FD10). Tool nhận `at`/`window` rõ ràng; khi để trống thì dùng `sim_now()`.

---

## Thiết kế dữ liệu

### 1. Quy mô và tham số sinh

| Hạng mục | Giá trị |
|---|---|
| Địa lý | 1 vùng (Hà Nội), 3 khu vực (KV01 Cầu Giấy, KV02 Hà Đông, KV03 Long Biên), 12 điểm vận hành (D01–D12, 4 điểm mỗi khu vực) |
| Đội xe | 400 taxi điện. Tỷ lệ model (giả định): VF e34 40%, VF 5 Plus 35%, Limo Green 15%, VF 8 10% |
| Xưởng | 4 xưởng (X01–X04; một xưởng thuê ngoài), cỡ để tải bình thường khoảng 70–80% |
| Trạm sạc | 8 trạm (ST01–ST08; V-Green và depot), khoảng 60 cổng; cỡ để giờ cao điểm lấp đầy khoảng 60–70% |
| Thời gian | Từ khoảng D−395 (13 tháng, để ngày đầu của "một năm trước" vẫn có đủ 14 ngày odometer và 7 ngày trung bình phía trước) đến D+92 (3 tháng), với D là ngày chạy sinh dữ liệu. Job gia hạn giữ luôn đủ 3 tháng tương lai. Tổng khoảng 487 ngày |
| Quy tắc sinh | Mục 11; tham số trong `sim_quy_tac_sinh.yaml` |
| Múi giờ | `timestamptz`, database đặt `Asia/Ho_Chi_Minh` |
| Seed | Cố định; mỗi ngày gia hạn dùng seed tách theo ngày để tái lập được |

### 2. Cấu trúc schema

| Schema | Chứa | Ai đọc |
|---|---|---|
| `raw` | 19 bảng nguồn, có cả dữ liệu tương lai | Chỉ simulator và view |
| `api_tinh_trang_xe`, `api_ha_tang_sac`, `api_nhu_cau_khu_vuc`, `api_shared` | View đã lọc theo `sim_now()` | Role tool của agent tương ứng; `run_scenario` và job KPI đọc nhiều schema |
| `derived` | 3 bảng phái sinh (job sinh) | Tool qua view `api_*` |
| `sim` | `sim_clock`, `sim_state`, hàm `sim_now()` | Mọi role đọc `sim_clock`; chỉ role test được sửa |

View không bật `security_invoker`, để role tool đọc được view mà không có quyền trên `raw`.

### 3. Cách nhả dữ liệu theo thời gian

| Nhóm | Bảng | Quy tắc của view |
|---|---|---|
| Tĩnh | `geo`, `calendar`, `vehicle_master`, `thong_so_model`, `lich_bao_duong`, `nang_luc_xuong`, `tram_sac`, `cong_sac`, `ke_hoach_phan_bo`, `he_so_nhu_cau` | Không lọc |
| Log sự kiện | `vehicle_status_log`, `vehicle_live_snapshot`, `cong_sac_status_log` | `available_at ≤ sim_now()` |
| Bản ghi có phiên bản (chỉ thêm, không sửa) | `lenh_sua_chua`, `ton_kho_phu_tung`, `ho_so_phap_ly` | Dòng mới nhất theo khóa có `available_at ≤ sim_now()` |
| Có cột chỉ biết sau | `phien_sac` | Hiện phiên khi `ts_den ≤ sim_now()`; mốc nào lớn hơn `sim_now()` thì để trống |
| | `nhu_cau_theo_gio` | Dự báo luôn thấy; số thực tế và số thất bại chỉ hiện khi giờ đó đã kết thúc |
| | `tai_xe_san_sang` | Số đăng ký luôn thấy; số thực tế chỉ hiện khi ca đó đã kết thúc |

Thông thường `available_at = ts`. Riêng lỗi "dữ liệu đến trễ" được cài bằng cách đặt `available_at` muộn hơn `ts`.

### 4. Danh mục bảng nguồn — schema `raw` (19 bảng)

Quy ước: PK = khóa chính; FK = khóa tham chiếu; `?` = có thể trống. Số dòng là ước tính cho khoảng 487 ngày.

#### 4.1. Dùng chung

**`geo`** — 1 dòng = 1 điểm vận hành. Tĩnh. 12 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| diem_id | text PK | D01–D12 |
| ten_diem | text | Tên phường/địa bàn |
| khu_vuc_id | text | KV01–KV03 |
| ten_khu_vuc | text | Cầu Giấy, Hà Đông, Long Biên |
| lat, lon | numeric(8,5) | Tọa độ trong Hà Nội, **dấu chấm thập phân** (seed hiện bị lỗi locale). Dùng cho km điều chuyển (M4) |

**`calendar`** — 1 dòng = 1 ngày. Tĩnh, được gia hạn hằng ngày. Khoảng 487 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| ngay | date PK | D−395 đến D+92 |
| loai_ngay | text | {thuong, cuoi_tuan, le, su_kien}. `le` theo ngày lễ Việt Nam thật; `su_kien` là sự kiện giả lập, khoảng 1–2 lần mỗi tháng, luôn có ít nhất một ngày trong 14 ngày tới (cho K2). Không có cột thời tiết (mục 11) |
| su_kien | text? | Tên sự kiện giả lập |

#### 4.2. `tinh_trang_xe` — A02

**`vehicle_master`** — 1 dòng = 1 xe. Tĩnh. 400 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| vehicle_id | text PK | TX0001–TX0400 |
| loai_xe | text | Luôn là `taxi` (giữ cột để mở rộng) |
| model | text FK | VF e34, VF 5 Plus, VF 8, Limo Green |
| diem_goc_id | text FK | Phân bổ theo `ke_hoach_phan_bo` |
| ngay_khai_thac | date | Rải từ 04/2023 đến D−30; làm mốc bảo dưỡng theo ngày khi xe chưa có lệnh bảo dưỡng |

**`thong_so_model`** — 1 dòng = 1 model. Tĩnh. 4 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| model | text PK | 4 model |
| tam_hoat_dong_km | int | Limo Green 450 (research); các model khác là giả định, ghi `nguon_thong_so = gia_dinh` |
| phut_sac_10_70 | int | VF 5 Plus 34, Limo Green 30 (research); các model khác là giả định |
| nguon_thong_so | text | {research, gia_dinh} |

**`vehicle_status_log`** — 1 dòng = 1 lần đổi trạng thái. Nguồn trạng thái xe duy nhất. Khoảng 1,5 triệu dòng (khoảng 8 lần đổi mỗi xe mỗi ngày).

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| event_id | bigint PK | Tăng dần |
| vehicle_id | text FK | |
| ts | timestamptz | Thời điểm đổi trạng thái |
| trang_thai | text | 9 trạng thái của spec v3 mục 5.1 |
| trang_thai_con | text? | {cho_chan_doan, cho_phu_tung, dang_sua, cho_ban_giao, het_dang_kiem, het_bao_hiem, het_phu_hieu} |
| diem_id | text FK | Điểm tại thời điểm đổi |
| available_at | timestamptz | = ts, trừ lỗi dữ liệu trễ |

Sinh từ máy trạng thái của simulator. `DANG_CHAY` ghi theo khối ca làm việc, không ghi theo từng chuyến.

**`vehicle_live_snapshot`** — 1 dòng = 1 xe × 1 giờ. Chỉ có số liệu telematics, **không có trạng thái**. Khoảng 4,7 triệu dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| vehicle_id | text FK | PK cùng `ts` |
| ts | timestamptz | Mỗi giờ |
| diem_id_gan_nhat | text FK | |
| soc_pct | numeric(5,1)? | Giảm theo km / tầm hoạt động; tăng lên khoảng 80% khi `DANG_SAC` |
| odo_km | int | Luôn tăng; khoảng 250 km mỗi ngày làm việc (giả định) |
| available_at | timestamptz | = ts, trừ lỗi dữ liệu trễ |

**`lich_bao_duong`** — 1 dòng = 1 model × 1 hạng mục. Tĩnh. Khoảng 10 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| model | text | Tên model, hoặc `ALL` cho kiểm tra nội bộ |
| hang_muc | text | Tên hạng mục ngắn, code đang dùng |
| loai | text | {theo_hang, kiem_tra_noi_bo, dang_kiem} |
| chu_ky_km | int? | Ví dụ VF e34 12.000 (research); 15.000 cho model mới hơn (research) |
| chu_ky_ngay | int? | 365 theo hãng; 14 cho kiểm tra nội bộ; trống với đăng kiểm (hạn lấy từ `ho_so_phap_ly`) |
| gio_xu_ly | numeric | Đăng kiểm 4 giờ (spec v3); các dòng khác là giả định |
| mo_ta | text | Mô tả hạng mục cho báo cáo |

**`lenh_sua_chua`** — 1 dòng = 1 phiên bản của lệnh. Chỉ thêm, không sửa. Khoảng 50.000 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| wo_id | text | PK cùng `available_at` |
| vehicle_id | text | Không đặt FK, vì có một dòng lỗi cài sẵn với `vehicle_id` không tồn tại |
| loai | text | {dinh_ky_km, kiem_tra_2_tuan, sua_chua} |
| xuong_id | text FK | |
| ts_vao | timestamptz | |
| trang_thai_con | text | {cho_chan_doan, cho_phu_tung, dang_sua, cho_ban_giao, hoan_thanh} |
| ma_phu_tung | text? | Có khi `cho_phu_tung` |
| ngay_du_kien_xong | date? | |
| ts_hoan_thanh | timestamptz? | Chỉ có ở phiên bản `hoan_thanh` |
| mo_ta | text | Lấy từ `thu_vien_mo_ta.yaml` theo seed; tool không đọc cột này để tính |
| available_at | timestamptz | Thời điểm phiên bản này được biết |

**`nang_luc_xuong`** — 1 dòng = 1 xưởng. Tĩnh. 4 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| xuong_id | text PK | X01–X04 |
| khu_vuc_id | text FK | |
| so_khoang | int | Số xe nằm trong xưởng cùng lúc |
| cong_suat_xe_ngay | int | Số xe nhận mỗi ngày (ràng buộc C2) |
| gio_mo, gio_dong | time | |
| ngay_lam_viec | smallint[] | Ngày làm việc theo ISO (1 = thứ Hai … 7 = Chủ nhật), ví dụ `{1,2,3,4,5,6}`; dùng để bắt lỗi xếp lịch vào ngày xưởng nghỉ |

**`ton_kho_phu_tung`** — 1 dòng = 1 phiên bản tồn kho của 1 mã. Chỉ thêm, không sửa. Vài nghìn dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| ma_phu_tung | text | Khoảng 30 mã; PK cùng `available_at` |
| ten | text | |
| ton_kho | int | Trừ khi xuất kho, cộng khi hàng về |
| lead_time_ngay | int | Bình thường 3–7 ngày; K1 tăng lên 14–21 ngày |
| available_at | timestamptz | |

**`ho_so_phap_ly`** — 1 dòng = 1 phiên bản hồ sơ của 1 xe. Chỉ thêm, không sửa. Khoảng 2.000 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| vehicle_id | text FK | PK cùng `available_at` |
| han_dang_kiem | date | Theo Thông tư 47/2024: chu kỳ đầu 24 tháng, sau đó 12 tháng (xe dưới 5 năm) |
| han_bh_tnds | date | Gia hạn 1 năm (giả định trong khung 1–3 năm của Nghị định 67/2023) |
| han_phu_hieu | date | Giả định trong khung 1–7 năm của Nghị định 158/2024 |
| available_at | timestamptz | Mỗi lần gia hạn thêm một dòng |

#### 4.3. `ha_tang_sac` — A03

**`tram_sac`** — 1 dòng = 1 trạm. Tĩnh. 8 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| station_id | text PK | ST01–ST08 |
| ten | text | |
| khu_vuc_id | text FK | |
| gio_mo, gio_dong | time | Phần lớn 00:00–24:00; depot có giờ giới hạn |

**`cong_sac`** — 1 dòng = 1 cổng. Tĩnh. Khoảng 60 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| port_id | text PK | |
| station_id | text FK | |
| cong_suat_kw | int | 60 hoặc 120 (tham chiếu trạm V-Green 120 kW CCS2) |

**`cong_sac_status_log`** — 1 dòng = 1 lần cổng đổi tình trạng. Vài trăm dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| port_id | text FK | |
| ts | timestamptz | |
| trang_thai | text | {hoat_dong, loi} |
| available_at | timestamptz | |

Hỏng ngẫu nhiên hiếm (vài lần mỗi cổng mỗi năm, sửa trong 1–3 ngày), cộng K3 cài sẵn.

**`phien_sac`** — 1 dòng = 1 phiên sạc. Khoảng 300.000 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| session_id | text PK | |
| port_id | text FK | |
| ts_den, ts_bat_dau, ts_ket_thuc, ts_roi_tram | timestamptz | Khớp với trạng thái `CHO_SAC` / `DANG_SAC` trong `vehicle_status_log` (simulator giữ ánh xạ xe ↔ phiên ở bên trong, không ghi `vehicle_id`) |

#### 4.4. `nhu_cau_khu_vuc` — A04

**`nhu_cau_theo_gio`** — 1 dòng = 1 điểm × 1 giờ. Khoảng 140.000 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| diem_id | text FK | PK cùng `ngay`, `gio` |
| ngay | date | |
| gio | smallint | 0–23 |
| so_chuyen_du_bao | numeric(6,1) | Dự báo **nền**, chưa tính ngày lễ hay sự kiện: đường nhu cầu theo giờ × thứ + nhiễu |
| so_chuyen_thuc_te | int? | = min(nhu cầu thật, xe khai thác được × `chuyen_per_xe_gio`). Trống với ngày tương lai |
| so_yeu_cau_that_bai | int? | = nhu cầu thật − thực tế |

Nhu cầu thật = dự báo nền × hệ số ngày × nhiễu (chỉ tồn tại trong simulator). Xe khai thác được = min(số xe sẵn sàng, số tài xế có mặt).

**`tai_xe_san_sang`** — 1 dòng = 1 điểm × 1 ca. Khoảng 17.500 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| diem_id | text FK | PK cùng `ngay`, `ca` |
| ngay | date | |
| ca | text | {sang, chieu, dem} |
| so_tai_xe_dang_ky | int | Biết trước, có cả ngày tương lai |
| so_tai_xe_thuc_te | int? | Bình thường 90–100% số đăng ký; K4 giảm mạnh |

**`ke_hoach_phan_bo`** — 1 dòng = 1 điểm × 1 ca. Tĩnh. 36 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| diem_id | text FK | PK cùng `ca` |
| ca | text | |
| so_xe_muc_tieu | int | Số xe cần = `ceil(so_xe_muc_tieu × hệ số)` (code hiện tại) |
| so_xe_toi_thieu | int | Ràng buộc C1 |

**`he_so_nhu_cau`** — 1 dòng = 1 tổ hợp. Tĩnh. Khoảng 6 dòng.

| Cột | Kiểu | Giá trị / cách sinh |
|---|---|---|
| loai_ngay | text | {thuong, cuoi_tuan, le, su_kien} |
| khung_gio | text | `tat_ca` hoặc `HH-HH` |
| he_so | numeric(4,2) | Theo seed: thuong 1,0; cuoi_tuan 0,9; le 1,3; su_kien 1,6 (khung 20–23) |

### 5. Bảng phái sinh — schema `derived` (job sinh, không mock)

| Bảng | Trường | Lịch sinh | Số dòng |
|---|---|---|---|
| `kpi_snapshot` | ts, pham_vi {diem, khu_vuc}, scope_id, ca, kpi, gia_tri. KPI: `ty_le_san_sang`, `so_xe_cho_phu_tung`, `so_xe_cho_sac`, `ty_le_dap_ung_nhu_cau`, `so_xe_khoa_phap_ly` | 06:00, 14:00, 22:00 | ~110.000 |
| `summary_tram_theo_gio` | station_id, ngay, gio, so_cong_hoat_dong, ty_le_lap_day, so_xe_cho, phut_cho_tb | Mỗi giờ | ~93.000 |
| `summary_cung_cau_ngay` | diem_id, ngay, ca, so_xe_can, so_tai_xe, so_chuyen, so_yeu_cau_that_bai, ty_le_dap_ung | Cuối mỗi ca | ~17.500 |

Job đọc qua view (chỉ dữ liệu đã biết tại thời điểm tính). Phần backfill được tính bằng cùng code, lần lượt đặt `frozen_at` về từng mốc trong quá khứ. Tỷ lệ cấp khu vực tính lại từ tử số và mẫu số, không lấy trung bình tỷ lệ các điểm.

### 6. Bảng hệ thống — schema `sim`

| Bảng | Trường |
|---|---|
| `sim_clock` | id (một dòng), frozen_at?, seed, template_version, quy_tac_sinh_version, updated_at |
| `sim_state` | sim_hour, state (jsonb): checkpoint trạng thái simulator để gia hạn tiếp |

### 7. File cấu hình mà tool đọc

| File | Nội dung (giá trị theo spec v3, chỉ taxi) |
|---|---|
| `sim_tham_so_mo_phong.yaml` | sim_params_version; km_ngay_mac_dinh 250; chuyen_per_xe_gio 1,5; soc_di_sac_pct 20; soc_muc_tieu_sac_pct 80; toc_do_dieu_chuyen_kmh 25; buoc_mo_phong_gio 1; so_vong_dieu_chinh_toi_da 3 |
| `sim_tieu_chi_danh_gia.csv` | T1; C1–C3; M1–M5 với trọng số 40 / 20 / 20 / 10 / 10; nguong (ví dụ 20 phút cho M2); criteria_version |
| `quy_tac_canh_bao.csv` | R01–R08 theo spec v3 mục 5.6: rule_id, kpi, pham_vi, loai_dieu_kien, chieu, gia_tri_nguong, bien_do_toi_thieu, muc_do {canh_bao, khan}, nhac_lai_sau_ca, bat |

### 8. Đầu vào và đầu ra khác của simulator

| File | Nội dung |
|---|---|
| `sim_quy_tac_sinh.yaml` (đầu vào) | Mọi tham số của mục 11 (đường nhu cầu, hệ số, tỷ lệ vắng, tỷ lệ hỏng…), có `version`; đổi tham số phải tăng version |
| `thu_vien_mo_ta.yaml` (đầu vào) | Câu mô tả theo loại lệnh, hạng mục và mã phụ tùng. LLM soạn một lần; nhóm duyệt rồi commit |
| `scenario_manifest.json` (đầu ra) | Với mỗi kịch bản: mã (K1–K4, biến thể K2 không khả thi, các lỗi dữ liệu), phạm vi, `frozen_at` để test, và kết quả mong đợi. Thêm **sự thật ẩn** theo ngày: thời tiết giả lập, sự kiện, đợt triệu hồi. Chỉ eval đọc phần này; agent không đọc được. Eval đọc file này thay vì ghi cứng ngày |

### 9. Kịch bản cài sẵn

Vị trí tính theo D (ngày sinh dữ liệu). Mọi mốc cụ thể ghi vào `scenario_manifest.json`.

| Kịch bản | Vị trí | Tín hiệu |
|---|---|---|
| K1. Phụ tùng về chậm | KV02, khoảng D−20 đến D−10 | Lead time 14–21 ngày; lệnh dồn ở `cho_phu_tung`; `so_xe_cho_phu_tung` tăng |
| K3. Trạm lỗi khoảng 30% cổng | 1 trạm ở KV03, khoảng D−8 đến D−6 | `cong_sac_status_log` chuyển `loi`; thời gian chờ trong `phien_sac` tăng; `CHO_SAC` tăng |
| K4. Thiếu tài xế ca đêm | 1 điểm ở KV01, khoảng D−5 | `so_tai_xe_thuc_te` giảm; `so_yeu_cau_that_bai` tăng; tỷ lệ sẵn sàng vẫn cao |
| K2. Bảo dưỡng và đăng kiểm trùng sự kiện | Sự kiện ở khoảng D+10 | Một số xe sát mốc km và hết hạn đăng kiểm quanh D+11; một xưởng kín khoang |
| K2 không khả thi | Bộ dữ liệu riêng (seed khác) | Số xe đến hạn đăng kiểm vượt năng lực xưởng |
| Lỗi dữ liệu | Rải trong 7 ngày gần D | Snapshot đến trễ (`available_at` > `ts`); thiếu SoC; `vehicle_id` không tồn tại trong `lenh_sua_chua`; một trạm thiếu dữ liệu summary theo giờ |
| Kịch bản cho chạy thật dài ngày | Mỗi lần gia hạn | Job gia hạn đặt thêm kịch bản vào ngày tương lai theo lịch dựng sẵn |

### 10. Job theo lịch (giờ Việt Nam)

| Job | Lịch | Việc |
|---|---|---|
| Job KPI | 06:00, 14:00, 22:00 | Ghi `kpi_snapshot` hai cấp |
| Trigger A05 | 06:05, 14:05, 22:05 | Sửa trong `triggers.yaml` để A05 chạy sau khi KPI đã ghi |
| Job summary | Mỗi giờ (phút 01) | `summary_tram_theo_gio`; `summary_cung_cau_ngay` khi hết ca |
| Job gia hạn | Mỗi ngày 00:30 | Simulator chạy tiếp từ `sim_state` để thêm một ngày ở cuối, giữ đủ 3 tháng tương lai |

### 11. Quy tắc sinh dữ liệu

Đã chốt. Mọi con số là **giả định cho mock**, đặt trong `sim_quy_tac_sinh.yaml` để tinh chỉnh.

**Nguyên tắc:** mọi bảng dùng chung một bộ **nguyên nhân gốc theo ngày**, sinh trước, để các bảng khớp nhau. Ví dụ, một ngày mưa lớn đồng thời làm tăng nhu cầu, giảm tốc độ chạy, tăng tài xế vắng, tăng va quẹt, và 1–3 tuần sau làm tăng sửa chữa hệ thống điện.

#### 11.0. Nguyên nhân gốc theo ngày

| Nguyên nhân | Cách sinh | Hiện trong dữ liệu? |
|---|---|---|
| Lịch | Ngày lễ theo lịch nghỉ chính thức; Tết Âm lịch tính bằng thư viện đổi âm–dương lịch | Có (`calendar.loai_ngay`) |
| Thời tiết Hà Nội | Theo khí hậu từng tháng: mùa mưa khoảng tháng 5–10 (mưa lớn, bão tập trung khoảng tháng 7–9), nắng nóng mùa hè, rét đậm khoảng tháng 12–1, nồm ẩm khoảng tháng 2–4 | **Không.** Chỉ ghi trong `scenario_manifest.json` cho eval (quyết định: agent tự suy luận theo mùa) |
| Sự kiện | 1–3 lần mỗi tháng, gắn với một khu vực | Có (`calendar.su_kien`) |
| Xu hướng dài hạn | Nhu cầu tăng dần theo năm (vài % mỗi quý) | Gián tiếp qua số liệu |

#### 11.1. Nhu cầu chuyến

| Yếu tố | Quy luật | Tham số gợi ý |
|---|---|---|
| Giờ trong ngày | Hai đỉnh 7–9h và 17–19h30; đỉnh phụ buổi trưa; thấp nhất 1–5h | Đêm khuya khoảng 10–15% giờ đỉnh |
| Loại điểm | Văn phòng; dân cư; đầu mối (ga, bến xe, sân bay); vui chơi. Mỗi loại một đường nhu cầu | Gán loại cho từng điểm |
| Thứ trong tuần | Sáng thứ Hai cao; tối thứ Sáu cao nhất; sáng cuối tuần thấp, tối cao | Hệ số 0,85–1,15 |
| Mùa | Hè giảm đi làm, tăng chuyến tới đầu mối; tháng cuối năm tăng dần | Hệ số tháng 0,9–1,1 |
| Tết Âm lịch | 2 tuần trước Tết tăng mạnh; mùng 1–3 giảm sâu; hồi phục trong 1–2 tuần | ×1,3–1,5 trước Tết; ×0,4–0,6 trong Tết |
| Mưa lớn | Nhu cầu tăng; tốc độ giảm nên mỗi xe chạy được ít chuyến hơn; yêu cầu thất bại tăng | Nhu cầu ×1,2–1,4; chuyến/xe/giờ ×0,7–0,8 |
| Nắng nóng, rét đậm | Tăng nhẹ giữa trưa hoặc sáng sớm | ×1,05–1,15 |
| Sự kiện | Tăng mạnh ở khu vực tổ chức, khung giờ tan | ×1,5–2 trong 2–3 giờ |
| Nhiễu | Poisson quanh kỳ vọng; giờ liền kề có tương quan | |

`so_chuyen_du_bao` chỉ gồm giờ, loại điểm, thứ, mùa và lễ; **không** gồm thời tiết. Vì vậy ngày thời tiết xấu có chênh lệch giữa dự báo và thực tế, giống thực tế vận hành.

#### 11.2. Cung tài xế

| Yếu tố | Quy luật |
|---|---|
| Ca | Ca đêm ít tài xế đăng ký nhất |
| Tỷ lệ vắng | Bình thường 3–8%; mưa bão 10–20%; sáng thứ Hai tăng nhẹ |
| Lễ Tết | Nhiều tài xế nghỉ đúng lúc nhu cầu cao; sau Tết quay lại chậm 3–7 ngày |

#### 11.3. Vận hành xe và pin

| Yếu tố | Quy luật |
|---|---|
| Km mỗi ngày | Theo số chuyến thực phục vụ; ngày mưa tắc ít km hơn nhưng chạy lâu hơn |
| Tiêu hao pin | Tăng 10–20% khi nắng nóng (điều hòa), rét (sưởi) và tắc đường; mùa hè đi sạc nhiều hơn |
| Pin xuống cấp | Tầm hoạt động giảm dần theo tuổi xe và số chu kỳ sạc (tính trong simulator) |

#### 11.4. Bảo dưỡng và hỏng hóc

| Yếu tố | Quy luật |
|---|---|
| Bảo dưỡng định kỳ | Theo mốc km của hãng và kiểm tra nội bộ 14 ngày; xe quá hạn thì tỷ lệ hỏng tăng |
| Tuổi xe và km | Xe mới hỏng lặt vặt ban đầu hơi cao, sau đó hỏng tăng theo km (lốp, phanh, treo) |
| Sau mùa mưa bão | 1–3 tuần sau đợt ngập: tăng hỏng điện, cảm biến, phanh gỉ, gạt mưa, thủng lốp; tạo đợt sửa chữa dồn khoảng tháng 9–10 |
| Mùa nóng | Tháng 5–8 tăng hỏng điều hòa |
| Nồm ẩm | Tháng 2–4 tăng lỗi điện do ẩm |
| Va quẹt | Tăng khi mưa, ban đêm, lễ Tết |
| Triệu hồi | Thỉnh thoảng một loạt xe cùng model vào xưởng trong một tuần |
| Phụ tùng | Lead time tăng dịp cuối năm và Tết; mã hay hỏng theo mùa dễ hết hàng |
| Xưởng | Giảm năng lực dịp lễ; không nhận xe ngày nghỉ |

#### 11.5. Pháp lý

| Yếu tố | Quy luật |
|---|---|
| Xe mua theo đợt | `ngay_khai_thac` theo lô lớn, nên hạn đăng kiểm và mốc bảo dưỡng đến theo cụm (nguồn tự nhiên cho K2) |
| Bảo hiểm | Gia hạn theo lô hợp đồng, cùng ngày cho cả lô |
| Trung tâm đăng kiểm | Quá tải trước Tết: thời gian xử lý dài hơn |

#### 11.6. Hạ tầng sạc

| Yếu tố | Quy luật |
|---|---|
| Lấp đầy theo giờ | Cao quanh giờ đổi ca (14h, 22h) và giờ nghỉ trưa; đêm sạc dài ở depot; mùa hè cao hơn |
| Hỏng cổng | Tăng khi mưa bão và nắng nóng |
| Đỗ quá giờ | Nhiều hơn giờ nghỉ trưa và ban đêm |

#### 11.7. Khoảng thời gian

13 tháng quá khứ + 3 tháng tương lai, job gia hạn giữ đủ 3 tháng. Thời tiết của phần tương lai là **giả lập theo khí hậu**, không phải dự báo; khi thời gian thật trôi tới, thời tiết thật có thể khác.

---

## Acceptance criteria

1. Role tool chỉ đọc được schema `api_*` của agent mình; truy vấn thẳng `raw` bị từ chối.
2. Với `frozen_at` bất kỳ, không view nào trả dòng có `available_at` > `frozen_at`, hay giá trị thực tế của giờ, ca hoặc mốc phiên sạc chưa kết thúc.
3. Cùng seed → cùng checksum của mọi bảng `raw`.
4. Ràng buộc nội tại: odometer không giảm; SoC chỉ tăng khi `DANG_SAC`; `so_chuyen_thuc_te ≤ xe khai thác được × chuyen_per_xe_gio`; mỗi `CHO_SAC`/`DANG_SAC` có phiên sạc tương ứng; lệnh `hoan_thanh` có `ts_hoan_thanh`.
5. Tại mốc `frozen_at` của từng kịch bản trong manifest, tool trả đúng tín hiệu ở mục 9.
6. Luôn còn ít nhất 3 tháng dữ liệu tương lai sau khi job gia hạn chạy.
7. Ở cấp khu vực, tổng các KPI số xe bằng tổng cấp điểm; tỷ lệ khớp với tỷ lệ tính lại từ dữ liệu gốc.
8. Ngày có thời tiết xấu hoặc sự kiện (theo sự thật ẩn trong manifest) được loại khỏi phép kiểm "ngày bình thường không phát sinh cảnh báo". Mọi ngày còn lại không phát sinh cảnh báo.
9. Các quy luật mục 11 kiểm được trên dữ liệu sinh ra: ví dụ đỉnh nhu cầu rơi vào 7–9h và 17–19h30; số lệnh sửa hệ thống điện trong 3 tuần sau ngày bão cao hơn trung bình.

## Verification

Dự kiến, chưa có runner:
- Test unit cho simulator (các ràng buộc ở tiêu chí 4) trên bộ nhỏ (6 điểm, 24 xe, khoảng 21 ngày).
- Test tích hợp: dựng database từ template (`pg_dump`), đặt `frozen_at` theo manifest, gọi 10 tool, so với golden file.
- Test phân quyền: đăng nhập bằng từng role tool, thử đọc `raw` và schema của agent khác.
- Test chống lộ tương lai: quét mọi view với vài `frozen_at` ngẫu nhiên.

## Điểm cần lưu ý

- Spec v3 mục 5.9 coi trạm là "cũ" khi không gửi trạng thái trong 1 giờ. `cong_sac_status_log` chỉ ghi khi đổi tình trạng, nên không đóng vai trò nhịp báo sống được. Đề xuất dùng `summary_tram_theo_gio` làm nhịp báo sống: thiếu dòng của giờ trước thì trạm bị coi là "cũ".
- Repo hiện dùng cả `so_khoang` và `cong_suat_xe_ngay`; spec v3 chỉ có C2 theo số xe nhận mỗi ngày. Giữ cả hai trường, chờ chốt ràng buộc.
- Seed đóng băng hiện có (`fixtures/seed/`) vẫn giữ cho test unit nhanh cho tới khi bộ nhỏ ở trên thay thế.

- **Thời tiết không có trong dữ liệu (đã chốt), nhưng cần lưu ý hai điểm:**
  - Nếu agent tra tin tức trên mạng để suy luận thời tiết, nó sẽ thấy **thời tiết thật** của ngày đó, có thể khác thời tiết giả lập đã sinh ra dữ liệu. Cách giảm lệch: với phần quá khứ, lấy thời tiết giả lập từ **dữ liệu thời tiết lịch sử thật** của Hà Nội (nguồn công khai), để tin tức khớp với dữ liệu. Phần tương lai vẫn là giả lập theo khí hậu.
  - Hiện chưa agent nào có tool tra cứu web (10 tool của spec v3 đều là tool fleet; policy `web.read` vẫn đang ở dạng draft). Muốn A01 tra tin tức thì phải thêm tool và policy tương ứng.

## Kết quả review

Chưa review.
