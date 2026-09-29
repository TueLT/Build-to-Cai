# Template `green_sm_fleet` — Green SM Fleet Intelligence (mock data)

Template cho nhóm agent đầu tiên của Ban Quản lý đội xe & phương tiện, theo spec v3 của team AI ("Green SM Fleet
Intelligence — đặc tả agent và quan hệ phối hợp", 9 tool, 5 agent). Toàn bộ dữ liệu là mock data tổng hợp.

**Mục đích vòng đầu: quan sát hành vi agent để hiểu và tinh chỉnh.** "Kết quả mong đợi" của K1–K4 trong README mock
data là giả định của team AI, dùng để so sánh khi quan sát; không được cài vào prompt, skill hay tool. Prompt mô tả vai
trò, dữ liệu sở hữu, tool trả gì, ranh giới cô lập và cách báo cáo; kết luận thuộc về agent, con số thuộc về tool tất
định.

> README nằm trong `eval/` vì validator Template chỉ nhận các file/thư mục của layout (`README.md` ở gốc thư mục Template
> bị báo "không thuộc layout Template"). File trong `eval/` đi theo nội dung Template version (digest, export).

## 1. Thành phần

| Thành phần | Vị trí |
| --- | --- |
| MCP server fleet (9 tool, chỉ đọc, tất định) | `tools/mcp_fleet/server.py` + `fleet_data.py`, `fleet_rules.py`, `fleet_tools.py`, `fleet_scenario.py`, `fleet_contracts.py` |
| Đồng bộ dữ liệu Drive → local | `tools/mcp_fleet/sync.py` (`npm run fleet:sync`) → `.local/fleet_data/` (gitignored) |
| Đọc thẳng Drive (nguồn `drive`, cache ngắn) | `tools/mcp_fleet/drive_source.py` (dùng chung code duyệt/tải của `sync.py`), xem §8.1 |
| Bản seed đóng băng cho test | `tools/mcp_fleet/fixtures/seed/` (CSV/MD, cùng layout với bản đồng bộ) |
| Job tính KPI | `tools/mcp_fleet/kpi_job.py` (`npm run fleet:kpi`, mặc định chỉ kiểm) |
| Công cụ quan sát | `tools/mcp_fleet/observe.py` (`npm run fleet:observe`) → `.local/observations/` (gitignored) |
| Template | `templates/green_sm_fleet/` (agent, role, tool, corpus, skill, effect, trigger) |
| Người mẫu (tổng hợp) | `configs/environments/local/people.yaml` (org `org-green-sm`): `user-fleet-director` (giam-doc-van-hanh), `user-fleet-manager` (quan-ly-doi-xe), `user-fleet-admin` (org-admin), `user-fleet-no-role`; chép vào `apps/web/src/api/identities.ts` cho màn đăng nhập. ID không chứa "gsm" vì people file dùng chung bị test chặn từ khóa kịch bản cũ |
| Connector | mục `fleet` trong `configs/environments/local/mcp-directory.yaml` (cổng 8767, bearer `CAI_FLEET_MCP_SHARED_TOKEN`, tier R) |
| Model | `configs/models.json`: `model-gsm-orchestrator` (A01, `gpt-5.6-terra`), `model-gsm-specialist` (A02–A04, `gpt-5.6-luna`), `model-gsm-notify` (A05, `gpt-5.6-luna`) — Project Lead chọn; đổi model là sửa một dòng |

Không sửa core platform: MCP server là server ngoài core, dùng connector `mcp` có sẵn.

## 2. Đối chiếu spec v3

| Mục spec | Cài đặt |
| --- | --- |
| §1.3 danh sách agent | `gsm-quan-ly-doi-xe` (A01), `gsm-tinh-trang-xe` (A02), `gsm-ha-tang-sac` (A03), `gsm-nhu-cau-khu-vuc` (A04), `gsm-noti-bot` (A05) |
| §1.4–1.5 quyền gọi | A01 `delegates` = A02, A03, A04; A02–A05 không giao việc cho ai; không có cạnh A05 → A01. Giao việc song song là outcome `delegate` nhiều đích của platform |
| §1.6 lớp bảo vệ | Playbook = skill `phan-tich-nguyen-nhan`, `lap-lich-bao-duong` của A01; vòng xác nhận = `validate_plan_*` qua giao việc; số liệu từ tool tất định; audit/run/approval của platform |
| §2 hồ sơ agent | `agents/*.yaml`; mỗi agent chỉ bind tool của mình |
| §3.1 9 tool | Đủ 9 tool, contract chung §6.1 (`contract, status, data_as_of, quality_flag, rule_version, limitations, errors, evidence, truncated` + `dataset`), ≤ 7.500 ký tự, `top_n` mặc định 10, lỗi nghiệp vụ trong payload |
| §3.2 chức năng platform | delegate, audit/run/approval, effect → role (`canh_bao_doi_xe`, `trinh_phuong_an`); không xây `send_alert`, `log_decision`… |
| §4.1 luồng K1/K3/K4 | skill `phan-tich-nguyen-nhan` (theo playbook loại 1) |
| §4.2 luồng K2 | skill `lap-lich-bao-duong` (theo playbook loại 2): giao việc → `run_scenario` → vòng điều chỉnh → vòng xác nhận → effect `trinh_phuong_an` chờ quản lý duyệt |
| §5.1–5.4 định nghĩa | Cài trong tool (`fleet_rules.py`): trạng thái ưu tiên, KPI sẵn sàng, bảo dưỡng km/tháng + kiểm tra nội bộ 14 ngày, khóa pháp lý |
| §6 contract | Đủ contract §6.2; `FleetAssessment`/`FleetRecommendation` do model A01 viết (instructions) |
| §7.2 quyền đọc | Qua binding corpus của từng agent (model): 00_shared → A01–A04; quy tắc xe → A02; quy định trạm → A03; tham số mô phỏng → A01; A05 không corpus. Tool chỉ đọc folder của agent sở hữu (trừ `run_scenario` và kiểm khóa tham chiếu ở §4) |
| §7.4 lỗi dữ liệu | Thiếu SoC → `partial_missing`; snapshot trễ → `stale` + trạng thái `CHUA_RO`; `vehicle_id` không tồn tại → `errors`; cooldown → `suppressed[]` |
| §8 thứ tự | Đủ công cụ cho K1, K3, K4, K2 |

## 3. Tool trên bản seed (số liệu tool trả, không phải kết luận)

| Tool | Gọi thử | Kết quả chính | Ký tự |
| --- | --- | --- | --- |
| `evaluate_alert_rules` | `2026-12-28T06:00` | R01 D03 (50), D04 (25), D05 (33); R03 D05 (2); R05 KV02 (3); R02 không đánh giá (thiếu 7 ngày lịch sử) | 2448 |
| `evaluate_alert_rules` | `latest` (22:00) | R04 D01 (62 < 75); R01 D03/D04 và R05 KV02 bị chặn do cooldown 1440 phút | 1936 |
| `get_vehicle_snapshot` | KV02, 06:00 | 3/8 sẵn sàng (37,5%); KHOA_PHAP_LY/het_bao_hiem 1 (20%), SUA_CHUA/cho_phu_tung 3 (60%), SUA_CHUA/dang_sua 1 (20%) | 3058 |
| `get_vehicle_snapshot` | KV03, 06:00 | 5/7 (71,4%); D05 1/3; CHO_SAC 2 (100%); V024 thiếu SoC → `partial_missing` | 2446 |
| `get_vehicle_snapshot` | D01, 22:00 | 5/5 (100%) | 1746 |
| `get_vehicle_snapshot` | D03, 22:00 | 1/4 (25%), V013 `CHUA_RO` (live cuối 13:40) → `stale`; bỏ xe chưa rõ: 33,3% | 2456 |
| `get_charging_snapshot` | ST02, 05:00–08:00 | 2/6 cổng ô tô lỗi (P0203 từ 24/12, P0205 từ 25/12); chờ TB 61,7 phút, P90 95; nghẽn 05h, 06h, 07h | 2136 |
| `get_regional_demand` | D01, ca đêm 28/12 | taxi cần 3 (tối thiểu 2); tài xế taxi đăng ký 4, thực tế 1; đáp ứng 52/84 = 61,9%; 22h taxi dự báo 14, thực 8, thất bại 6 | 2054 |
| `get_regional_demand` | ALL, 31/12–01/01 | hệ số 1,6 (31/12 và 01/01 ca chiều/đêm), 1,3 (01/01 sáng); dự báo 22h 31/12 D01 22 → 35,2; không có số tài xế tương lai (`PARTIAL`) | 5415 |
| `get_maintenance_snapshot` | ALL, 28/12–03/01 | 9 xe đến hạn (V001, V002, V003, V006, V007, V011, V014, V018, V019); đăng kiểm V001, V006 hết 02/01; X02 còn 0 suất tới 02/01; 3 mã phụ tùng tồn 0 (lead time 14/14/21 ngày) | 7179 |
| `run_scenario` | 2 phương án thử | baseline điểm 65,5, thiếu 224 ô-xe, 33 ô dưới tối thiểu; phương án sớm ở X01/X03 khả thi; phương án dồn X02 ngày 31/12 vi phạm hạn bảo dưỡng + hạn đăng kiểm, quá tải X02 5 xe | 6338 |
| `validate_plan_*` | | xe: VETO khi xưởng hết suất/quá hạn/xe đang nằm xưởng; sạc: từ chối danh sách xe/SoC, VETO khi thêm xe vào trạm đang nghẽn có ≥30% cổng ô tô lỗi; nhu cầu: VETO khi số xe còn lại < tối thiểu | < 1500 |

Job KPI tái tạo đúng 48/48 giá trị `kpi_snapshot` của seed (so với dữ liệu Drive đồng bộ ngày chạy).

## 4. Giả định cho điểm spec/dữ liệu còn mơ hồ

- **Trạng thái tại thời điểm `at`:** dòng `vehicle_status_log` gần nhất có ts ≤ at, cộng khóa pháp lý tính từ `ho_so_phap_ly`
  và `trang_thai_tai_san = thanh_ly`; lấy trạng thái ưu tiên cao nhất. Trạng thái vận hành (ưu tiên ≥ 5) cần snapshot live
  không cũ hơn **2 giờ** (D08), nếu không → `CHUA_RO`, tính là chưa sẵn sàng (có thêm `pct_if_unknown_excluded`). Live và
  log lệch nhóm sẵn sàng (khi live mới hơn log) → `inconsistent`. Không có `at` → mốc snapshot live mới nhất.
- **Job KPI** dùng log + pháp lý, **không** dùng telematics (định nghĩa KPI: "sinh từ vehicle_status_log và summary"), nên
  tái tạo được seed nhưng khác A02 với xe dữ liệu cũ (D03 lúc 22:00: KPI 50%, A02 25%/33,3%). `ty_le_dap_ung_nhu_cau` đầu
  ca lấy từ `summary_cung_cau_ngay` của chính ca đó (seed làm vậy, dù số của cả ca chưa có lúc đầu ca).
- **Cảnh báo:** KPI tỷ lệ ở phạm vi khu vực = trung bình không trọng số của các điểm; `so_voi_tb_7_ngay` cần 7 ngày cùng giờ,
  thiếu thì `not_evaluated`; cooldown tính lại từ lịch sử `kpi_snapshot` (D15), không phải lịch sử cảnh báo đã gửi thật.
- **Bảo dưỡng:** mốc km = bội số kế tiếp của `chu_ky_km` (mốc đã qua coi như đã làm); mốc tháng = kỷ niệm kế tiếp từ lệnh
  `dinh_ky_km` gần nhất, không có thì từ `ngay_khai_thac`; km/ngày giả định taxi 250, xe máy 45 (D05); kiểm tra nội bộ 14
  ngày chỉ tính cho xe có lịch sử `kiem_tra_2_tuan`. Suất xưởng/ngày = `cong_suat_xe_ngay × khoang trống / so_khoang`, khoang
  bị chiếm bởi lệnh mở tới hết `ngay_du_kien_xong`.
- **Nhu cầu (D04):** xe cần theo ca = `ceil(so_xe_muc_tieu × hệ số)`, hệ số ca = hệ số lớn nhất trong các giờ của ca (dòng
  `su_kien` áp cho mọi ngày có cột `su_kien`, gồm cả 01/01 và 02/01); tối thiểu = `so_xe_toi_thieu`. `chuyen_per_xe_gio`
  chưa dùng (dùng thì mọi điểm đều thiếu xe với quy mô seed).
- **Sạc:** cổng không có log = hoạt động (quy định trạm §3); trạng thái cổng lấy tại cuối khung; nghẽn = lấp đầy ≥ 90% và
  có xe chờ; P90 theo nearest-rank.
- **`run_scenario` (D04, D06, D10):** cung theo điểm gốc × ca × loại xe; hành động bảo dưỡng chiếm các ca giao giờ mở cửa
  xưởng (đăng kiểm ngoài xưởng: 07:00–17:00), cùng xe cùng ngày chỉ mất một lần (gộp); bảo dưỡng vào/trước ngày đến hạn
  đáp ứng mọi hạng mục đến hạn; ràng buộc cứng theo `sim_tieu_chi_danh_gia` (quá hạn bảo dưỡng, hết hạn đăng kiểm trong
  cửa sổ mà không có `dang_kiem`); xe đang nằm xưởng vào ngày đến hạn không tính quá hạn. Điểm = trung bình trọng số mức
  đạt của tiêu chí mềm; proxy đáp ứng = Σ min(có, cần)/Σ cần (chưa tính tài xế); hàng chờ sạc = chờ TB lịch sử × tỷ lệ xe
  khả dụng khu vực (chưa mô phỏng SoC). Kiểm tra nội bộ chỉ báo, không là ràng buộc cứng (D05). `so_vong_dieu_chinh_toi_da`
  trả trong kết quả; platform không ép số vòng (A01 tự tuân theo skill).
- **Lỗi locale:** số nhận cả dấu phẩy thập phân; cột lat/lon của seed bị mất dấu chấm (`210.368`) nhưng không tool nào dùng
  tọa độ.

## 5. Lệch so với spec và lý do

| Lệch | Lý do |
| --- | --- |
| `options` của `run_scenario` và `plan_part` của `validate_plan_*` là **chuỗi JSON** | Platform chỉ nhận `inputSchema` phẳng, scalar (không mảng/object lồng) |
| A05 đề xuất effect `canh_bao_doi_xe` **cần người duyệt** trước khi tới quản lý | Quyết định Project Lead: mọi effect cần duyệt; cảnh báo không cần duyệt là spec sau |
| A01 trình phương án bằng effect `trinh_phuong_an` (duyệt xong thành task ghi nhận cho role quản lý) | Approval của platform gắn với proposal/effect |
| `get_charging_snapshot` kiểm `vehicle_id` của phiên sạc với danh mục xe (chỉ để báo `errors`, không trả thông tin xe) | README seed yêu cầu `V099` xuất hiện trong `errors`, nhưng A03 không sở hữu danh mục xe |
| Không khai evidence rule | Xem §7 (khoảng trống platform) |
| `role_nhan` trong dữ liệu là `quan_ly_doi_xe`, role của Template là `quan-ly-doi-xe` | ID role của platform không nhận dấu gạch dưới; effect đi theo `recipient_role` trong `effects.yaml` |

## 6. Quyết định mở và mặc định hiện tại

| ID | Mặc định trong Template/tool | Sửa ở đâu |
| --- | --- | --- |
| D03 ngưỡng/cooldown | Theo `noti_bot/quy_tac_canh_bao` (Drive) nguyên trạng | Sheet trên Drive → `npm run fleet:sync` (nguồn `drive`: tự thấy sau một chu kỳ cache) |
| D04 tham số mô phỏng | Tối thiểu theo `ke_hoach_phan_bo`; km/ngày 250/45; `chuyen_per_xe_gio` chưa dùng | Sheet/Doc trên Drive; công thức ở `fleet_scenario.py` |
| D06 trọng số, ràng buộc cứng | Theo `sim_tieu_chi_danh_gia` nguyên trạng | Sheet trên Drive |
| D07 role | `quan-ly-doi-xe`: hỏi A01, xem bằng chứng, duyệt yêu cầu của mình, giám sát agent, nhận cảnh báo; `giam-doc-van-hanh`: xem cấu hình mọi agent, tự hỏi A01–A04 và duyệt yêu cầu của mình, không cấu hình, không chạy A05; `org-admin`: toàn quyền như Template mẫu. Platform chỉ cho **người khởi tạo** duyệt | `roles.yaml` |
| D10 số vòng điều chỉnh | 3 (tham số mô phỏng); A01 tự tuân theo skill | Doc trên Drive + corpus `tham-so-mo-phong` |
| D15 lịch sử cảnh báo | Tính lại từ `kpi_snapshot` | `fleet_tools.evaluate_alert_rules` |
| D16 model | A01 `gpt-5.6-terra`; A02–A05 `gpt-5.6-luna` (Project Lead chọn) | `configs/models.json` |
| D08 dữ liệu cũ | Live cũ > 2 giờ → `CHUA_RO`, status `PARTIAL` | `fleet_rules.STALE_HOURS` |

## 7. Khoảng trống platform đã gặp (không sửa core; đi vòng trong Template)

1. **Evidence rule chỉ AND và áp toàn Template.** Không diễn đạt được "số liệu phải đến từ MỘT trong các tool fleet"; rule
   một tool sẽ chặn nhầm báo cáo cite tool khác. Hiện dựa vào bất biến platform (mọi observation phải cite source có thật
   trong cây run) + instructions.
2. **Layout Template không nhận file khác** (README, people file) ở gốc thư mục → README đặt ở `eval/`, người mẫu ở people
   file local.
3. **`inputSchema` MCP chỉ phẳng/scalar** → danh sách truyền dạng chuỗi JSON (model phải tự serialize).
4. **Người duyệt luôn là người khởi tạo run**; cảnh báo routine của A05 do người giám sát A05 (quản lý) duyệt.
5. **Budget cây mặc định 48 lượt model** (`CAI_RUN_TREE_MAX_MODEL_STEPS`): luồng K2 đủ (giao việc 3 agent, mô phỏng, tối đa
   3 vòng điều chỉnh, vòng xác nhận) có thể chạm trần → `tree_budget_exceeded`. Đây là biến môi trường, không phải core.
6. Kết quả tool do chính run gốc gọi (A01 `run_scenario`, A05 `evaluate_alert_rules`) không xem được qua source viewer
   (giới hạn đã biết của §14 platform-core); trace quan sát lấy args/kích thước từ nhật ký của MCP server fleet.
7. Routine chạy theo lịch khi worker chạy và gọi model thật mỗi đầu ca; dữ liệu mock đứng yên nên mọi lần đánh giá cùng
   mốc mới nhất.

## 8. Cách chạy local

```shell
# 1. Dữ liệu: tải mock data từ Drive (link-share, không cần credential) vào .local/fleet_data
npm run fleet:sync
npm run fleet:kpi                       # kiểm job KPI so với kpi_snapshot (thêm -- --write để ghi lại)

# 2. .env: đặt CAI_FLEET_MCP_SHARED_TOKEN (giá trị ngẫu nhiên dài) và OPENAI_API_KEY; CAI_MCP_DIRECTORY_FILE trỏ
#    configs/environments/local/mcp-directory.yaml (đã có mục fleet, cổng 8767)
npm run mcp:fleet                       # terminal riêng (hoặc để dev:all tự chạy khi có token), cần shell có token

# 3. Template
npm run db:up && npm run db:migrate
npm run template:validate -- templates/green_sm_fleet
npm run template:seed -- templates/green_sm_fleet --org org-green-sm --people configs/environments/local/people.yaml

# 4. Chạy platform (API + worker + web; mcp:fleet chạy kèm khi .env có CAI_FLEET_MCP_SHARED_TOKEN)
npm run dev:all                         # đăng nhập web bằng "Quản lý phụ trách đội xe (mẫu Green SM)"

# 5. Quan sát (gọi model thật qua worker đang chạy): trace ở .local/observations/<thời điểm>-<nhãn>/
npm run fleet:observe -- --persona user-fleet-manager --label k1 --prompt "<câu hỏi của quản lý>"
npm run fleet:observe -- --trigger canh-bao-dau-ca-sang --label a05
```

`npm run mcp:fleet` đọc token từ môi trường của shell (không đọc `.env`); `dev:all` chuyển token từ `.env` sang server.
Server tự dùng bản seed đóng băng nếu chưa đồng bộ dữ liệu. Seed lại sau khi sửa Template:
`npm run template:seed -- templates/green_sm_fleet --org org-green-sm --people configs/environments/local/people.yaml --force-new-version`
(export trước nếu đã sửa agent qua UI).

### 8.1. Nguồn dữ liệu của server: `sync` | `seed` | `drive`

Chọn bằng `CAI_FLEET_DATA_SOURCE` trong `.env` (dev:all chuyển sang server) hoặc `npm run mcp:fleet -- --source drive`.

| Nguồn | Server đọc | Khi nào dùng |
| --- | --- | --- |
| `sync` (mặc định) | `.local/fleet_data` (`CAI_FLEET_DATA_DIR`) do `npm run fleet:sync` tải; thiếu thì bản seed đóng băng | Mặc định: không phụ thuộc mạng lúc chạy, dữ liệu chỉ đổi khi chủ động đồng bộ, không đổi hành vi dev/test hiện có |
| `seed` | Luôn bản seed đóng băng `tools/mcp_fleet/fixtures/seed` | So sánh với số liệu trong README này, tái lập lỗi |
| `drive` | Thẳng thư mục Drive `CAI_FLEET_DRIVE_FOLDER_ID`, cache `CAI_FLEET_DRIVE_CACHE_SECONDS` giây (mặc định 60; `0` = đọc lại mỗi lượt gọi) | Team AI sửa Sheets tại chỗ và muốn agent thấy ngay, không cần chạy `fleet:sync` |

**Chỉ dùng `drive` cho mock data tổng hợp.** Server đọc qua endpoint export công khai của file chia sẻ bằng link, không
credential: ai có link đều đọc được. Dữ liệu thật phải chuyển sang nguồn có xác thực (D02) trước.

Cách `drive` hoạt động:

- Duyệt cây thư mục như `fleet:sync` (sửa/thay Sheet tại chỗ là đủ; đổi tên file hay tách nhiều tab thì server coi là thiếu
  file), chỉ tải các file server cần (27 sheet + 1 doc), song song tối đa 10 request; HTTP 429/5xx thử lại với thời gian chờ
  tăng dần (theo `Retry-After` nếu có). Parse, xử lý dấu phẩy thập phân và giờ Việt Nam dùng đúng code của nguồn `sync`,
  nên cùng nội dung → cùng contract và cùng `dataset.version`.
- **Mỗi lượt gọi tool dùng đúng một bộ dữ liệu.** Mỗi lần làm mới tải TOÀN BỘ file rồi mới thay bộ
  dữ liệu trong một bước; lượt gọi đang chạy vẫn tính trên bộ cũ. Không bao giờ trộn sheet của hai lần làm mới.
- `dataset` trong mọi contract: `{"source": "drive", "version": <hash nội dung>, "fetched_at": <lần đọc Drive thành công
  gần nhất, giờ VN>}`. Cùng input + cùng `version` → cùng output (chỉ `fetched_at` khác).
- Làm mới lỗi (mất mạng, 429 hết lượt thử, thiếu sheet, export trả trang đăng nhập vì file chưa chia sẻ) → dùng bộ tốt gần
  nhất, `quality_flag` tối thiểu `stale`, `limitations` mở đầu bằng "dữ liệu Drive chưa làm mới được (<lý do>); dùng bản
  lúc <fetched_at>"; thử lại sau một chu kỳ cache. Chưa từng đọc được lần nào → tool trả contract `status: FAILED`,
  `errors[0].code = data_unavailable` (server vẫn chạy, không crash).
- **Làm mới nền:** server nạp Drive lúc khởi động rồi một thread làm mới mỗi chu kỳ cache (tối thiểu 5 giây). Lượt gọi tool
  chỉ đọc bộ dữ liệu trong bộ nhớ, không bao giờ chờ Drive (một lượt tải đủ mất khoảng 9–17 giây, sát
  `CAI_MCP_TIMEOUT_SECONDS`). Dữ liệu trên Drive đổi → agent thấy sau tối đa khoảng một chu kỳ cache + thời gian tải.
- Job KPI (`npm run fleet:kpi`) luôn đọc thư mục local: ở nguồn `drive`, server lấy `kpi_snapshot` từ sheet trên Drive.
  Kiểm với bản Drive hiện tại bằng `npm run fleet:sync && npm run fleet:kpi`; `--write` chỉ ghi file local, muốn server
  thấy thì cập nhật sheet `kpi_snapshot` trên Drive.

Gợi ý câu hỏi quan sát (câu hỏi của quản lý, không kèm đáp án): sau cảnh báo đầu ca sáng 28/12/2026, hỏi vì sao tỷ lệ
sẵn sàng ở một khu vực/điểm thấp; sau cảnh báo ca đêm, hỏi vì sao tỷ lệ đáp ứng ở một điểm thấp; yêu cầu lập lịch bảo
dưỡng/đăng kiểm cho các xe đến hạn từ 28/12/2026 tới 03/01/2027 để không ảnh hưởng dịp Tết Dương lịch.

## 9. Kiểm thử

- `backend/tests/unit/test_mcp_fleet.py`: 9 tool trên bản seed (contract, ≤ 8.000 ký tự, tất định, lỗi dữ liệu, tổng 100%,
  từ chối số liệu trong `run_scenario`, job KPI, nạp lại dữ liệu), server qua client MCP của cAI (bearer, chỉ đọc, schema).
- `backend/tests/unit/test_fleet_sync.py`: đồng bộ với HTTP giả.
- `backend/tests/unit/test_fleet_drive.py`: nguồn `drive` với Drive giả (HTTP giả, không gọi mạng): contract giống `sync`,
  cache/làm mới, một bộ dữ liệu mỗi lượt gọi, lỗi làm mới → `stale`, chưa nạp → `FAILED`, 429, chọn nguồn qua env.
- `backend/tests/unit/test_green_sm_template.py`: validate + discover, cô lập tool/corpus, model, role D07, prompt không cài
  kịch bản.
- `backend/tests/integration/test_green_sm_flow.py` (PostgreSQL): A01 → A02 + A03 song song → trả lời cite nguồn MCP;
  A01 `run_scenario`; routine A05 → effect → duyệt → task.

Model scripted trong test không chứng minh chất lượng suy luận; chất lượng cần quan sát với model thật.
