# DB mock đội xe Green SM (`fleet_mock`) — Spec 028, Spec 035 (bộ sinh của team AI, có dữ liệu tương lai)

DB PostgreSQL chứa **dữ liệu động tổng hợp** của Template `green_sm_fleet` (400 taxi điện, 12 điểm, 3 khu vực, 8 trạm,
60 cổng, 4 xưởng; lịch sử 395 ngày tới 29/09/2026 và **92 ngày tương lai** tới 30/12/2026; tình huống MVP lúc 29/09/2026
06:00 giờ VN; bốn đợt sự cố tương lai E1–E4). Dữ liệu tương lai (kể cả số thực tế) đã nằm sẵn trong bảng; view `api_*`
chỉ "nhả" phần hệ thống đã biết tới giờ của **đồng hồ mô phỏng**, nên agent kéo dữ liệu như từ một hệ thống ngoài đang
chạy. Snapshot KPI đầu mỗi ca 06:00, 14:00, 22:00. Agent đọc qua MCP server
[`tools/mcp_fleet_db`](../mcp_fleet_db/server.py) (connector `fleet-db`), mỗi miền đăng nhập DB bằng role riêng.

**13 danh mục ổn định** (điểm, lịch ngày, xe, model, lịch bảo dưỡng, xưởng, hồ sơ pháp lý, trạm, cổng, hệ số nhu cầu,
quy tắc cảnh báo, tham số mô phỏng, tiêu chí đánh giá) **không nằm trong DB này**: bộ sinh ghi chúng ra CSV, bản dùng là
Google Sheet trên Drive của org, agent đọc qua connector Google. Setup ghi CSV vào `.local/fleet_db/reference/` (verify
của team AI cần); không tự đưa lên Drive.

Không có dữ liệu công ty, tài xế hay khách hàng thật. Mật khẩu DB local sinh ngẫu nhiên lúc setup, chỉ nằm trong
`.local/fleet_db/credentials.env` (gitignored).

## Dựng DB (máy sạch)

```bash
npm run db:up                 # PostgreSQL docker local của repo (cổng 5433)
npm run fleet:db:setup        # sinh + kiểm tra SQLite, tạo database fleet_mock, nạp, user đăng nhập; ~15 phút
npm run fleet:db:verify       # kiểm tra SQLite của team AI + smoke test 002 + số dòng/digest + quyền + đồng hồ
```

- Setup chạy lại = **xóa và dựng lại từ đầu** (hỏi xác nhận; `-- --yes` để bỏ hỏi) và đổi mật khẩu user đăng nhập local
  (user là đối tượng cấp cluster: checkout khác dùng file credentials cũ phải chạy lại setup hoặc chép file mới). Có kết
  nối đang mở tới `fleet_mock` (ví dụ `mcp:fleet-db` đang chạy) thì setup/reset dừng và báo, không tự ngắt kết nối.
- Không tải file lớn: bộ sinh của team AI chạy lại tất định (seed 250929, một chuỗi ngẫu nhiên mỗi ngày). Setup: sinh
  SQLite (~740 MiB, `.local/fleet_db/green_sm_fleet_mock.sqlite`, đổi bằng `CAI_FLEET_DB_SQLITE_FILE`) + CSV danh mục
  (khoảng 3 phút) → chạy `verify_fleet_sqlite.py` của team AI (khoảng 10 phút; hỏng thì dừng, chưa đụng database) →
  xóa/tạo database, nạp (khoảng 1,5 phút; database ~820 MB). Cần khoảng 2 GB trống. SQLite giữ lại để verify chạy lại
  kiểm tra của team AI; `-- --drop-sqlite` (hoặc xóa file bất cứ lúc nào) thì verify dùng kết quả kiểm tra đã ghi lúc
  setup (`sim.dataset_info.sqlite_verify`).
- Showcase dùng lệnh riêng `npm run gsm:db:setup` để dựng slice gọn và dời ngày tình huống về hôm nay.
  `npm run dev:all` không tự seed hay khởi động GSM.
- Hai người chạy ra cùng dữ liệu: verify so số dòng + checksum từng bảng với [`expected_dataset.json`](expected_dataset.json).
  Team AI đổi bộ sinh → chạy setup rồi `npm run fleet:db:verify -- --write-expected`.
- `npm run fleet:db:reset` xóa database, user đăng nhập local và file credentials (hỏi xác nhận). Role nhóm NOLOGIN
  (`fleet_tool_*`, `fleet_sim`, `fleet_test`) là đối tượng cấp cluster nên được giữ lại.
- Slice cho test/máy yếu: `npm run fleet:db:setup -- --slice-from 2026-09-21 --slice-to 2026-10-14` (chỉ các ngày trong
  khoảng, vài giây; bằng chứng MVP/E1–E4 và kế hoạch sạc luôn có; KPI chỉ trong khoảng; tập con đúng của bộ đủ; không
  chạy kiểm tra SQLite của team AI, verify không so `expected_dataset.json`). Ngày đầu nằm giữa một đợt xe ngừng → lỗi.

Biến môi trường (đều có mặc định cho máy dev, ADR 007): `CAI_FLEET_DB_ADMIN_URL` (kết nối quản trị, mặc định cluster
docker local, database `postgres`), `CAI_FLEET_DB_NAME` (mặc định `fleet_mock`), `CAI_FLEET_DB_CREDENTIALS_FILE` (mặc
định `.local/fleet_db/credentials.env`), `CAI_FLEET_DB_REFERENCE_DIR` (mặc định `.local/fleet_db/reference`),
`CAI_FLEET_DB_SQLITE_FILE` (mặc định `.local/fleet_db/green_sm_fleet_mock.sqlite`),
`CAI_FLEET_DB_REFERENCE_SHIFTED_DIR` (CSV danh mục bản dời, mặc định `.local/fleet_db/reference-shifted`). Lệnh
`fleet:db:*` đọc biến từ shell, không đọc `.env`.

## Đồng hồ mô phỏng

```bash
npm run fleet:clock -- --status
npm run fleet:clock -- --freeze "2026-09-29 06:10"     # đóng băng (giờ Việt Nam), ngay sau tình huống MVP 06:00
npm run fleet:clock -- --speed 60 --from "2026-09-29 05:00"   # tua nhanh: 1 phút thật = 1 giờ mô phỏng
npm run fleet:clock -- --real                          # theo giờ thật (mặc định sau setup)
```

- Lưu ở `sim.clock_control` (`schema/010_platform_clock.sql`); `sim.sim_now()` theo `mode`.
- Trần: đồng hồ không vượt hết dữ liệu (`data_end` = 0:00 giờ VN sau ngày cuối đã nạp, bộ đủ: 31/12/2026 00:00).
  `--freeze`/`--from` quá mốc → lỗi. Real/tua nhanh chạy quá → đồng hồ dừng ở mốc đó; `--status` và mọi kết quả tool báo
  `quality_flag: clock_at_data_end`. Trong khoảng dữ liệu, chế độ real nhả dữ liệu "tương lai" theo giờ thật.
- Routine A05 (06:05/14:05/22:05, sau snapshot 06:00/14:00/22:00) theo giờ thật; khi tua nhanh, kích A05 bằng tay
  (trang Routine hoặc `npm run fleet:db:observe -- --trigger canh-bao-dau-ca-sang`).
- CLI đăng nhập bằng `fleet_login_test` (role `fleet_test`, role duy nhất được sửa đồng hồ).

## Dời ngày cho demo (tình huống MVP vào ngày demo)

```bash
npm run fleet:db:shift-to-today -- --dry-run           # in N, cột sẽ dời, file CSV sẽ ghi; không đổi gì
npm run fleet:db:shift-to-today -- --yes               # ngày tình huống = hôm nay (giờ VN)
npm run fleet:db:shift-to-today -- --to 2026-10-12 --yes
npm run fleet:db:shift-to-today -- --to 2026-09-29 --yes   # về đúng dữ liệu gốc của bộ sinh
```

- [`shift_dates.py`](shift_dates.py) dời **N ngày nguyên** (N = ngày đích − ngày tình huống hiện tại) trong một
  transaction. Ngày tình huống lưu ở `sim.dataset_shift` (`scenario_day`, `shifted_days` so với bộ sinh, `shifted_at`;
  script tạo bảng khi chưa có; chưa có = 29/09/2026). Chạy lại cùng ngày → không đổi DB. Chạy mỗi ngày demo.
- Cột dời (tìm từ pg_catalog): mọi cột `date`/`timestamp`/`timestamptz` của bảng trong `raw`, `derived`, `planning`
  (`ts`, `available_at`, `ngay`, `ts_*`, `as_of`, `due_at`, `latest_start`…) và cột tình huống của `sim`:
  `clock_control.data_end`, `frozen_at`, `anchor_sim` (đồng hồ frozen/accelerated vẫn ở cùng khoảnh khắc của tình huống,
  ví dụ 06:10 ngày tình huống), `dataset_info.first_day/last_day`. Giữ nguyên: `clock_control.anchor_wall` (giờ thật),
  `updated_at`, `dataset_info.loaded_at` (sổ sách), `dataset_info.sqlite_verify` (kết quả kiểm tra SQLite gốc, có ngày
  gốc như `background_days`), `dataset_info.digest`. Chế độ đồng hồ không đổi. Không có cột text/JSON nào của dữ liệu chứa
  ngày (đã quét slice); không có thứ trong tuần lưu trong DB; không có materialized view, partition hay trigger (script
  tự phát hiện: matview → REFRESH, trigger → từ chối).
- Mỗi bảng dữ liệu: bỏ index/khóa chính (khóa có cột thời gian, dời cả bảng sẽ đụng khóa của dòng chưa dời) → UPDATE →
  dựng lại đúng định nghĩa cũ → sau commit `VACUUM (ANALYZE)`. Cần khóa ACCESS EXCLUSIVE suốt transaction: lời gọi tool
  fleet-db trong lúc dời phải chờ (slice 24 ngày: ~4 s; bộ đủ ước tính 1–1,5 phút, chưa đo; quá `statement_timeout` 25 giây của MCP
  server → lời gọi tool lúc đó lỗi; **không dời khi đang demo**). Phiên khác giữ khóa quá `--lock-timeout` (mặc định
  10 s) → hủy, không đổi gì, in pid/app/trạng thái các phiên đó; script không ngắt kết nối của ai. UPDATE toàn bảng làm
  bảng phình khoảng gấp đôi lần dời đầu (VACUUM cho dùng lại chỗ ở lần sau): cần ~1 GB trống với bộ đủ.
- `fleet:db:verify` trên DB đã dời: in số ngày đã dời, tính số dòng/digest trên dữ liệu **dời ngược** về ngày gốc nên vẫn
  so được với lúc nạp và `expected_dataset.json`.
- CSV danh mục: script ghi bản dời (tổng số ngày so với bộ sinh) của CSV trong `CAI_FLEET_DB_REFERENCE_DIR` vào
  `CAI_FLEET_DB_REFERENCE_SHIFTED_DIR` (mặc định `.local/fleet_db/reference-shifted/`, cùng tên file): mọi ô dạng
  `YYYY-MM-DD[ HH:MM:SS]` dời N ngày, `thu` của lịch tính lại (1 = thứ Hai … 7 = Chủ nhật, như bộ sinh), `loai_ngay`
  giữ giá trị sinh ra (nhu cầu của bộ sinh tính theo loại ngày gốc). Ba file có ngày: `raw__calendar.csv` (`ngay`, `thu`),
  `raw__ho_so_phap_ly.csv` (`available_at`, `han_*`), `raw__vehicle_master.csv` (`ngay_khai_thac`; `nam_sx` giữ nguyên).
  Mười file còn lại không có ngày. Script in đường dẫn từng file: **tải đè lên Google Sheet cùng tên trên Drive** (thao tác
  tay; script không ghi Drive). Doc quy định/kế hoạch trên Drive vẫn ghi ví dụ ngày 29/09/2026, không dời. Template GSM
  giữ quy tắc "hôm nay = sim_now"; chỉ dẫn agent không giữ ngày ví dụ cụ thể (viết dạng placeholder).

### Tự dời mỗi ngày (cron)

```bash
npm run fleet:db:shift-cron                    # chạy dài: 03:30 giờ VN mỗi ngày tự `shift-to-today --yes`
npm run fleet:db:shift-cron -- --once          # chạy một lần rồi thoát (cho crontab/systemd timer)
npm run fleet:db:shift-cron -- --at 04:00 --retries 3
```

- [`shift_daily.py`](shift_daily.py) gọi `shift-to-today` (bên trên) vào giờ cấu hình: `--at HH:MM` hoặc
  `CAI_FLEET_DB_SHIFT_AT` (mặc định 03:30 giờ VN). Đã ở hôm nay → không đổi gì, chạy lại vô hại. Chọn giờ ngoài khung
  demo: dời cần khóa ACCESS EXCLUSIVE, lời gọi tool trong lúc dời có thể lỗi.
- npm script nạp `.env` (`--env-file`) nên chạy nền được mà không cần export biến (`fleet:db:*` khác chỉ đọc shell).
- Lỗi tạm thời (mất khóa, mất kết nối) thử lại tối đa `--retries` lần, cách nhau `--retry-delay` giây (mặc định 2 lần,
  300 s); `--once` hết lượt → thoát mã 1, cron dài thì chờ ghé kế tiếp.
- Sau mỗi lượt dời: ghi checklist các CSV cần tải đè lên Google Sheet cùng tên trên Drive vào
  `CAI_FLEET_DB_UPLOAD_CHECKLIST_FILE` (mặc định `.local/fleet_db/needs-drive-upload.json`; cron **không tự upload
  Drive**). Tổng dời = 0 (dữ liệu ở ngày gốc, CSV dời trùng bản gốc) → checklist tự xóa; tải đè xong thì xóa tay.

## Nhật ký gọi tool và tracing

MCP server ghi nhật ký gọi tool (JSONL `CAI_FLEET_DB_CALL_LOG`, mặc định `.local/observations/fleet_db_calls.jsonl`) để
`npm run fleet:db:observe` có args và kích thước kết quả. Theo [Spec 038](../../docs/specs/038-langsmith-tracing.md):

- `CAI_TRACING_ENABLED=false` (mặc định): nhật ký **bật** như trên; `CAI_FLEET_DB_CALL_LOG=off` tắt.
- `CAI_TRACING_ENABLED=true`: nhật ký **tự tắt** (không có kho trace cục bộ mới; chi tiết lời gọi tool chỉ đi tới
  LangSmith). Server in lý do lúc khởi động; `observe.py` ghi rõ trong `trace.md` rằng nhật ký tắt vì tracing đang bật,
  kèm link trace LangSmith khi có `CAI_TRACE_URL_TEMPLATE`.
- `npm run dev:all` chuyển `CAI_TRACING_ENABLED` (shell, không có thì `.env`) cho server; chạy riêng
  `npm run mcp:fleet-db` thì đặt biến này trong shell.

## Miền, view, role

| Miền (tool) | Role nhóm (NOLOGIN) | User đăng nhập local | View |
| --- | --- | --- | --- |
| `tinh_trang_xe` (A02) | `fleet_tool_a02` | `fleet_login_a02` | `api_tinh_trang_xe`: vehicle_status_log, vehicle_live_snapshot, bien_ban_giao_nhan, lenh_sua_chua, ton_kho_phu_tung, maintenance_due (+ view ảo `vehicle_status_asof` của MCP server: trạng thái mỗi xe tại mốc, không phải relation trong DB) |
| `ha_tang_sac` (A03) | `fleet_tool_a03` | `fleet_login_a03` | `api_ha_tang_sac`: cong_sac_status_log, phien_sac, summary_tram_theo_gio, planning_capacity |
| `nhu_cau_khu_vuc` (A04) | `fleet_tool_a04` | `fleet_login_a04` | `api_nhu_cau_khu_vuc`: nhu_cau_theo_gio, tai_xe_san_sang, ke_hoach_phan_bo, summary_cung_cau_ngay |
| `kpi` (A05) | `fleet_tool_a05` | `fleet_login_a05` | `api_noti_bot`: kpi_snapshot |
| — | `fleet_sim` | `fleet_login_sim` | (dành cho simulator/job sau này) ghi `raw`, `derived`, `planning` |
| — | `fleet_test` | `fleet_login_test` | CLI đồng hồ, kiểm thử: mọi `api_*`, sửa đồng hồ |

Không role tool nào có quyền trên bảng nguồn; view không bật `security_invoker`. Quy tắc nhả dữ liệu từng view: Spec 035
§3 và từ điển dữ liệu [`dictionary/`](dictionary/) (trả kèm `describe_<miền>`).

## File

| File | Nguồn | Ghi chú |
| --- | --- | --- |
| `generate_fleet_sqlite.py`, `fleet_schema.sql` | team AI | bộ sinh SQLite + CSV danh mục, **giữ nguyên**; bộ nạp luôn gọi `generate()` (slice: `daily_data` chỉ chạy ngày trong khoảng) |
| `verify_fleet_sqlite.py` | team AI | kiểm tra SQLite + CSV bộ đủ (tình huống 5.1/5.2, E1–E4 kích đủ R01–R08), **giữ nguyên**; setup/verify gọi |
| `schema/001_schema.sql` | platform | port bảng động của `fleet_schema.sql` v3 sang PostgreSQL (tên bảng/cột giữ nguyên), chú thích cột |
| `schema/010_platform_clock.sql` | platform | đồng hồ real/frozen/accelerated, `sim.clock_status()`, hàm giờ/ca |
| `schema/011_platform_access.sql` | platform | view `api_*` nhả theo đồng hồ, role/quyền, chú thích view, `sim.dataset_info` |
| `schema/002_smoke_test.sql` | platform | smoke test (transaction, ROLLBACK) |
| `load_postgres.py` | platform | setup/verify/reset; nạp SQLite → PostgreSQL **theo tên cột**, lệch bảng/cột → dừng và liệt kê |
| `clock.py` | platform | CLI đồng hồ |
| `shift_dates.py` | platform | `npm run fleet:db:shift-to-today`: dời ngày tình huống + CSV danh mục bản dời |
| `shift_daily.py` | platform | `npm run fleet:db:shift-cron`: cron dời ngày mỗi ngày + checklist CSV cần tải đè lên Drive |
| `observe.py` | platform | `npm run fleet:db:observe`: gửi câu hỏi/kích routine qua API, ghi trace vào `.local/observations/` (nhật ký gọi tool: xem dưới) |
| `dictionary/*.md` | platform (nháp cho team AI) | từ điển dữ liệu theo miền |
| `expected_dataset.json` | sinh bởi verify | số dòng + checksum bộ đủ |
| `docs/025-green-sm-fleet-mock-data.md` | team AI | bản Draft "Spec 025" cũ, **chỉ tham khảo** |

Khi nạp, thời gian trong SQLite là chuỗi UTC → `timestamptz`, riêng `derived.maintenance_due.due_at/latest_start` bộ sinh
ghi theo giờ VN nên nạp kèm `+07:00`; cờ 0/1 (`checklist_dat`, `can_defer`) → `boolean`.

## Connector `fleet-db`

`npm run mcp:fleet-db` (cổng 8768, bearer `CAI_LOCAL_DATA_MCP_SHARED_TOKEN`, chỉ loopback; chạy riêng cạnh
`dev:all`). Tool theo miền: `describe_<miền>(view)` và `export_<miền>(view, time_from, time_to, filters, columns, limit)`;
tool chỉ số (Spec 028, bổ sung 07/10/2026, JSON nhỏ vào context): `fleet_get_readiness(moc, moc_so_sanh, diem_id,
nhom_diem, theo_diem)` và `fleet_list_unready_vehicles(moc, trang_thai, trang_thai_con, diem_id, chi_tiet)` (miền tình trạng xe),
`fleet_get_station_metrics(moc, tu, station_id)` (hạ tầng sạc), `fleet_get_demand_fulfillment(ngay, ca, diem_id, nhom_diem, he_so,
theo_diem)` (nhu cầu khu vực); tool dashboard (Spec 067 §2, Spec 068 §8.2) `fleet_get_dashboard(ngay)` (miền kpi: JSON dữ liệu dashboard từ
snapshot KPI 06:00, vào context như tool chỉ số, thẻ Template `dashboard-doi-xe` vẽ từ đó)
— chi tiết ở docstring của [server](../mcp_fleet_db/server.py), [Spec 035](../../docs/specs/035-fleet-db-generator-v3.md)
và [platform core §27](../../docs/implementation/platform-core.md#27-db-mock-đội-xe-và-connector-fleet-db-spec-028).
