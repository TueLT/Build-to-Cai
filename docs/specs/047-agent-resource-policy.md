# SPEC 047 — Phạm vi tài nguyên mặc định của Template cho agent không tự khai

- Trạng thái: **Approved** 22/10/2026, quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026 cho vòng 1 của kế
  hoạch production (`/mnt/project-files/plans/streams/README.md`, quy tắc 1: Q&A của rule 6 được miễn; quyết định ghi ở
  mục [Quyết định](#quyết-định)). Bản nháp 03/10 (Draft — để sau) được viết lại theo code hiện tại; phần thiết kế cũ
  không còn dùng tóm tắt ở [Bản nháp cũ](#bản-nháp-cũ-và-phần-đã-có-chỗ-khác).
- Issue/PR: PR của thread "Platform features backlog" (bước 7 của kế hoạch).
- Owner và nhóm phối hợp: BE (Template, gateway), FE (cấu hình agent); bước 6 giữ chuẩn connector (danh mục,
  `resource_scope`, hồ sơ scope Drive của [ADR 025](../decisions/025-google-drive-scope.md)).
- Người/ngày phê duyệt: owner (Project Lead), chấp thuận chung 21/10/2026.
- Finding gốc: [kiểm thử hành vi agent 01/10](../reviews/agent-behavior-test-2026-10-01.md) AB-23 (agent tạo từ form không
  dùng được Drive).
- Sửa [Spec 039](039-tool-catalog-agent-scopes.md) §1–§2 (luật opt-in `scope_required`). Giữ của Spec 039: tool khai một
  lần trong `tools.yaml`, phạm vi tính mỗi lần gọi ở gateway, server nhận phạm vi qua header của mục danh mục.
- Nền: [Spec 087](087-template-definitions-and-spaces.md) (định nghĩa Template, slot `slot:NAME` điền theo nơi dùng),
  [ADR 025](../decisions/025-google-drive-scope.md) (hồ sơ `picked`: tài khoản Google chỉ thấy file người dùng chọn qua
  Picker hoặc cAI tạo), [Spec 014](014-agent-create-disable.md) (tạo agent từ UI), [policy decisions](../decisions/policy-framework-decisions.md)
  (quyền của run = requester ∩ agent ∩ task; delegation không tăng quyền).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `394153c`.

## Vấn đề

1. **Luật tất cả hoặc không** (`backend/integrations/tool_scopes.py`, `scoped_connectors`): Template khai phạm vi cho
   connector ở một agent thì mọi agent khác không khai bị từ chối `scope_required`. Agent tạo từ form (Spec 014), agent
   trợ lý quản trị đề xuất qua `template_update`, và chính trợ lý quản trị của GSM đều không khai, nên không gọi được
   tool Drive nào (AB-23).
2. **Màn cấu hình agent không cho đặt phạm vi ghi** cho agent chưa có: lựa chọn ghi chỉ là phạm vi ghi agent đang có
   (`task_services/agent_configuration.py: scope_options`). Agent mới không bao giờ ghi được vào Drive dù người giám sát
   muốn.
3. Người tạo agent không biết nên chọn thư mục nào; Template author biết (ví dụ GSM: gốc `GSM/` để đọc, `08. Báo cáo` để
   ghi) nhưng không có chỗ nói "mặc định".

## Chuẩn tham chiếu

Đã kiểm các nguồn dưới đây; chúng cùng một mẫu: **danh sách tool của agent tách khỏi luật quyền theo tài nguyên**, luật
nằm ở một chỗ, được đánh giá mỗi lần gọi, mặc định từ chối khi không khớp.

| Hệ thống | Agent khai gì | Luật theo tài nguyên | Đánh giá ở đâu |
| --- | --- | --- | --- |
| Claude Code | Danh sách tool (`tools` của subagent) | `permissions.allow/deny` dạng `Read(~/secrets/**)`, `Edit(/src/**)` theo đường dẫn, tách khỏi danh sách tool | Mỗi lần gọi; deny thắng allow |
| Claude Agent SDK | `allowedTools`/`disallowedTools` | Rule có specifier (`Bash(rm *)`, `Edit(//secrets/**)`) | Thứ tự cố định: hooks → deny → ask → mode → allow → `canUseTool` |
| OpenAI Codex | `enabled_tools`/`disabled_tools` theo MCP server | — (lọc tool, deny áp sau allow) | Lúc nạp server |
| OpenAI Agents SDK | Lọc tool MCP tĩnh (`create_static_tool_filter`: `allowed_tool_names`, `blocked_tool_names`) | Bộ lọc động nhận `ToolFilterContext` (theo agent, ngữ cảnh chạy) | Lúc liệt kê tool |
| AWS Bedrock AgentCore Policy | Tool qua Gateway | Policy Cedar (principal, action, resource, điều kiện trên tham số tool), mặc định deny | Gateway chặn mọi lời gọi trước khi tới tool |
| Microsoft Entra Agent ID | Danh tính agent | Quyền delegated (thay người dùng — không vượt quyền người đó, ví dụ `Files.Read`) hoặc application (admin cấp, phạm vi hẹp); quyền cao bị chặn | Nền tảng định danh |
| MCP authorization (Cerbos) | — | OAuth ở tầng transport thô; quyết định theo tool + đối số cần policy decision point bên ngoài (AuthZEN) | Mỗi lần gọi |

Nguồn:

- Claude Code tools reference — tên tool dùng trong permission rule, subagent tool list, hook; rule `Read(...)`/`Edit(...)`
  theo đường dẫn: https://code.claude.com/docs/en/tools-reference
- Claude Agent SDK permissions — thứ tự đánh giá và allow/deny rule: https://code.claude.com/docs/en/agent-sdk/permissions
  (link cũ https://platform.claude.com/docs/en/agent-sdk/permissions chuyển hướng 307 tới đây).
- Codex MCP — `enabled_tools` (allow list), `disabled_tools` (deny list, áp sau `enabled_tools`):
  https://learn.chatgpt.com/docs/extend/mcp?surface=cli (link cũ https://developers.openai.com/codex/mcp chuyển hướng 308).
- OpenAI Agents SDK — tool filtering tĩnh và động: https://openai.github.io/openai-agents-python/mcp/ . Trang
  https://developers.openai.com/api/docs/guides/agents-api/tools/mcp chỉ nêu `allowed_tools` giới hạn tool agent thấy.
- AWS Bedrock AgentCore Policy — Cedar, thực thi ở AgentCore Gateway, mặc định deny:
  https://docs.aws.amazon.com/zh_cn/bedrock-agentcore/latest/devguide/policy.html
- Microsoft Entra Agent ID authorization — delegated vs application, least privilege, chặn quyền cao:
  https://learn.microsoft.com/en-us/entra/agent-id/authorization-agent-id
- Cerbos — MCP authorization standards (OAuth thô ở transport; quyết định theo tool/tài nguyên cần PDP bên ngoài):
  https://cerbos.dev/blog/mcp-authorization-standards

Áp vào cAI: agent = danh sách tool (như subagent `tools`, Codex `enabled_tools`); trần ngoài = phạm vi của kết nối org
(như quyền application Entra admin cấp); luật thu hẹp = file policy của Template (như Cedar/permission rules), đánh giá ở
gateway (như AgentCore Gateway); `account: user` = quyền delegated (không vượt quyền chính người dùng).

## Mục tiêu

1. Template author khai **phạm vi mặc định** cho một connector; agent không tự khai phạm vi cho connector đó dùng mặc
   định, kể cả agent tạo sau này (form, trợ lý quản trị).
2. Không mặc định thì giữ luật hiện nay (`scope_required`, fail closed).
3. Màn cấu hình agent cho thấy agent đang dùng mặc định hay phạm vi riêng, và chọn được trong các tham chiếu Template đã
   khai (kể cả mặc định), không mở rộng ra ngoài Template.

## Ngoài phạm vi

- Luật theo role của requester, file `resources.yaml`, bảng vị trí theo org, header nhiều lớp và `drive_list` không
  `folder_id` của bản nháp cũ (xem [Bản nháp cũ](#bản-nháp-cũ-và-phần-đã-có-chỗ-khác)).
- Đổi cổng quyền hiện có (`tool.execute`, `source.read`, `agent.execute`) và luật effect cần người duyệt.
- Phạm vi cho tool `personal_*` (`account: user`): trần là Drive của chính requester (Spec 032), như nay.

## Thiết kế

### §1 `default_scopes` trong `template.yaml`

```yaml
default_scopes:                     # tùy chọn; khóa là connector_id có resource_scope trong danh mục
  google-workspace:
    read: ["slot:drive_root"]
    write: ["slot:bao_cao"]
```

- Cùng dạng với `connector_scopes` của agent (`read`, `write`; id, `env:NAME` hoặc `slot:NAME` loại `drive_folder` /
  `drive_file`). Slot dựng theo nơi dùng như mọi chỗ khác (Spec 087 §3).
- Agent **có** mục `connector_scopes[<connector>]` thì dùng mục của mình (như nay, thay hẳn mặc định, không giao với
  mặc định). Agent **không có** mục đó thì dùng `default_scopes[<connector>]`. Danh sách rỗng ở mặc định = không được
  dùng chế độ đó (`scope_denied`), như agent khai rỗng.
- Connector có trong `default_scopes` tính là connector đã được Template khai phạm vi (`scoped_connectors`), nên agent
  không có mục riêng không bao giờ gọi không giới hạn.
- Validate: connector phải là mục danh mục có `resource_scope` (cùng kiểm với `connector_scopes`, `template/discovery.py`);
  slot đúng loại (`SLOT_POSITIONS`); mặc định không dùng connector nào của Template → cảnh báo.
- Không khai `default_scopes` thì nội dung và digest của Template cũ không đổi.
- Sửa mặc định: màn Template (`PUT /api/v1/admin/template-config`, mục `default_scopes`, `{}` = bỏ) và `template_update`
  của trợ lý quản trị (`template.yaml`: sửa được `name`, `description`, `default_scopes`). Đổi mặc định của một connector
  là đổi phạm vi của mọi agent dùng connector đó mà không tự khai, nên cần `agent.configure` trên từng agent ấy (ngoài
  `role.manage` của màn Template).

### §2 Gateway

`effective_scope` (`integrations/tool_scopes.py`): lớp `agent` lấy mục riêng của agent, không có thì lấy mặc định (lớp
`default` trong audit/test). Phần còn lại không đổi: `allowed_folders` của binding vẫn giao theo id; không lớp nào và
connector đã được khai phạm vi → `scope_required`.

### §3 Màn cấu hình agent

- `scope_options` thêm connector có mặc định mà agent dùng; tham chiếu đọc chọn được = mọi tham chiếu đọc Template đã khai
  (agent khác, binding, **mặc định**); tham chiếu ghi chọn được = phạm vi ghi riêng của agent ∪ **mặc định**. Vẫn không
  thêm được tham chiếu Template chưa khai.
- Mỗi connector có `default` (đọc, ghi của mặc định) và `uses_default` (agent chưa có mục riêng). Màn hiện "Đang dùng phạm
  vi mặc định của Template" với các chip mặc định; sửa chip thì agent có mục riêng; nút **Dùng mặc định** bỏ mục riêng.
  Lệnh lưu gửi `connector_scopes` không có connector đó. Người chỉ xem (không có `agent.configure`, ví dụ người giám sát
  theo Spec 058 §12) thấy trạng thái, không thấy gợi ý sửa hay nút.

### §4 Template

- GSM (`templates/green_sm_fleet/template.yaml`): `google-workspace` đọc `slot:drive_root`, ghi `slot:bao_cao` — agent mới
  và trợ lý quản trị đọc được cả cây GSM như A01 và chỉ ghi vào `08. Báo cáo` (ghi vẫn qua duyệt). A01–A05 giữ phạm vi riêng.
- Template khởi đầu và Template thư viện: không khai (không có connector nào được khai phạm vi; với hồ sơ `picked` của ADR
  025 trần là các file tổ chức đã chọn cho cAI).

## Quyết định

Quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026.

1. **Mặc định ở mức Template, không có luật theo role.** Câu hỏi mở 1 của bản nháp: chỉ cần mặc định cho agent; quyền
   theo người vẫn là cổng tool hiện có. Đơn giản, đủ cho AB-23.
2. **Mục riêng thay mặc định, không giao.** Như Claude Code subagent khai `tools` riêng thì không thừa hưởng danh sách
   chung; giao sẽ làm "gốc ∩ phòng ban" thành rỗng như lỗi giao theo id của Spec 039.
3. **Không bảng DB, không trang Kết nối cho thư mục gốc.** Slot của Spec 087 đã là "tên vị trí, id theo nơi dùng"; hồ sơ
   `picked` của ADR 025 đã là trần phía nhà cung cấp.
4. **Không đổi `drive_list` (`folder_id` bắt buộc).** Đổi schema làm lệch manifest đã ghim của mọi org đang chạy; agent
   lấy id từ `drive_search` hoặc từ hướng dẫn của Template.
5. **Không có release chuyển tiếp** vì không bỏ gì: `connector_scopes` và `env:` vẫn hợp lệ.
6. Sản phẩm khả dụng trước (owner 22/10): không có chính sách phạm vi theo role hay theo người, không có báo cáo phạm vi
   hiệu lực cho kiểm toán. Thêm sau được bằng một lớp mới trong `effective_scope` mà không đổi dữ liệu.

## Tiêu chí chấp nhận

1. Template có mặc định: agent không khai phạm vi gọi tool đọc với phạm vi đọc mặc định, tool ghi với phạm vi ghi mặc
   định; agent có mục riêng dùng mục riêng.
2. Template không có mặc định mà đã khai phạm vi ở agent khác: agent không khai vẫn bị `scope_required`.
3. Mặc định rỗng cho một chế độ → `scope_denied`; connector không có `resource_scope` → lỗi validate.
4. GSM: agent tạo từ form và trợ lý quản trị đọc được thư mục gốc GSM, ghi chỉ vào `bao_cao` (AB-23).
5. Màn cấu hình agent hiện mặc định, chọn được tham chiếu mặc định, "Dùng mặc định" bỏ mục riêng; không thêm được tham
   chiếu ngoài Template (422).
6. Template không khai `default_scopes` giữ nguyên nội dung và digest; slot trong mặc định dựng đúng theo nơi dùng.
7. Màn Template và `template_update` sửa được mặc định (slot giữ nguyên dạng `slot:NAME` trong định nghĩa); đổi mặc định
   cần `agent.configure` trên agent bị ảnh hưởng.

## Test

- Unit: `backend/tests/unit/test_tool_scopes.py` (mặc định, mục riêng thắng, rỗng, giao với binding, validate, cảnh báo,
  agent bị ảnh hưởng khi đổi mặc định), `test_template_definitions.py` (slot trong mặc định, export, digest không đổi, lỗi
  slot), `test_template_files.py` (sửa `template.yaml`), `test_green_sm_template.py` (trợ lý quản trị và agent mới dùng
  mặc định GSM).
- DB: `test_drive_corpus_and_sheet_preview.py`: đọc Drive trong phạm vi mặc định (server nhận đúng thư mục, thư mục anh
  em bị chặn); luồng AB-23: agent tạo bằng API dùng mặc định, màn cấu hình sửa thành mục riêng (422 khi ngoài Template)
  rồi Dùng mặc định. `test_template_config.py`: mục `default_scopes` lưu, 422 khi sai dạng, `{}` bỏ mặc định.
- Web: `AgentConfigPanel.test.tsx` (hiện mặc định, sửa thành mục riêng, Dùng mặc định, lưu).
- E2E: `tests/e2e/default-scopes.spec.ts` (`@goal:H2`): admin đặt mặc định, hồ sơ agent hiện mặc định / phạm vi riêng.

## Việc của owner

Không có.

## Hạn chế

- Không có phạm vi theo role của requester; người dùng khác nhau gọi cùng agent thấy cùng phạm vi (trong quyền tool của họ).
- Mục riêng của agent thay hẳn mặc định; muốn "mặc định cộng thêm" thì khai đủ trong mục riêng.

## Bản nháp cũ và phần đã có chỗ khác

Bản nháp 03/10 đề xuất bỏ `connector_scopes`, thêm `resources.yaml` (tên vị trí, rule theo agent/role), bảng thư mục gốc và
vị trí theo org đặt ở trang Kết nối, header nhiều lớp và `drive_list` không `folder_id`. Từ đó:

- Spec 087 thêm slot: id Drive không còn nằm trong Template hay biến môi trường dùng chung; mỗi org/space điền slot
  (vấn đề 1 và 3 của bản nháp, mục tiêu 2–3).
- ADR 025 và Spec 131 phần 2 (PR #276): hồ sơ `picked`, tổ chức chọn file/thư mục cho cAI qua Google Picker — trần ngoài
  do nhà cung cấp áp, không cần bảng thư mục gốc.
- Spec 039 đã cho sửa `connector_scopes` ở màn cấu hình agent.

Phần còn lại là AB-23 (luật tất cả hoặc không), nên spec này chỉ giải quyết phần đó.

