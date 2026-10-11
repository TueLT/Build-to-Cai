# SPEC 032 — Template đọc/ghi Google Drive qua kết nối của org; Template chỉ chứa cấu hình

> Tên tool đổi theo [Spec 063](063-tools-skills-naming-and-capabilities.md): `drive_list_folder` → `drive_list`, `sheets_outline` → `sheets_describe`, tool_id `sheets_read_rendered` → `sheets_read`; effect `sheet_*` → tên tool ghi (`sheets_update_cells`…).

- Trạng thái: **Approved (thiết kế)** — 30/09/2026. Project Lead chọn:
  - Template Green SM đọc **hai nguồn**: (1) DB mock `fleet_mock` qua connector `fleet-db` (mô phỏng nền tảng ngoài stream dữ liệu GSM thời gian thực — Spec 028); (2) **Google Drive** (Docs + Sheets) qua kết nối Google của org.
  - **Template không chứa nội dung/dữ liệu** (bỏ `fixtures/`); chỉ còn cấu hình (agent, role, tool, effect, trigger, skill, khai báo nguồn corpus).
  - **Từ điển dữ liệu** đi theo connector `fleet-db` (không nằm trong Template).
  - Nội dung nghiệp vụ (định nghĩa, quy tắc, tham số) và Sheet cấu hình/làm việc nằm trên Drive; quyền đọc theo agent; **đọc + ghi** (ghi qua effect có duyệt).
  - Skill (cách làm, công thức chỉ số + pandas mẫu) giữ trong Template như cấu hình.
- Nhánh: chưa tạo.
- **Sửa bởi [Spec 034](034-green-sm-human-drive-layout.md):** thư mục theo miền/agent và biến `GSM_DRIVE_FOLDER_*` ở §5 được
  thay bằng bố cục phòng ban của con người (`GSM_DRIVE_<PHÒNG BAN>`); corpus Drive thêm `file_types` (§1).
- **Bổ sung bởi [Spec 039](039-tool-catalog-agent-scopes.md):** giới hạn thư mục (§2) khai theo agent
  (`connector_scopes`), tool khai một lần; `allowed_folders` của binding vẫn nhận để tương thích.
- Quyết định nền: [Spec 016](016-google-workspace-mcp-and-connector-directory.md), [Spec 018](018-google-connector-org-oauth.md), [Spec 022](022-mcp-write-tools-and-connector-limits.md), [Spec 023](023-google-workspace-write-tools.md), [Spec 024](024-agent-code-sandbox.md), [Spec 028](028-fleet-mock-db-connector-and-sandbox-template.md), [ADR 010](../decisions/010-knowledge-retrieval-strategies.md), ADR 008.
- Thư mục Drive của Green SM (mock): `My Drive › cAI › Mock Data Template v1.1 › GSM/` (id `1sd-IDWpRB4Iwt3KleSCnFBQfBDaoBKJf`); thư mục con theo miền (`00_chung`, `tinh_trang_xe`, `ha_tang_sac`, `nhu_cau_khu_vuc`, `noti_bot`, `orchestrator`) do Project Lead/team AI tạo; nội dung do team AI viết. Template tham chiếu id bằng `env:NAME`, không hardcode.

## Mục tiêu

1. Corpus lấy nội dung từ Google Docs/Sheets trên Drive **qua kết nối Google của org** (trang Kết nối, Spec 018), không qua refresh token ingestion riêng; nội dung được nạp và **ghim theo phiên bản**, làm mới khi cần.
2. Tool Google bind theo agent được **giới hạn thư mục** (agent chỉ thấy file trong thư mục được phép).
3. Agent làm việc được với Sheet "làm cho người đọc": hiểu bố cục (ô gộp, header nhiều dòng, màu, ghi chú, công thức, hàng ẩn) và sửa có cấu trúc (thêm/xóa hàng, định dạng, ghi chú), mọi thay đổi qua effect có duyệt với **diff trước/sau** trên thẻ duyệt.
4. Template `green_sm_fleet` chỉ còn cấu hình; từ điển dữ liệu do `fleet-db` cung cấp.

## Ngoài phạm vi

- Nội dung thật của Docs/Sheets và sửa bộ sinh mock (team AI).
- Chạy lại `fleet:db:setup` / nạp dữ liệu mới vào `fleet_mock` (Project Lead: chưa chạy).
- Dùng MCP server Drive do Google host (`drivemcp.googleapis.com`) — chỉ ghi nhận hướng nghiên cứu.
- Browser/computer use (ADR 013).

## 1. Corpus từ Drive qua kết nối của org

- Connector corpus mới (ví dụ `workspace_drive`) đọc qua MCP server Google của deployment (`tools/mcp_google`, header org, token của org) — không đọc `CAI_GOOGLE_INGESTION_REFRESH_TOKEN`. Tham số: `folder_id` (mọi Docs/Sheets/text trong thư mục, không đệ quy trừ khi khai `recursive: true`) hoặc `file_ids`; nhận `env:NAME`.
- Nạp nội dung khi seed và khi **làm mới**: route admin `POST /corpora/{corpus_id}/refresh` (quyền `connector.manage` hoặc tương đương, `authorize` + `route_authorization.py`) và nút trên màn Kết nối/Quản trị; lưu snapshot (nguồn `gdrive:<file_id>@<modified_time>`), run ghim snapshot như corpus hiện có. Chiến lược `full_context` và `indexed` đều dùng được.
- Org **chưa kết nối Google** hoặc thư mục trống: seed vẫn thành công, corpus ở trạng thái `pending` (agent chạy được, context ghi rõ corpus chưa nạp); kết nối xong thì làm mới nạp được. Không lặng lẽ bỏ qua: trạng thái hiện trên màn quản trị.
- Connector corpus `google_drive`/`google_sheets` cũ (ADR 008, refresh token) giữ để không phá Template khác; ghi rõ trong tài liệu là cách cũ.

## 2. Giới hạn thư mục cho tool Google

- Binding tool Google trong `tools.yaml` nhận `allowed_folders` (danh sách id, `env:NAME`); platform truyền cho MCP server (header/tham số ẩn không để model sửa), server Google kiểm: file phải nằm (trực tiếp hoặc qua cây thư mục) trong thư mục được phép, `drive_search` chỉ tìm trong các thư mục đó, tạo file chỉ vào thư mục được phép. Vi phạm → lỗi có cấu trúc `folder_not_allowed`.
- Binding không khai `allowed_folders` giữ hành vi hiện tại (toàn bộ tài khoản thấy).

## 3. Tool cho Sheet "làm cho người đọc" (trong `tools/mcp_google`)

- Đọc (R):
  - `sheets_outline(spreadsheet_id)` — tab, vùng đã dùng, **khối bảng** phát hiện được (vùng, số dòng header), vùng gộp, hàng/cột ẩn, có màu/ghi chú/công thức hay không.
  - `sheets_read_rendered(spreadsheet_id, range)` — bảng HTML giữ bố cục: `rowspan/colspan` cho ô gộp, in đậm/nghiêng, màu nền/chữ, ghi chú (title), công thức (thuộc tính riêng, kèm giá trị hiển thị), hàng/cột ẩn đánh dấu, định dạng số giữ nguyên; trần ô (ví dụ 2.000) + `truncated`.
- Ghi (qua effect `kind: tool`, Spec 022/023; bind trong Template):
  - `sheets_insert_rows` (W), `sheets_delete_rows` (X), `sheets_format_range` (W: màu nền, đậm, định dạng số), `sheets_set_note` (W); `sheets_update_values`/`sheets_append_values` hiện có.
  - Ghi từ chối ghi đè ô công thức trừ khi khai rõ `allow_formula_overwrite: true`; trả giá trị/định dạng cũ để hoàn tác.
- Thẻ duyệt hiển thị **diff** theo ô (trước → sau) cho effect ghi Sheet: server trả bản xem trước (dry-run) lúc đề xuất; platform lưu và hiện trên thẻ.

## 4. Từ điển dữ liệu trong `fleet-db`

- Chuyển `templates/green_sm_fleet/fixtures/tu_dien_*.md` sang `tools/fleet_db/dictionary/`; `describe_<miền>` trả kèm nội dung từ điển của miền (ngoài cột/comment từ DB). Prompt/skill dặn gọi `describe_<miền>` trước khi export.

## 5. Template `green_sm_fleet`

- Xóa `fixtures/`. `corpora.yaml` khai corpus nguồn Drive theo thư mục miền (`env:GSM_DRIVE_FOLDER_<MIEN>`), `readers` như hiện tại; agent giữ binding corpus theo miền.
- `tools.yaml` thêm tool Google (đọc + ghi theo §3) với `allowed_folders` theo miền; agent nào có tool nào theo quyền agent (A02 → `tinh_trang_xe` + `00_chung`, A03 → `ha_tang_sac` + `00_chung`, A04 → `nhu_cau_khu_vuc` + `00_chung`, A05 → `noti_bot`, A01 → `orchestrator` + `00_chung`); effect ghi Sheet khai trong `effects.yaml` (`kind: tool`).
- `.env.example`: biến id thư mục (mặc định rỗng); README Template: cách tạo cấu trúc thư mục, chia sẻ cho tài khoản agent, kết nối, làm mới corpus.
- AGENTS.md / template guide: "Template chỉ chứa cấu hình; nội dung ở nguồn (Drive, connector)".

## Acceptance criteria

1. Corpus nguồn Drive: org chưa kết nối → seed được, corpus `pending`; kết nối (fake Google) → làm mới nạp nội dung, run ghim snapshot; sửa file trên Drive → làm mới → run mới thấy bản mới, run cũ giữ bản cũ.
2. `allowed_folders`: tìm/đọc/ghi ngoài thư mục bị từ chối `folder_not_allowed`, kể cả file ở thư mục con (được) và thư mục anh em (không).
3. `sheets_outline`/`sheets_read_rendered` trên Sheet mẫu có ô gộp, header 2 dòng, màu, ghi chú, công thức, hàng ẩn cho kết quả đúng (fake backend dựng từ fixture grid data).
4. Effect ghi Sheet: thẻ duyệt có diff trước/sau; không ghi đè công thức khi chưa cho phép; ghi đúng một lần; trả dữ liệu hoàn tác.
5. `describe_<miền>` trả từ điển; Template không còn `fixtures/`, seed + chạy luồng mẫu với model scripted.
6. Unit, integration, web, E2E liên quan xanh; chạy đủ bộ **một lần** trước merge.
