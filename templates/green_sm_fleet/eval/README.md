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
| DB mock đội xe `fleet_mock` (dữ liệu động của bộ sinh v3 của team AI + đồng hồ mô phỏng của platform, Spec 035) | `tools/fleet_db/` — xem [README](../../../tools/fleet_db/README.md) |
| MCP server `fleet-db` (describe/export theo miền, chỉ đọc, mỗi miền một role PostgreSQL) | `tools/mcp_fleet_db/server.py` |
| Sandbox chạy code (backend `docker`, Spec 031 §2; trước đây OpenAI Code Interpreter) | built-in `sandbox_run` (platform core §24, §53) |
| File của hội thoại (người tải lên / agent lưu, dùng lại qua các yêu cầu) và file của yêu cầu (Spec 031 §1) | built-in `files_list` / `files_read` / `files_save` (platform core §53, Spec 063) |
| Công cụ quan sát | `tools/fleet_db/observe.py` (`npm run fleet:db:observe`) → `.local/observations/` (gitignored) |
| Template | `templates/green_sm_fleet/` (agent, role, tool, corpus, skill, effect, trigger) |
| Người mẫu (tổng hợp) | `configs/environments/local/people-green-sm.yaml` (org `org-green-sm`): `user-fleet-director` (giam-doc-van-hanh), `user-fleet-manager` (quan-ly-doi-xe), `user-fleet-admin` (giam-doc-van-hanh, org-admin — tài khoản demo kiểm thử mọi màn hình; không giữ role nhận việc/cảnh báo quan-ly-doi-xe, truong-xuong để người nhận là một người); chép vào `apps/web/src/api/identities.ts` cho màn đăng nhập |
| Connector | mục `fleet-db` trong `configs/environments/local/mcp-directory.yaml` (cổng 8768, bearer `CAI_FLEET_DB_MCP_SHARED_TOKEN`, tier R, timeout 60 giây) |
| Model | `configs/models.json`: `model-gsm-orchestrator` (A01, `gpt-5.6-terra`), `model-gsm-specialist` (A02–A04, `gpt-5.6-luna`), `model-gsm-notify` (A05, `gpt-5.6-luna`) — Project Lead chọn |

Không có code riêng của kịch bản trong core: connector `mcp` + `result: file` + sandbox là tính năng chung của platform.

## 2. Tool, corpus, skill theo agent

| Agent | Tool | Corpus | Skill |
| --- | --- | --- | --- |
| A01 QUAN_LY_DOI_XE | `sandbox_run` (không có export), `files_list`/`files_read`/`files_save`, `knowledge_search`, `knowledge_read`; tool Drive (xem mục Google Drive) | `gsm-quy-dinh-chung`, `gsm-ke-hoach`* | `analyzing-kpi-root-causes`, `scheduling-maintenance`, `analyzing-data`†, `managing-conversation-files`† |
| A02 TINH_TRANG_XE | `fleet_describe_vehicles`/`fleet_export_vehicles`, tool chỉ số `fleet_get_readiness`, `fleet_list_unready_vehicles`, `sandbox_run`, `files_list`/`files_read`/`files_save`, `knowledge_search`, `knowledge_read`; tool Drive | `gsm-quy-dinh-chung`, `gsm-doi-xe`*, `gsm-ky-thuat`* | `computing-vehicle-metrics`, `analyzing-data`†, `managing-conversation-files`† |
| A03 HA_TANG_SAC | `fleet_describe_charging`/`fleet_export_charging`, tool chỉ số `fleet_get_station_metrics`, `sandbox_run`, `files_list`/`files_read`/`files_save`, `knowledge_search`, `knowledge_read`; tool Drive | `gsm-quy-dinh-chung`, `gsm-tram-sac`* | `computing-charging-metrics`, `analyzing-data`†, `managing-conversation-files`† |
| A04 NHU_CAU_KHU_VUC | `fleet_describe_demand`/`fleet_export_demand`, tool chỉ số `fleet_get_demand_fulfillment`, `sandbox_run`, `files_list`/`files_read`/`files_save`, `knowledge_search`, `knowledge_read`; tool Drive | `gsm-quy-dinh-chung`, `gsm-dieu-phoi`* | `computing-demand-metrics`, `analyzing-data`†, `managing-conversation-files`† |
| A05 NOTI_BOT | `fleet_describe_kpi`, `fleet_export_kpi`, `sandbox_run`; tool Drive (chỉ đọc) | `gsm-canh-bao` | `evaluating-shift-alerts` |

(\*) corpus dạng mục lục. (†) skill nền tảng chung về cách dùng sandbox/file hội thoại (chỉ A01–A04, Project Lead 08/10/2026) (copy của `templates/_sample_sandbox/skills/`), không phải nghiệp vụ GSM.

Spec 032/034: corpus là các Google Docs quy định của một thư mục phòng ban trên Drive (nguồn `workspace_drive`,
`file_types: [document]`, nạp thành snapshot); từ điển dữ liệu theo miền trả kèm `fleet_describe_<miền>` của fleet-db
(`tools/fleet_db/dictionary/`). Tool Drive (Spec 039, khai một lần, mọi agent dùng chung): `drive_search`,
`drive_list`, `drive_read`, `sheets_describe`, `sheets_read`; thư mục mỗi agent được đọc/ghi khai ở
`connector_scopes.google-workspace.read|write` trong `agents/<id>.yaml`. A01–A04 sửa Sheet trong thư mục được ghi qua
effect `sheets_*` dùng chung (con người duyệt, thẻ duyệt có diff). Thiết lập: mục "Google Drive" bên dưới.

\* Corpus `indexed` (RAG cơ bản): không nạp vào context; agent tìm đoạn trích bằng `knowledge_search` (vector cosine,
`top_k: 5`, `min_similarity: 0.3`) và cite source_id của corpus. `gsm-quy-dinh-chung` (định nghĩa trạng thái xe, KPI,
ca; ~8.400 token ước lượng, trần 12.000) là `outline` (Spec 053): agent thấy mục lục section đầu run và đọc section cần
bằng `knowledge_read` với `section_refs`; `gsm-canh-bao` (~600) vẫn `full_context`. Tài liệu coi là tĩnh: corpus
indexed được ingest vào pgvector một lần — tự động khi seed (cần `OPENAI_API_KEY` và Google đã kết nối), hoặc chạy tay
sau khi seed: `npm run google:ingest -- --org org-green-sm --corpus <corpus_id>` cho từng corpus (đọc snapshot đã nạp,
không gọi lại Drive). Sửa Doc trên Drive thì làm mới corpus (mục 7 bên dưới) để nạp và ingest lại. Hybrid/rerank và
retrieval eval để sau (ADR 010 §5).

- `fleet_export_*` bind với `result: file`: CSV đầy đủ thành file của run, model chỉ thấy tóm tắt (file_id, tên, cột, số
  dòng) + `meta` (`sim_now`, `data_as_of`, `rows`, `truncated`, khung thời gian đã lọc, `quality_flag`).
- Tool chỉ số (Spec 028, bổ sung 07/10/2026, Draft chờ Project Lead duyệt): một lời gọi trả JSON nhỏ vào context cho
  chỉ số hay hỏi (tỷ lệ sẵn sàng + phân rã + so sánh mốc, xe chưa sẵn sàng kèm lệnh/phụ tùng/giao nhận, trạm sạc tại
  mốc và trong khung, cung–cầu theo ca), định nghĩa trùng skill; agent gọi tool chỉ số trước, câu hỏi tool không trả lời
  được thì export + sandbox như trên. Tool tính từ dữ liệu, không chứa kết quả mong đợi của kịch bản.
- Cô lập theo agent do PostgreSQL bảo đảm: tool của miền nào kết nối bằng role miền đó (A02 không đọc được view của
  A03/A04, không role tool nào đọc `raw`).
- Skill = định nghĩa chỉ số (thứ tự ưu tiên trạng thái, tỷ lệ sẵn sàng, phân rã nguyên nhân tổng 100%, tỷ lệ đáp ứng,
  trạng thái cổng/chờ/đỗ quá giờ, cách đánh giá quy tắc cảnh báo) + pandas mẫu. Spec 035 (bộ sinh v3): fleet-db chỉ còn
  dữ liệu động; 13 danh mục ổn định (điểm, lịch ngày, xe, model, lịch bảo dưỡng, xưởng, hồ sơ pháp lý, trạm, cổng, hệ số
  nhu cầu, quy tắc cảnh báo, tham số mô phỏng, tiêu chí đánh giá) là Google Sheet trên Drive, agent đọc bằng tool Drive
  (nội dung vào context, không thành file trong sandbox). Pandas mẫu của skill viết lại theo view v3, chưa chạy thử với
  model thật.
- Trigger A05: 06:05, 14:05, 22:05, 5 phút sau snapshot `kpi_snapshot` đầu mỗi ca (06:00, 14:00, 22:00 mỗi ngày; bản
  sửa đổi Spec 035).

## 3. Phần spec v3 cần team AI sửa theo mô hình mới

Spec 028 thay mô hình "9 tool tất định trả contract" bằng "export dữ liệu miền + tính trong sandbox". Các phần sau của
spec v3 **không còn đúng** với Template và cần team AI viết lại:

| Phần spec v3 | Trước | Bây giờ |
| --- | --- | --- |
| Nguyên tắc 5 (số liệu do tool tất định tính, model không tự tính) | 9 tool fleet tính chỉ số | Agent chuyên môn tự tính trong sandbox theo skill; số là **phân tích thăm dò** (nêu công thức, `sim_now`/`data_as_of`, cite `sandbox:`); chưa có tool tất định cho chỉ số chính thức |
| Nguyên tắc 6 (contract JSON chuẩn giữa agent) | Contract §6 do tool sinh (`status`, `quality_flag`, `rule_version`…) | Agent trả báo cáo của platform (observation có `claim_type`, nguồn); `meta` của export thay cho `data_as_of`/`quality_flag` của contract |
| §3 (9 tool: `get_*_snapshot`, `validate_plan_*`, `run_scenario`, `evaluate_alert_rules`) | MCP server fleet | `fleet_describe_*`/`fleet_export_*` theo miền + `sandbox_run`; vòng xác nhận và so sánh phương án là giao việc + sandbox (skill `scheduling-maintenance`); A05 đánh giá quy tắc trong sandbox (skill `evaluating-shift-alerts`) |
| §6 contract (`VehicleSnapshot`, `ScenarioComparison`…) | Tool trả | Không còn; nội dung tương ứng nằm trong skill (định nghĩa) và báo cáo của agent |

Các phần còn giữ: vai trò 5 agent, quyền gọi (A01 → A02–A04, A05 độc lập), cô lập dữ liệu **giữa các agent chuyên môn**
(A02, A03, A04 không đọc dữ liệu của nhau — nay bằng role PostgreSQL), effect `fleet_send_alert`/`task_assign` cần con
người duyệt, role D07.

**Đổi so với spec v3 §1.2 (nguyên tắc 2–3), Project Lead quyết định 30/09/2026:** A01 **được** đọc kết quả và file dữ
liệu mà agent con đã export (qua sandbox của A01) để tổng hợp và kiểm lại số; A01 vẫn không có tool export riêng. Team AI
cập nhật spec v3 theo quyết định này.

## 4. Điều cần biết khi quan sát

- **A01 có `sandbox_run` nên sandbox của A01 có file export mà agent con đã tạo** (platform Spec 024 §2: file của
  run con trả về cha theo kết quả giao việc; test `test_green_sm_flow.py` kiểm hành vi này). Đây là chủ ý (Project Lead,
  30/09/2026): A01 dùng file này để kiểm lại số của agent con khi đáng ngờ.
- Bộ sinh cài tình huống MVP lúc 29/09/2026 06:00 (giờ VN, END 06:00; mốc trước 28/09 06:00): xe sửa chữa/chờ phụ
  tùng/chậm bàn giao/hết đăng kiểm/chờ sạc, 3 cổng lỗi và hàng chờ ở một trạm, bảo dưỡng đến hạn, KPI tương ứng. Quan
  sát nên đóng băng đồng hồ ngay sau 06:00 (ví dụ `npm run fleet:clock -- --freeze "2026-09-29 06:10"`). Bộ sinh mới
  dựng tình huống bằng các đợt xe ngừng có phục hồi và có thêm bốn đợt tương lai E1–E4 (bản sửa đổi Spec 035).
- Tỷ lệ sẵn sàng A02 tính theo định nghĩa (log trạng thái) có thể khác `kpi_snapshot` (bảng tính sẵn của bộ sinh).
- Corpus `quy_dinh_*`, `quy_tac_phap_ly` là bản chụp tài liệu Drive cũ (có ví dụ mã xe/trạm của seed cũ); team AI rà lại
  theo dữ liệu mới.

- **A01 lập kế hoạch trước khi giao việc (Spec 042; Spec 062 sửa đổi 10/10/2026: tool `plan_update` + skill `planning-work`).**
  Yêu cầu cần từ 2 việc trở lên (giao cho A02–A04, trình phương án) thì A01 gọi tool `plan_update` (các bước, agent của từng
  bước, kết quả mong đợi, giả định, câu hỏi mở) — lời gọi tạo tin kế hoạch và thẻ bước. Chế độ Tự động: áp dụng ngay;
  chế độ Duyệt kế hoạch: quản lý duyệt, sửa rồi duyệt, hoặc từ chối kèm lý do, chưa duyệt thì A01 chờ. Câu hỏi một miền
  (một lần giao việc) không có kế hoạch, không có thẻ. Platform không có cổng: khi nào lập và cách viết bước nằm trong
  skill (admin sửa ở màn Template). Khi quan sát, ghi lại: A01 có lập kế hoạch cho yêu cầu nhiều bước không (không còn
  bị ép), kế hoạch có đúng phạm vi/mốc đã xác nhận không, tên bước có ngắn và mở đầu bằng động từ không, A01 có đổi
  hướng qua kế hoạch sửa đổi hay tự giao ngoài kế hoạch (việc ngoài kế hoạch chỉ là một dòng, không có thẻ).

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
npm run template:seed -- templates/green_sm_fleet --org org-green-sm --people configs/environments/local/people-green-sm.yaml

# 3. Chạy platform (API + worker + web; mcp:fleet-db chạy kèm khi .env có CAI_FLEET_DB_MCP_SHARED_TOKEN)
npm run dev:all                         # đăng nhập web bằng "Quản lý phụ trách đội xe"

# 4. Quan sát (gọi model thật qua worker đang chạy): đóng băng đồng hồ để câu hỏi và dữ liệu cùng một mốc
npm run fleet:clock -- --freeze "2026-09-29 06:10"
npm run fleet:db:observe -- --persona user-fleet-manager --label k1 --prompt "<câu hỏi của quản lý>"
npm run fleet:db:observe -- --trigger canh-bao-dau-ca-sang --label a05
```

Seed lại sau khi sửa Template: `npm run template:seed -- templates/green_sm_fleet --org org-green-sm --people
configs/environments/local/people-green-sm.yaml --force-new-version` (export trước nếu đã sửa agent qua UI).

Gợi ý câu hỏi quan sát (câu hỏi của quản lý, không kèm đáp án): sau cảnh báo đầu ca sáng, hỏi vì sao tỷ lệ sẵn sàng ở
một khu vực/điểm thấp; hỏi vì sao tỷ lệ đáp ứng ở một điểm thấp trong ca đêm; yêu cầu lập lịch bảo dưỡng/đăng kiểm cho
xe đến hạn trong hai tuần tới để không ảnh hưởng dịp sự kiện.

## Google Drive (Spec 032, bố cục phòng ban Spec 034)

Template chỉ chứa cấu hình; tài liệu nghiệp vụ (định nghĩa, quy định, quy trình) và Sheet dữ liệu/làm việc nằm trên Drive,
nội dung do team AI viết. Tất cả đi qua **kết nối Google của org** (trang Kết nối, Spec 018), không dùng refresh token
ingestion riêng. Spec 034: Drive giữ bố cục như một Drive công ty do con người lập trước khi có AI — thư mục theo phòng
ban, tên người đặt, Google Docs quy định nằm cạnh Google Sheets mà nó giải thích; Template thích nghi với bố cục đó.

1. **Cấu trúc thư mục** (mock hiện tại: `My Drive › cAI › Mock Data Template v1.1 › GSM/`, do Project Lead dựng):

   | Thư mục | Biến môi trường | Id (Drive mock hiện tại) | Nội dung |
   | --- | --- | --- | --- |
   | `GSM/` | `GSM_DRIVE_ROOT` | `1sd-IDWpRB4Iwt3KleSCnFBQfBDaoBKJf` | gốc (A01 đọc toàn bộ) |
   | `01. Quy định chung/` | `GSM_DRIVE_QUY_DINH_CHUNG` | `1F0ZwhUMnTZEUlDaWr_F6r_Ra055FP_bd` | Doc định nghĩa trạng thái xe, định nghĩa KPI và ca vận hành; Sheet geo, lịch |
   | `02. Đội xe/` (gồm `Pháp lý/`) | `GSM_DRIVE_DOI_XE` | `1Bjq7vtd-4ZI9_zM17ZnG02EfZyqHzQ8T` | Sheet danh mục xe, thông số model; `Pháp lý/`: Doc quy định pháp lý + Sheet hồ sơ |
   | `03. Kỹ thuật - Bảo dưỡng/` | `GSM_DRIVE_KY_THUAT` | `1bGFQ0GZWd5vxeXQiy1pIJfpstf3aIjAN` | Doc quy định khai thác, bảo dưỡng, giao nhận xe; Sheet lịch bảo dưỡng, năng lực xưởng |
   | `04. Trạm sạc/` | `GSM_DRIVE_TRAM_SAC` | `1773FXu6u1WdcunF6UJ-dkG5KpN7dyls2` | Doc quy định vận hành trạm sạc; Sheet trạm, cổng sạc |
   | `05. Điều phối/` | `GSM_DRIVE_DIEU_PHOI` | `11ZTVOTE4-f_EM_SQmS4187QW0AoYYxkC` | Doc quy định điều phối cung - cầu; Sheet hệ số nhu cầu |
   | `06. Cảnh báo vận hành/` | `GSM_DRIVE_CANH_BAO` | `1lFDzWUyHUj-7IL-Z4lZVvWJxwjjTynn_` | Doc chính sách cảnh báo; Sheet quy tắc cảnh báo |
   | `07. Kế hoạch - Phương án/` | `GSM_DRIVE_KE_HOACH` | `1bZMtlHOajBlImuGvdEzJ0QUL2dpGXv21` | Doc quy trình phân tích nguyên nhân và lập phương án; Sheet tham số mô phỏng, tiêu chí đánh giá |
   | `07. …/Phương án đã trình/` | `GSM_DRIVE_PHUONG_AN` | `10CEVzm4onFg1dwRFzxY2iGIlrqZlmOXu` | phương án đã trình (nơi ghi) |
   | `08. Báo cáo/` | `GSM_DRIVE_BAO_CAO` | `1IUrGv_YqL6N_LnmsLMVNg60C7vi-3oIB` | báo cáo ca theo năm/tháng (nơi ghi) |

   Id là của Drive mock hiện tại (không phải secret nhưng gắn với org) — chỉ ghi ở đây làm ví dụ local; Template chỉ tham
   chiếu `env:NAME`. Google Docs / Google Sheets / file text (`.md`, `.txt`, `.csv`) đọc được; PDF, ảnh, Office nhị phân
   bị bỏ qua khi nạp corpus (màn Kết nối liệt kê). Corpus chỉ lấy **Doc** của thư mục phòng ban (`file_types: [document]`),
   Sheet cạnh bên agent đọc bằng tool khi cần; `02. Đội xe` nạp đệ quy (gồm `Pháp lý/`), `07` không đệ quy (không lấy
   phương án đã trình). Sheet còn nằm ở gốc `GSM/` (chưa được chuyển vào thư mục phòng ban) chỉ A01 thấy; thư mục trống
   còn sót (`tai_lieu`, `du_lieu`, `lam_viec`) không ảnh hưởng.
2. **Chia sẻ.** Chia sẻ thư mục GSM cho tài khoản Google mà org dùng để kết nối (khuyến nghị tài khoản riêng cho agent) với
   quyền **Editor** nếu cần ghi Sheet, **Viewer** nếu chỉ đọc. Tài khoản đó thấy gì thì connector thấy nấy; giới hạn theo
   agent do `connector_scopes` của từng agent (Spec 039).
3. **Biến môi trường** (`.env` của API/worker; xem `.env.example`): đặt các biến ở bảng trên = id thư mục (phần cuối URL
   `drive.google.com/drive/folders/<id>`). Biến rỗng → corpus dùng biến đó `pending`, tool Google dùng biến đó bị từ chối
   (`config_error`). Các biến `GSM_DRIVE_FOLDER_*` cũ (Spec 032) không còn dùng.
4. **Server Google** (`npm run mcp:google`, OAuth của org; hướng dẫn `docs/guides/google-drive-mcp-setup.md`) phải chạy
   khi validate/seed (discover manifest) và khi agent chạy.
5. **Seed** như mục 5 (`template:seed`). Seed thử nạp corpus ngay; org chưa kết nối Google thì corpus `pending`, seed vẫn
   thành công.
6. **Kết nối Google**: đăng nhập bằng tài khoản quản trị org (`Quản trị org` của people file) → trang **Kết nối** → mục
   Google Drive và Sheets → **Kết nối** → đăng nhập, cho phép (kể cả quyền ghi Sheets nếu cần ghi).
7. **Làm mới corpus**: trang Kết nối → khối **Corpus** → **Làm mới** từng corpus (hoặc `POST /api/v1/corpora/<id>/refresh`).
   Mỗi lần làm mới lưu một snapshot; run mới dùng snapshot mới, run đang chạy giữ bản đã ghim. Sửa file trên Drive xong
   thì làm mới lại.

Agent ↔ thư mục (`connector_scopes.google-workspace`: `read` cho tool đọc, `write` cho effect ghi; thư mục con được
phép theo cha):

| Agent | Đọc | Ghi (qua effect có duyệt) | Corpus |
| --- | --- | --- | --- |
| A01 | toàn bộ `GSM/` | `07 › Phương án đã trình`, `08. Báo cáo` | 01, 07 |
| A02 | 01, 02 (gồm Pháp lý), 03 | 02, 03, 08 | 01, 02, 03 |
| A03 | 01, 04 | 04, 08 | 01, 04 |
| A04 | 01, 05 | 05, 08 | 01, 05 |
| A05 | 06 | — | 06 |

Sheet làm cho người đọc: agent gọi `sheets_describe` (khối bảng,
header nhiều dòng, ô gộp, hàng ẩn, công thức, ghi chú) rồi `sheets_read`. Sửa Sheet (A01–A04) chỉ qua effect
`sheets_*` (thư mục ghi theo `write` của agent đề xuất) — người duyệt thấy diff trước → sau theo ô; ô công thức không bị ghi đè/xóa trừ khi đối số khai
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
  cấu trúc, kiểm tham số trước khi chạm DB, điều kiện thời gian, danh mục view khớp 011 và bộ sinh v3, phát hiện lệch schema).
- `backend/tests/unit/test_green_sm_template.py`: validate + discover, cô lập tool/corpus, `result: file`, skill, trigger,
  model, role D07, prompt/skill không cài kịch bản.
- `backend/tests/integration/test_fleet_db.py` (PostgreSQL, slice 21–29/09/2026): smoke 002, digest tất định, lệch schema,
  đồng hồ frozen/accelerated/real + trần dữ liệu, cô lập bằng role, describe/filters/trần dòng-byte.
- `backend/tests/integration/test_fleet_db_metrics.py` (PostgreSQL, cùng slice): tool chỉ số khớp phép tính độc lập
  trên export cùng view/mốc và bảng tính sẵn (`kpi_snapshot`, `summary_*`); role miền khác bị PostgreSQL từ chối.
- `backend/tests/integration/test_green_sm_flow.py` (PostgreSQL + runner + fleet-db + client OpenAI giả): câu hỏi tỷ lệ
  sẵn sàng thấp tại mốc đóng băng A01 → A02/A03 → export → sandbox → báo cáo có công thức và cite; routine A05 → export →
  sandbox → effect → duyệt → task.

Model scripted trong test không chứng minh chất lượng suy luận; chất lượng cần quan sát với model thật.
