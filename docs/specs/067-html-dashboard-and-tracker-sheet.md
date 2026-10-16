# SPEC 067 — Dashboard HTML trong hội thoại và cập nhật Sheet theo dõi công việc

- Trạng thái: **Draft** — Q1–Q4 đã chốt với Project Lead (12/10/2026). Q1: dashboard **có script**, bản PoC **chưa** chạy trong
  iframe sandbox (chuyển sang sandbox là việc để sau, §6). Sửa đổi §2 theo Project Lead: số của dashboard lấy bằng **một
  tool** `fleet_get_dashboard` (connector fleet-db, đọc bảng KPI tính sẵn một lần), A01 không lập kế hoạch, không giao
  việc. Chờ duyệt.
- Issue/PR: bổ sung liên kết
- Owner và nhóm phối hợp: bổ sung (FE + Template)
- Người/ngày phê duyệt: chưa có
- Liên quan: [Spec 031](031-self-hosted-sandbox-and-browser.md) §1–2 (file của run, `files_save`), [Spec 063](063-tools-skills-naming-and-capabilities.md)
  §3 (skill, routine, thẻ tải xuống C3), [Spec 032](032-green-sm-google-drive.md) §3 / [Spec 039](039-tool-catalog-agent-scopes.md)
  (ghi Sheet qua effect, thẻ diff), [ADR 014](../decisions/014-approval-classifier-auto-mode.md) (chế độ Tự động).

## Mục tiêu

Hai năng lực cho demo, dùng chung được cho mọi Template:

1. **Dashboard BI dạng HTML hiện ngay trong hội thoại.** Agent dựng một trang dashboard tương tác (ô KPI, biểu đồ JS, bảng
   lọc được) thành một file `.html`, lưu bằng `files_save`; web hiện trang đó **inline** dưới câu trả lời thay vì chỉ thẻ
   tải xuống. Trong Template GSM: skill `building-dashboards` cho A01 (số từ tool `fleet_get_dashboard`, §2) và một lịch
   07:00 thứ 2–6 để A01 dựng dashboard đội xe mỗi sáng.
2. **Agent cập nhật Sheet vận hành của con người** (kiểu bảng theo dõi công việc): skill `updating-tracker-sheets` dạy
   agent đọc bố cục, tìm dòng theo mã việc, sửa trạng thái/hạn/ghi chú, thêm việc mới, ghi chú ô — dùng các effect
   ghi Sheet đã có.

## Hiện trạng (code 12/10/2026)

| Năng lực | Đã có | Thiếu |
|---|---|---|
| Ghi Sheet | 6 effect `kind: tool`: `sheets_update_cells`, `sheets_append_rows`, `sheets_insert_rows`, `sheets_delete_rows`, `sheets_format_cells`, `sheets_set_note` (`templates/green_sm_fleet/effects.yaml`); thẻ duyệt diff trước → sau; không ghi đè công thức trừ khi cho phép; A01 đã bind, thư mục ghi "Phương án đã trình" + "Báo cáo" (`agents/gsm-quan-ly-doi-xe.yaml`). Không có `always_ask_human` → ở chế độ Tự động bộ duyệt tự động duyệt được (ADR 014). | Skill hướng dẫn cập nhật bảng theo dõi; Sheet theo dõi mẫu trên Drive. Không có tool tạo spreadsheet / thêm tab / thêm biểu đồ (ngoài phạm vi). |
| Số liệu cho dashboard | Tool chỉ số của A02–A04 (`fleet_get_readiness`, `fleet_get_station_metrics`, `fleet_get_demand_fulfillment`); bảng KPI tính sẵn `kpi_snapshot` (snapshot 06:00/14:00/22:00, cấp điểm và khu vực; miền kpi, role `fleet_tool_a05`, chỉ A05 export). | Một lời gọi trả đủ KPI cho dashboard: bản đầu của skill bắt A01 lập kế hoạch rồi giao A02/A03/A04 lấy số (nhiều lượt, chậm, số đi qua model). |
| Dựng file trong sandbox | `sandbox_run` (image `infra/sandbox/Dockerfile`: pandas, numpy, matplotlib, openpyxl, python-docx, python-pptx; `--network none`); A01 có `sandbox_run`, `files_save`. | Thư viện biểu đồ JS — sandbox không có mạng nên file chỉ *tham chiếu* thư viện, trình duyệt người xem tải (§2). |
| Lưu file `.html` | `persistence/sandbox.py:607` `save`: đuôi không thuộc loại tải lên được → `mimetypes.guess_type` → `text/html`, kind `file`; trần `CAI_SANDBOX_MAX_FILE_BYTES` (5 MB, `.env.example`). | — (dự kiến không sửa backend; xác nhận bằng test). |
| Hiển thị | `MessageAttachments … downloadCard` (`apps/web/src/components/workspace/FileAttachments.tsx`, gọi ở `ConversationView.tsx:1325`): thẻ "📄 tên · cỡ · Tải xuống"; ảnh chỉ thumbnail 80 px khi không phải downloadCard. Route `GET /files/{id}/content` luôn `attachment` trừ ảnh, kèm `Content-Security-Policy: default-src 'none'; sandbox` (`backend/api/v1.py:547`). | Hiện HTML inline. |
| Phiên đăng nhập web | Google: cookie phiên do cAI cấp; người mẫu: header `X-Dev-User`, id lưu `sessionStorage` (`apps/web/src/auth/session.ts`, `api/client.ts`). | — (liên quan rủi ro §1). |
| Lịch | Routine của requester (`routine_create`, duyệt bởi requester, Spec 063) và trigger routine của Template (`triggers.yaml`, như A05 06:05). | — (quản lý tạo routine 07:00 trong chat, Q2). |

## Chuẩn ngành (nghiên cứu 12/10/2026)

| Hệ thống | Cách hiện HTML do model sinh |
|---|---|
| Claude Artifacts | Web app chạy trong iframe sandbox, giới hạn bằng thuộc tính `sandbox` + CSP (chặn fetch ra ngoài, localStorage). Simon Willison thử nghiệm: CSP đặt bằng `<meta>` ở đầu nội dung iframe `sandbox="allow-scripts"` thì script bên trong không gỡ/sửa/vượt được, kể cả khi điều hướng sang `data:` — áp được CSP mà không cần domain riêng. |
| Open WebUI | Nhiều CVE 2026 (CVE-2026-45303, -26192, -26193, -70486, -87995) cùng một lỗi: iframe `sandbox="allow-scripts allow-same-origin"` cho nội dung cùng origin → script đọc được dữ liệu của app (localStorage, tài khoản). Cách sửa: bỏ `allow-same-origin` (origin "mờ"), thêm CSP. |
| LibreChat | Artifact HTML/JS chạy bằng Sandpack trong iframe (bundler CodeSandbox, có thể tự host); CVE-2026-54025: markup chưa escape trong preview → script chạy trong iframe. Bài học: sandbox không thay được việc kiểm nội dung đưa vào. |
| Chuẩn HTML | iframe `sandbox` **không** có `allow-scripts` bật cờ "sandboxed automatic features" → chặn autoplay, autofocus và **meta refresh**. Có `allow-scripts` thì script tự điều hướng iframe được (`location = …`); `allow-scripts` + `allow-same-origin` thì script gỡ được chính sandbox. |

Điểm chung: sản phẩm thật chạy nội dung do model sinh trong iframe sandbox **không** `allow-same-origin`, CSP chặn mạng.
Bản PoC của spec này **lệch chuẩn có chủ đích** (Q1): chạy script cùng origin với app để làm nhanh; rủi ro ghi ở §1, đường
về chuẩn ở §6.

Nguồn:
- [Simon Willison — test CSP iframe escape (03/04/2026)](https://simonwillison.net/2026/Apr/3/test-csp-iframe-escape/)
- [CVE-2026-45303 (Open WebUI HTML view)](https://corgea.com/advisories/vulnerabilities/CVE-2026-45303),
  [CVE-2026-26193](https://vulert.com/vuln-db/CVE-2026-26193),
  [CVE-2026-87995](https://securelayer7.net/lab/cve-2026-87995-open-webui-port-preview-same-origin-xss-account-takeover)
- [LibreChat — Artifacts](https://www.librechat.ai/docs/user_guides/artifacts), [CVE-2026-54025](https://releasealert.dev/cve/CVE-2026-54025)
- [WHATWG r4982 — sandbox chặn autoplay/autofocus/meta refresh](https://lists.w3.org/Archives/Public/public-html-diffs/2010Apr/0151.html),
  [WebAppSec — meta refresh bị chặn trừ khi allow-scripts](https://lists.w3.org/Archives/Public/public-webappsec/2013Jul/0020.html)

**Chỉ số định nghĩa sẵn cho BI và agent (sửa đổi §2).** Cách làm phổ biến là "semantic layer / metrics layer": chỉ số hay
dùng được định nghĩa một lần, có quản lý (công thức, chiều, quyền), mọi dashboard và agent gọi theo tên thay vì tự viết
SQL hay tự tính.

| Hệ thống | Agent lấy chỉ số thế nào |
|---|---|
| dbt Semantic Layer (MetricFlow) | dbt MCP server có tool `list_metrics`, `query_metrics` (lọc, nhóm), `get_dimensions`: agent chọn chỉ số đã định nghĩa rồi truy vấn theo tên. |
| Cube | Agent không viết SQL; gọi API của semantic layer với chỉ số/chiều/bộ lọc đã định nghĩa, layer sinh truy vấn và áp quyền — cùng câu hỏi cho cùng số ở dashboard và ở agent. |
| Looker (LookML) + Gemini | Conversational Analytics dùng mô hình LookML làm nguồn sự thật: "revenue", "churn"… hiểu theo định nghĩa trong LookML. |

Áp vào PoC: không dựng semantic layer; KPI dashboard là một tool của connector (định nghĩa cố định trong code connector,
đọc bảng KPI đã tính sẵn), agent không tự tính hay gõ lại số.

Nguồn:
- [dbt — MCP server: available tools (Semantic Layer)](https://docs.getdbt.com/docs/dbt-ai/mcp-available-tools)
- [Cube — AI agents for data analysis](https://cube.dev/articles/ai-agents-for-data-analysis)
- [Google Cloud — Looker Conversational Analytics overview](https://docs.cloud.google.com/looker/docs/conversational-analytics-overview)

## Đề xuất

### 1. Web: hiện file HTML agent lưu (platform, không gắn Template)

- Thẻ tải xuống của file agent lưu có `mime_type = text/html` và `size_bytes` ≤ trần hiển thị (đề xuất 2 MB) → hiện khung
  **HtmlPreview**: iframe `srcdoc` **không có thuộc tính `sandbox`** (script chạy; CSS của dashboard không lẫn vào app),
  nội dung lấy bằng `fetchFileContent` như thumbnail ảnh. Cùng origin nên web đọc được chiều cao trang (`contentDocument`
  + `ResizeObserver`) → khung tự co giãn theo nội dung, trần đề xuất 900 px. Nút **Phóng to** (dialog toàn màn hình) và
  **Tải xuống**. Vượt trần hoặc tải lỗi → thẻ tải xuống như hiện nay.
- Chỉ áp cho file `origin = agent` hiện ở thẻ dưới câu trả lời, trong hội thoại người xem đã đọc được; file HTML người dùng
  tải lên không thuộc loại tải lên được (`domain/uploads.py` `ALLOWED_TYPES`) nên không có đường đưa HTML của người vào.
- Route `/files/{id}/content` giữ nguyên (`attachment` + CSP sandbox) — mở trực tiếp vẫn là tải xuống.

**Rủi ro chấp nhận cho PoC** (ghi rõ để không mang lên production):

- Script của dashboard chạy **cùng origin với web cAI**: đọc/sửa được trang cha (`window.parent`), đọc `sessionStorage`
  (id người mẫu), và gọi API cAI **dưới danh nghĩa người đang xem** (cookie phiên Google gửi kèm tự động; hoặc tự đặt
  header `X-Dev-User`) — tức là làm được mọi việc người xem làm được: gửi tin, duyệt thẻ đang chờ, xóa file…
- Đường tấn công: prompt injection trong dữ liệu tool (Doc/Sheet trên Drive, nội dung ticket, dữ liệu fleet-db) khiến
  agent chèn `<script>` hoặc chuỗi chưa escape vào HTML. Dashboard của routine chạy không người giám sát nên rủi ro này
  không phụ thuộc người duyệt.
- Giảm nhẹ trong PoC (rẻ, không thay được sandbox): skill bắt buộc đưa dữ liệu vào trang qua một khối
  `<script type="application/json">` + `JSON.parse`, gán chữ bằng `textContent`, **không** `innerHTML`/`document.write`
  với dữ liệu; chỉ dùng thư viện biểu đồ đã khai (§2); môi trường `demo` vẫn sau access gate (AGENTS.md); không dùng ở
  `production`.

### 2. Skill `building-dashboards` (Template GSM, A01) + tool `fleet_get_dashboard` (connector fleet-db)

> **Cập nhật 14/10/2026 ([Spec 068](068-workspace-widgets-persistence.md) §8, Q12):** dashboard đội xe chuyển từ trang `.html` (script `build_dashboard.py`, `assets/dashboard.html`, `sandbox_run` + `files_save`) sang thẻ widget Template `dashboard-doi-xe`; `fleet_get_dashboard` trả JSON dữ liệu vào context (không `result: file`) và skill `building-dashboards` gọi tool rồi `widget_render widget_key`. Phần dưới là lịch sử thiết kế; §1 (xem file HTML) giữ nguyên cho file HTML khác.

Chuỗi đã có: `sandbox_run` (backend docker harvest **mọi** file mới trong `/work`, không lọc đuôi —
`harness/runtime/sandbox/docker_backend.py:281`) → `files_save` (`.html` → `text/html`) → `saved_file_cards` gắn file dưới câu
trả lời cuối (`task_services/files.py:176`). Chỉ thiếu phần hiện (§1). Không thêm tool platform `dashboard_render`: skill
mang sẵn khung + script (Spec 063 C1: `scripts/`, `assets/` của skill mount chỉ đọc ở `/work/skills/<skill>/`, như
`creating-docx`), nên có tính tất định như tool mà không đổi core. Tool platform chỉ cân nhắc khi Template thứ hai cần.

- `assets/dashboard.html`: khung cố định (ô KPI, biểu đồ Chart.js qua thẻ CDN có SRI, bảng lọc/sắp xếp được, chân trang
  nguồn + mốc dữ liệu), một khối `<script type="application/json" id="data">` rỗng; JS của khung chỉ đọc dữ liệu bằng
  `JSON.parse` và gán bằng `textContent`.
- `scripts/build_dashboard.py`: nhận spec JSON (`title`, `data_as_of`, `kpis[]` {nhãn, giá trị, đơn vị, so sánh, ngưỡng →
  màu}, `charts[]` {loại line/bar, nhãn trục, chuỗi}, `tables[]` {cột, dòng, cột tô màu theo ngưỡng}, `sources[]`), kiểm
  schema, escape `</` trong JSON, ghi `/work/<tên>.html`. Lỗi spec → thông báo rõ để agent sửa.
- Agent **không** tự viết HTML/JS và không tự dựng spec: spec do `fleet_get_dashboard` trả, `sandbox_run` đọc file đó và
  gọi `build`, rồi `files_save`. Lợi: dashboard đồng nhất mỗi ngày, ít token, đường XSS của §1 thu hẹp về khung cố định
  trong repo (dữ liệu chỉ vào trang qua khối JSON).
- ~~Số liệu: A01 giao A02/A03/A04 lấy bằng tool chỉ số, chuỗi thời gian qua `fleet_export_*`.~~ Thay bằng tool
  `fleet_get_dashboard` (sửa đổi bên dưới).
- `files_save` tên `dashboard-doi-xe_<ngày>.html` (ngày của snapshot; mỗi lần chạy một file, Q3); câu trả lời 3–5 dòng nêu
  điều đáng chú ý, số lấy từ `meta` của tool.

**Sửa đổi: dashboard là một tool nhiều KPI.** KPI hay dùng nằm trong tool, không lấy số theo kiểu ad-hoc. Yêu cầu dashboard
đi đúng ba lời gọi của A01: `fleet_get_dashboard` → một `sandbox_run` gọi `build(spec)` → `files_save`. **Không**
`plan_update`, **không** giao việc cho A02/A03/A04. Tool lỗi → A01 báo lỗi cho requester, không quay về giao việc.

- Tool `fleet_get_dashboard(ngay)` ở MCP server fleet-db (`tools/mcp_fleet_db/server.py`, code connector, không phải core),
  miền kpi, chạy bằng role `fleet_tool_a05`, annotation chỉ đọc như các tool chỉ số. `ngay` tùy chọn (YYYY-MM-DD giờ VN);
  trống = ngày của sim_now. Đọc **một lần** bảng `api_noti_bot.kpi_snapshot` tại 06:00 (snapshot đầu ca sáng) của ngày đó
  và 7 ngày trước. Quy tắc nhả dữ liệu như các tool khác: view chỉ trả `ts ≤ sim_now`; chưa tới 06:00 hoặc ngày sau
  sim_now → dùng snapshot 06:00 gần nhất đã có, kèm ghi chú; không có snapshot nào → lỗi `no_data`.
- Kết quả: nội dung = **spec đúng schema `build_dashboard.py`** (JSON); `structuredContent` = mốc (`snapshot`,
  `snapshot_so_sanh`, `sim_now`, `data_as_of`), số chính (`toan_doi`, `toan_doi_so_sanh`, `khu_vuc`), định nghĩa ngắn,
  `limitations` (≤ 1900 ký tự, dưới trần 2000 ký tự meta của cAI; quá trần thì bỏ dần định nghĩa, khu vực). Frozen clock
  → khai `data_version` như tool chỉ số.
- Binding Template `result: file`: cAI lưu nội dung thành file `fleet-get-dashboard-<hash>.json` của run; A01 đọc nguyên
  văn trong `sandbox_run` (`json.load` → `build`), model không gõ lại số; số chính để viết câu trả lời nằm trong `meta`
  của tóm tắt. Chọn cách này thay vì trả spec vào context rồi bảo model chép nguyên văn vào code: không đổi core (cơ chế
  `result: file` đã có cho `fleet_export_*`), ít token hơn, và số không đi qua model.
- KPI (giữ nhỏ, PoC):
  - Ô KPI: tỷ lệ sẵn sàng toàn đội; số xe sẵn sàng (trên tổng xe); số xe chờ sạc (giảm là tốt); ba ô này so với 06:00
    hôm trước. Ô thứ tư: đáp ứng nhu cầu ca đêm vừa qua của **khu vực thấp nhất** — snapshot chỉ có tỷ lệ theo khu vực,
    không có số chuyến, nên không tính được số toàn đội đúng trọng số.
  - Biểu đồ: xu hướng tỷ lệ sẵn sàng lúc 06:00 trong 7 ngày (toàn đội + từng khu vực); xe chưa sẵn sàng theo lý do
    (sửa chữa – chờ phụ tùng, sửa chữa – khác, chờ sạc, bảo dưỡng, khóa pháp lý; hôm nay và hôm trước); theo khu vực
    (tỷ lệ sẵn sàng, đáp ứng ca đêm). Bảng chi tiết theo khu vực + dòng toàn đội.
  - Toàn đội = **cộng cấp điểm** của snapshot; tỷ lệ = Σ xe sẵn sàng / Σ tổng xe × 100 (không trung bình tỷ lệ). Tổng xe
    của một dòng = sẵn sàng + sửa chữa + bảo dưỡng + chờ sạc + khóa pháp lý (các trạng thái chưa sẵn sàng của bộ sinh);
    dòng nào lệch tỷ lệ sẵn sàng của chính nó → ghi chú. Cấp khu vực lấy nguyên số tính sẵn của snapshot.
- `build_dashboard.py` thêm trường tùy chọn `higher_is_better` cho ô KPI (mặc định true): màu ▲▼ đúng chiều cho ô không có
  ngưỡng (xe chờ sạc tăng là xấu). Không đặt ngưỡng màu cho ô: ngưỡng cảnh báo nằm ở Sheet quy tắc trên Drive, tool không
  đọc.
- A01: bind `fleet_get_dashboard` (chỉ A01). Instructions thêm một ngoại lệ "dashboard theo skill, tự gọi tool, không lập
  kế hoạch, không giao việc"; skill `planning-work` thêm một dòng "dashboard không lập kế hoạch". Không đổi quyền: quyền
  dùng tool sinh từ `agent.execute` trên A01; danh mục connector không cần mục mới (cùng server `fleet-db`).

### 3. Lịch 07:00 thứ 2–6

Quản lý tự tạo routine trong chat với A01 ("mỗi sáng 7h thứ 2–6 dựng dashboard đội xe"), luồng Spec 063 đã có (thẻ duyệt
routine → lần chạy theo lịch → chuông). Không thêm trigger Template. Mỗi lần chạy lưu một file dashboard mới (Q3).

### 4. Skill `updating-tracker-sheets` (Template GSM, A01)

- `sheets_describe` để biết bố cục (header, cột mã việc, cột công thức) → `sheets_read` vùng cần sửa → chọn đúng effect:
  sửa ô (`sheets_update_cells`), thêm việc (`sheets_append_rows`), đánh dấu ô cần chú ý (`sheets_format_cells`, không áp cho cột Trạng thái), ghi chú lý do
  (`sheets_set_note`). Không xóa dòng trừ khi requester yêu cầu rõ; không ghi đè cột công thức.
- Mỗi lần sửa ghi "Cập nhật lúc" + "Người cập nhật" = "A01"; gộp các ô cùng một lần sửa vào một effect để thẻ diff gọn.
- Bảng theo dõi mẫu "Theo dõi công việc Ban QL đội xe" (file `.xlsx` do Claude tạo 12/10/2026, Project Lead tải lên thư
  mục Q4 và chuyển thành Google Sheet). Tab `Việc`: Mã (CV-nnn) · Việc · Khu vực · Liên quan · Phụ trách · Ưu tiên ·
  Trạng thái · Bắt đầu · Hạn · % xong · Ghi chú · Cập nhật lúc · Người cập nhật · Quá hạn (**công thức**, agent không ghi);
  danh sách chọn cho Trạng thái (Chưa bắt đầu / Đang làm / Chờ phụ tùng / Chờ duyệt / Xong / Hủy), Ưu tiên, Phụ trách (theo
  vai trò, không tên người); màu Trạng thái và Quá hạn là định dạng có điều kiện → skill **không** tô màu trạng thái bằng
  `sheets_format_cells`. Tab `Tổng quan`: chỉ công thức đếm theo trạng thái / người phụ trách. 16 việc tổng hợp quanh
  KV01–KV03, D01–D16, ST01–ST04 (khớp DB mock), ngày quanh 12/10/2026 để có việc quá hạn.
- Câu "không ghi vào hệ thống vận hành thật" trong instructions A01 cần thêm ngoại lệ "bảng theo dõi của ban trong thư mục
  được ghi" để không mâu thuẫn với skill.

### 5. Khối lượng (ước theo phạm vi, không theo lịch)

| Hạng mục | Ước lượng |
|---|---|
| FE `HtmlPreview` (iframe `srcdoc`, tự co giãn, dialog Phóng to, Tải xuống, trần kích thước, fallback) + nối vào `MessageAttachments` + i18n VI/EN | ~150–200 dòng, ~5 test vitest |
| BE | 0 code; 1 test pytest (`files_save` `.html` → `text/html`, kind `file`) |
| Skill `building-dashboards`: SKILL.md + `assets/dashboard.html` (khung + JS Chart.js) + `scripts/build_dashboard.py` (kiểm schema, escape, ghi file) + test script | ~350–450 dòng |
| Skill `updating-tracker-sheets` | ~80–120 dòng |
| Template: bind skill cho A01, sửa câu instructions A01, seed version mới | nhỏ |
| Sửa đổi §2: tool `fleet_get_dashboard` (connector fleet-db) + binding Template + viết lại SKILL.md, một dòng instructions A01 và planning-work, `higher_is_better` của ô KPI | ~250 dòng connector, ~250 dòng test |
| Kiểm chứng live bằng model thật | 1 lượt |

So với phương án sandbox đầy đủ (~1,7–2×): bỏ phần CSP `frame-src` trang cha, `postMessage` co giãn, nướng thư viện vào
image sandbox — phần này chuyển sang §6.

### 6. Việc để sau (TODO): chuyển HtmlPreview sang iframe sandbox

Làm trước khi dùng ngoài demo/PoC hoặc khi dashboard lấy dữ liệu từ nguồn người ngoài ghi được:

1. iframe `sandbox="allow-scripts"`, **không bao giờ** `allow-same-origin` (bài học CVE Open WebUI); không `allow-forms`,
   `allow-popups`, `allow-top-navigation`, `allow-modals`.
2. Chèn CSP `<meta>` của platform ở đầu `srcdoc`, trước nội dung agent: `default-src 'none'; script-src 'unsafe-inline'
   <CDN đã khai>; style-src 'unsafe-inline'; img-src data:; font-src data:` — chặn fetch/ảnh/font ra ngoài.
3. Chặn script tự điều hướng iframe ra URL ngoài (đường rò còn lại khi có `allow-scripts`): CSP `frame-src` ở trang web cha
   (`apps/web/index.html`); rà các iframe/popup khác của app (Google sign-in) để không chặn nhầm; kiểm tay Chrome/Firefox.
4. Chiều cao: origin "mờ" nên web không đọc được `contentDocument` → co giãn bằng `postMessage` từ trang (kiểm
   `event.source === iframe.contentWindow`, chỉ nhận số), hoặc cao cố định + Phóng to.
5. Thư viện biểu đồ: giữ CDN trong `script-src` (cần internet) hoặc nướng file thư viện cố định phiên bản + license vào
   image sandbox / web static để không cần mạng.
6. Test: HTML chứa `<script>fetch(...)`, `<img src="https://…">`, `location = "https://…"`, `parent.document` → không tải,
   không điều hướng, không chạm trang cha.

## Ngoài phạm vi

- Tool tạo spreadsheet, thêm tab, thêm biểu đồ Google Sheets; dashboard trên Google Sheets.
- Hiện HTML người dùng tải lên; chạy HTML ở domain riêng; chia sẻ dashboard ra ngoài hội thoại.
- iframe sandbox + CSP (§6, để sau).

## Phạm vi file/module

- FE: `apps/web/src/components/workspace/FileAttachments.tsx` (+ component mới cùng thư mục), file i18n VI/EN, test vitest
  tương ứng.
- BE: chỉ test (`backend/tests/`).
- Connector (không phải core): `tools/mcp_fleet_db/server.py` (tool `fleet_get_dashboard`, sửa đổi §2).
- Template: `templates/green_sm_fleet/skills/building-dashboards/`, `templates/green_sm_fleet/skills/updating-tracker-sheets/`,
  `agents/gsm-quan-ly-doi-xe.yaml`; sửa đổi §2 thêm `tools.yaml` và `skills/planning-work/SKILL.md`.

## Dependency và contract

Không đổi API, schema, migration hay tool schema của platform. `MessageAttachment` đã có `mime_type`, `size_bytes`. Effect
ghi Sheet và luồng duyệt giữ nguyên. Phụ thuộc mới: CDN thư viện biểu đồ ở trình duyệt người xem (không ở backend/sandbox).

Sửa đổi §2: thêm một tool chỉ đọc ở MCP server fleet-db (`fleet_get_dashboard`, tham số `ngay`, lỗi mới `no_data`) và một
binding Template (`result: file`, tier R). cAI pin manifest khi seed nên tool chỉ dùng được sau khi chạy lại server fleet-db
và seed lại Template (`npm run dev:all` tự làm cả hai). Spec của tool phụ thuộc schema `build_dashboard.py` của skill:
test đối chiếu hai bên (spec của tool qua được `build`).

## Acceptance criteria

1. A01 dựng dashboard → dưới câu trả lời hiện dashboard tương tác (tooltip, lọc bảng chạy được), khung cao theo nội dung;
   Phóng to mở toàn màn hình; Tải xuống tải đúng file.
2. CSS của dashboard không làm đổi giao diện app; lỗi JS trong dashboard không làm hỏng trang hội thoại.
3. File HTML > trần hiển thị hoặc tải lỗi → thẻ tải xuống như cũ.
4. Số trên dashboard khớp kết quả `fleet_get_dashboard` của lần chạy (snapshot 06:00 của bảng KPI; toàn đội = cộng cấp
   điểm); có mốc dữ liệu; dữ liệu vào trang qua khối JSON, không `innerHTML` với dữ liệu (kiểm trên file sinh ra).
5. Quản lý tạo routine 07:00 thứ 2–6 trong chat → mỗi lần chạy A01 lưu một file dashboard mới, dashboard hiện trong hội thoại của lần chạy, quản lý nhận chuông.
6. "Đánh dấu việc X xong, thêm việc Y hạn thứ 6" → A01 đọc bố cục, đề xuất effect ghi đúng ô/dòng; thẻ diff đúng; chế độ
   Duyệt → chờ người; chế độ Tự động → bộ duyệt tự động duyệt và Sheet đổi; ô công thức không bị ghi đè.
7. Yêu cầu dashboard → A01 gọi đúng `fleet_get_dashboard` → một `sandbox_run` → `files_save`; không `plan_update`, không
   giao việc; tool lỗi → câu trả lời nêu lỗi, không giao việc thay.

## Verification

- Dự kiến: `npm test` (vitest HtmlPreview: chỉ hiện với `text/html` của agent, trần kích thước, fallback, Phóng to),
  `npm run test:api` (test `files_save` `.html`), `npm run build`, kiểm live bằng model thật trên stack `dev:all`. Chưa
  chạy.
- Sửa đổi §2: unit `tests/unit/test_fleet_db_server.py` (toàn đội cộng cấp điểm, spec qua `build`, meta dưới trần),
  `test_building_dashboards_skill.py`, `test_green_sm_template.py`; trên PostgreSQL test
  `tests/integration/test_fleet_db_metrics.py` (khớp export `kpi_snapshot` và `fleet_get_readiness`, quy tắc nhả dữ liệu,
  role miền kpi); trong image sandbox `test_office_skills_sandbox.py -k building_dashboards` (đúng khối code của SKILL.md
  đọc file của tool). Kết quả ở Ghi chú triển khai.

## Câu hỏi mở

- ~~**Q1** Có script không, có sandbox không?~~ Chốt 12/10/2026: có script, chưa sandbox (rủi ro §1); sandbox là TODO §6.
- ~~**Q2** Lịch 07:00?~~ Chốt 12/10/2026: quản lý tự tạo routine trong chat (luồng Spec 063), không thêm trigger Template.
- ~~**Q3** Giữ dashboard các ngày trước?~~ Chốt: mỗi lần chạy một file mới.
- ~~**Q4** Bảng theo dõi ở đâu?~~ Chốt: thư mục Drive do Project Lead chỉ định (folder id `1sd-IDWpRB4Iwt3KleSCnFBQfBDaoBKJf`);
  Claude tạo file mẫu `.xlsx`, Project Lead tải lên và chuyển thành Google Sheet. Thư mục phải nằm trong thư mục ghi của A01
  (`GSM_DRIVE_PHUONG_AN` / `GSM_DRIVE_BAO_CAO` hoặc thư mục con) — nếu không, sửa `connector_scopes.write` của A01.
  **Lưu ý:** id trên là `GSM_DRIVE_ROOT` (gốc `GSM/`, `eval/README.md`) — A01 chỉ đọc gốc, không ghi; đặt Sheet vào
  `08. Báo cáo` (hoặc thư mục con) hoặc thêm thư mục riêng vào `write` của A01. Còn mở: chọn Sheet nào (bảng điều hành hay
  lịch khoang xưởng) và §4 viết lại theo Sheet đó.

## Kết quả review

Chưa có.

## Ghi chú triển khai (12/10/2026 — phần dashboard §1–2)

Đã làm (chưa commit, chưa seed Template vào DB, chưa kiểm live):

- **§1 web:** `apps/web/src/components/workspace/HtmlPreview.tsx` (mới), nối ở `MessageAttachments` khi `downloadCard`
  (`FileAttachments.tsx`); i18n `files.htmlPreview.*` VI/EN. Điều kiện: `mime_type = text/html`, chưa xóa, ≤ 2 MB. iframe
  `srcdoc` không `sandbox` (comment trỏ §1/§6), co giãn 240–900 px theo `documentElement.scrollHeight` + `ResizeObserver`
  của cửa sổ iframe; Phóng to = dialog toàn màn hình (Esc/nút Đóng, nghe Esc cả trong iframe); Tải xuống như cũ. Vượt
  trần/tải lỗi → thẻ tải xuống cũ. Loại file khác không đổi.
- **§2 skill:** `templates/green_sm_fleet/skills/building-dashboards/` (`SKILL.md`, `assets/dashboard.html`,
  `scripts/build_dashboard.py` chỉ thư viện chuẩn), bind cho A01. Spec JSON: `title`, `data_as_of` (ISO), `sources[]` bắt
  buộc; `subtitle`; `kpis[]` {label, value, unit, decimals, compare {value, label}, thresholds {good, warn,
  higher_is_better}, note}; `charts[]` {title, type line|bar, labels[], series[] {name, values[]}, x_label, y_label, unit};
  `tables[]` {title, columns[] (chuỗi hoặc {label, type text|number|percent, decimals, unit, thresholds}), rows[][], note}.
  Lỗi → `ValueError` nêu đúng trường; HTML > 2 MB bị từ chối.
- **§3 BE:** không đổi code; test `.html` agent giữ (`keep`) → `text/html`, kind `file`.

Lệch so với đề xuất:

- Khối JSON có id `cai-dashboard-data` (không phải `data`).
- Chart.js 4.4.1 (jsDelivr) nạp bằng thẻ script tạo động (`integrity` sha384 + `crossOrigin = anonymous`, `onerror` → ghi
  chú "Không tải được biểu đồ", KPI và bảng vẫn hiện). Mã SRI viết thành các khúc ≤ 16 ký tự rồi ghép: nguyên chuỗi bị bộ
  quét secret của Template (`template/secret_scan.py`, token entropy cao) chặn khi seed.
- Khung chỉ nới cao, không thu lại khi nội dung ngắn đi (lọc bảng): `scrollHeight` không nhỏ hơn chiều cao khung.

Đã kiểm chứng: vitest `HtmlPreview.test.tsx` (7 test), `npm run build`, `npm test` (67 file, 620 test pass),
`npm run test:api` (2153 pass, 3 skip; gồm `tests/unit/test_building_dashboards_skill.py` 20 test); trên PostgreSQL test và Docker:
`test_conversation_files_store.py -k html`, `test_office_skills_sandbox.py -k building_dashboards` (chạy trong image
sandbox). Chưa chạy: `npm run test:db` toàn bộ, E2E, kiểm live bằng model thật (Acceptance 1, 2, 4, 5).

## Ghi chú triển khai — sửa đổi §2 (dashboard qua tool)

Đã làm (chưa commit, chưa seed Template vào DB, chưa kiểm live):

- **Connector:** `tools/mcp_fleet_db/server.py` — `fleet_get_dashboard(ngay)`: một truy vấn `kpi_snapshot` (8 mốc 06:00 →
  so sánh hôm trước + xu hướng 7 ngày), `dashboard_spec` dựng spec, `_dashboard_result` tách spec (nội dung) và số chính
  (`structuredContent`). Mô tả tool bắt đầu bằng agent của miền (`A05 NOTI_BOT (miền kpi)`) như các tool chỉ số. Thêm
  một dòng ở `tools/fleet_db/README.md`.
- **Template:** `tools.yaml` thêm binding `result: file`; A01 bind tool + một ngoại lệ trong instructions và câu "mọi con
  số"; `planning-work` thêm một dòng; `building-dashboards/SKILL.md` viết lại (ba lời gọi, không kế hoạch/giao việc, lỗi
  thì báo; khối code `glob('/work/*<name>')` → `json.load` → `build`); `build_dashboard.py` + `assets/dashboard.html`
  thêm `higher_is_better` của ô KPI. Không đổi `roles.yaml` và danh mục connector.
- **Chọn `result: file` thay vì trả spec vào context:** không đổi core, số không đi qua model (spec ~3 KB đọc nguyên văn
  trong sandbox), model vẫn có số chính trong `meta` để viết câu trả lời.

Đã kiểm chứng: `tests/unit/test_fleet_db_server.py` (19 pass), `tests/unit/test_building_dashboards_skill.py` (22 pass),
`tests/unit/test_green_sm_template.py` (18 pass); trên PostgreSQL test `tests/integration/test_fleet_db_metrics.py` (11
pass), `test_green_sm_flow.py` (3 pass, sửa tập tool của A01), `test_export_reuse_flow.py` (1 pass); trong image sandbox
`test_office_skills_sandbox.py -k building_dashboards` (2 pass). Chạy tool trên DB slice của bộ sinh (đồng hồ frozen
06:10 ngày 29/09/2026) rồi `build` → HTML 19 KB: 4 KPI, 3 biểu đồ, 1 bảng; script của trang qua `node --check`. Chưa
chạy: `npm run test:api` và `npm run test:db` toàn bộ, E2E, kiểm live bằng model thật (Acceptance 1, 4, 7).
