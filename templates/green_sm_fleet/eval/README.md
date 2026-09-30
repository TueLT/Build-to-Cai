# Template `green_sm_fleet` — Green SM Fleet Intelligence (mock data)

Template cho nhóm agent đầu tiên của Ban Quản lý đội xe & phương tiện, theo spec v3 của team AI ("Green SM Fleet
Intelligence — đặc tả agent và quan hệ phối hợp", 5 agent). Từ [Spec 028](../../../docs/specs/028-fleet-mock-db-connector-and-sandbox-template.md)
agent **kéo dữ liệu** từ DB mock đội xe (connector `fleet-db`) và **tính số trong sandbox** (Spec 024) thay cho 9 tool
chỉ số của MCP server fleet cũ (đã bỏ). Toàn bộ dữ liệu là mock data tổng hợp.

**Mục đích vòng đầu: quan sát hành vi agent để hiểu và tinh chỉnh.** Kết quả mong đợi của các kịch bản trong tài liệu
mock data là giả định của team AI, dùng để so sánh khi quan sát; không được cài vào prompt, skill hay tool.
**Skill, corpus và prompt hiện là bản nháp để team AI tinh chỉnh.**

> README nằm trong `eval/` vì validator Template chỉ nhận các file/thư mục của layout (`README.md` ở gốc thư mục Template
> bị báo "không thuộc layout Template"). File trong `eval/` đi theo nội dung Template version (digest, export).

## 1. Thành phần

| Thành phần | Vị trí |
| --- | --- |
| DB mock đội xe `fleet_mock` (schema của team AI + đồng hồ mô phỏng của platform) | `tools/fleet_db/` — xem [README](../../../tools/fleet_db/README.md) |
| MCP server `fleet-db` (describe/export theo miền, chỉ đọc, mỗi miền một role PostgreSQL) | `tools/mcp_fleet_db/server.py` |
| Sandbox chạy code (OpenAI Code Interpreter) | built-in `code_sandbox` (platform core §24) |
| Công cụ quan sát | `tools/fleet_db/observe.py` (`npm run fleet:db:observe`) → `.local/observations/` (gitignored) |
| Template | `templates/green_sm_fleet/` (agent, role, tool, corpus, skill, effect, trigger) |
| Người mẫu (tổng hợp) | `configs/environments/local/people.yaml` (org `org-green-sm`): `user-fleet-director` (giam-doc-van-hanh), `user-fleet-manager` (quan-ly-doi-xe), `user-fleet-admin` (org-admin), `user-fleet-no-role`; chép vào `apps/web/src/api/identities.ts` cho màn đăng nhập |
| Connector | mục `fleet-db` trong `configs/environments/local/mcp-directory.yaml` (cổng 8768, bearer `CAI_FLEET_DB_MCP_SHARED_TOKEN`, tier R, timeout 60 giây) |
| Model | `configs/models.json`: `model-gsm-orchestrator` (A01, `gpt-5.6-terra`), `model-gsm-specialist` (A02–A04, `gpt-5.6-luna`), `model-gsm-notify` (A05, `gpt-5.6-luna`) — Project Lead chọn |

Không có code riêng của kịch bản trong core: connector `mcp` + `result: file` + sandbox là tính năng chung của platform.

## 2. Tool, corpus, skill theo agent

| Agent | Tool | Corpus | Skill |
| --- | --- | --- | --- |
| A01 QUAN_LY_DOI_XE | `code_sandbox` (không có export); Drive `*_a01` (thư mục orchestrator + 00_chung) | `gsm-orchestrator`, `gsm-chung` | `phan-tich-nguyen-nhan`, `lap-lich-bao-duong` |
| A02 TINH_TRANG_XE | `describe_/export_tinh_trang_xe`, `describe_/export_shared`, `code_sandbox`; Drive `*_a02` (tinh_trang_xe + 00_chung) | `gsm-tinh-trang-xe`, `gsm-chung` | `chi-so-tinh-trang-xe` |
| A03 HA_TANG_SAC | `describe_/export_ha_tang_sac`, `describe_/export_shared`, `code_sandbox`; Drive `*_a03` (ha_tang_sac + 00_chung) | `gsm-ha-tang-sac`, `gsm-chung` | `chi-so-ha-tang-sac` |
| A04 NHU_CAU_KHU_VUC | `describe_/export_nhu_cau_khu_vuc`, `describe_/export_shared`, `code_sandbox`; Drive `*_a04` (nhu_cau_khu_vuc + 00_chung) | `gsm-nhu-cau-khu-vuc`, `gsm-chung` | `chi-so-nhu-cau` |
| A05 NOTI_BOT | `describe_kpi`, `export_kpi`, `code_sandbox`; Drive `*_a05` (noti_bot, chỉ đọc) | `gsm-noti-bot` | `danh-gia-canh-bao` |

Spec 032: corpus là thư mục miền trên Google Drive (nguồn `workspace_drive`, nạp thành snapshot); từ điển dữ liệu theo miền
trả kèm `describe_<miền>` của fleet-db (`tools/fleet_db/dictionary/`). Tool Drive: `drive_search_`, `drive_list_folder_`,
`drive_read_`, `sheets_outline_`, `sheets_read_rendered_` + hậu tố agent, giới hạn thư mục bằng `allowed_folders`. A01–A04
sửa Sheet trong thư mục của mình qua effect `sheet_*_<agent>` (con người duyệt, thẻ duyệt có diff). Thiết lập: mục "Google Drive" bên dưới.

- `export_*` bind với `result: file`: CSV đầy đủ thành file của run, model chỉ thấy tóm tắt (file_id, tên, cột, số
  dòng) + `meta` (`sim_now`, `data_as_of`, `rows`, `truncated`, khung thời gian đã lọc, `quality_flag`).
- Cô lập theo agent do PostgreSQL bảo đảm: tool của miền nào kết nối bằng role miền đó (A02 không đọc được view của
  A03/A04, không role tool nào đọc `raw`).
- Skill = định nghĩa chỉ số (thứ tự ưu tiên trạng thái, tỷ lệ sẵn sàng, phân rã nguyên nhân tổng 100%, tỷ lệ đáp ứng,
  hệ số nhu cầu, trạng thái cổng/chờ/đỗ quá giờ, quy tắc cảnh báo + cooldown) + pandas mẫu (đã chạy thử trên dữ liệu
  export thật lúc 29/09/2026 06:00).
- Trigger A05: 06:05, 14:05, 22:05 (5 phút sau job KPI ghi `kpi_snapshot`).

## 3. Phần spec v3 cần team AI sửa theo mô hình mới

Spec 028 thay mô hình "9 tool tất định trả contract" bằng "export dữ liệu miền + tính trong sandbox". Các phần sau của
spec v3 **không còn đúng** với Template và cần team AI viết lại:

| Phần spec v3 | Trước | Bây giờ |
| --- | --- | --- |
| Nguyên tắc 5 (số liệu do tool tất định tính, model không tự tính) | 9 tool fleet tính chỉ số | Agent chuyên môn tự tính trong sandbox theo skill; số là **phân tích thăm dò** (nêu công thức, `sim_now`/`data_as_of`, cite `sandbox:`); chưa có tool tất định cho chỉ số chính thức |
| Nguyên tắc 6 (contract JSON chuẩn giữa agent) | Contract §6 do tool sinh (`status`, `quality_flag`, `rule_version`…) | Agent trả báo cáo của platform (observation có `claim_type`, nguồn); `meta` của export thay cho `data_as_of`/`quality_flag` của contract |
| §3 (9 tool: `get_*_snapshot`, `validate_plan_*`, `run_scenario`, `evaluate_alert_rules`) | MCP server fleet | `describe_*`/`export_*` theo miền + `code_sandbox`; vòng xác nhận và so sánh phương án là giao việc + sandbox (skill `lap-lich-bao-duong`); A05 đánh giá quy tắc trong sandbox (skill `danh-gia-canh-bao`) |
| §6 contract (`VehicleSnapshot`, `ScenarioComparison`…) | Tool trả | Không còn; nội dung tương ứng nằm trong skill (định nghĩa) và báo cáo của agent |

Các phần còn giữ: vai trò 5 agent, quyền gọi (A01 → A02–A04, A05 độc lập), cô lập dữ liệu **giữa các agent chuyên môn**
(A02, A03, A04 không đọc dữ liệu của nhau — nay bằng role PostgreSQL), effect `canh_bao_doi_xe`/`trinh_phuong_an` cần con
người duyệt, role D07.

**Đổi so với spec v3 §1.2 (nguyên tắc 2–3), Project Lead quyết định 30/09/2026:** A01 **được** đọc kết quả và file dữ
liệu mà agent con đã export (qua sandbox của A01) để tổng hợp và kiểm lại số; A01 vẫn không có tool export riêng. Team AI
cập nhật spec v3 theo quyết định này.

## 4. Điều cần biết khi quan sát

- **A01 có `code_sandbox` nên sandbox của A01 có file export mà agent con đã tạo** (platform Spec 024 §2: file của
  run con trả về cha theo kết quả giao việc; test `test_green_sm_flow.py` kiểm hành vi này). Đây là chủ ý (Project Lead,
  30/09/2026): A01 dùng file này để kiểm lại số của agent con khi đáng ngờ.
- Dữ liệu mock hiện tại: `so_xe_cho_sac` nền = 2 ở mọi điểm, quy tắc R03 là "≥ 2" với cooldown 120 phút < 8 giờ giữa hai
  snapshot → R03 bắn ở mọi điểm mỗi đầu ca (chạy thử 29/09/2026 06:00: 12 cảnh báo R03, không có R01/R02/R04/R05). Cần
  team AI chỉnh ngưỡng hoặc dữ liệu.
- `kpi_snapshot.ca` của dữ liệu mock: 06:00 ghi `dem`, 14:00 `sang`, 22:00 `chieu` (ca vừa kết thúc) — team AI xác nhận.
- Tỷ lệ sẵn sàng A02 tính theo định nghĩa (log trạng thái) có thể khác `kpi_snapshot` (job KPI tính sẵn của bộ sinh, quy
  tắc đơn giản hơn); ví dụ khu vực Hà Đông lúc 29/09/2026 06:00: A02 122/132 = 92,4% (mọi xe chưa sẵn sàng là
  CHO_SAC), `kpi_snapshot` ghi 86.
- Corpus `quy_dinh_*`, `quy_tac_phap_ly` là bản chụp tài liệu Drive cũ (có ví dụ mã xe/trạm của seed cũ); team AI rà lại
  theo dữ liệu mới.

## 5. Cách chạy local

```shell
# 1. DB mock + connector
npm run db:up && npm run fleet:db:setup && npm run fleet:db:verify
# .env: đặt CAI_FLEET_DB_MCP_SHARED_TOKEN (giá trị ngẫu nhiên dài) và OPENAI_API_KEY; CAI_MCP_DIRECTORY_FILE trỏ
#        configs/environments/local/mcp-directory.yaml (đã có mục fleet-db, cổng 8768)
npm run mcp:fleet-db                    # terminal riêng (hoặc để dev:all tự chạy khi có token), cần shell có token

# 2. Template (server fleet-db phải đang chạy để discover; sandbox bật mặc định ở CAI_ENV=local)
npm run db:migrate
npm run template:validate -- templates/green_sm_fleet
npm run template:seed -- templates/green_sm_fleet --org org-green-sm --people configs/environments/local/people.yaml

# 3. Chạy platform (API + worker + web; mcp:fleet-db chạy kèm khi .env có CAI_FLEET_DB_MCP_SHARED_TOKEN)
npm run dev:all                         # đăng nhập web bằng "Quản lý phụ trách đội xe (mẫu Green SM)"

# 4. Quan sát (gọi model thật qua worker đang chạy): đóng băng đồng hồ để câu hỏi và dữ liệu cùng một mốc
npm run fleet:clock -- --freeze "2026-09-29 06:00"
npm run fleet:db:observe -- --persona user-fleet-manager --label k1 --prompt "<câu hỏi của quản lý>"
npm run fleet:db:observe -- --trigger canh-bao-dau-ca-sang --label a05
```

Seed lại sau khi sửa Template: `npm run template:seed -- templates/green_sm_fleet --org org-green-sm --people
configs/environments/local/people.yaml --force-new-version` (export trước nếu đã sửa agent qua UI).

Gợi ý câu hỏi quan sát (câu hỏi của quản lý, không kèm đáp án): sau cảnh báo đầu ca sáng, hỏi vì sao tỷ lệ sẵn sàng ở
một khu vực/điểm thấp; hỏi vì sao tỷ lệ đáp ứng ở một điểm thấp trong ca đêm; yêu cầu lập lịch bảo dưỡng/đăng kiểm cho
xe đến hạn trong hai tuần tới để không ảnh hưởng dịp sự kiện.

## Google Drive (Spec 032)

Template chỉ chứa cấu hình; tài liệu nghiệp vụ (định nghĩa, quy tắc, tham số) và Sheet cấu hình/làm việc nằm trên Drive,
nội dung do team AI viết. Tất cả đi qua **kết nối Google của org** (trang Kết nối, Spec 018), không dùng refresh token
ingestion riêng.

1. **Cấu trúc thư mục.** Dưới thư mục GSM của org (mock hiện tại: `My Drive › cAI › Mock Data Template v1.1 › GSM/`) tạo
   sáu thư mục con: `00_chung`, `tinh_trang_xe`, `ha_tang_sac`, `nhu_cau_khu_vuc`, `noti_bot`, `orchestrator`. Mỗi thư mục
   chứa Google Docs / Google Sheets / file text (`.md`, `.txt`, `.csv`) của miền đó; PDF, ảnh, Office nhị phân bị bỏ qua
   khi nạp corpus (màn Kết nối liệt kê file bị bỏ qua). Corpus không đọc thư mục con của thư mục miền.
2. **Chia sẻ.** Chia sẻ thư mục GSM (hoặc từng thư mục miền) cho tài khoản Google mà org dùng để kết nối (khuyến nghị tài
   khoản riêng cho agent) với quyền **Editor** nếu cần ghi Sheet, **Viewer** nếu chỉ đọc. Tài khoản đó thấy gì thì
   connector thấy nấy; giới hạn theo agent do `allowed_folders` của từng binding.
3. **Biến môi trường** (`.env` của API/worker; xem `.env.example`): `GSM_DRIVE_FOLDER_00_CHUNG`,
   `GSM_DRIVE_FOLDER_TINH_TRANG_XE`, `GSM_DRIVE_FOLDER_HA_TANG_SAC`, `GSM_DRIVE_FOLDER_NHU_CAU_KHU_VUC`,
   `GSM_DRIVE_FOLDER_NOTI_BOT`, `GSM_DRIVE_FOLDER_ORCHESTRATOR` = id thư mục (phần cuối URL
   `drive.google.com/drive/folders/<id>`). Biến rỗng → corpus `pending`, tool Google của agent đó bị từ chối.
4. **Server Google** (`npm run mcp:google`, OAuth của org; hướng dẫn `docs/guides/google-drive-mcp-setup.md`) phải chạy
   khi validate/seed (discover manifest) và khi agent chạy.
5. **Seed** như mục 5 (`template:seed`). Seed thử nạp corpus ngay; org chưa kết nối Google thì corpus `pending`, seed vẫn
   thành công.
6. **Kết nối Google**: đăng nhập bằng tài khoản quản trị org (`Quản trị org` của people file) → trang **Kết nối** → mục
   Google Drive và Sheets → **Kết nối** → đăng nhập, cho phép (kể cả quyền ghi Sheets nếu cần ghi).
7. **Làm mới corpus**: trang Kết nối → khối **Corpus** → **Làm mới** từng corpus (hoặc `POST /api/v1/corpora/<id>/refresh`).
   Mỗi lần làm mới lưu một snapshot; run mới dùng snapshot mới, run đang chạy giữ bản đã ghim. Sửa file trên Drive xong
   thì làm mới lại.

Agent ↔ thư mục: A01 → orchestrator + 00_chung; A02 → tinh_trang_xe + 00_chung; A03 → ha_tang_sac + 00_chung; A04 →
nhu_cau_khu_vuc + 00_chung; A05 → noti_bot (chỉ đọc). Sheet làm cho người đọc: agent gọi `sheets_outline_*` (khối bảng,
header nhiều dòng, ô gộp, hàng ẩn, công thức, ghi chú) rồi `sheets_read_rendered_*`. Sửa Sheet (A01–A04) chỉ qua effect
`sheet_*_<agent>` — người duyệt thấy diff trước → sau theo ô; ô công thức không bị ghi đè/xóa trừ khi đối số khai
`allow_formula_overwrite: true`; kết quả ghi kèm dữ liệu hoàn tác.

## 6. Khoảng trống platform đã gặp (không sửa core; đi vòng trong Template)

1. **Evidence rule chỉ AND và áp toàn Template.** Không diễn đạt được "số liệu phải đến từ MỘT trong các nguồn"; hiện
   dựa vào bất biến platform (mọi observation phải cite source có thật trong cây run) + instructions.
2. **Layout Template không nhận file khác** (README, people file) ở gốc thư mục → README ở `eval/`.
3. **`inputSchema` MCP chỉ phẳng/scalar** → `filters` của export là chuỗi JSON.
4. **Người duyệt luôn là người khởi tạo run**; cảnh báo routine của A05 do người giám sát A05 (quản lý) duyệt.
5. **Budget cây mặc định 48 lượt model** (`CAI_RUN_TREE_MAX_MODEL_STEPS`): luồng lập lịch đủ vòng có thể chạm trần.
6. **Số tính trong sandbox là thăm dò**: model có thể khai `claim_type: metric`; Template muốn chặn thì cần evidence rule
   (xem mục 1).
7. **Sandbox của agent cha thấy file export của agent con** (mục 4).
8. Routine theo giờ thật, không theo đồng hồ mô phỏng (Spec 028, ngoài phạm vi).

## 7. Kiểm thử

- `backend/tests/unit/test_fleet_db_server.py`: server không DB (tool theo miền, chỉ đọc, schema phẳng, bearer, lỗi có
  cấu trúc, kiểm tham số trước khi chạm DB, điều kiện thời gian, danh mục view khớp 001, phát hiện lệch schema).
- `backend/tests/unit/test_green_sm_template.py`: validate + discover, cô lập tool/corpus, `result: file`, skill, trigger,
  model, role D07, prompt/skill không cài kịch bản.
- `backend/tests/integration/test_fleet_db.py` (PostgreSQL, slice 21–29/09/2026): smoke 002, digest tất định, lệch schema,
  đồng hồ frozen/accelerated/real + trần dữ liệu, cô lập bằng role, describe/filters/trần dòng-byte.
- `backend/tests/integration/test_green_sm_flow.py` (PostgreSQL + runner + fleet-db + client OpenAI giả): câu hỏi tỷ lệ
  sẵn sàng thấp tại mốc đóng băng A01 → A02/A03 → export → sandbox → báo cáo có công thức và cite; routine A05 → export →
  sandbox → effect → duyệt → task.

Model scripted trong test không chứng minh chất lượng suy luận; chất lượng cần quan sát với model thật.
