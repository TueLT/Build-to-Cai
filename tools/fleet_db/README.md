# DB mock đội xe Green SM (`fleet_mock`) — Spec 028

DB PostgreSQL chứa **dữ liệu tổng hợp** của Template `green_sm_fleet` (400 taxi điện, 12 điểm, 3 khu vực, 8 trạm, 60
cổng; mốc 29/09/2026, D−395…D+92). Dữ liệu tương lai đã nằm sẵn trong bảng `raw`; view `api_*` chỉ "nhả" phần đã xảy
ra tới giờ của **đồng hồ mô phỏng**, nên agent kéo dữ liệu như từ một hệ thống ngoài đang chạy. Agent đọc qua MCP server
[`tools/mcp_fleet_db`](../mcp_fleet_db/server.py) (connector `fleet-db`), mỗi miền đăng nhập DB bằng role riêng.

Không có dữ liệu công ty, tài xế hay khách hàng thật. Mật khẩu DB local sinh ngẫu nhiên lúc setup, chỉ nằm trong
`.local/fleet_db/credentials.env` (gitignored).

## Dựng DB (máy sạch)

```bash
npm run db:up                 # PostgreSQL docker local của repo (cổng 5433)
npm run fleet:db:setup        # tạo database fleet_mock, schema, dữ liệu, user đăng nhập; ~4–5 phút
npm run fleet:db:verify       # smoke test 002 + số dòng/digest + thử quyền + trạng thái đồng hồ (~10 giây)
```

- Setup chạy lại = **xóa và dựng lại từ đầu** (hỏi xác nhận; `-- --yes` để bỏ hỏi). Có kết nối đang mở tới `fleet_mock`
  (ví dụ `mcp:fleet-db` đang chạy) thì setup/reset dừng và báo, không tự ngắt kết nối.
- Không tải file lớn: bộ sinh của team AI chạy lại tất định (seed 250929), sinh SQLite tạm (~752 MiB, xóa sau khi nạp)
  rồi nạp vào PostgreSQL. Kết quả đo trên máy dev (30/09/2026): sinh SQLite 122 giây, nạp 133 giây, ANALYZE + digest
  10 giây, tổng 4 phút 28 giây; database 773 MB; 6.462.886 dòng raw/derived.
- Hai người chạy ra cùng dữ liệu: verify so số dòng + checksum từng bảng với [`expected_dataset.json`](expected_dataset.json)
  (digest tổng `9be18449…2005`). Team AI đổi bộ sinh → chạy setup rồi `npm run fleet:db:verify -- --write-expected`.
- `npm run fleet:db:reset` xóa database, user đăng nhập local và file credentials (hỏi xác nhận). Role nhóm NOLOGIN
  (`fleet_tool_*`, `fleet_sim`, `fleet_test`) là đối tượng cấp cluster nên được giữ lại.
- Slice cho test/máy yếu: `npm run fleet:db:setup -- --slice-from 2026-09-21 --slice-to 2026-09-29` (tập con đúng của bộ
  đủ; verify không so `expected_dataset.json`).

Biến môi trường (đều có mặc định cho máy dev, ADR 007): `CAI_FLEET_DB_ADMIN_URL` (kết nối quản trị, mặc định cluster
docker local, database `postgres`), `CAI_FLEET_DB_NAME` (mặc định `fleet_mock`), `CAI_FLEET_DB_CREDENTIALS_FILE` (mặc
định `.local/fleet_db/credentials.env`). Lệnh `fleet:db:*` đọc biến từ shell, không đọc `.env`.

## Đồng hồ mô phỏng

```bash
npm run fleet:clock -- --status
npm run fleet:clock -- --freeze "2026-09-29 06:00"     # đóng băng (giờ Việt Nam)
npm run fleet:clock -- --speed 60 --from "2026-09-29 05:00"   # tua nhanh: 1 phút thật = 1 giờ mô phỏng
npm run fleet:clock -- --real                          # theo giờ thật (mặc định sau setup)
```

- Lưu ở `sim.clock_control` (`schema/010_platform_clock.sql`); `sim.sim_now()` được định nghĩa lại: `sim.sim_clock.frozen_at`
  của team AI (mốc test) vẫn ưu tiên nếu có; không thì theo `mode`. CLI đổi đồng hồ thì xóa `sim_clock.frozen_at`.
- Trần: đồng hồ không vượt hết dữ liệu (0:00 giờ VN sau ngày cuối của `calendar`, D+92). `--freeze`/`--from` quá mốc →
  lỗi. Real/tua nhanh chạy quá → đồng hồ dừng ở mốc đó; `--status` và mọi kết quả tool báo `quality_flag:
  clock_at_data_end`.
- Routine A05 (06:05/14:05/22:05) theo giờ thật; khi tua nhanh, kích A05 bằng tay (trang Routine hoặc
  `npm run fleet:db:observe -- --trigger canh-bao-dau-ca-sang`).
- CLI đăng nhập bằng `fleet_login_test` (role `fleet_test`, role duy nhất được sửa đồng hồ).

## Role và user đăng nhập

| Role nhóm (NOLOGIN) | User đăng nhập local | Dùng cho | Đọc |
| --- | --- | --- | --- |
| `fleet_tool_a02` | `fleet_login_a02` | tool miền `tinh_trang_xe` | `api_tinh_trang_xe`, `api_shared` |
| `fleet_tool_a03` | `fleet_login_a03` | tool miền `ha_tang_sac` | `api_ha_tang_sac`, `api_shared` |
| `fleet_tool_a04` | `fleet_login_a04` | tool miền `nhu_cau_khu_vuc` | `api_nhu_cau_khu_vuc`, `api_shared` |
| `fleet_tool_a05` | `fleet_login_a05` | tool miền `kpi` | chỉ `api_shared.kpi_snapshot` |
| `fleet_tool_shared` (platform, `011`) | `fleet_login_shared` | tool miền `shared` | chỉ `api_shared.geo`, `api_shared.calendar` |
| `fleet_tool_scenario` | `fleet_login_scenario` | (chưa dùng: không còn `run_scenario`) | mọi `api_*` |
| `fleet_sim` | `fleet_login_sim` | (dành cho simulator/job sau này) | ghi `raw`, `derived` |
| `fleet_test` | `fleet_login_test` | CLI đồng hồ, kiểm thử | mọi `api_*`, sửa đồng hồ |

Không role tool nào có quyền trên `raw`; view không bật `security_invoker` (quy tắc của team AI). Lưu ý: 001 cấp
`SELECT ON ALL TABLES IN SCHEMA api_shared` cho A02–A04 nên ở mức DB ba role này đọc được cả `kpi_snapshot`; server
chỉ mở `kpi_snapshot` qua miền `kpi` (role A05).

## File

| File | Nguồn | Ghi chú |
| --- | --- | --- |
| `schema/001_schema.sql`, `schema/002_smoke_test.sql` | team AI | **giữ nguyên nội dung** (đường dẫn `tools/mcp_fleet/db/` trong chú thích là bố cục đề xuất cũ) |
| `generate_fleet_sqlite.py`, `fleet_schema.sql` | team AI | bộ sinh SQLite, giữ nguyên; bộ nạp gọi `generate()` (bộ đủ) hoặc `static_data`/`daily_data` (slice) |
| `schema/010_platform_clock.sql` | platform | đồng hồ real/frozen/accelerated, `sim.clock_status()` |
| `schema/011_platform_access.sql` | platform | role `fleet_tool_shared`, chú thích cột cho view `api_*` (từ bảng nguồn), `sim.dataset_info` |
| `load_postgres.py` | platform | setup/verify/reset; nạp SQLite → PostgreSQL **theo tên cột**, lệch bảng/cột → dừng và liệt kê |
| `clock.py` | platform | CLI đồng hồ |
| `observe.py` | platform | `npm run fleet:db:observe`: gửi câu hỏi/kích routine qua API, ghi trace (cây run, giao việc, lời gọi fleet-db, code + output sandbox) vào `.local/observations/` |
| `expected_dataset.json` | sinh bởi verify | số dòng + checksum bộ đủ |
| `docs/025-green-sm-fleet-mock-data.md` | team AI | bản Draft "Spec 025" của team AI, **chỉ tham khảo** (số 025 đã dùng cho spec khác; quyết định hiện hành ở Spec 028) |

Khi nạp, thời gian trong SQLite là chuỗi UTC → `timestamptz`; `ngay_lam_viec` dạng `[1,…]` → `smallint[]`;
`sim__sim_clock.id` 1 → `true`. Lần đối chiếu 30/09/2026: bộ sinh và 001 khớp tên bảng/cột (22 bảng raw/derived + 2
bảng sim), nạp đủ không vi phạm ràng buộc nào của 001.

## Connector `fleet-db`

`npm run mcp:fleet-db` (cổng 8768, bearer `CAI_FLEET_DB_MCP_SHARED_TOKEN`, chỉ loopback; `dev:all` tự chạy khi có
token). Tool theo miền: `describe_<miền>(view)` và `export_<miền>(view, time_from, time_to, filters, columns, limit)`
— chi tiết ở docstring của [server](../mcp_fleet_db/server.py) và [platform core §27](../../docs/implementation/platform-core.md#27-db-mock-đội-xe-và-connector-fleet-db-spec-028).
