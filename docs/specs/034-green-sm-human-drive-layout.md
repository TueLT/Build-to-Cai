# SPEC 034 — Template Green SM làm việc với Drive theo bố cục phòng ban của con người

- Trạng thái: **Draft (đã hiện thực, chờ Project Lead duyệt)**. Sửa [Spec 032](032-green-sm-google-drive.md) §5 (thư mục
  theo miền/agent) và bổ sung §1 (lọc loại file của corpus Drive).
- Nhánh: chưa tạo.
- **Sửa bởi [Spec 039](039-tool-catalog-agent-scopes.md):** binding/effect theo agent (`*_a01`…`*_a05`, §4) thay bằng tool
  và effect khai một lần + `connector_scopes` của agent; bảng thư mục đọc/ghi §4 giữ nguyên.
- Nguyên tắc (Project Lead): cAI giúp đội GSM đưa agent vào làm việc **trên dữ liệu sẵn có của họ**. Drive trông như Drive
  một công ty tự lập trước khi có AI — thư mục theo phòng ban, tên do người đặt, Google Docs quy định nằm cạnh Google
  Sheets mà Doc giải thích. Platform và Template thích nghi với bố cục đó, không bắt con người sắp Drive theo agent.
- Quyết định nền: Spec 016, 018, 022, 023, 032; ADR 009 (Template chỉ chứa cấu hình, core không có logic kịch bản),
  ADR 010 (chiến lược truy xuất theo corpus; số liệu qua tool).

## Mục tiêu

1. Template `green_sm_fleet` tham chiếu thư mục **phòng ban** (không còn thư mục theo agent `00_chung`, `tinh_trang_xe`,
   `ha_tang_sac`, `nhu_cau_khu_vuc`, `noti_bot`, `orchestrator`).
2. Corpus = các **Doc quy định** của một thư mục phòng ban; Sheet nằm cạnh không bị nạp vào `full_context` (trần token),
   agent đọc Sheet bằng tool khi cần.
3. Quyền Drive của từng agent theo phòng ban, **đọc và ghi tách riêng**; agent tìm file theo tên người đặt, không dựa vào
   id file hay tên kỹ thuật.

## Ngoài phạm vi

- Nội dung Docs/Sheets, đổi tên file, chuyển Sheet từ gốc `GSM/` vào thư mục phòng ban (người phụ trách Drive làm).
- Bind tool tạo file (`drive_create_file`) để agent tạo phương án/báo cáo mới — xem Câu hỏi mở.
- Phần fleet-db (Spec 035) và dữ liệu `fleet_mock`.
- Gọi hay sửa Drive thật từ code/test.

## Bố cục Drive (do Project Lead dựng)

```
GSM/
├── 01. Quy định chung/          Docs: định nghĩa trạng thái xe; định nghĩa KPI và ca vận hành — Sheets: geo, lịch
├── 02. Đội xe/                  Sheets: danh mục xe, thông số model
│   └── Pháp lý/                 Doc: quy định pháp lý phương tiện — Sheet: hồ sơ pháp lý
├── 03. Kỹ thuật - Bảo dưỡng/    Doc: quy định khai thác, bảo dưỡng, giao nhận xe — Sheets: lịch bảo dưỡng, năng lực xưởng
├── 04. Trạm sạc/                Doc: quy định vận hành trạm sạc — Sheets: trạm, cổng sạc
├── 05. Điều phối/               Doc: quy định điều phối cung - cầu — Sheet: hệ số nhu cầu
├── 06. Cảnh báo vận hành/       Doc: chính sách cảnh báo — Sheet: quy tắc cảnh báo
├── 07. Kế hoạch - Phương án/    Doc: quy trình phân tích nguyên nhân và lập phương án — Sheets: tham số mô phỏng, tiêu chí
│   └── Phương án đã trình/      nơi ghi phương án đã trình
└── 08. Báo cáo/                 nơi ghi báo cáo ca (theo năm / tháng)
```

- Thiết kế **không phụ thuộc** việc Sheet đã nằm đúng thư mục phòng ban: Sheet còn ở gốc `GSM/` chỉ A01 thấy tới khi được
  chuyển; thư mục trống còn sót (`tai_lieu`, `du_lieu`, `lam_viec`) không ảnh hưởng.
- Id thư mục không nằm trong Template/tài liệu core; bảng id của Drive mock hiện tại ở
  `templates/green_sm_fleet/eval/README.md` (ví dụ local).

## 1. Lọc loại file của corpus Drive (core, chung cho mọi Template)

- `WorkspaceDriveParams.file_types` (tùy chọn): tập con không trùng của `document` (Google Docs), `spreadsheet` (Google
  Sheets), `text` (`text/*`); chỉ dùng với `folder_id` (với `file_ids` là lỗi validate — đã chọn đúng file).
- Loader lọc danh sách `drive_list_folder` theo loại **trước khi** gọi `drive_export_text`; file bị lọc không phải lỗi, không
  ghi vào `skipped`. File loại không hỗ trợ (PDF, ảnh…) vẫn ghi `unsupported_file_type` như trước. Lọc xong không còn file →
  `empty` (corpus `pending`).
- Không khai = hành vi cũ; tham số nguồn của corpus cũ không đổi nên snapshot hiện có vẫn khớp nguồn.
- Validate Template dùng chính model tham số (connector library): giá trị lạ/trùng/rỗng bị từ chối.

## 2. Biến môi trường (thay `GSM_DRIVE_FOLDER_*`)

| Biến | Thư mục |
| --- | --- |
| `GSM_DRIVE_ROOT` | `GSM/` |
| `GSM_DRIVE_QUY_DINH_CHUNG` | `01. Quy định chung` |
| `GSM_DRIVE_DOI_XE` | `02. Đội xe` (gồm `Pháp lý/`) |
| `GSM_DRIVE_KY_THUAT` | `03. Kỹ thuật - Bảo dưỡng` |
| `GSM_DRIVE_TRAM_SAC` | `04. Trạm sạc` |
| `GSM_DRIVE_DIEU_PHOI` | `05. Điều phối` |
| `GSM_DRIVE_CANH_BAO` | `06. Cảnh báo vận hành` |
| `GSM_DRIVE_KE_HOACH` | `07. Kế hoạch - Phương án` |
| `GSM_DRIVE_PHUONG_AN` | `07. Kế hoạch - Phương án › Phương án đã trình` |
| `GSM_DRIVE_BAO_CAO` | `08. Báo cáo` |

`Pháp lý/` không cần biến riêng: `allowed_folders` và corpus đệ quy đã phủ thư mục con. Biến rỗng → corpus dùng biến đó
`pending`, tool dùng biến đó bị từ chối `config_error` (fail closed như Spec 032 §2).

## 3. Corpus (`corpora.yaml`)

Mọi corpus: `workspace_drive`, `file_types: [document]`, `full_context`, `readers` như Spec 032.

| Corpus | Thư mục | `recursive` | `max_tokens` |
| --- | --- | --- | --- |
| `gsm-quy-dinh-chung` | 01 | không | 6000 (2 Doc) |
| `gsm-doi-xe` | 02 | có (Pháp lý) | 4000 |
| `gsm-ky-thuat` | 03 | không | 4000 |
| `gsm-tram-sac` | 04 | không | 4000 |
| `gsm-dieu-phoi` | 05 | không | 4000 |
| `gsm-canh-bao` | 06 | không | 4000 |
| `gsm-ke-hoach` | 07 | không (không lấy phương án đã trình) | 4000 |

Trần tính theo ~3 ký tự/token, mỗi Doc hiện ~2,5–3,8 KB (~1.000–1.300 token), để dư khoảng 3 lần. Không có corpus cho
`Phương án đã trình` và `08. Báo cáo` (nơi ghi, không phải quy định). Corpus cũ (`gsm-chung`, `gsm-orchestrator`,
`gsm-tinh-trang-xe`, `gsm-ha-tang-sac`, `gsm-nhu-cau-khu-vuc`, `gsm-noti-bot`) bị bỏ; snapshot cũ không còn được ghim.

## 4. Quyền Drive theo agent (`tools.yaml`, `agents/*.yaml`, `effects.yaml`)

Tool id, risk tier, effect và cơ chế duyệt giữ nguyên Spec 032 (đọc RX gọi trực tiếp; ghi Sheet W/X chỉ qua effect
`kind: tool` có duyệt, diff trước → sau). Chỉ đổi `allowed_folders`; tool đọc và tool ghi của cùng agent khai riêng.

| Agent | Tool đọc (`allowed_folders`) | Tool ghi / effect `sheet_*` | Corpus |
| --- | --- | --- | --- |
| A01 | `GSM_DRIVE_ROOT` (toàn bộ, Project Lead 30/09) | `GSM_DRIVE_PHUONG_AN`, `GSM_DRIVE_BAO_CAO` | quy định chung, kế hoạch |
| A02 | `QUY_DINH_CHUNG`, `DOI_XE`, `KY_THUAT` | `DOI_XE`, `KY_THUAT`, `BAO_CAO` | quy định chung, đội xe, kỹ thuật |
| A03 | `QUY_DINH_CHUNG`, `TRAM_SAC` | `TRAM_SAC`, `BAO_CAO` | quy định chung, trạm sạc |
| A04 | `QUY_DINH_CHUNG`, `DIEU_PHOI` | `DIEU_PHOI`, `BAO_CAO` | quy định chung, điều phối |
| A05 | `CANH_BAO` | — (chỉ đọc, như trước) | cảnh báo vận hành |

- Khác Spec 032: A02–A04 không còn ghi vào thư mục dùng chung (quy định chung chỉ đọc); A01 đọc cả cây nhưng chỉ ghi vào
  nơi nộp phương án và báo cáo. A05 trước không đọc thư mục chung nên giữ nguyên (chỉ 06).
- Prompt/skill: mô tả Drive theo phòng ban, dặn tìm file theo tên người đặt bằng `drive_search_*`/`drive_list_folder_*`,
  không đoán id file, không nêu tên kỹ thuật của Sheet.

## Câu hỏi mở (Project Lead chốt)

1. A01 được ghi `Phương án đã trình` và `08. Báo cáo` nhưng chỉ bằng tool sửa Sheet có sẵn; tạo file phương án/báo cáo mới
   cần bind `drive_create_file` (đã có trong `tools/mcp_google`) + effect có duyệt — chưa làm vì ngoài phạm vi "giữ ngữ
   nghĩa ghi hiện có".
2. A01 có cần thêm corpus phòng ban khác (đội xe, trạm sạc…) trong context, hay đọc bằng tool khi cần là đủ (hiện: tool).
3. Tên Sheet trên Drive còn dạng kỹ thuật (`raw__…`, `sim__…`); agent tìm được theo tên hiện có, nhưng mục tiêu "tên người
   đặt" cần người phụ trách Drive đổi tên.

## Acceptance criteria

1. `file_types`: tham số hợp lệ/không hợp lệ đúng như §1; loader trên fake Google: thư mục có Doc + Sheet + thư mục con →
   `[document]` + `recursive` chỉ nạp Doc (kể cả thư mục con), `[spreadsheet]` chỉ Sheet, PDF vẫn `unsupported_file_type`,
   không còn loại khớp → `empty`; không khai → như cũ.
2. Template validate + discover (fleet-db thật không DB + Google fake): corpus, `allowed_folders` đọc/ghi, effect đúng bảng
   §3–§4; không biến `GSM_DRIVE_FOLDER_*` nào còn trong Template.
3. Luồng mẫu (model scripted, org chưa kết nối Google): A02 nhận ba corpus `gsm-quy-dinh-chung`, `gsm-doi-xe`,
   `gsm-ky-thuat` ở trạng thái pending, run vẫn chạy hết.
4. Unit, integration, web liên quan xanh; chạy đủ bộ một lần trước merge.

## Verification

- `backend/tests/unit/test_drive_corpus_config.py` (tham số `file_types`, loader lọc loại), `test_green_sm_template.py`
  (corpus, `allowed_folders` đọc/ghi, effect), `backend/tests/integration/test_green_sm_flow.py` (corpus của A02).
- `npm run template:validate -- templates/green_sm_fleet` cần MCP server Google (`npm run mcp:google`) và fleet-db đang
  chạy để discover.
- Sau khi đặt biến: seed lại Template (`--force-new-version`), kết nối Google, làm mới 7 corpus ở trang Kết nối.
