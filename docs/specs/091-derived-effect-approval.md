# SPEC 091 — Duyệt effect suy ra từ annotation của tool, Template chỉ khai ngoại lệ

- Trạng thái: **Approved** 18/10/2026. Owner duyệt ba quyết định ở §Quyết định ("yes to all") và yêu cầu triển khai ngay
  sau khi viết xong spec ("implement right after finishing designing the doc").
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: BE (Template, effect, bộ duyệt tự động, connector), FE (màn Kết nối, màn sửa Template), Template
  (GSM, starter)
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, 18/10/2026 (trong thread)
- Quyết định nền: [ADR 017](../decisions/017-derived-effect-approval.md) (sửa ADR 011 D8 và ADR 014 §6);
  [ADR 011](../decisions/011-tool-platform-and-connector-framework.md) D5, D8 (ghi ra ngoài = effect, risk tier);
  [ADR 014](../decisions/014-approval-classifier-auto-mode.md) (chế độ duyệt, bộ duyệt tự động);
  [Spec 022](022-mcp-write-tools-and-connector-limits.md) (tool ghi qua effect `kind: tool`, `allow_write`);
  [Spec 016](016-google-workspace-mcp-and-connector-directory.md) (màn Kết nối); [Spec 057](057-google-sign-in-and-meetings.md) §5
  (`attendee_field`); [Spec 069](069-role-connector-policy.md) (mức `read`/`write` theo đơn vị connector).
- Nghiên cứu: `/mnt/project-files/architecture/effect-approval-research.md` (17 sản phẩm, nguồn trích dẫn).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `61db69b`.

## Bối cảnh

Owner (18/10/2026): "having to manually setup which effect need approval is not scalable".

Thực tế hiện nay không ai chọn effect nào cần duyệt: mọi effect đều cần, vì validator từ chối `requires_approval: false`
(`backend/template/validate.py:460`). Phần làm tay là dây nối quanh **mỗi** tool ghi:

1. `risk_tier` R/RX/W/X khai tay trên binding (`tools.yaml`). Lúc chạy chỉ phân biệt đọc/ghi; W và X xử lý như nhau.
2. Một mục `kind: tool` trong `effects.yaml` bọc đúng một tool, kèm `requires_approval: true` (không có tác dụng).
3. Thêm effect đó vào `effects:` của từng agent.
4. Chọn `always_ask_human` (người duyệt) hay để bộ duyệt tự động xét (`approval_classifier.py:64`).

GSM có 11 effect, 9 effect chỉ bọc một tool ghi; 4 effect khai `always_ask_human`; 5 agent lặp lại 6 effect Sheets.
9 tier ghi khai tay trùng khớp annotation mà chính server Google của ta đã gửi (`tools/mcp_google/server.py:211-216`:
`WRITE` → W, `OVERWRITE`/`DELETE` → X). Annotation hiện chỉ dùng để từ chối (`validate.py:607`). Màn Kết nối không bật
được tool ghi (`task_services/connectors.py:658`, lý do `write_tool`), nên org mới phải sửa Template bằng tay cho từng
tool ghi. Hai định nghĩa W/X còn lệch nhau (ADR 011 D8: ghi nội bộ / ghi ra ngoài; Spec 022 §1: hoàn tác được /
không hoàn tác).

Thực tiễn ngành (chi tiết và nguồn trong file nghiên cứu): mặc định theo **loại** tool lấy từ annotation MCP của tác giả
tool (đọc chạy, ghi hỏi, không khai thì coi là rủi ro); admin chỉ khai **ngoại lệ**; bộ duyệt AI cho vùng giữa; con
người cho hành động ra ngoài/không hoàn tác. cAI đã có bộ duyệt và sàn con người; thiếu phần mặc định suy ra.

## Quyết định của owner (18/10/2026)

1. **Tin annotation của server trong danh mục connector** để phân loại tool (đọc/ghi, ghi trong org/ra ngoài).
2. **Ghi đè/xóa trong org đi qua bộ duyệt tự động** (ở chế độ Tự động), không bắt buộc người duyệt; chỉ ghi ra ngoài
   (chạm người khác, hệ thống ngoài) hoặc tool không khai annotation mới luôn cần người.
3. **Template được nới một tool từ "người duyệt" xuống "bộ duyệt tự động"** (không xuống "không duyệt").

## Mục tiêu

1. Thêm một tool ghi cho agent = chỉ liệt kê tool trong `tools:` của agent. Không cần mục `effects.yaml`, không cần
   `risk_tier`, không cần cờ duyệt.
2. Đường duyệt suy ra từ annotation; Template chỉ khai `approval: human | auto` khi không đồng ý mặc định.
3. Màn Kết nối bật được tool ghi của connector mà deployment cho ghi (`allow_write: true`).
4. Template cũ (version đã pin, fixture test) chạy như trước; `kind: tool`, `requires_approval`, `always_ask_human` vẫn
   đọc được.

## Ngoài phạm vi

- Policy engine (Cedar/OPA), luật theo đối số (ví dụ "xóa quá 100 dòng thì cần người"), nhớ quyết định duyệt ("không
  hỏi lại trong hội thoại này"), học từ lịch sử duyệt.
- Override theo cả đơn vị connector trong file Template: override khai trên từng binding. Màn Kết nối áp một lựa chọn cho
  mọi tool ghi của connector cùng lúc (bật/tắt nhóm "Cho phép thay đổi").
- Đổi bộ duyệt tự động (đầu vào, prompt, ngưỡng 3/20), chế độ Tự động / Duyệt kế hoạch trước, approval rule của Template
  (corpus nhạy cảm, giao việc cho role), `allow_write`, `connector_scopes`, mức `write` của role (Spec 069).
- Built-in ghi của platform (`memory`, `notify`, `ticket_*`, `files_save`, `routine_*`, `template_update`): giữ nguyên.
- Đổi thẻ duyệt hay dòng "Đã tự duyệt".

## 1. Tier suy ra từ annotation

Server trong danh mục connector (`directory:<id>`) hoặc khai bằng `env:NAME` đều do deployment cấu hình, nên annotation
của chúng được tin để **đặt sàn** tier. Mặc định của MCP: `readOnlyHint` false, `destructiveHint` true, `openWorldHint`
true.

| Annotation (sau khi áp mặc định MCP cho trường thiếu) | Tier suy ra |
| --- | --- |
| `readOnlyHint: true`, `openWorldHint: false` | R |
| `readOnlyHint: true`, `openWorldHint` true/thiếu | RX |
| `readOnlyHint: false`, `destructiveHint: false` | W |
| `readOnlyHint: false`, `destructiveHint` true/thiếu | X |
| Server không khai `readOnlyHint`, khai `destructiveHint: true` | X |
| Server không khai `readOnlyHint` (còn lại) | không có sàn (Template quyết; không khai thì X) |

- `risk_tier` trên binding thành **tùy chọn**. Không khai → platform điền tier suy ra lúc pin manifest (seed, bật
  connector); tool đọc lấy tier cao hơn giữa tier suy ra và `risk_tier` của mục danh mục (R/RX, như khi bật hiện nay).
  Version Template lưu tier đã điền, nên mọi chỗ đọc `risk_tier` lúc chạy không đổi.
- Khai `risk_tier` → chỉ được **bằng hoặc cao hơn** sàn (R < RX < W < X; giữ ADR 011 D8 cho tier). Thay kiểm
  `destructiveHint` hiện nay (`validate.py:607`) bằng kiểm sàn này.
- Trần `allow_write` của danh mục kiểm **sau** khi biết tier (discover chỉ đọc `tools/list`, không gọi tool).

## 2. Tool ghi là effect ngầm

- Tool ghi (W/X) nằm trong `tools:` của agent = agent đề xuất được effect `kind: tool` có `effect_type` = `tool_id`.
  Agent vẫn không gọi trực tiếp tool ghi (Spec 022 §2 giữ nguyên): model chỉ thấy nó trong danh mục effect.
- Mô tả effect = `description` của binding (rỗng thì lấy mô tả manifest). `attendee_field` (Spec 057 §5) chuyển lên
  binding (`tools.yaml`).
- Mục `kind: tool` trong `effects.yaml` và tên effect đó trong `effects:` của agent vẫn được nhận (Template cũ). Có cả
  hai cho cùng tool thì mục khai báo thắng. Validator cảnh báo (không chặn) mục `kind: tool` mới, gợi ý chuyển sang
  binding.
- `effect_type` của effect task không được trùng `tool_id` của tool ghi.

## 3. Đường duyệt

Một effect đi một trong hai đường khi graph dừng chờ duyệt:

- `human`: luôn chờ requester (mọi chế độ).
- `auto`: chế độ Tự động → bộ duyệt tự động (chặn/không kết luận → requester, như ADR 014); Duyệt kế hoạch trước →
  requester.

Thứ tự quyết định (dừng ở bước đầu có giá trị):

1. Effect khai `always_ask_human: true` (cũ) → `human`.
2. `approval` khai trên effect (`effects.yaml`) hoặc trên binding của tool ghi (`tools.yaml`) → giá trị đó.
3. Effect tool: `openWorldHint: false` trong manifest đã pin → `auto`; true hoặc thiếu → `human`.
4. Effect task (giao việc cho role): người nhận là chính requester → `auto`; người khác → `human` (khớp ADR 014 §7:
   cảnh báo A05 gửi chính người giám sát routine thì bộ duyệt xét được).
5. Built-in `routine_*` → `auto`; `template_update` → `human` (như hiện nay).

`approval` chỉ nhận `human` hoặc `auto`; không có "không duyệt" cho effect. `requires_approval` thành tùy chọn (mặc định
`true`, `false` vẫn bị từ chối). Approval rule của Template, cổng duyệt kế hoạch, giao việc cho người và org tắt chế độ
Tự động giữ nguyên.

## 4. Màn Kết nối

- Xem trước trả thêm `risk_tier` (suy ra) và `approval` (`auto` / `human`, chỉ với tool ghi) cho từng tool.
- Tool ghi bind được khi mục danh mục `allow_write: true`; không thì lý do `write_tool` (đổi nghĩa: deployment không cho
  ghi qua connector này). Lý do `destructive_hint` không còn sinh ra (tool phá dữ liệu nay là tool ghi X).
- Mặc định chỉ chọn tool đọc; tool ghi nằm trong nhóm "Cho phép thay đổi" (một ô chọn cả nhóm, chọn lẻ từng tool vẫn
  được), mỗi tool ghi hiện đường duyệt của nó.
- Bật ghi binding với tier suy ra. Gắn tool vào agent vẫn ở màn sửa agent; danh sách tool chọn được của agent nay gồm cả
  tool ghi.

## 5. Màn sửa Template

- Binding (`tools.yaml`): thêm trường `approval` (Mặc định / Người duyệt / Bộ duyệt tự động) và `attendee_field`.
- Effect (`effects.yaml`): công tắc "Luôn hỏi người duyệt" thay bằng chọn `approval`; effect cũ có
  `always_ask_human: true` hiện là "Người duyệt".

## 6. Template

- GSM: bỏ 9 effect `kind: tool`; agent liệt kê `sheets_*` / `calendar_*` trong `tools:`; bỏ `risk_tier` khai tay ở 9
  binding tool ghi (tier suy ra trùng; binding đọc giữ nguyên); `attendee_field: attendees` lên binding Calendar;
  `task_assign` bỏ `always_ask_human` (người nhận là trưởng xưởng, khác requester → `human` theo §3.4); bỏ
  `requires_approval`.
- Server Google: tool ghi Calendar (`calendar_create_event`, `calendar_update_event`, `calendar_delete_event` và bản
  `personal_*`) khai `openWorldHint: true` vì Google gửi email cho người được mời; đường duyệt suy ra là `human`, như
  `always_ask_human` hiện nay.
- Skill `administering-template` (starter, GSM): hướng dẫn thêm tool ghi theo cách mới.
- `docs/guides/template-guide.md`: mục tool ghi và effect.

## Phạm vi file/module

- `backend/template/` (`model.py`, `connectors.py`, `discovery.py`, `validate.py`, `effects.py`, `runtime.py`)
- `backend/harness/coordination/approval_classifier.py`, `backend/persistence/auto_approvals.py`
- `backend/integrations/mcp_gateway.py`, `backend/task_services/connectors.py`, `backend/api/schemas/connectors.py`
- `tools/mcp_google/server.py`
- `apps/web/src/components/workspace/ConnectionsView.tsx`, `apps/web/src/components/workspace/templateEditor/`,
  `apps/web/src/api/schema.d.ts`, `apps/web/src/i18n/locales/`
- `templates/green_sm_fleet/`, `templates/starter/skills/`, `docs/`
- Test tương ứng trong `backend/tests/`, `apps/web/src/**.test.tsx`

## Dependency và contract

- Không đổi schema DB, không migration. Nội dung Template version thêm trường tùy chọn `approval`, `attendee_field` trên
  binding và `approval` trên effect, không ghi khi không khai (digest Template cũ không đổi).
- API: `ConnectorPreviewTool` thêm `risk_tier`, `approval` (tùy chọn). Config editor nhận các trường mới qua model
  Template hiện có.
- Run đã pin version cũ: effect `kind: tool` khai báo chạy như trước; đường duyệt theo §3 (effect task cũ không khai
  `always_ask_human` gửi người khác nay chờ người, đúng ADR 014 §7).

## Acceptance criteria

1. Template chỉ liệt kê tool ghi trong `tools:` của agent (không `effects.yaml`, không `risk_tier`) seed được; agent đề
   xuất được effect của tool đó; tool không có trong tool gọi trực tiếp của model.
2. Tier suy ra theo bảng §1; khai `risk_tier` thấp hơn sàn → lỗi validate ở `tools[i].params.risk_tier`; mục danh mục
   không `allow_write` → lỗi như hiện nay.
3. Đường duyệt theo §3 cho từng nhánh: `always_ask_human`, `approval` trên effect, trên binding, `openWorldHint`
   false/true/thiếu, effect task gửi requester/người khác, built-in.
4. Template cũ có effect `kind: tool` (fixture `_sample_b`) chạy như trước.
5. Màn Kết nối: tool ghi của mục `allow_write: true` hiện trong nhóm "Cho phép thay đổi", không chọn sẵn; bật thì binding
   có tier suy ra và agent gắn được tool đó.
6. GSM seed được ở dạng mới; nội dung `tools.yaml` sau seed giữ tier như trước; ba tool Calendar đi đường `human`, sáu
   tool Sheets đi đường `auto`.

## Verification

Dự kiến: `npm run build`, `npm test`, `npm run test:api`, `npm run test:db`; test đơn vị cho bảng §1 và §3; lượt trình
duyệt (rule 18 của dự án): màn Kết nối, màn sửa Template, một effect Sheets tự duyệt và một effect Calendar chờ người với
model scripted. Model scripted không chứng minh chất lượng phán đoán của bộ duyệt thật.

Đã chạy trên nhánh triển khai: `npm run build` đạt; `npm test` 874 đạt; `npm run test:api` 2490 đạt; `npm run test:db`
1014 đạt, các test lỗi khi chạy song song đều đạt khi chạy riêng trừ test ngân sách debate, test này cũng chập chờn trên
main. Lượt trình duyệt với model scripted và bộ duyệt giả luôn duyệt: màn Kết nối hiện nhóm "Cho phép thay đổi" và
huy hiệu đường duyệt, bật được tool ghi với tier suy ra; màn sửa Template chọn được "Ai duyệt" trên binding và gắn tool
ghi cho agent; effect `sheets_append_rows` tự duyệt rồi chạy; effect `calendar_create_event` chờ người ở chế độ Tự động,
người duyệt xong thì chạy.

## Kết quả review

Chưa có.
