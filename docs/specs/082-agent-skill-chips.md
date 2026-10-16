# SPEC 082 — Chip agent, skill, ticket và việc trong chữ của agent

- Trạng thái: **Đã duyệt, đã triển khai** (nhánh `claude/project-thread-ke2vng`)
- Issue/PR: bổ sung liên kết
- Owner và nhóm phối hợp: FE
- Người/ngày phê duyệt: owner (Hoang Phong), 16/10/2026; câu hỏi còn mở dùng đề xuất mặc định (mục "Quyết định").
- Quyết định nền: Scope §1 (người và agent là đồng nghiệp), [Spec 065](065-tickets-and-admin-assistant.md) (trợ lý quản
  trị, `template_update`, ticket `T-n`), [Spec 062](062-plan-step-cards-parallel-tasks.md) (việc `#n`),
  [ADR 006](../decisions/006-frontend-ui-stack.md) (không thêm thư viện component).
- Liên quan: [Spec 083](083-in-app-links.md) (link `cai:`; dùng chung chip và context).

## Bối cảnh

Owner (16/10/2026): khi trợ lý quản trị tạo agent mới và viết "…new-agent-1 sẽ được giao việc cho sub-agent-1…", hai tên
đó là **chip**; bấm thì mở khung chi tiết agent bên phải. "…agent sẽ dùng skill skill-name1…": tên skill là chip; bấm thì mở
trang skill trong Template. Hướng "rê chuột hiện thẻ xem nhanh" đã bỏ.

Trước spec này: chip `@nhắc` chỉ có cho người nhận của tin (`addressed_to`); tên agent khác trong câu là chữ thường (đã đổi id
thành tên hiển thị qua `useHumanizeRefs`); khung chi tiết agent chỉ mở được ở màn hội thoại; agent/skill mới chỉ có trong đề
xuất `template_update` cho tới khi admin duyệt.

Chuẩn ngành: Slack lưu id ổn định và hiện tên lúc render; GitHub autolink để platform nhận diện `#26`, không bắt người viết gõ
cú pháp; lỗi ROVO-1183 của Atlassian cho thấy bắt model tự viết mention cho kết quả thất thường. Vì vậy chip do platform nhận
diện lúc hiện, không đổi prompt.

## Mục tiêu

1. Trong chữ agent viết (Markdown của tin agent, ở mọi nơi có `EntityChipsContext`), id, tên hiển thị và mã ngắn ("A02") của
   agent trong danh bạ thành **chip agent**; bấm mở hồ sơ agent: khung phải ở màn hội thoại, Inspector ở các trang khác.
2. Id skill thành **chip skill** khi viewer vào được trang Template; bấm mở `/template` ở đúng skill.
3. `T-n` thành **chip ticket** khi viewer dùng được Tickets; bấm mở `/tickets/n`.
4. `#n` (việc của viewer trong hội thoại) thành **chip việc**; bấm cuộn tới tin mở việc.
5. Agent/skill **chỉ có trong một đề xuất `template_update` đang chờ** của hội thoại thành chip viền đứt, tooltip "Đề xuất,
   chưa tạo: <tên>". Agent: khung phải hiện YAML đề xuất và nút "Mở thẻ duyệt". Skill: mở thẻ duyệt. Đề xuất được duyệt thì
   cùng chữ đó thành chip thường.
6. Badge skill ở hồ sơ agent thành chip skill (khi viewer có chip skill).

## Ngoài phạm vi

- Thẻ xem nhanh khi rê chuột; chip trong tin của người; chip cho người, role, tool, corpus, phòng.
- Sửa agent/skill từ chip; chip trong chữ đang stream (chỉ hiện chip khi tin đã lưu); Telegram.

## Thiết kế

```mermaid
flowchart LR
  Dir[Danh bạ agent] --> P[EntityChipsProvider ở App]
  Cfg[Template config, chỉ admin] --> P
  Tk[Quyền Tickets] --> P
  P --> S[EntityChipsScope ở hội thoại]
  Tasks[Việc của viewer] --> S
  Ap[Thẻ duyệt template_update] --> S
  S --> M[Markdown: rehypeEntities]
  M --> C[Chip]
  C -->|agent| Pane[Khung phải hoặc Inspector]
  C -->|skill| Tpl[Trang Template ở skill]
  C -->|ticket| Tkt[Trang ticket]
  C -->|đề xuất| Prop[YAML đề xuất, mở thẻ duyệt]
```

- **Từ điển token** (`components/common/entityTokens.ts`, thuần): token → ref (`agent:<id>`, `skill:<id>`, `ticket:<n>`,
  `task:<n>`, `proposed:<section>:<id>`). Luật khớp:
  - nguyên từ, phân biệt hoa thường; trước token không là chữ/số/`_`/`@`/`#` hay "chữ-", sau token không là chữ/số/`_` hay
    "-chữ" (`new-agent-1` không ăn vào `new-agent-10`, `@A02` vẫn là @nhắc);
  - token dài khớp trước; token trùng thì token đứng trước thắng (cấp App đứng trước cấp hội thoại, nên agent thật thắng bản
    đề xuất cùng id);
  - token chỉ là một từ chữ thường (vd skill `remembering`) chỉ khớp khi đứng riêng trong `code` trong dòng;
  - `code` trong dòng mà toàn bộ nội dung là token thành chip; khối code, link và @nhắc giữ nguyên.
- **Markdown** (`components/common/Markdown.tsx`): plugin `rehypeEntities` chạy sau `rehypeMentions` khi có
  `EntityChipsContext`; không có context thì hiện như cũ.
- **Provider cấp App** (`components/workspace/EntityChips.tsx` `EntityChipsProvider`): agent từ `useDirectory` (cả member
  loại agent); skill từ `GET /admin/template-config` khi viewer có quyền Quản trị (lỗi → không có chip skill); ticket theo
  `useTicketAccess`. App cấp thêm `OpenAgentProfileProvider` mở Inspector ở trang có Inspector; màn hội thoại tự cấp khung phải.
- **Scope hội thoại** (`EntityChipsScope` trong `ConversationView.tsx`): `#n` từ việc của viewer; agent/skill đề xuất đọc từ
  thẻ duyệt (`GET /approvals/{proposal_id}`) của tin `approval` do agent `administers_template` viết, mỗi phiếu đọc một lần và
  đọc lại khi phiếu được quyết định. Trạng thái `pending` → chip đề xuất; `approved` → chip thường; còn lại → không chip.
- **Trang Template**: `TemplateRoute` dịch thêm `state.focusSkill` → `focus = skill:<id>`.

## Quyết định (mặc định khi chưa Q&A)

1. Câu viết trước khi có thẻ diff: tên hiện chữ thường; khi thẻ diff xuất hiện, chính tin đó tự thành chip (nhận diện lúc
   hiện).
2. Chỉ agent, skill, cộng `T-n` và `#n` (theo Spec 083 câu hỏi 6); người/role/tool để sau.
3. Chip skill chỉ cho viewer vào được trang Template (không thêm skill vào danh bạ chung).
4. Skill mở thẳng trang Template (Back của trình duyệt về hội thoại).
5. Khớp cả id, tên hiển thị (nguyên cụm) và mã ngắn đầu tên (`[A-Z]{1,3}\d{1,4}`, vd "A02").
6. Không có chip trong tin của người.

## Phạm vi file/module

- Mới: `apps/web/src/components/common/entityTokens.ts`, `entityChipsContext.ts`,
  `apps/web/src/components/workspace/EntityChips.tsx`, `proposedEntities.ts`, test tương ứng.
- Sửa: `components/common/Markdown.tsx`, `workspace/agentProfileLink.tsx` (`onOpen` nhận null), `ConversationView.tsx`,
  `ConversationPanes.tsx` (khung `proposed`), `RegistryAgentProfile.tsx`, `App.tsx`, `styles.css`, i18n vi/en
  (`entityChips.*`).

## Dependency và contract

Không đổi prompt, không đổi API. Dùng `GET /admin/template-config` và `GET /approvals/{id}` sẵn có. Chip chỉ hiện tên vốn đã
thấy được (danh bạ, thẻ duyệt viewer đang xem); trang đích vẫn tự kiểm quyền. Mỗi thẻ duyệt `template_update` trong hội thoại
sinh một request đọc phiếu (không theo từng chip).

## Acceptance criteria

- "new-agent-1 sẽ giao việc cho sub-agent-1" khi thẻ diff tạo new-agent-1 đang chờ và sub-agent-1 đã có: chip đề xuất viền đứt
  (bấm → khung phải YAML đề xuất + "Mở thẻ duyệt") và chip agent thường (bấm → hồ sơ).
- Duyệt xong: cùng tin, chip đề xuất thành chip thường.
- Câu nhắc A02 bằng id, tên hiển thị hoặc mã ngắn: chip; bấm mở hồ sơ.
- "dùng skill `stock-review`" với admin: chip; bấm → `/template` ở skill đó. Người không vào được Template: chữ thường.
- `T-14` với người dùng được Tickets: chip → `/tickets/14`.
- Khối code, id dài hơn, `@A02`, chữ thường trùng tên skill một từ: không thành chip.
- Không có provider: Markdown hiện như cũ.

## Verification

- Đã chạy: `npx vitest run src/components/common/entityTokens.test.ts src/components/workspace/proposedEntities.test.ts
  src/components/workspace/EntityChips.test.tsx src/components/common/Markdown.test.tsx` (pass); `npx tsc --noEmit` pass;
  `npm test` toàn bộ (kết quả ghi ở PR).
- Chưa làm: thử tay ở `npm run dev:all` với trợ lý quản trị đề xuất một team mới; E2E (cloud không có Docker).

## Kết quả review

Chờ review của owner trên PR.
