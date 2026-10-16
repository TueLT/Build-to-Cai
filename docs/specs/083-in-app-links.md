# SPEC 083 — Link `cai:` tới trang và đối tượng của app trong chữ của agent

- Trạng thái: **Đã duyệt, đã triển khai** (nhánh `claude/project-thread-ke2vng`)
- Issue/PR: bổ sung liên kết
- Owner và nhóm phối hợp: FE + BE (harness, persistence, gateway Telegram)
- Người/ngày phê duyệt: owner (Hoang Phong), 16/10/2026; câu hỏi còn mở dùng đề xuất mặc định (mục "Quyết định").
- Quyết định nền: [Spec 050](050-source-handles.md) (không lộ mã thô cho người đọc), `PLAIN_LANGUAGE_RULE`,
  guardrail chống lộ dữ liệu qua URL/ảnh Markdown, [Spec 065](065-tickets-and-admin-assistant.md) (ticket).
- Liên quan: [Spec 082](082-agent-skill-chips.md) (chip do platform nhận diện; agent, skill, `T-n`, `#n` không cần link).

## Bối cảnh

Trước spec này, mọi `<a>` trong chữ agent mở tab mới, kể cả link tương đối; không prompt nào dạy agent link tới trang của
app; Telegram chuyển nguyên văn chữ của agent. Điều hướng trong app từ chat chỉ dựng từ dữ liệu có cấu trúc.

Chuẩn ngành: Slack lưu tham chiếu có loại và hiện lúc render; Teams deep link mở trong app; react-markdown chỉ cho
`https?`/`mailto`… (scheme riêng phải mở có chủ đích); nghiên cứu cho thấy 3–13% URL do LLM tạo là bịa. Vì vậy: model chỉ
viết tham chiếu có loại, server kiểm trước khi lưu, không giải được thì chỉ còn nhãn.

## Mục tiêu

1. Agent viết được link Markdown có đích `cai:` khi người dùng cần mở một trang, ticket hay hội thoại để làm tiếp; link hiện
   thành chip điều hướng trong app (cùng tab).
2. Chỉ giữ link tới thứ có thật; link sai dạng, loại lạ, trang ngoài danh sách, ticket/hội thoại không có trong org chỉ còn
   nhãn.
3. Bấm link không cấp quyền: trang đích vẫn kiểm quyền người xem.
4. Telegram không lộ `cai:` thô.

## Ngoài phạm vi

- Unfurl URL ngoài; link tới tin nhắn; backlink; link trong tin của người.
- Loại `agent`, `skill`, `task`, `thread`: agent/skill/`T-n`/`#n` do Spec 082 nhận diện trong chữ.
- Trường `link_refs` trên tin (không đổi contract tin nhắn).
- Chip xám "không xem được" theo quyền người xem: trang đích tự trả 403/404.

## Thiết kế

```mermaid
flowchart LR
  Model[Model viết nhãn và đích cai] --> Rule[APP_LINK_RULE trong native protocol]
  Model --> Pub[Ghi tin: harness_stores và run_activity]
  Pub --> San[sanitize_message_links: dạng, loại, tồn tại trong org]
  San --> DB[(messages)]
  DB --> Web[Markdown: urlTransform giữ cai, renderer a]
  Web --> Chip[Chip điều hướng bằng router]
  DB --> Tg[Telegram: nhãn kèm URL web]
  Stream[Chữ đang stream] --> Label[Chỉ nhãn, chưa kiểm]
```

- **Cú pháp** (`backend/domain/app_links.py`, `apps/web/src/lib/caiLinks.ts`, cùng danh sách):
  - `cai:ticket/<số>` → `/tickets/<số>`;
  - `cai:conversation/<conversation_id>` → `/conversations/<id>`;
  - `cai:page/<key>`, key thuộc danh sách đóng: `workspace`, `tasks`, `members`, `tickets`, `overview`, `template`,
    `settings`, `settings/connectors`, `settings/approval`, `settings/appearance`, `admin`, `admin/runs`, `admin/trace`,
    `admin/approvals`, `admin/connectors`, `admin/roles`, `admin/changes`, `admin/audit`. Tab Quản trị đi qua
    `state.adminTab` kèm `nonce` (đang ở Quản trị vẫn chuyển tab).
- **Prompt**: `APP_LINK_RULE` nối sau `PLAIN_LANGUAGE_RULE` (hằng cố định, giữ prompt cache): chỉ link khi người dùng sẽ bấm để
  làm tiếp; chỉ ticket/hội thoại có số/id từ kết quả tool hoặc hội thoại; không bịa, không viết URL của app.
- **Kiểm trước khi lưu** (`backend/persistence/app_links.py`): trong transaction ghi tin ở `PgRunStore._publish_message`
  (câu trả lời cuối, tin xin duyệt, câu hỏi, `ask_parent`/`answer_child`, lỗi provider) và `run_activity._append_message`
  (tiến độ, tin giao việc). Ticket theo `org_id + number`; hội thoại theo `org_id + conversation_id` chưa xóa. Ảnh `cai:` luôn
  chỉ còn nhãn; link trong code giữ nguyên; tin không có `cai:` không tốn query.
- **Web** (`Markdown.tsx`): `urlTransform` chỉ mở thêm đúng `cai:`; link `cai:` có `EntityChipsContext` thành chip, không có
  (vd chữ đang stream) chỉ còn nhãn; link ngoài vẫn tab mới với `rel="noopener noreferrer"`; `javascript:` vẫn bị loại.
- **Telegram** (`gateways/telegram/outbound.py`): tin đã lưu → `nhãn (<CAI_WEB_BASE_URL>/<path>)` (tab admin → `/admin`);
  bản nháp đang gõ → chỉ nhãn.

## Quyết định (mặc định khi chưa Q&A)

1. Link tới ticket, hội thoại và trang cố định; agent/skill thuộc Spec 082.
2. Agent chỉ đặt link khi người dùng cần mở chỗ đó để làm tiếp.
3. Không nhận link trong tin của người.
4. Scheme `cai:` với danh sách loại đóng, không dùng đường dẫn tương đối.
5. Tồn tại kiểm theo org, không theo người xem; trang đích kiểm quyền người xem.
6. `T-n`, `#n` do platform nhận diện (Spec 082), không cần `cai:`.

## Phạm vi file/module

- BE: `backend/domain/app_links.py` (mới), `backend/persistence/app_links.py` (mới), `harness/runtime/native_protocol.py`,
  `persistence/harness_stores.py`, `persistence/run_activity.py`, `gateways/telegram/outbound.py`; test
  `tests/unit/test_app_links.py`, `tests/unit/test_gateways_telegram.py`, `tests/integration/test_basic_chat.py`.
- FE: `apps/web/src/lib/caiLinks.ts` (mới), `components/common/Markdown.tsx`, `components/workspace/EntityChips.tsx`,
  `App.tsx` (`AdminRoute` theo `nonce`), test tương ứng.

## Dependency và contract

Đổi system prompt (thêm `APP_LINK_RULE`). Không đổi API hay schema tin nhắn. Giới hạn parser: chỉ link inline trên một dòng
(nhãn tối đa một lớp ngoặc vuông lồng); link kiểu tham chiếu `[x][ref]`, autolink `<cai:…>` và khối code thụt lề không xử lý.

## Rủi ro còn lại

- `payload.summary` của phiếu duyệt (ApprovalPanel) lấy từ proposal, không qua bước kiểm: link bịa ở đó mở trang trả 403/404.
  Không sửa payload vì người duyệt duyệt đúng payload đó.
- Chỉ dẫn agent-to-agent (`task_message`, lý do tự duyệt) và report không qua bước kiểm (không hiện thành chip).
- Chưa chạy thử với model thật trên kịch bản GSM để xem agent có rải link không.

## Acceptance criteria

- Tin agent có `[ticket xin quyền](cai:ticket/3)`, ticket 3 có trong org: chip; bấm → `/tickets/3` cùng tab.
- `cai:ticket/999` không có trong org, `cai:page/secret`, `cai:agent/x`: chỉ còn nhãn (lúc lưu và lúc hiện).
- `[x](javascript:alert(1))`: không thành link. `https://…`: tab mới, `rel="noopener noreferrer"`.
- `[tab Role](cai:page/admin/roles)`: chip → `/admin` tab Role & quyền, kể cả khi đang ở Quản trị.
- Telegram: không có chuỗi `cai:` thô.

## Verification

- Đã chạy: `uv run pytest` 10 file unit liên quan (230 pass); `npm run test:api` toàn bộ (kết quả ghi ở PR);
  `npx vitest run src/lib/caiLinks.test.ts src/components/workspace/EntityChips.test.tsx src/components/common/Markdown.test.tsx`
  (pass).
- Chưa chạy: `tests/integration/test_basic_chat.py::test_link_cai_toi_doi_tuong_khong_co_trong_org_chi_con_nhan` (cần
  PostgreSQL: chạy `npm run test:db` ở máy local); thử tay với model thật.

## Kết quả review

Chờ review của owner trên PR.
