# SPEC 047 — Agent chỉ khai tool; phạm vi tài nguyên theo kết nối của org và policy của Template

- Trạng thái: **Draft — để sau (pending)**. Project Lead xem lại sau; chưa hiện thực.
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: chưa phân công.
- Người/ngày phê duyệt: chưa có.
- Finding gốc: [kiểm thử hành vi agent 01/10](../reviews/agent-behavior-test-2026-10-01.md) AB-23 (agent tạo từ form không
  dùng được Drive).
- Sửa [Spec 039](039-tool-catalog-agent-scopes.md) §1–§2 (`connector_scopes` trên agent, luật opt-in theo Template). Giữ
  của Spec 039: tool khai một lần trong `tools.yaml`, effect ghi khai một lần, phạm vi tính mỗi lần gọi ở gateway, server
  nhận phạm vi đã thu hẹp qua header của mục danh mục.
- Quyết định nền: ADR 009 (Template chỉ chứa cấu hình, core generic), [Spec 016](016-google-workspace-mcp-and-connector-directory.md)
  (danh mục connector, quyền dùng tool theo `agent.execute`), [Spec 018](018-google-connector-org-oauth.md) (kết nối Google
  của org), [Spec 032 Drive](032-green-sm-google-drive.md) và [Spec 032 per-user](032-per-user-google-oauth.md) (`account:
  user`), [Spec 034](034-green-sm-human-drive-layout.md) (Drive theo bố cục phòng ban), [Spec 014](014-agent-create-disable.md)
  (tạo agent từ UI), [policy decisions](../decisions/policy-framework-decisions.md) (quyền của run = requester ∩ agent ∩
  task; delegation không tăng quyền).

## Vấn đề

1. **Id tài nguyên nằm trong bản ghi agent.** `AgentMember.connector_scopes` (`backend/template/model.py`,
   `ConnectorScope.read/write`) chứa id thư mục Drive hoặc `env:NAME`. Template GSM dùng `env:GSM_DRIVE_*`; giá trị lấy từ
   biến môi trường của **deployment** (`resolve_drive_refs`, `integrations/mcp_client.py`). Biến môi trường dùng chung cho
   mọi org nên hai org dùng cùng Template không thể trỏ tới hai Drive khác nhau; đổi thư mục phải sửa env và khởi động lại.
   Corpus Drive (`corpora.yaml`, `folder_id: env:GSM_DRIVE_*`) có cùng vấn đề.
2. **Luật tất cả hoặc không.** `integrations/tool_scopes.py`: khi một agent bất kỳ khai phạm vi cho connector
   (`scoped_connectors`), mọi agent khác không khai bị từ chối `scope_required`. Form tạo agent (Spec 014) không có chỗ khai
   phạm vi, nên agent tạo từ UI trong org GSM không gọi được tool Drive nào (AB-23) — chỉ dùng được tool fleet-db.
3. **Định nghĩa agent lẫn quyền với năng lực.** Muốn thêm agent phải biết id thư mục; người tạo agent (quản lý) không có
   thông tin đó và không nên phải có.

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

1. Định nghĩa agent chỉ còn tool (và corpus, effect, skill như hiện nay); không chứa id tài nguyên.
2. Trần ngoài theo org: thư mục gốc được phép của kết nối Google, lưu theo org trong DB, đặt ở trang Kết nối; thay biến
   `GSM_DRIVE_*` của deployment.
3. Luật thu hẹp tùy chọn trong file policy riêng của Template, dùng **tên vị trí** (named location); tên → id theo org
   trong DB.
4. Agent không có luật dùng được ngay phạm vi của kết nối (sửa AB-23); không có luật nào mở rộng quá trần.
5. Template/run cũ vẫn chạy trong một release chuyển tiếp.

## Ngoài phạm vi

- Luật theo tham số tool tùy ý (kiểu Cedar đầy đủ); chỉ có phạm vi theo vị trí × đọc/ghi.
- Loại phạm vi khác Drive (fleet-db `domains`…): mô hình chung, nhưng chỉ Google hiện thực.
- Đổi cổng quyền hiện có (`tool.execute`, `source.read`, `agent.execute` — Spec 016) và quy tắc effect cần người duyệt.
- Tự động cập nhật bản đồ Drive khi Drive đổi.
- Lịch và người làm (Project Lead quản lý).

## Thiết kế

### 1. Agent = tool

`connector_scopes` bị deprecate. Trong **một release chuyển tiếp** vẫn đọc được (alias, §6): validate cảnh báo, gateway
áp như một lớp thu hẹp như hiện nay. Sau release đó, model từ chối field. Form tạo agent và editor không có mục phạm vi;
editor chỉ hiển thị (read-only) phạm vi hiệu lực tính từ §2–§3.

### 2. Trần ngoài: phạm vi của kết nối org

- Mỗi org đặt **thư mục gốc được phép** cho kết nối Google (mục danh mục có `resource_scope`), ở trang Kết nối, quyền
  `connector.manage`. Lưu trong DB theo `(org_id, connector_id)`; danh sách id + nhãn hiển thị. Đặt/sửa ghi audit.
- Khi lưu, platform kiểm từng id bằng chính kết nối của org (thư mục tồn tại, account đọc được) — sai thì từ chối lưu.
- Mục danh mục có `resource_scope` mà org chưa đặt thư mục gốc → mọi lời gọi tool của connector đó (account org) bị từ
  chối `connection_scope_missing` (fail closed; không quay về "không giới hạn" như Spec 016). Mục không có
  `resource_scope` giữ hành vi cũ.
- `account: user` (Spec 032 per-user): trần ngoài là **Drive của chính requester** (token cá nhân, Google tự áp ACL).
  Không áp thư mục gốc của org; luật của Template không áp cho tool `personal_*` trong spec này (Câu hỏi mở 4).
- Đọc lúc gọi (không pin theo run), như quyền hiện nay: thu hẹp có hiệu lực ngay.

### 3. Luật thu hẹp tùy chọn trong Template

File mới `templates/<name>/resources.yaml` (tùy chọn; nằm trong nội dung version, digest, seed/export round-trip):

```yaml
locations:                       # tên vị trí; id theo org nằm trong DB, không nằm ở đây
  - name: quy-dinh-chung
    connector: google-workspace
    description: 01. Quy định chung
  - name: tram-sac
    connector: google-workspace
    description: 04. Trạm sạc
  - name: bao-cao
    connector: google-workspace
    description: 08. Báo cáo
rules:
  - principal: agent:gsm-ha-tang-sac
    connector: google-workspace
    access: read
    locations: [quy-dinh-chung, tram-sac]
  - principal: agent:gsm-ha-tang-sac
    connector: google-workspace
    access: write
    locations: [tram-sac, bao-cao]
```

- `principal`: `agent:<member_id>` hoặc `role:<role_id>` (role con người của requester). `access`: `read` (tool R/RX) hoặc
  `write` (tool W/X và bản xem trước, qua effect đã duyệt) — theo tier Template khai như Spec 039.
- Tên vị trí → id: bảng theo org trong DB, đặt ở trang Kết nối (cùng chỗ với thư mục gốc, `connector.manage`, audit). Khi
  lưu, platform kiểm id nằm trong cây của một thư mục gốc (§2) — vị trí ngoài trần bị từ chối ngay lúc đặt.
- Validate (seed/editor): tên vị trí khai đúng một lần, `connector` là mục danh mục có `resource_scope`, `principal` tồn
  tại, mỗi `(principal, connector, access)` tối đa một rule, `locations` chỉ dùng tên đã khai. Vị trí chưa được org gán id
  → cảnh báo lúc seed; lời gọi dùng rule đó bị từ chối `location_unmapped`.
- Corpus Drive nhận thêm tham chiếu `location:<name>` cho `folder_id`/`file_ids` (thay `env:NAME`); `env:` còn nhận trong
  release chuyển tiếp.

**Phạm vi hiệu lực** = trần kết nối ∩ rule khớp ∩ quyền requester:

| Tình huống (cho một `connector` × `access`) | Kết quả |
| --- | --- |
| Không có rule nào khớp agent hay role của requester | Toàn bộ trần kết nối |
| Có rule cho agent | Trần ∩ vị trí của rule agent |
| Có rule cho role của requester | Trần ∩ hợp các vị trí của các role requester đang giữ có rule (người nhiều role nhận hợp) |
| Có cả rule agent và rule role | Trần ∩ rule agent ∩ hợp rule role |
| Rule khớp có `locations: []` | Từ chối `scope_denied` (rule rỗng = cấm) |
| Giao rỗng | Từ chối `scope_denied` |

"Quyền requester" ở tầng cAI là cổng `tool.execute`/`source.read` hiện có (requester ∩ agent) chạy trước bước này; với
`account: user` còn là ACL Google của chính requester.

**Delegation không bao giờ mở rộng.** Run con giữ requester (initiator) của run gốc, nên rule theo role và trần kết nối
không đổi; agent con chỉ dùng rule của chính nó, không thừa hưởng phạm vi của agent cha (như Spec 039). Cổng
`agent.execute` trên cả chuỗi vẫn áp (Spec 016).

### 4. Đánh giá ở gateway

Vẫn ở `effective_scope` (`integrations/tool_scopes.py`), gọi từ `call_scope` (`integrations/mcp_gateway.py`), **sau** cổng
quyền tool và **trước** khi kết nối server. Thứ tự:

1. Cổng quyền hiện có (`tool.execute` + `source.read`); deny → `denied` như nay.
2. Chế độ `read`/`write` theo tier của binding.
3. `account: user` → không gửi header phạm vi (Drive của requester); dừng.
4. Trần kết nối của org (DB). Mục có `resource_scope` mà chưa đặt → `connection_scope_missing`.
5. Rule agent, rồi rule role của requester (Template version đã pin của run); rule rỗng → `scope_denied`; vị trí chưa gán →
   `location_unmapped`.
6. Lớp alias `connector_scopes` (release chuyển tiếp) và `allowed_folders` của binding (Spec 032) nếu có.
7. Gửi phạm vi cho server.

**Giao theo cây, không theo id.** Spec 039 giao theo id nên "gốc GSM ∩ thư mục phòng ban" ra rỗng. Spec này gửi các lớp
riêng trong header của mục danh mục, ngăn cách bằng `;` (id trong một lớp vẫn ngăn cách bằng `,`): file hợp lệ khi nằm
trong cây của ít nhất một thư mục **ở mỗi lớp**. Header không có `;` = một lớp (tương thích server cũ). Mục danh mục khai
`resource_scope.layers: true` khi server hỗ trợ; không hỗ trợ mà cần hơn một lớp → `config_error`, không gửi.

Từ chối không gọi server, ghi audit `tool_call` `deny` với mã, trả lỗi có cấu trúc cho agent (run không chết) — như Spec 039.
Mã mới: `connection_scope_missing`, `location_unmapped`. Bỏ luật `scope_required` do opt-in theo Template (`scoped_connectors`);
`required` của danh mục được thay bằng điều kiện "đã đặt thư mục gốc".

### 5. Bản đồ Drive và điều hướng

- **Bản đồ Drive là một Google Doc hướng dẫn ở thư mục gốc** (như `AGENTS.md`/`CLAUDE.md` của repo): con người viết thư
  mục nào chứa gì, quy ước đặt tên, Sheet nào là danh mục. Template nạp nó thành corpus `full_context` nhỏ (nguồn
  `workspace_drive`, `file_ids: [location:<tên>]`), bind cho các agent cần. Nội dung ở Drive, không ở Template (Spec 032).
  Quy ước chung dạng văn bản của Template là việc của [Spec 048](048-template-shared-conventions.md); bản đồ Drive thuộc
  dữ liệu của org nên ở Drive.
- **Soạn nháp một lần:** ở trang Kết nối, sau khi đặt thư mục gốc, platform có thể đề nghị tạo bản nháp bằng cách duyệt cây
  thư mục (tên, cấp, loại file; không đọc nội dung). Con người sửa rồi lưu thành Doc; ghi Doc đi qua tool ghi đã duyệt như
  mọi ghi khác. Không tự cập nhật về sau.
- **`drive_list_folder` không có `folder_id`** liệt kê các thư mục gốc hiệu lực của lời gọi (thư mục ở lớp hẹp nhất nằm
  trong mọi lớp; bỏ thư mục là con của thư mục khác trong danh sách), kèm tên và id. Agent bắt đầu điều hướng từ đây thay vì
  đoán id. Thay đổi server Google: `folder_id` hiện bắt buộc (`min_length=1`) thành tùy chọn; thiếu `folder_id` mà lời gọi
  không có header phạm vi → `invalid_argument`.

### 6. Tương thích

- Release chuyển tiếp: `connector_scopes` đọc được, áp như một lớp (§4 bước 6), validate cảnh báo; agent có cả
  `connector_scopes` và rule trong `resources.yaml` cho cùng connector → lỗi validate. Export ghi lại như cũ.
- Version Template/snapshot đã pin không có `resources.yaml` → không có rule; nếu có `connector_scopes` thì áp như alias.
  Run đang chạy giữ Template version đã pin; trần kết nối và bảng vị trí đọc lúc gọi.
- `env:` trong `connector_scopes` và corpus vẫn resolve trong release chuyển tiếp.
- Template không dùng connector có `resource_scope` (`_sample*`) không đổi.

## Migration GSM

Một version Template mới; dữ liệu org đặt bằng trang Kết nối (hoặc API tương ứng), không phải env.

| Hiện tại | Sau |
| --- | --- |
| `GSM_DRIVE_ROOT` | Thư mục gốc kết nối của `org-green-sm` |
| `GSM_DRIVE_QUY_DINH_CHUNG`, `_DOI_XE`, `_KY_THUAT`, `_TRAM_SAC`, `_DIEU_PHOI`, `_CANH_BAO`, `_KE_HOACH`, `_PHUONG_AN`, `_BAO_CAO` | Vị trí `quy-dinh-chung`, `doi-xe`, `ky-thuat`, `tram-sac`, `dieu-phoi`, `canh-bao`, `ke-hoach`, `phuong-an`, `bao-cao` (khai trong `resources.yaml`, id gán theo org) |
| `connector_scopes` ở 5 file `agents/*.yaml` | Rule trong `resources.yaml` (bảng dưới); xóa khỏi agent |
| Corpus `folder_id: env:GSM_DRIVE_*` | `folder_id: location:<tên>` |

Rule (đúng bảng thư mục Spec 034 §4 / Spec 039 §6):

| Agent | `read` | `write` |
| --- | --- | --- |
| A01 `gsm-quan-ly-doi-xe` | không rule (= trần kết nối, tức gốc GSM — như `ROOT` hiện nay) | `phuong-an`, `bao-cao` |
| A02 `gsm-tinh-trang-xe` | `quy-dinh-chung`, `doi-xe`, `ky-thuat` | `doi-xe`, `ky-thuat`, `bao-cao` |
| A03 `gsm-ha-tang-sac` | `quy-dinh-chung`, `tram-sac` | `tram-sac`, `bao-cao` |
| A04 `gsm-nhu-cau-khu-vuc` | `quy-dinh-chung`, `dieu-phoi` | `dieu-phoi`, `bao-cao` |
| A05 `gsm-noti-bot` | `canh-bao` | `[]` (cấm ghi; A05 không có effect ghi) |
| Agent tạo từ UI | không rule (= gốc GSM) | không rule (= gốc GSM, vẫn chỉ qua effect đã duyệt) — xem Câu hỏi mở 2 |

Kiểm tương đương: test hiện có `test_google_tools_are_limited_to_the_agent_folders`
(`backend/tests/unit/test_green_sm_template.py`) chuyển sang so phạm vi hiệu lực (theo lớp) với bảng trên. Biến
`GSM_DRIVE_*` trong `.env.example` giữ trong release chuyển tiếp rồi bỏ; có thể có lệnh một lần chép giá trị env hiện tại
vào bảng vị trí của org (chạy tay, không tự chạy lúc khởi động).

## Pha

1. **Trần kết nối:** bảng thư mục gốc theo org + API/route (`connector.manage`, `PlatformServices.authorize`, dòng trong
   `backend/tests/route_authorization.py`) + mục trên trang Kết nối; header nhiều lớp và `resource_scope.layers` ở server
   Google; `drive_list_folder` không id; bỏ luật opt-in `scope_required`. `connector_scopes` áp như alias. Sửa AB-23.
2. **Policy Template:** `resources.yaml` (model, loader, validate, digest, seed/export), bảng vị trí theo org + API/UI,
   tham chiếu `location:` cho corpus, gateway đánh giá rule; editor hiển thị phạm vi hiệu lực read-only. Migrate GSM.
3. **Bản đồ Drive:** corpus Doc hướng dẫn cho GSM, công cụ soạn nháp một lần. Hết release chuyển tiếp: bỏ
   `connector_scopes` và `env:` cho tham chiếu tài nguyên.

Migration DB: hai bảng mới (thư mục gốc theo `(org_id, connector_id)`; vị trí theo `(org_id, connector_id, name)`), số
migration kế tiếp lúc hiện thực.

## Acceptance criteria

1. Agent tạo từ form trong org GSM gọi được tool Drive đọc trong gốc GSM; không đọc được ngoài gốc (`folder_not_allowed`
   từ server hoặc từ chối trước khi gọi).
2. Org chưa đặt thư mục gốc: lời gọi tool connector có `resource_scope` (account org) bị từ chối
   `connection_scope_missing`, có audit, không gọi server.
3. Hai org dùng cùng Template, mỗi org gốc khác nhau → mỗi org chỉ thấy Drive của mình; không cần biến env.
4. Rule agent/role thu hẹp đúng bảng §3; rule rỗng → `scope_denied`; vị trí chưa gán → `location_unmapped`; agent con
   không thừa hưởng phạm vi cha; requester khác role cho kết quả theo role của requester.
5. Header nhiều lớp: file trong phòng ban của agent và trong gốc → được; ngoài một lớp bất kỳ → `folder_not_allowed`.
6. `drive_list_folder` không id trả thư mục gốc hiệu lực của lời gọi.
7. GSM: phạm vi hiệu lực mỗi agent × tool trùng bảng Migration; corpus nạp từ `location:`; không còn `connector_scopes`
   và `env:GSM_DRIVE_*` trong Template.
8. Release chuyển tiếp: Template có `connector_scopes` vẫn seed (cảnh báo) và chạy; version cũ đã pin chạy được.
9. Route mới có dòng trong `route_authorization.py`, gọi `PlatformServices.authorize`, ghi audit.

## Verification

Dự kiến (chưa chạy — spec chưa hiện thực): unit `test_tool_scopes.py` (bảng §3, §4), `test_green_sm_template.py`;
test server Google cho header nhiều lớp và `drive_list_folder` không id (chế độ fake); integration cho route thư mục
gốc/vị trí (quyền, audit, kiểm id lúc lưu) và luồng AB-23; web `ConnectionsView.test.tsx`, `AgentsView.test.tsx`.

## Câu hỏi mở (Project Lead chốt)

1. Có cần `role:` trong pha 2 không, hay chỉ `agent:` (đơn giản hơn; quyền theo người vẫn qua cổng tool hiện có)?
2. Agent không có rule ghi được ghi trong toàn bộ trần kết nối (vẫn chỉ qua effect người duyệt). Có cần rule mặc định
   (ví dụ `principal: agent:*`) để Template đặt mặc định chặt hơn cho agent tạo từ UI không?
3. Ai đặt thư mục gốc và vị trí: chỉ `connector.manage` (admin) hay thêm quyền riêng cho người phụ trách dữ liệu?
4. `account: user`: có áp rule của Template lên Drive cá nhân không (vị trí theo người dùng), hay giữ "Drive của requester"
   là đủ?
5. Bản đồ Drive: tên/vị trí Doc cố định theo quy ước (ví dụ Doc "AGENTS" ở gốc) hay Template khai qua vị trí? Có cần công
   cụ soạn nháp ở pha 3 không?
6. Độ dài release chuyển tiếp cho `connector_scopes` và `env:` (một release như đã thống nhất, hay tới khi GSM migrate xong)?
7. Có giữ `allowed_folders` của binding (Spec 032) không? Không Template nào trong repo còn dùng (Spec 039, câu hỏi mở 5).
