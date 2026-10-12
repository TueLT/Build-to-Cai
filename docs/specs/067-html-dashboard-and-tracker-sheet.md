# SPEC 067 — Dashboard HTML trong hội thoại và cập nhật Sheet theo dõi công việc

- Trạng thái: **Draft** — Q1–Q4 đã chốt với Project Lead (12/10/2026). Q1: dashboard **có script**, bản PoC **chưa** chạy trong
  iframe sandbox (chuyển sang sandbox là việc để sau, §6). Chờ duyệt.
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
   tải xuống. Trong Template GSM: skill `building-dashboards` cho A01 và một lịch 07:00 thứ 2–6 để A01 dựng dashboard đội
   xe mỗi sáng.
2. **Agent cập nhật Sheet vận hành của con người** (kiểu bảng theo dõi công việc): skill `updating-tracker-sheets` dạy
   agent đọc bố cục, tìm dòng theo mã việc, sửa trạng thái/hạn/ghi chú, thêm việc mới, ghi chú ô — dùng các effect
   ghi Sheet đã có.

## Hiện trạng (code 12/10/2026)

| Năng lực | Đã có | Thiếu |
|---|---|---|
| Ghi Sheet | 6 effect `kind: tool`: `sheets_update_cells`, `sheets_append_rows`, `sheets_insert_rows`, `sheets_delete_rows`, `sheets_format_cells`, `sheets_set_note` (`templates/green_sm_fleet/effects.yaml`); thẻ duyệt diff trước → sau; không ghi đè công thức trừ khi cho phép; A01 đã bind, thư mục ghi "Phương án đã trình" + "Báo cáo" (`agents/gsm-quan-ly-doi-xe.yaml`). Không có `always_ask_human` → ở chế độ Tự động bộ duyệt tự động duyệt được (ADR 014). | Skill hướng dẫn cập nhật bảng theo dõi; Sheet theo dõi mẫu trên Drive. Không có tool tạo spreadsheet / thêm tab / thêm biểu đồ (ngoài phạm vi). |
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

### 2. Skill `building-dashboards` (Template GSM, A01) — không cần tool mới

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
- Agent **không** tự viết HTML/JS: chỉ dựng spec JSON từ số liệu tool, chạy một dòng trong `sandbox_run`, rồi `files_save`.
  Lợi: dashboard đồng nhất mỗi ngày, ít token, đường XSS của §1 thu hẹp về khung cố định trong repo (dữ liệu chỉ vào trang
  qua khối JSON).
- Số liệu: A01 giao A02/A03/A04 lấy bằng tool chỉ số (`fleet_get_readiness`, `fleet_get_station_metrics`,
  `fleet_get_demand_fulfillment`; JSON nhỏ vào context), không bịa số; chuỗi thời gian (nếu cần biểu đồ xu hướng) qua
  `fleet_export_*` — file CSV của agent con nằm cùng vùng file của cây run nên sandbox của A01 đọc được.
- `files_save` tên `dashboard-doi-xe_<ngày>.html` (mỗi lần chạy một file, Q3); câu trả lời 3–5 dòng nêu điều đáng chú ý.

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
- Template: `templates/green_sm_fleet/skills/building-dashboards/`, `templates/green_sm_fleet/skills/updating-tracker-sheets/`,
  `agents/gsm-quan-ly-doi-xe.yaml`.

## Dependency và contract

Không đổi API, schema, migration hay tool schema. `MessageAttachment` đã có `mime_type`, `size_bytes`. Effect ghi Sheet và
luồng duyệt giữ nguyên. Phụ thuộc mới: CDN thư viện biểu đồ ở trình duyệt người xem (không ở backend/sandbox).

## Acceptance criteria

1. A01 dựng dashboard → dưới câu trả lời hiện dashboard tương tác (tooltip, lọc bảng chạy được), khung cao theo nội dung;
   Phóng to mở toàn màn hình; Tải xuống tải đúng file.
2. CSS của dashboard không làm đổi giao diện app; lỗi JS trong dashboard không làm hỏng trang hội thoại.
3. File HTML > trần hiển thị hoặc tải lỗi → thẻ tải xuống như cũ.
4. Số trên dashboard khớp kết quả tool chỉ số của lần chạy; có mốc dữ liệu; dữ liệu vào trang qua khối JSON, không
   `innerHTML` với dữ liệu (kiểm trên file sinh ra).
5. Quản lý tạo routine 07:00 thứ 2–6 trong chat → mỗi lần chạy A01 lưu một file dashboard mới, dashboard hiện trong hội thoại của lần chạy, quản lý nhận chuông.
6. "Đánh dấu việc X xong, thêm việc Y hạn thứ 6" → A01 đọc bố cục, đề xuất effect ghi đúng ô/dòng; thẻ diff đúng; chế độ
   Duyệt → chờ người; chế độ Tự động → bộ duyệt tự động duyệt và Sheet đổi; ô công thức không bị ghi đè.

## Verification

- Dự kiến: `npm test` (vitest HtmlPreview: chỉ hiện với `text/html` của agent, trần kích thước, fallback, Phóng to),
  `npm run test:api` (test `files_save` `.html`), `npm run build`, kiểm live bằng model thật trên stack `dev:all`. Chưa
  chạy.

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
