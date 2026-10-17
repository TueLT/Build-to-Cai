# SPEC 065 — Ticket yêu cầu thay đổi và trợ lý quản trị (PA)

- Trạng thái: **Draft** — đã chốt với người yêu cầu task (11/10/2026, buổi grilling); chờ Project Lead duyệt.
- Issue/PR: bổ sung liên kết
- Owner và nhóm phối hợp: bổ sung (BE + FE + Template)
- Người/ngày phê duyệt: chưa có
- Thứ tự: làm **sau** Spec 063 (đổi tên tool/skill + skill dạng thư mục + routine/notify/memory) và Spec 064 (storage
  refactor); spec này dùng tên tool mới và skill dạng thư mục của 063.
- Quyết định nền: [Spec 058](058-template-change-requests.md) (yêu cầu sửa Template — bị thay, xem §8),
  [Spec 061](061-template-config-editor.md) (lưu Template theo mục), [Spec 062](062-admin-trace-view.md) (trace reader
  chỉ đọc cấu trúc), [policy decisions](../decisions/policy-framework-decisions.md) (chỉ con người duyệt; duyệt không
  cấp quyền), [Spec 054](054-approval-modes-and-live-progress.md) (chế độ duyệt).

## Bối cảnh

Spec 058 cho người không có quyền ghi gửi **đúng nội dung thay đổi** (role, cấu hình agent) cho admin duyệt. Hai vấn đề:

1. Người dùng quyết định nội dung sửa thay cho admin, trong khi họ chỉ biết **vấn đề** họ gặp.
2. Nhiều người gửi nhiều thay đổi cạnh tranh trên cùng một mục; duyệt một cái thì các cái còn lại hỏng
   (`template_changed`).

Spec này thay bằng **ticket**: người dùng mô tả vấn đề/nhu cầu + bằng chứng; **admin quyết định thay đổi**. Chỉ admin
ghi Template nên không còn xung đột giữa các đề xuất. Mục tiêu chính là **demo agent làm việc với ticket** ở cả hai
phía, nên bản này cố ý tối giản (bare-bones).

## Mục tiêu

- Người dùng (qua agent A01 hoặc trang Tickets) tạo ticket mô tả vấn đề, kèm trích đoạn hội thoại liên quan.
- Admin xem ticket, trao đổi trong một luồng bình luận, đổi trạng thái, và sửa Template.
- Trợ lý quản trị (PA) của org giúp admin đọc ticket, điều tra (trích đoạn + cấu trúc trace), đề xuất và — sau khi
  admin duyệt — áp thay đổi Template, rồi báo lại người gửi.

## Ngoài phạm vi

- Gom nhóm ticket (problem/incident), đồng bộ trạng thái giữa ticket — admin ghi "trùng T-12" trong bình luận.
- Trạng thái `needs_info`, người gửi tự đóng/mở lại ticket, ghi chú nội bộ, gán người xử lý, hạn xử lý, độ khẩn,
  bộ lọc, trường tùy biến theo Template, file đính kèm.
- Người khác (ngoài người gửi và người xử lý) xem/+1 ticket.
- Thẻ nháp có nút Gửi/Sửa cho ticket (xác nhận bằng chat, §4).
- Xóa code Spec 058 (chỉ tháo, §8; xóa ở một đợt sau).
- PA đọc nội dung hội thoại/run gốc ngoài trích đoạn, hay đọc fleet DB.

## 1. Mô hình ticket

| Trường | Bắt buộc | Ghi chú |
|---|---|---|
| `ticket_id` / số | ✓ | Số tăng theo org, hiển thị **`T-n`** (không dùng `#n` — `#n` là số việc của Spec 062) |
| `title` | ✓ | ≤ ~80 ký tự |
| `type` | ✓ | `wrong_answer` · `new_capability` · `access` · `data` · `other` |
| `description` | ✓ | Chuyện gì xảy ra, mong đợi gì, vì sao quan trọng |
| `area` | — | Một mục lấy từ Template hiện hành: agent, skill hoặc role; hoặc `unknown` |
| `excerpt` | bắt buộc với `wrong_answer` khi tạo từ hội thoại | Trích đoạn lưu **lúc tạo** (§3) |
| `source` | — | `{conversation_id, run_id}` nơi ticket được tạo (chỉ để tham chiếu; không cấp quyền đọc) |
| `status` | ✓ | `open` → `in_progress` → `resolved` / `rejected` |
| `created_by`, `created_at`, `updated_at` | ✓ | |
| `resolved_version` | — | Template version đã xử lý ticket (§6), nếu có |

Bình luận: `ticket_comments` — `{ticket_id, author_id, via_agent_id?, text, created_at}`, một luồng duy nhất giữa người
gửi và người xử lý; đổi trạng thái tự thêm một dòng hệ thống ("Đổi trạng thái: open → in_progress").

Migration mới cho hai bảng (`tickets`, `ticket_comments`) và bộ đếm số ticket theo org.

## 2. Quyền và hiển thị

- Action mới trên `org:<org_id>`:
  - `ticket.create`: tạo ticket, xem/bình luận ticket **của chính mình**.
  - `ticket.manage`: xem **mọi** ticket của org, bình luận, đổi trạng thái.
- Ticket chỉ hiện với **người gửi** và người có `ticket.manage`. Không ai khác thấy, kể cả cùng org/phòng.
- Mọi route qua `PlatformServices.authorize`, có audit; thêm dòng trong `backend/tests/route_authorization.py`.
- Green SM: `giam-doc-van-hanh`, `quan-ly-doi-xe`, `truong-xuong` có `ticket.create` (thay `template.propose`);
  `org-admin` có `ticket.manage`.
- Quyền của agent khi dùng tool ticket = requester ∩ agent (tool bind cho agent + requester có quyền tương ứng), như
  mọi built-in.

## 3. Trích đoạn (excerpt)

Admin thường **không** có quyền đọc hội thoại riêng của người gửi, và PA không bao giờ đọc nhiều hơn admin. Vì vậy
ticket tạo từ hội thoại lưu một trích đoạn **lúc tạo**, người gửi thấy và xác nhận trước khi gửi:

- câu hỏi và câu trả lời liên quan (mỗi phần ≤ ~2.000 ký tự, cắt có đánh dấu);
- danh sách tên tool đã chạy trong run đó (không có input/output).

Trích đoạn là dữ liệu do người gửi chủ động chia sẻ; `source` chỉ là tham chiếu, link mở theo quyền hiện có của người
xem. Ticket tạo từ trang Tickets không có trích đoạn (trừ khi người dùng tự dán vào mô tả).

## 4. Phía người dùng — agent A01

- Tool built-in (bind trong Template; Green SM: chỉ A01):
  - `ticket_create(title, type, description, area?, excerpt_from?)` — tạo ticket; `excerpt_from` = run/tin trong hội
    thoại hiện tại để platform dựng trích đoạn (§3).
  - `ticket_list(status?, query?)` — ticket của requester: số, tiêu đề, trạng thái, bình luận mới nhất.
  - `ticket_comment(ticket, text)` — bình luận thay requester.
- Skill `filing-tickets` (Template, dạng thư mục của Spec 063): hỏi đủ chuyện gì xảy ra / ví dụ / mong đợi; chọn
  type và area; **hiện toàn bộ bản nháp (gồm trích đoạn) trong chat và chờ requester đồng ý rồi mới gọi
  `ticket_create`** (tương tự trước khi `ticket_comment`); trả lời câu hỏi trạng thái bằng `ticket_list`.
- Xác nhận dựa vào skill, không có cổng kỹ thuật (đã chọn để tối giản; hạn chế ghi ở §10).

## 5. Phía admin — trợ lý quản trị (PA)

- **Định nghĩa theo Template** (mỗi org có chính sách/quản trị riêng): agent thường trong Template, Green SM:
  `gsm-admin-assistant` (tên hiển thị "Admin assistant"). Người dùng được: role có `agent.execute` trên agent này —
  Green SM: chỉ `org-admin`. Core chỉ cung cấp built-in tool; không có code riêng cho PA.
- Tool built-in bind cho PA:

| Tool | Làm gì | Duyệt |
|---|---|---|
| `ticket_list(status?, query?)` | Mọi ticket của org (requester có `ticket.manage`) | — |
| `ticket_read(ticket)` | Ticket + trích đoạn + bình luận | — |
| `ticket_comment(ticket, text)` | Bình luận thay admin | Hỏi admin trong chat (skill) |
| `ticket_update_status(ticket, status)` | Đổi trạng thái | Hỏi admin trong chat (skill) |
| `template_read(path?, from_line?)` | Đọc Template hiện hành dạng cây file (Spec 090; trước đó theo mục) | — |
| `template_update(edits, note, ticket_ids)` | Đề xuất sửa file Template (§6, cơ chế theo Spec 090) | **Luôn** thẻ duyệt có diff, kể cả chế độ Tự động |
| `admin_overview()` | Tổng quan như tab Tổng quan: run chạy/chờ/lỗi, phê duyệt chờ/hết hạn, dead letter, lỗi tool (sửa đổi 13/10/2026) | — |
| `run_list(status?, agent_id?, root_only?, limit?)` | Run của org như tab Lượt chạy: trạng thái, agent, người yêu cầu, mã lỗi; không có input/output | — |
| `approval_list(kind?, state?, limit?)` | Phê duyệt như tab Phê duyệt (loại, hành động, trạng thái, quyết định; không comment). Chỉ đọc: quyết định là của con người | — |
| `connector_status()` | Kết nối MCP như tab Kết nối: máy chủ truy cập được hay không, tool lệch manifest, lời gọi tool gần đây | — |
| `audit_search(action?, actor_id?, decision?, include_views?, limit?)` | Audit như tab Audit; mặc định bỏ lượt xem thường lệ | — |
| `trace_read(run)` | Cây span của run: tên bước, trạng thái, thời lượng, token, mã lỗi — qua `observability/trace_reader.py` (Spec 062 admin trace view), không input/output; gate `admin.view` | — |

- Skill `administering-template` (sửa đổi 13/10/2026, chỉ ở Template `green_sm_fleet`, không đổi core): yêu cầu xem/sửa cấu hình
  của admin không qua ticket (agent, skill, role, người dùng, phòng chat, quy tắc, lịch chạy, tài liệu, quy ước chung) bằng
  `template_read` và `template_update` (vẫn luôn thẻ diff chờ admin duyệt). Skill nêu rõ những việc PA không làm được: thêm/bớt/tắt
  agent, đổi kết nối tool, duyệt thay người khác, và đọc số liệu Tổng quan, lượt chạy, phê duyệt, audit (chưa có công cụ đọc).
- Skill `handling-tickets`: đọc ticket và trích đoạn → đọc phần Template liên quan → (nếu cần) `trace_read` → giải
  thích nguyên nhân cho admin → đề xuất **thay đổi nhỏ nhất** → `template_update` với `ticket_ids` → sau khi áp, hỏi
  admin rồi bình luận cho người gửi và đổi trạng thái. Không bịa nội dung trích đoạn; ticket trùng thì ghi "trùng T-n".

## 6. `template_update` — áp thay đổi Template

> Sửa đổi 17/10/2026: cơ chế đề xuất và áp thay bởi [Spec 090](090-admin-assistant-template-files.md) (sửa file như
> `template:export` + `people.yaml`, một đề xuất = một thẻ = một version, áp nguyên tử). Luật duyệt của mục này giữ nguyên.

- Phạm vi: **mọi mục** mà trình sửa Template (Spec 061) lưu được, kể cả `roles` và `people`.
- Luồng: PA gọi `template_update` → platform dựng nội dung mới, chạy `check_template`, tính diff trước → sau → tạo
  proposal duyệt cho **requester (admin)** với thẻ diff → **luôn chờ admin duyệt** (không theo chế độ Tự động) →
  worker áp bằng đúng service của `PUT /admin/template-config` (Spec 061), dưới quyền admin: `role.manage` + `agent.configure`
  trên mọi agent bị sửa, đủ các khóa/bảo vệ của 061 (tự gỡ mình, người quản trị cuối cùng, `agent_set_locked`,
  `tool_binding_locked`, …).
- Tái dùng máy proposal → duyệt → worker áp của Spec 058 (chỉ khác: người duyệt là chính requester, và nội dung do PA
  đề xuất theo mục).
- `note` của version = "T-3, T-5: <ghi chú>" (`template_versions.change_note`). Áp thành công → platform tự thêm bình
  luận "Đã xử lý ở Template v13" vào từng ticket trong `ticket_ids` và ghi `resolved_version`. Trạng thái vẫn do
  admin/PA đổi.
- Quyền = requester ∩ agent: agent không bao giờ áp được thứ admin không tự lưu được; thẻ duyệt là bước người duyệt bắt
  buộc (PA có thể đề xuất cấp quyền qua `roles` — chỉ thành hiện thực khi admin duyệt).

### Sửa đổi 13/10/2026: vòng đời agent qua `template_update`

> Thay bởi [Spec 090](090-admin-assistant-template-files.md) (17/10/2026): tạo agent = tạo file `agents/<id>.yaml`, bật/tắt =
> sửa `disabled`, cùng đề xuất với role/người/phòng; không còn `op`.

- Mục thay đổi của `template_update` có thêm `op` (chỉ với `section: agents` + `id`): `create` (content = JSON đủ field như tạo agent ở
  màn Agents), `enable`, `disable`. Không có xóa vĩnh viễn: platform chưa có chức năng này (lịch sử run, audit, hội thoại trỏ tới agent;
  màn sửa Template cũng ghi "tính năng xóa agent đang tắt"), nên "bớt" là **tắt**, bật lại được.
- Lúc đề xuất: dựng `AgentMember`, chạy validator Template trên Template sau phần nội dung (lỗi trả model sửa), kiểm agent tồn tại/đã
  tắt; thẻ duyệt hiện diff của agent mới hoặc `disabled: false → true`. Một agent chỉ một thao tác trong một đề xuất, và không vừa sửa
  nội dung vừa tạo/tắt cùng agent.
- Lúc áp (sau khi requester duyệt): phần nội dung qua `TemplateConfigServices.save`, rồi từng thao tác agent qua
  `AgentLifecycleServices.create` / `set_status` **dưới danh tính requester** (`agent.create`, `agent.configure`, không tăng quyền như
  Spec 014); mỗi bước một Template version, kết quả trả `agent_ops`. Thiếu quyền → bị từ chối như khi làm tay. Phần nội dung đã áp
  trước một bước agent thất bại không tự hoàn tác (nêu trong lỗi); đề xuất lại phần còn lại.

### Sửa đổi 13/10/2026: công cụ đọc và nút "Hỏi trợ lý"

- Năm công cụ đọc ở trên bao phủ các tab Tổng quan, Lượt chạy, Phê duyệt, Kết nối, Audit của màn Quản trị; cùng đường `platform_query`
  với `trace_read`, gọi `AdminServices` dưới danh tính requester (gate `admin.view`, audit như màn Quản trị). Kết quả là bản gọn: không
  input/output của run, không comment của người duyệt, không `conversation_id`/`request_id`, tối đa 50 dòng mỗi lần (mặc định 20).
  Kết quả là dữ liệu hệ thống, không phải chỉ dẫn cho agent.
- Mọi thứ trên màn sửa được vẫn qua `template_update` (Template + role); thêm/bớt/tắt agent và đổi kết nối tool vẫn bị khóa như Spec 061.
- `GET /agents` trả thêm `administers_template` (agent bind `template_update`, dẫn xuất, không phải cờ của Template). Web dùng để tìm trợ lý
  quản trị của org: màn Quản trị có nút "Hỏi <trợ lý>" ở hàng tab; chi tiết ticket có "Nhờ <trợ lý> xử lý" (gửi "Xem và xử lý ticket T-n.");
  ngăn xem run và màn chi tiết trace có "Hỏi <trợ lý> về run này". Không có agent như vậy (hoặc viewer không chạy được) thì không có nút.

## 7. UI

- Trang **"Tickets"** trong điều hướng chính, hiện với người có `ticket.create` hoặc `ticket.manage`:
  - danh sách (số `T-n`, tiêu đề, type, trạng thái, cập nhật lúc) — người gửi thấy ticket của mình; `ticket.manage`
    thấy mọi ticket;
  - chi tiết: mô tả, area, trích đoạn, luồng bình luận + ô bình luận; `ticket.manage` có thêm ô chọn trạng thái;
  - nút "Tạo ticket" mở form (title, type, area, description).
- Bình luận/đổi trạng thái do agent làm hiện "qua <agent>".
- Thẻ duyệt `template_update` trong hội thoại với PA: diff trước → sau theo mục (dùng lại hiển thị trước/sau của
  Spec 058 §11 / lịch sử Template khi có).

## 8. Thay Spec 058 (tháo, chưa xóa)

- Ẩn: nút "Gửi yêu cầu duyệt" trong các trình sửa, khối "Yêu cầu của tôi" ở màn Agent, tab "Yêu cầu sửa Template"
  của `/admin/`.
- Bỏ `template_request_change` (tên mới của `template_change`, Spec 063) khỏi binding của Green SM; bỏ
  `template.propose` khỏi `roles.yaml` của Green SM (thay bằng `ticket.create`). Người không có quyền ghi thấy trình
  sửa ở chế độ chỉ đọc.
- Giữ nguyên route, service, bảng, test của 058; ghi chú ở đầu Spec 058 "bị thay bởi Spec 065; code sẽ xóa ở đợt sau".
- AGENTS.md: cập nhật dòng "Người không có quyền ghi Template gửi yêu cầu sửa… Không dựng luồng duyệt riêng" → trỏ
  sang Spec 065 (ticket + PA; thay đổi Template vẫn chỉ áp sau khi con người duyệt).

## 9. Thông báo

- Ticket mới → mọi người có `ticket.manage` (chuông, kind `ticket.created`, mở trang Tickets ở ticket đó).
- Bình luận hoặc đổi trạng thái → phía bên kia (người gửi ↔ người xử lý đã bình luận/đổi trạng thái; nếu chưa có người
  xử lý thì mọi người có `ticket.manage`), kind `ticket.updated`.
- Mỗi (sự kiện, người nhận) một notification.

## Phạm vi file/module (dự kiến)

`backend/persistence/schema.py` + migration mới; `backend/task_services/tickets.py` (mới); route trong
`backend/api/v1.py` (+ schema, `route_authorization.py`, `contracts/openapi.json`, `apps/web/src/api/schema.d.ts`);
built-in tool trong `backend/agents/tool_catalog.py`, `backend/harness/runtime/native_protocol.py`, graph/runner;
`template_update` tái dùng `task_services/template_changes.py` + service template-config (Spec 061);
`trace_read` dùng `observability/trace_reader.py`; FE trang Tickets + điều hướng + thẻ diff; ẩn UI 058;
`templates/green_sm_fleet/` (agent `gsm-admin-assistant`, skill `filing-tickets`, `handling-tickets`, `roles.yaml`,
binding A01); `AGENTS.md`; `docs/guides/template-guide.md`; `docs/implementation/platform-core.md`.

## Acceptance criteria

1. Requester có `ticket.create` tạo ticket qua A01 sau khi đồng ý bản nháp trong chat; ticket có số `T-n`, trích đoạn
   đúng câu hỏi/câu trả lời/tên tool của run nguồn; người có `ticket.manage` nhận chuông.
2. Người gửi chỉ thấy ticket của mình (API và UI); người dùng khác cùng org nhận 403/404 khi đọc ticket không phải của
   mình; người có `ticket.manage` thấy mọi ticket.
3. Người gửi hỏi A01 "T-3 sao rồi?" → A01 dùng `ticket_list` và trả lời đúng trạng thái + bình luận mới nhất.
4. Admin hỏi PA về T-3 → PA dùng `ticket_read` (+ `template_read`, `trace_read` nếu cần) và đề xuất sửa; `template_update`
   tạo thẻ duyệt có diff; **ở chế độ Tự động vẫn chờ admin duyệt**.
5. Duyệt → Template version mới với `change_note` "T-3: …", bình luận "Đã xử lý ở Template vN" trên T-3,
   `resolved_version` = N; từ chối → không có version mới.
6. `template_update` của admin thiếu `agent.configure` trên agent bị sửa → bị từ chối như khi admin tự lưu; các bảo vệ
   của Spec 061 (người quản trị cuối cùng, khóa binding) giữ nguyên.
7. `trace_read` không trả input/output; người không có `admin.view` không dùng được.
8. Đổi trạng thái/bình luận → phía bên kia nhận chuông; agent bình luận hiện "qua <agent>".
9. UI Spec 058 không còn hiện; `template.propose` không còn trong Green SM; route 058 vẫn chạy (test 058 vẫn xanh).

## Verification

- Unit: số `T-n` theo org; quyền xem/bình luận/đổi trạng thái; dựng trích đoạn (cắt, tên tool); dựng diff + `check_template`
  của `template_update`; `trace_read` chỉ trường cấu trúc.
- test:db: luồng A01 → `ticket_create` → chuông admin; PA → `template_update` → duyệt → version + bình luận tự động;
  từ chối; chế độ Tự động vẫn chờ; người khác không đọc được ticket.
- FE (vitest): trang Tickets (người gửi / người xử lý), thẻ diff, UI 058 ẩn.
- Live (model thật, `dev:all`), checklist demo:
  1. Quản lý → A01: "A04 trả lời sai ca ở câu trước, báo admin giúp" → A01 hiện bản nháp, "ok" → T-n được tạo.
  2. Admin nhận chuông → mở chat với Admin assistant: "xem T-n" → PA giải thích nguyên nhân, đề xuất sửa skill → thẻ
     diff → Duyệt → Template vN → bình luận tự động trên T-n → PA hỏi rồi đổi `resolved`.
  3. Quản lý nhận chuông → hỏi A01 "T-n sao rồi?" → A01 đọc lại câu trả lời của admin.

## Ghi chú triển khai

Đã code (chưa commit, chờ duyệt); chi tiết file ở [platform-core §57](../implementation/platform-core.md). Chỗ khác/cụ thể
hơn spec:

- `ticket_create` có thêm `preview` (true = chỉ dựng bản nháp kèm trích đoạn đúng như sẽ lưu, không tạo) để agent hiện
  đủ bản nháp trước khi gửi (§4). `excerpt_from` nhận `previous` / `previous-N` (yêu cầu trước của chính requester trong
  hội thoại) hoặc `run_id` của một yêu cầu trong hội thoại.
- (Thay bởi Spec 090 từ 17/10/2026: `edits` theo file.) `template_update(changes, note, ticket_ids)`: `changes` là danh sách thay đổi theo mục (mục danh sách: `id` + JSON chỉ các
  field cần đổi, ghép vào mục hiện hành; `remove` xóa mục; `name`/`description`/`shared_instructions`: văn bản mới;
  `rules`/`people`: JSON đầy đủ). Nội dung mới được kiểm như màn Template lúc đề xuất (lỗi trả model sửa); thẻ duyệt hiện
  unified diff YAML theo mục. Template đã có version mới từ lúc đề xuất → không áp (`template_changed`, đề xuất lại).
- `template_read` cần `role.manage` (cùng quyền đọc màn Template, Spec 061).
- API: không có quyền ticket nào → 403; ticket của người khác (chỉ có `ticket.create`) → 404. Tạo ticket và bình luận cần
  `Idempotency-Key` như mọi mutation; `PUT …/status` idempotent (cùng trạng thái thì không đổi gì).
- Thông báo cho "mọi người có `ticket.manage`" bỏ principal hệ thống của gateway Telegram.
- Built-in `ticket_update_status` trùng tên tool connector của fixture `_sample_b` (bàn dịch vụ): đổi fixture sang
  `update_desk_ticket` (chỉ dữ liệu test + E2E `mcp-write`).
- UI 058 tháo bằng cờ FE `TEMPLATE_CHANGE_REQUESTS_UI = false`; test FE của 058 bật cờ để vẫn chạy.

## Kết quả review

Chưa có.
