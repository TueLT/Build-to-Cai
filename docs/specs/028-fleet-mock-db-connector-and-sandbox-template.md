# SPEC 028 — Connector mock DB đội xe (Postgres, dữ liệu nhả theo thời gian) và Template Green SM dùng sandbox

> Tên tool đổi theo [Spec 063](063-tools-skills-naming-and-capabilities.md): tool fleet-db → `fleet_<verb>_<miền>` (vd `export_tinh_trang_xe` → `fleet_export_vehicles`, `chi_so_san_sang_xe` → `fleet_get_readiness`); skill `chi-so-*` → `computing-*-metrics`.

- Trạng thái: **Approved (thiết kế)** — 30/09/2026. Project Lead chọn: kéo dữ liệu (pull) qua tool; DB mock để cả team dựng và thử giống nhau; đồng hồ có chế độ thật, đóng băng và tua nhanh; chuyển Template Green SM từ 9 tool chỉ số sang **export dữ liệu + sandbox** (Spec 024); **bỏ** MCP server fleet cũ.
- Bổ sung 07/10/2026 (tool chỉ số): **Draft, chờ Project Lead duyệt** — mục cuối "Tool chỉ số (bổ sung 07/10/2026)".
- Nhánh: chưa tạo.
- Tài liệu của team AI (tham khảo, không đưa nguyên vào repo nếu trùng số): "Spec 025 — Mock data Green SM Fleet trên PostgreSQL" (Draft), `001_schema.sql`, `002_smoke_test.sql`, `HUONG_DAN.md`, bộ sinh SQLite `generate_fleet_sqlite.py` (seed 250929, mốc 29/09/2026, D−395…D+92, 400 taxi, 12 điểm, 8 trạm, 60 cổng; bảng `derived` tính sẵn kèm thời điểm công bố).
- Quyết định nền: [Spec 024](024-agent-code-sandbox.md) (sandbox, `result: file`), [Spec 016](016-google-workspace-mcp-and-connector-directory.md) (danh mục connector), spec v3 Green SM của team AI (cô lập dữ liệu theo agent), ADR 007.

## Mục tiêu

1. Ai trong team cũng dựng được **cùng một** DB mock bằng một lệnh, không cần tải file lớn.
2. Agent **kéo** dữ liệu tới thời điểm hiện tại của đồng hồ mô phỏng; dữ liệu mới "đến" khi đồng hồ chạy — mô phỏng connector ngoài liên tục có dữ liệu.
3. Template Green SM tính số trong sandbox trên dữ liệu export, giữ cô lập dữ liệu theo agent (A02 chỉ thấy miền của A02…).

## Ngoài phạm vi

- Đẩy sự kiện vào cAI (push/webhook trigger agent) — spec riêng nếu cần.
- Simulator sinh dữ liệu vượt D+92 / job gia hạn; job KPI chạy theo lịch (dữ liệu `derived` đã tính sẵn).
- Kết nối hệ thống thật của Green SM (D02).
- Routine A05 theo giờ **mô phỏng** khi tua nhanh (routine vẫn theo giờ thật; tua nhanh thì kích A05 bằng tay).

## 1. DB mock `fleet_mock`

- Thư mục `tools/fleet_db/`: `schema/001_schema.sql` + `schema/002_smoke_test.sql` (của team AI, giữ nguyên nội dung), `generate_fleet_sqlite.py` + `fleet_schema.sql` (bộ sinh của team AI), `load_postgres.py` (sinh SQLite tạm rồi nạp vào Postgres theo tên cột, báo lỗi rõ nếu schema hai bên lệch), `clock.py`, README tiếng Việt.
- DB riêng `fleet_mock` trên cluster docker local hiện có (không dùng DB platform). Role của team AI (`fleet_tool_a02`, `_a03`, `_a04`, `_a05`, `fleet_tool_scenario`, `fleet_sim`, `fleet_test`) + user đăng nhập local cho từng role (mật khẩu local sinh ngẫu nhiên, ghi `.local/fleet_db/credentials.env`, gitignored).
- Lệnh: `npm run fleet:db:setup` (tạo DB, chạy 001, nạp dữ liệu, tạo user; chạy lại = làm lại từ đầu, có xác nhận), `npm run fleet:db:verify` (002 + kiểm số dòng), `npm run fleet:db:reset`.
- Giữ quy tắc của team AI: không `security_invoker`, tool không có quyền trên `raw`, múi giờ `Asia/Ho_Chi_Minh`.

## 2. Đồng hồ mô phỏng

- Thêm lớp điều khiển đồng hồ của platform (file SQL riêng `tools/fleet_db/schema/010_platform_clock.sql`, không sửa 001): `sim.clock_control` với `mode = real | frozen | accelerated`, `frozen_at`, `anchor_sim`, `anchor_wall`, `speed`. `sim.now` định nghĩa lại: real → giờ hiện tại; frozen → `frozen_at`; accelerated → `anchor_sim + (now() − anchor_wall) × speed`.
- CLI `npm run fleet:clock -- --real | --freeze "2026-09-29 06:00" | --speed 60 [--from "…"] | --status` (giờ Việt Nam ở CLI, lưu timestamptz).
- Trần: đồng hồ không vượt D+92 (báo `quality_flag`/lỗi rõ khi vượt).

## 3. Connector `fleet-db` (MCP server mới)

- `tools/mcp_fleet_db/`: MCP server streamable HTTP, bearer chia sẻ `CAI_FLEET_DB_MCP_SHARED_TOKEN`, loopback, cổng 8768; mục `fleet-db` trong danh mục connector local (tier R). Kết nối DB bằng **user theo tool** (tool của miền nào dùng role miền đó) — cô lập do Postgres bảo đảm, không chỉ do prompt.
- Tool (mọi tool chỉ đọc view `api_*`):
  - `describe_<miền>()` — danh sách view của miền: cột, kiểu, ý nghĩa (comment), cột thời gian, số dòng tới `sim.now`, `sim_now` hiện tại.
  - `export_<miền>(view, time_from, time_to, filters, columns, limit)` — xuất CSV, dùng với `result: file`; `filters` là chuỗi JSON dạng `{"diem_id": ["D01"], …}` (so sánh bằng/nằm trong, không SQL tự do); bảng lớn bắt buộc khung thời gian; trần dòng/kích thước theo `CAI_SANDBOX_MAX_FILE_BYTES`, vượt → cắt + `truncated` và gợi ý thu hẹp.
  - Miền: `tinh_trang_xe` (role a02), `ha_tang_sac` (a03), `nhu_cau_khu_vuc` (a04), `kpi` (a05, chỉ `api_shared.kpi_snapshot`), `shared` (geo, calendar — mọi agent).
- Payload kèm `sim_now`, `data_as_of`, `rows`, `truncated`, cột thời gian đã lọc — để agent nêu mốc dữ liệu.

## 4. Template `green_sm_fleet` (đổi sang export + sandbox)

- `tools.yaml`: bỏ 9 tool fleet; thêm tool `fleet-db` theo miền (`result: file` cho `export_*`) + `code_sandbox`.
- A02/A03/A04: `describe_` + `export_` của miền mình + `shared` + `code_sandbox`. A05: `export_kpi` + `code_sandbox`. **A01: không có export** (không thấy dữ liệu thô, giữ spec v3); có `code_sandbox` để tổng hợp/so sánh số từ kết quả con.
- Skill: định nghĩa chỉ số (tỷ lệ sẵn sàng, thứ tự ưu tiên trạng thái, phân rã nguyên nhân tổng 100%, tỷ lệ đáp ứng, quy tắc cảnh báo + cooldown) kèm pandas mẫu; A05 tự đánh giá quy tắc cảnh báo trong sandbox. Corpus: từ điển dữ liệu theo miền (view, cột, cột thời gian, thời điểm công bố).
- Prompt: export đúng khung cần, tính trong sandbox, nêu công thức + `sim_now`/`data_as_of`, cite `sandbox:`; số thăm dò không coi là chính thức khi thiếu dữ liệu.
- `triggers.yaml`: A05 lúc 06:05 / 14:05 / 22:05; bỏ ghi chú "mock data đứng yên 28/12".
- Bản nháp skill/corpus/prompt để team AI tinh chỉnh; ghi rõ spec v3 nguyên tắc 5–6 và §3 (9 tool) cần team AI sửa theo mô hình mới.

## 5. Bỏ MCP server fleet cũ

Xóa `tools/mcp_fleet/` (server, sync, drive_source, KPI job, observe, fixture seed), npm script `mcp:fleet`, `fleet:sync`, `fleet:kpi`, `fleet:observe`, mục `fleet` trong danh mục và `start-all.mjs`, biến env liên quan, test liên quan. Giữ công cụ quan sát (observe) nếu còn dùng được với template mới — chuyển sang `tools/fleet_db/observe.py`.

## Acceptance criteria

1. Máy sạch: `npm run db:up && npm run fleet:db:setup && npm run fleet:db:verify` thành công; hai người chạy ra cùng số dòng/digest dữ liệu.
2. Đồng hồ: frozen ở một mốc → export trả đúng dữ liệu tới mốc đó (số thực tế của giờ chưa kết thúc là rỗng); accelerated → cùng một export gọi cách nhau có thêm dữ liệu; real theo giờ thật.
3. Cô lập: tool `export_tinh_trang_xe` không đọc được view miền khác (lỗi quyền từ Postgres), không tool nào đọc `raw`.
4. Template: seed được; run K1-kiểu (câu hỏi tỷ lệ sẵn sàng thấp ở một khu vực tại một mốc đóng băng) chạy hết luồng A01 → A02/A03 → export → sandbox → báo cáo có công thức và cite (model scripted trong test; một smoke thật ghi trong verification).
5. Không còn tham chiếu `mcp_fleet`/`fleet:*` cũ; dev:all chạy `mcp:fleet-db` khi có token.
6. Unit, integration, web (nếu đổi), E2E liên quan xanh; chạy đủ bộ **một lần** trước merge.

## Ghi chú thực hiện

Cài đặt chi tiết: [platform core §27](../implementation/platform-core.md#27-db-mock-đội-xe-và-connector-fleet-db-spec-028), [tools/fleet_db/README.md](../../tools/fleet_db/README.md), [eval/README của Template](../../templates/green_sm_fleet/eval/README.md). Tài liệu Draft "Spec 025" của team AI giữ ở `tools/fleet_db/docs/025-green-sm-fleet-mock-data.md` (chỉ tham khảo). Các điểm spec để ngỏ hoặc phải chọn khi làm:

- **Metadata của export tới model.** Với `result: file`, cả văn bản kết quả thành file nên model không thấy `sim_now`/`truncated`. Server trả CSV trong `content` và metadata trong `structuredContent`; gateway (`integrations/mcp_gateway.py`, thay đổi core duy nhất, chung cho mọi connector MCP) đưa `structuredContent` (object ≤ 2000 ký tự) vào tóm tắt file dưới khóa `meta`.
- **Miền `shared` dùng role riêng `fleet_tool_shared`** (thêm ở `011_platform_access.sql`): 001 không có role cho miền dùng chung; dùng role A02 hay `fleet_tool_scenario` sẽ nới cô lập.
- **`sim_now()` định nghĩa lại** trong `010`: `sim.sim_clock.frozen_at` của 001 vẫn ưu tiên (002 và role `fleet_test` giữ nguyên hành vi), trần `data_end` áp cho mọi chế độ; viết thành một truy vấn vì view lọc theo giờ/ca gọi hàm cho từng dòng (bản gọi lồng làm `describe_ha_tang_sac` mất 5,6 giây, bản một truy vấn 1 giây trên bộ đủ).
- **`fleet:db:reset`** = xóa database + user đăng nhập local + file credentials; role nhóm NOLOGIN giữ lại (cấp cluster). Setup/reset không tự ngắt kết nối đang mở tới `fleet_mock`.
- **Digest** = số dòng + tổng checksum md5 từng dòng (không phụ thuộc thứ tự) của mọi bảng `raw`/`derived`, so với `tools/fleet_db/expected_dataset.json`.
- **Chú thích view** chép từ cột cùng tên của bảng nguồn để `describe_*` đọc được mà role tool không cần quyền trên `raw`.
- **Khung thời gian:** `time_to` chỉ có ngày = hết ngày đó, có giờ = tính cả mốc; view có cột `ngay` so theo ngày. `data_as_of` = mốc mới nhất ≤ `sim_now` trong file.
- **Test** dùng slice 21–29/09/2026 của bộ sinh trong database `<database test>_fleet`, server kết nối bằng user của database test + `SET ROLE` role miền (không tạo user đăng nhập trên cluster khi chạy test).
- **Skill A01 `lap-lich-bao-duong`** viết lại cho mô hình mới (không còn `run_scenario`/`validate_plan_*`): so sánh phương án trong sandbox của A01 trên bảng số agent con trả, vòng xác nhận bằng giao việc.
- **Đối chiếu bộ sinh SQLite ↔ 001:** khớp tên bảng/cột (22 bảng raw/derived + 2 bảng sim); nạp bộ đủ không vi phạm ràng buộc nào. Chuyển kiểu khi nạp: chuỗi thời gian UTC → `timestamptz`, `ngay_lam_viec` `[1,…]` → `smallint[]`, `sim__sim_clock.id` 1 → `true`.

Điều cần team AI/Project Lead biết (không sửa, chỉ ghi nhận): 001 cấp A02–A04 đọc mọi `api_shared` (gồm `kpi_snapshot`); sandbox của A01 thấy file export của agent con (Spec 024 §2); bộ sinh không có trạng thái SUA_CHUA/BAO_DUONG/KHOA_PHAP_LY trong `vehicle_status_log` (tín hiệu phụ tùng chỉ ở `kpi_snapshot`/`ton_kho_phu_tung`); `so_xe_cho_sac` nền = 2 nên R03 (≥ 2, cooldown 120 phút) bắn ở mọi điểm mỗi đầu ca; `kpi_snapshot.ca` ghi ca vừa kết thúc.

## Kiểm chứng

| Lệnh | Kết quả |
| --- | --- |
| `npm run fleet:db:setup` + `fleet:db:verify` (bộ đủ, hai lần) | 4 phút 28 giây / 4 phút 42 giây; 6.462.886 dòng raw/derived, database 773 MB, SQLite tạm 752 MiB; hai lần cùng digest `9be18449e7fd05e7d683ef71e94d25e14750f9c4c37f0712122f1cf3da3b2005`; 002 đạt 11/11; thử quyền bằng user đăng nhập của 5 role tool đạt |
| `npm run test:api` | 1115 passed, 3 skipped |
| `npm run test:db` (DB riêng `cai_wt_fdb`) | 434 passed, 1 failed (`test_stream.py::test_delta_theo_thu_tu_roi_tin_nhan_hoan_chinh_chi_toi_thanh_vien`); chạy lại riêng file đó: 12/12 passed |
| `npm test` | 146 passed |
| `npm run build` | build xong; `python -m api.export_contracts --check` khớp |
| `npm run test:e2e` (cổng 8431/5431/8432/8433, DB `cai_wt_fdb_e2e`) | 16 passed, 1 failed: `mcp-tool.spec.ts` chờ `ticket_lookup` riêng trong vùng "Tool" của tab Template, UI hiện gộp "MCP ticket_lookup, ticket_update_status" (thay đổi FE `71c10d8` trên main; Spec 028 không sửa `apps/` hay `tests/e2e`); chạy lại riêng file vẫn fail như vậy |

**Smoke thật (một lần, OpenAI thật, bộ đủ, đồng hồ đóng băng 15/09/2026 06:00):** quản lý hỏi A01 vì sao tỷ lệ sẵn sàng đầu ca sáng ở Hà Đông thấp. Run gốc `succeeded` sau 278 giây, 22 lượt model cả cây: A01 giao A02 + A03 → 12 lần export (đều `ok`, không `truncated`), 16 lần chạy code → báo cáo có tử số/mẫu số/công thức (125/135 = 92,6%, phân rã 100% CHO_SAC), `sim_now`/`data_as_of`, giả thuyết nghẽn sạc ST08, giả thuyết đã loại, hạn chế; cite `sandbox:` và export. Dọn OpenAI (retention 0): xóa 16 file/container, không còn file nào trên provider. Phát hiện: (1) A01 tự liệt kê điểm của KV02 sai (D02–D05 thay vì D05–D08) vì không có dữ liệu geo; (2) lần giao đầu A02 gọi `read_file` (không bind) → run con `tool_not_available`, A01 giao lại; (3) A02 lọc `ho_so_phap_ly` theo mã xe không tồn tại (0 dòng) và tự nêu là hạn chế. Sau smoke đã thêm vào prompt: A01 giao mã khu vực, không tự liệt kê điểm; A02–A04 tra geo và chỉ đọc file trong sandbox — **chưa smoke lại**.

## Tool chỉ số (bổ sung 07/10/2026)

- Trạng thái: **Draft, chờ Project Lead duyệt.**
- Đảo một phần quyết định 30/09/2026 (§4: bỏ 9 tool chỉ số, thay bằng export + sandbox): thêm lại một **số ít** tool chỉ số
  vào connector `fleet-db` cho các chỉ số hay hỏi nhất. Export + `code_sandbox` **giữ nguyên** cho câu hỏi mở; không bỏ
  tool nào.

### Lý do (đo được)

Trace câu hỏi demo "@A01 sao sáng nay nhiều xe nằm không chạy được thế?" mất 329 giây: A01 lập kế hoạch 25 giây → A02
xác minh tiền đề 78 giây → A01 lập lại 18 giây → A02/A03/A04 song song 137 giây (mỗi agent 3–5 lượt model describe/export,
rồi một lượt chạy pandas trong Code Interpreter 30–58 giây) → ~48 giây đính kèm file sandbox + 21 giây A01 tổng hợp. Phần
chậm nhất là chuỗi describe → export → pandas lặp lại cho cùng vài chỉ số. Tool chỉ số thay chuỗi đó bằng một lời gọi
(đo trên bộ đủ, đồng hồ đóng băng: 0,06–0,14 giây mỗi lời gọi, 2,6–4,6 nghìn ký tự). Mức giảm thời gian cả luồng **chưa
đo với model thật**.

### Chuẩn ngành (tra cứu 07/10/2026)

- Anthropic, "Writing effective tools for agents" (https://www.anthropic.com/engineering/writing-tools-for-agents): tool
  nên gộp nhiều thao tác rời thường được gọi nối tiếp ("Tools can consolidate functionality, handling potentially
  multiple discrete operations (or API calls) under the hood") và chỉ trả thông tin tín hiệu cao, tiết kiệm token ("return
  only high signal information back to agents"; mục "Optimizing tool responses for token efficiency").
- Mẫu metrics/semantic layer, dbt Semantic Layer (https://docs.getdbt.com/docs/use-dbt-semantic-layer/dbt-sl): định nghĩa
  chỉ số một lần ở tầng trung tâm, nơi dùng truy vấn chỉ số chứ không tự tính từ bảng thô ("By centralizing metric
  definitions, data teams can ensure consistent self-service access to these metrics in downstream data tools and
  applications").

Áp vào đây: định nghĩa chỉ số nằm một lần ở server (trùng skill `chi-so-*`), agent gọi chỉ số; tính tự do trong sandbox
vẫn có cho câu hỏi ngoài các chỉ số này.

### Thiết kế

| Tool | Miền / role | Agent | Trả về |
| --- | --- | --- | --- |
| `chi_so_san_sang_xe(moc, moc_so_sanh, diem_id, nhom_diem, theo_diem)` | `tinh_trang_xe` / a02 | A02 | tỷ lệ sẵn sàng, phân rã xe chưa sẵn sàng theo (`trang_thai`, `trang_thai_con`) tổng 100%, tại mốc và mốc so sánh (mặc định cùng giờ hôm trước), chênh lệch theo nhóm; theo nhóm điểm (khu vực) và từng điểm |
| `xe_chua_san_sang(moc, trang_thai, trang_thai_con, diem_id, chi_tiet)` | `tinh_trang_xe` / a02 | A02 | xe chưa sẵn sàng theo nhóm: mã xe, từ khi nào, theo điểm; lệnh sửa chữa đang mở (xưởng, dự kiến xong); phụ tùng chờ (tồn kho, lead time, ngày có hàng ước tính = cập nhật tồn kho + lead time); biên bản giao nhận chưa xong |
| `chi_so_tram_sac(moc, tu, station_id)` | `ha_tang_sac` / a03 | A03 | theo trạm tại mốc: cổng tổng/hoạt động/lỗi, xe đang sạc/đang chờ, thời gian chờ, tỷ lệ sử dụng, nghẽn; trong khung [tu, moc]: chờ TB/P90, lấp đầy, giờ nghẽn |
| `chi_so_dap_ung_nhu_cau(ngay, ca, diem_id, nhom_diem, he_so, theo_diem)` | `nhu_cau_khu_vuc` / a04 | A04 | theo ca: số xe cần (và sau hệ số do agent đưa từ Sheet), mục tiêu/tối thiểu, tài xế đăng ký/thực tế, chuyến, thất bại, tỷ lệ đáp ứng (chỉ giờ đã kết thúc) + đối chiếu summary |

- Kết quả JSON nhỏ vào context (không `result: file`), luôn có `sim_now`, `data_as_of`, mốc đã áp, `dinh_nghia` (công
  thức), tử số/mẫu số, `quality_flag`, `limitations`; khai `data_version` (đồng hồ frozen) như export nên được tái dùng
  trong một request (`reuse_tools` của mục danh mục).
- Mỗi tool chạy bằng role PostgreSQL của miền, chỉ đọc view `api_*` (quy tắc nhả dữ liệu theo `sim_now` giữ nguyên); mốc
  sau `sim_now` tính tại `sim_now`; trạng thái tại mốc dùng chung truy vấn của `vehicle_status_asof`.
- Khu vực không có trong fleet-db (danh mục điểm ↔ khu vực là Sheet trên Drive): agent đưa `nhom_diem`.
- Template: khai 4 tool trong `tools.yaml` (`risk_tier: R`, có `source` để cite), bind cho đúng agent sở hữu miền; skill
  `chi-so-*` và instructions A02–A04: "có tool chỉ số phù hợp → gọi trước; câu hỏi tool không trả lời được → export +
  `code_sandbox`". A01: số từ tool chỉ số là nguồn đủ, không giao lại chỉ vì không có file.
- Không cài kết quả mong đợi của kịch bản vào tool/skill/prompt (eval README).

### Acceptance

1. Mỗi tool khớp phép tính độc lập trên export cùng view/mốc và bảng tính sẵn của bộ sinh (test integration).
2. Role miền khác → PostgreSQL từ chối; tham số sai → lỗi có cấu trúc trước khi chạm DB.
3. Template validate/seed được; mỗi tool chỉ bind cho agent sở hữu miền.
4. Một lần quan sát với model thật (do Project Lead quyết định khi chạy) để đo thời gian luồng demo trước/sau.

### Ghi nhận khi làm

- Bộ sinh tính `summary_cung_cau_ngay` ca `dem` theo giờ 0–5 và 22–23 **cùng ngày**, trong khi từ điển dữ liệu và skill
  định nghĩa ca đêm 22:00–06:00 hôm sau. Tool tính theo định nghĩa của từ điển và trả kèm số của summary để đối chiếu; số
  chuyến ca đêm có thể lệch (ví dụ một điểm ngày 28/09: 26 theo giờ, 30 theo summary). Team AI cần chốt một định nghĩa.
- Ngày kiểm định lại của xe hết đăng kiểm không có trong miền tình trạng xe tới `sim_now` (nằm ở Sheet hồ sơ pháp lý,
  phiên bản tương lai); `xe_chua_san_sang` chỉ trả "từ khi nào".
