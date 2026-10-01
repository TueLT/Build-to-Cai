# SPEC 035 — DB mock đội xe và connector `fleet-db` theo bộ sinh v3 của team AI

- Trạng thái: **Draft (đã cài đặt, chờ Project Lead duyệt)**.
- Nhánh: chưa tạo.
- Nguồn (team AI, nguồn chuẩn, chép nguyên vào repo — chỉ đổi CRLF → LF): bộ sinh `generate_fleet_sqlite.py` v3 và
  `fleet_schema.sql` v3 (`PRAGMA user_version=3`) → `tools/fleet_db/`. Seed 250929, ngày cuối có dữ liệu quan sát
  END = 29/09/2026 (lịch sử END−395…END), dự báo END+1…END+7, 400 taxi, 12 điểm, 3 khu vực, 8 trạm, 60 cổng, 4 xưởng,
  quy tắc R01–R08; tình huống MVP cài lúc END 06:05 (giờ VN; mốc trước END−1 06:05). Dữ liệu động ghi vào SQLite, 13
  danh mục ổn định ghi ra CSV (`--reference-dir`).
- Quyết định nền: [Spec 028](028-fleet-mock-db-connector-and-sandbox-template.md) (DB mock, đồng hồ, connector theo miền),
  [Spec 032](032-green-sm-google-drive.md) (Template chỉ chứa cấu hình; nội dung ở Drive/connector; từ điển dữ liệu theo
  connector), ADR 007, ADR 010.
- Liên quan: Spec 034 (bố cục thư mục Google Drive của Template) — nơi đặt 13 danh mục ổn định dạng Google Sheet.

## Mục tiêu

1. `fleet_mock` và connector `fleet-db` dùng bộ sinh v3; mọi người dựng lại được cùng dữ liệu bằng một lệnh.
2. `fleet-db` chỉ phục vụ **dữ liệu động**; 13 danh mục ổn định là Google Sheet trên Drive của org, agent đọc qua
   connector Google (không qua `fleet-db`).
3. Giữ nguyên hành vi của Spec 028: dòng chỉ thấy khi tới thời điểm hệ thống biết (`available_at` ≤ đồng hồ mô phỏng hoặc
   quy tắc tương đương), ba chế độ đồng hồ real/frozen/accelerated, cô lập theo miền bằng role PostgreSQL.

## Ngoài phạm vi

- Sửa logic hoặc dữ liệu của bộ sinh (team AI). Điểm bất thường chỉ ghi nhận (§8).
- Đưa CSV danh mục lên Drive, bố cục thư mục, binding tool Google (Spec 034).
- Đưa file đọc từ Drive vào sandbox (hiện nội dung Drive vào context, không thành file của run) — ghi nhận ở §8.

## 1. Bộ sinh và nạp dữ liệu

- `tools/fleet_db/generate_fleet_sqlite.py`, `tools/fleet_db/fleet_schema.sql`: bản v3 của team AI, không sửa. Bộ nạp
  (`load_postgres.py`) chỉ bọc: bộ đủ gọi nguyên `generate(output, reference_dir)`.
- Bảng động v3 (SQLite `schema__bang` → PostgreSQL `schema.bang`, nạp **theo tên cột**, lệch bảng/cột → dừng và liệt kê):
  `raw.vehicle_status_log`, `raw.vehicle_live_snapshot`, `raw.bien_ban_giao_nhan`, `raw.ton_kho_phu_tung`,
  `raw.lenh_sua_chua`, `derived.maintenance_due`, `raw.cong_sac_status_log`, `raw.phien_sac`,
  `planning.charging_capacity`, `raw.nhu_cau_theo_gio`, `raw.tai_xe_san_sang`, `raw.ke_hoach_phan_bo`,
  `derived.kpi_snapshot`, `derived.summary_tram_theo_gio`, `derived.summary_cung_cau_ngay` (15 bảng; schema mới
  `planning`).
- **13 danh mục ổn định không nạp vào PostgreSQL.** Lý do: view `api_*__*` của v3 là SELECT thuần trên đúng một bảng động,
  không join danh mục; quy tắc nhả dữ liệu (§3) chỉ cần cột thời gian của chính bảng. Không cần bảng nội bộ. Bộ đủ chép CSV
  danh mục vào `.local/fleet_db/reference/` (gitignored, `CAI_FLEET_DB_REFERENCE_DIR`) để đối chiếu/tải lên Drive.
- Thời gian trong SQLite là chuỗi UTC → `timestamptz` (phiên nạp đặt `TimeZone = UTC`); cờ 0/1 (`checklist_dat`,
  `can_defer`) → `boolean`.
- Slice (`--slice-from/--slice-to`, test): bộ sinh v3 dùng **một** chuỗi ngẫu nhiên cho mọi ngày nên không bỏ qua ngày
  được. Bộ nạp gọi đúng các hàm của bộ sinh theo thứ tự của `generate()` (`reference_data`, `daily_data` từng ngày,
  `planning_data`, `inject_mvp_cases`), ngày ngoài khoảng ghi vào một DB giả không lưu gì → slice là **tập con đúng** của
  bộ đủ (đã đối chiếu từng dòng, §Kiểm chứng), luôn gồm dự báo và tình huống MVP. Vẫn phải chạy mọi ngày (khoảng 50
  giây) nên SQLite của slice được cache ở `.local/fleet_db/cache/` theo digest bộ sinh + khoảng ngày.
- Digest dữ liệu (số dòng + checksum từng bảng `raw`/`derived`/`planning`) so với `expected_dataset.json` (ghi lại bằng
  `fleet:db:verify -- --write-expected` sau khi đổi bộ sinh).

## 2. Schema PostgreSQL (platform)

v3 chỉ có schema SQLite, nên platform viết bản PostgreSQL:

| File | Nội dung |
| --- | --- |
| `schema/001_schema.sql` | Port bảng động v3: cùng tên bảng/cột, kiểu PostgreSQL, ràng buộc của v3, chú thích cột (data dictionary), index |
| `schema/010_platform_clock.sql` | `sim.clock_control` (real/frozen/accelerated, `data_end`), `sim.sim_now()`, `sim.clock_status()`, `sim.gio_ket_thuc`, `sim.ca_ket_thuc` |
| `schema/011_platform_access.sql` | View `api_<miền>.<bảng>` + quy tắc nhả dữ liệu, role nhóm và quyền, chép chú thích bảng/cột sang view, `sim.dataset_info` |
| `schema/002_smoke_test.sql` | Smoke test trong transaction (ROLLBACK): mọi quy tắc nhả dữ liệu, trần `data_end`, ràng buộc, phân quyền theo miền, quyền sửa đồng hồ |

So với Spec 028: bỏ `sim.sim_clock`/`sim.sim_state` của schema cũ (đồng hồ chỉ còn `sim.clock_control`); bỏ schema
`api_shared`, thêm `api_noti_bot`.

## 3. View và quy tắc nhả dữ liệu

Tên view = tên view của `fleet_schema.sql` v3 (`api_<miền>__<bảng>` → `api_<miền>.<bảng>`), cùng cột. `sim_now` = đồng hồ
mô phỏng.

| View | Nhả dữ liệu |
| --- | --- |
| `api_tinh_trang_xe.vehicle_status_log`, `.vehicle_live_snapshot` | `available_at` ≤ sim_now (cột `available_at` không xuất, như v3) |
| `api_tinh_trang_xe.bien_ban_giao_nhan` | Dòng hiện từ `ts_du_kien`; `ts_thuc_te` hiện khi ≤ sim_now; `checklist_dat`, `loi_phat_hien` ẩn khi `ts_thuc_te` > sim_now |
| `api_tinh_trang_xe.lenh_sua_chua`, `.ton_kho_phu_tung` | Mỗi khóa lấy phiên bản mới nhất có `available_at` ≤ sim_now (`cap_nhat_luc`) |
| `api_tinh_trang_xe.maintenance_due` | `as_of` ≤ sim_now |
| `api_ha_tang_sac.cong_sac_status_log` | `available_at` ≤ sim_now |
| `api_ha_tang_sac.phien_sac` | `ts_den` ≤ sim_now; `ts_bat_dau`/`ts_ket_thuc`/`ts_roi_tram` ẩn khi > sim_now; `kwh` ẩn tới `ts_ket_thuc` |
| `api_ha_tang_sac.summary_tram_theo_gio` | Giờ đã kết thúc (`ngay` + `gio` + 1 giờ ≤ sim_now) |
| `api_ha_tang_sac.planning_capacity` | Kế hoạch biết trước: luôn thấy |
| `api_nhu_cau_khu_vuc.nhu_cau_theo_gio` | Dự báo luôn thấy; số thực tế/thất bại khi giờ kết thúc |
| `api_nhu_cau_khu_vuc.tai_xe_san_sang` | Số đăng ký luôn thấy; số thực tế khi ca kết thúc |
| `api_nhu_cau_khu_vuc.ke_hoach_phan_bo` | Tĩnh |
| `api_nhu_cau_khu_vuc.summary_cung_cau_ngay` | `so_xe_can` luôn thấy (v3 có dòng cho ngày dự báo); số thực tế và `ty_le_dap_ung` khi ca kết thúc (Spec 028: cả dòng chỉ hiện khi ca kết thúc) |
| `api_noti_bot.kpi_snapshot` | `ts` ≤ sim_now |

Bảng không có `available_at` (biên bản, phiên sạc, kế hoạch, nhu cầu, tài xế, summary) dùng cột thời gian nghiệp vụ như
trên — đây là lựa chọn của platform, team AI xác nhận.

## 4. Miền, role, tool

| Miền (tool) | Agent | Role PostgreSQL | View |
| --- | --- | --- | --- |
| `tinh_trang_xe` (`describe_/export_tinh_trang_xe`) | A02 | `fleet_tool_a02` | `vehicle_status_log`, `vehicle_live_snapshot`, `bien_ban_giao_nhan`, `lenh_sua_chua`, `ton_kho_phu_tung`, `maintenance_due` |
| `ha_tang_sac` (`describe_/export_ha_tang_sac`) | A03 | `fleet_tool_a03` | `cong_sac_status_log`, `phien_sac`, `summary_tram_theo_gio`, `planning_capacity` |
| `nhu_cau_khu_vuc` (`describe_/export_nhu_cau_khu_vuc`) | A04 | `fleet_tool_a04` | `nhu_cau_theo_gio`, `tai_xe_san_sang`, `ke_hoach_phan_bo`, `summary_cung_cau_ngay` |
| `kpi` (`describe_/export_kpi`) | A05 | `fleet_tool_a05` | `kpi_snapshot` (schema `api_noti_bot` theo tên v3) |

- Nhóm miền giữ như Spec 028 và khớp tiền tố view của v3; miền `kpi` giữ tên tool cũ để không đổi binding, schema theo v3.
- **Bỏ miền `shared`** (`describe_/export_shared`, role `fleet_tool_shared`): geo và calendar nay là Sheet trên Drive. Bỏ
  role `fleet_tool_scenario` (không dùng từ Spec 028). Setup/reset xóa user đăng nhập cũ `fleet_login_shared`,
  `fleet_login_scenario` nếu còn. Role còn lại: `fleet_tool_a02..a05`, `fleet_sim`, `fleet_test`.
- Ở mức DB, A02–A04 không còn đọc được `kpi_snapshot` (Spec 028 cấp cả `api_shared` cho ba role này).
- Server (`tools/mcp_fleet_db/server.py`) giữ nguyên giao thức: bearer `CAI_FLEET_DB_MCP_SHARED_TOKEN`, cổng 8768,
  `describe_<miền>` kèm từ điển dữ liệu (`tools/fleet_db/dictionary/<miền>.md`, viết lại theo v3, nêu tên Sheet danh mục
  liên quan), `export_<miền>` CSV + `structuredContent`.

## 5. Đồng hồ

- Ba chế độ giữ nguyên (`npm run fleet:clock`). `data_end` = 0:00 giờ VN sau ngày cuối có dữ liệu quan sát (bộ đủ:
  30/09/2026 00:00). Dự báo/kế hoạch các ngày sau vẫn thấy (luôn nhả). Giờ thật đã qua `data_end` → chế độ real dừng ở
  `data_end`, báo `quality_flag: clock_at_data_end`.
- Quan sát tình huống MVP: đóng băng ngay sau 06:05 ngày 29/09 (ví dụ `--freeze "2026-09-29 06:10"`).

## 6. Template `green_sm_fleet` (chỉ phần fleet-db)

- `tools.yaml`: bỏ `describe_shared`/`export_shared`; mô tả tool theo view v3.
- `agents/*.yaml`: A02–A04 bỏ hai tool trên; prompt nói danh mục ổn định đọc ở Sheet trên Drive (không nêu id tool Drive).
  A05: quy tắc cảnh báo lấy từ Sheet `raw__quy_tac_canh_bao`.
- Skill: nguồn dữ liệu theo view v3 + Sheet danh mục; `danh-gia-canh-bao` đọc quy tắc R01–R08 từ Sheet thay vì bảng chép
  cứng (cách hiểu cột `so_voi_tb_7_ngay`, `giam_hon`/`tang_hon`, `bien_do_toi_thieu`, `nhac_lai_sau_ca` là bản nháp, team
  AI xác nhận).
- Phần Drive (corpus, binding Google, `allowed_folders`, `.env.example` GSM_DRIVE_*) thuộc Spec 034, không sửa ở đây.

## 7. Acceptance criteria

1. `npm run fleet:db:setup` + `npm run fleet:db:verify` trên PostgreSQL local đạt; digest khớp `expected_dataset.json`.
2. Slice là tập con đúng của bộ đủ; hai lần dựng cùng slice cùng digest.
3. Mỗi quy tắc nhả dữ liệu ở §3 đúng theo đồng hồ (002 + test integration); real/frozen/accelerated hoạt động.
4. Role miền đọc được view của mình, bị PostgreSQL từ chối ở view miền khác và bảng nguồn.
5. MCP server chạy thật: `describe_`/`export_` của 4 miền trả dữ liệu với token chia sẻ.
6. Template validate được với server fleet-db đang chạy; test unit/integration liên quan xanh.

## 8. Ghi nhận cho team AI / Project Lead (không sửa bộ sinh)

- Tình huống MVP cài lúc END 06:05 nhưng `daily_data` vẫn sinh cả ngày END: log trạng thái thường tiếp tục sau 06:05
  (ví dụ xe cài SUA_CHUA lúc 06:05 có dòng DANG_CHAY lúc 07:00), nên tình huống chỉ nhất quán trong khoảng ngắn sau 06:05.
- Phiên sạc MVP ở trạm có hàng chờ: xe đến 05:00–05:04, bắt đầu sạc 07:00–07:10 (chờ khoảng 120–130 phút theo mốc thời
  gian), trong khi biến `wait` của bộ sinh là 40–50 phút và summary giờ 6 của trạm ghi `phut_cho_tb = 45`.
- `derived.maintenance_due.due_at`/`latest_start` được bộ sinh ghi dạng `"YYYY-MM-DD 18:00:00"`/`"… 14:00:00"` (không qua
  hàm `utc()`); bộ nạp hiểu là UTC như mọi thời gian khác của bộ sinh (→ 01:00/21:00 giờ VN). Có thể ý định là giờ VN.
- `kpi_snapshot` chỉ có 8 snapshot 06:05 (END−7…END), không có 14:00/22:00; routine A05 14:05/22:05 thấy lại snapshot
  06:05.
- `raw__ho_so_phap_ly` có `available_at` (nhiều phiên bản) nhưng là danh mục trên Drive: không còn nhả theo đồng hồ; agent
  phải tự lọc `available_at` ≤ `sim_now`. Tình huống hết đăng kiểm MVP nằm trong Sheet này (phiên bản END 06:05).
- Nội dung đọc từ Drive vào context, không thành file trong sandbox: danh mục lớn (xe 400 dòng, hồ sơ pháp lý 1.321
  dòng) khó dùng trong pandas. Skill đã tránh phụ thuộc (phạm vi theo `diem_id` của log); cần quyết định nếu muốn đưa
  Sheet vào sandbox.

## Kiểm chứng

| Lệnh | Kết quả |
| --- | --- |
| `npm run fleet:db:setup -- --yes` (bộ đủ, thay `fleet_mock` cũ) | 148 giây (sinh 96 giây, nạp 44 giây, ANALYZE + digest 7 giây); SQLite tạm 585 MiB; 5.159.865 dòng; database 648 MB; digest `160e310f0e64850a90079aa757b5ebf9f28dfee41b629b6af5de229a74eb5c0f`; 13 CSV danh mục chép vào `.local/fleet_db/reference/`; xóa user cũ `fleet_login_shared`, `fleet_login_scenario` |
| `npm run fleet:db:verify -- --write-expected` rồi `npm run fleet:db:verify` | 002 đạt 11/11 thông báo; digest khớp `expected_dataset.json`; thử quyền 4 role tool đạt; VERIFY ĐẠT |
| Slice 21–29/09/2026 đối chiếu bộ đủ (SQLite, `EXCEPT` từng bảng) | 15/15 bảng: mọi dòng của slice có trong bộ đủ; mọi dòng log trạng thái của bộ đủ trong khoảng có trong slice |
| `npm run mcp:fleet-db` (token tạm, đồng hồ đóng băng 29/09/2026 06:10) + gọi qua client MCP của cAI | 8 tool; `describe_` 4 miền trả `sim_now`, số dòng thấy được, từ điển; `export_` 15 view không lỗi (ví dụ 25 phiên sạc MVP đang xếp hàng ở trạm có cổng lỗi, 42 dòng bảo dưỡng đến hạn, 960 dòng KPI); `export_kpi(view=phien_sac)` bị từ chối. Server đã dừng |
| `template.cli validate templates/green_sm_fleet` (fleet-db đang chạy) | Chỉ lỗi thiếu `CAI_GOOGLE_MCP_SHARED_TOKEN` cho 49 tool Google (server Google không chạy trong phiên này); không lỗi nào của fleet-db. Validate đầy đủ với server Google giả: `tests/unit/test_green_sm_template.py` |
| `npm run test:api` | 1138 passed, 3 skipped |
| `npm run test:db` (DB test riêng) | 454 passed |

Chưa chạy: `npm test`, `npm run build`, `npm run test:e2e` (không đổi web/contract); chưa quan sát với model thật.
