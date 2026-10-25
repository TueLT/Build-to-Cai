# SPEC 039 — Danh mục tool khai một lần, phạm vi tài nguyên theo agent

> Tên tool đổi theo [Spec 063](063-tools-skills-naming-and-capabilities.md): effect `sheet_*` → tên tool ghi (`sheets_update_cells`…), `drive_list_folder` → `drive_list`, `sheets_outline` → `sheets_describe`.
>
> [Spec 047](047-agent-resource-policy.md) sửa luật opt-in: Template khai `default_scopes` thì agent không tự khai dùng mặc
> định thay vì bị `scope_required`. [Spec 163](163-admin-assistant-org-drive.md) thêm mục `unrestricted: true` (agent cố ý
> không giới hạn thư mục; không làm agent khác bị `scope_required`).

- Trạng thái: **Draft (đã hiện thực, chờ Project Lead duyệt)**.
- Nhánh: chưa tạo.
- Sửa [Spec 032](032-green-sm-google-drive.md) §2 (giới hạn thư mục khai ở binding) và [Spec 034](034-green-sm-human-drive-layout.md)
  §4 (mỗi agent một bộ binding có hậu tố). Bảng thư mục đọc/ghi theo agent của Spec 034 giữ nguyên.
- Quyết định nền: [Spec 016](016-google-workspace-mcp-and-connector-directory.md) (danh mục connector, quyền dùng tool
  theo `agent.execute`), [Spec 018](018-google-connector-org-oauth.md), [Spec 022](022-mcp-write-tools-and-connector-limits.md)
  và [Spec 023](023-google-workspace-write-tools.md) (tool ghi chỉ qua effect đã duyệt), ADR 009 (Template chỉ chứa cấu
  hình, core không có logic kịch bản), [policy decisions](../decisions/policy-framework-decisions.md) (quyền của run =
  requester ∩ agent ∩ task, delegation không tăng quyền).

## Vấn đề

Phạm vi tài nguyên của tool (`allowed_folders` của google-workspace) nằm trên binding trong `tools.yaml`, nên mỗi agent cần
phạm vi khác phải có một bản sao binding. `templates/green_sm_fleet` có 58 binding, trong đó 53 là bản sao theo agent
(`sheets_outline_a01 … _a05`, `drive_search_a0x`, tool ghi) và 26 effect (24 effect ghi Sheet theo agent). Hệ quả: cấu hình
lặp, danh sách thư mục dễ lệch nhau, effect nhân theo agent, thêm agent = chép khoảng 12 binding, model thấy tên có hậu tố,
rà soát quyền phải đọc từng bản sao.

## Chuẩn tham chiếu

Cách làm phổ biến: tool khai **một lần** trong danh mục; quyền theo tài nguyên gắn với agent (hoặc principal mà agent làm
thay) như policy; gateway/platform đánh giá policy **mỗi lần gọi** và chuyển grant đã thu hẹp (token/header) cho tool server.
MCP gateway làm việc này bằng mục kiểm soát truy cập theo agent, lọc tool, đánh giá policy theo lời gọi và grant theo phạm
vi; lý do là tránh "tool entitlement creep" do danh sách tool cứng theo agent, và giữ rà soát quyền ở một chỗ.

- API7 — MCP gateway architecture: https://api7.ai/blog/mcp-gateway-architecture
- PolicyLayer — MCP gateway: https://policylayer.com/blog/mcp-gateway
- Boomi — MCP Gateway access control list: https://help.boomi.com/docs/Atomsphere/AIGateway/MCPGateway/features/access_control_list
- Morph — enterprise MCP gateway platforms: https://www.morphllm.com/best-enterprise-mcp-gateway-platforms
- MCP Authorization (2025-06-18): client gửi `resource` (RFC 8707) để token gắn với đúng server; server chỉ nhận token cấp
  cho chính nó, không chuyển tiếp token — quyền được thu hẹp theo đích ở mỗi lời gọi:
  https://modelcontextprotocol.io/specification/2025-06-18/basic/authorization
- OAuth 2.0 Rich Authorization Requests (RFC 9396): quyền chi tiết theo tài nguyên (`authorization_details` gồm `type`,
  `locations`, `actions` đọc/ghi…) thay cho scope thô — cùng mô hình "loại tài nguyên + danh sách + hành động":
  https://www.rfc-editor.org/rfc/rfc9396

Áp vào cAI: danh mục tool = `tools.yaml`; policy theo agent = `connector_scopes`; điểm đánh giá = gate `tool.execute`
(`integrations/mcp_gateway.py`); grant thu hẹp = header phạm vi của mục danh mục (server Google đã kiểm header
`X-Cai-Allowed-Folders` từ Spec 032, không đổi).

## Mục tiêu

1. Tool khai một lần (connector, remote tool, risk tier, result mode); effect ghi khai một lần mỗi tool ghi.
2. Phạm vi tài nguyên khai trên agent theo connector, tách đọc và ghi; mô hình chung cho mọi connector (connector tự khai
   loại phạm vi trong danh mục của deployment), không riêng Google trong core.
3. Platform tính phạm vi hiệu lực mỗi lần gọi, từ chối trước khi gọi khi rỗng/thiếu (fail closed), có audit.
4. Template cũ, version/snapshot đã ghim vẫn chạy; Template `green_sm_fleet` chuyển sang mô hình mới, không còn id có hậu tố.

## Ngoài phạm vi

- Đổi MCP server Google (`tools/mcp_google`) hay giao thức header.
- Gộp tool fleet-db theo miền: ranh giới dữ liệu do role PostgreSQL bảo đảm (Spec 028/035), không phải bản sao theo phạm vi.
- Phạm vi tài nguyên theo requester/task, nhiều loại phạm vi trên một connector, phạm vi trong form tạo agent (xem Câu hỏi mở).
- Hiển thị phạm vi ghi hiệu lực trên thẻ duyệt effect.

## 1. Cấu hình

### Danh mục connector của deployment (`CAI_MCP_DIRECTORY_FILE`)

```yaml
connectors:
  - connector_id: google-workspace
    # … như Spec 016/018/022/032
    resource_scope:
      kind: folders                  # tên loại phạm vi (hiển thị, kiểm cấu hình)
      header: X-Cai-Allowed-Folders  # header cAI gửi danh sách id đã resolve; bắt đầu X-Cai-, không trùng X-Cai-Org-Id
      required: false                # true: lời gọi không có phạm vi bị từ chối
```

Mục không khai `resource_scope` = connector không hỗ trợ phạm vi theo agent. fleet-db sau này có thể khai
`{kind: domains, header: X-Cai-Allowed-Domains}` mà không sửa core.

### `tools.yaml` — tool khai một lần

```yaml
  - tool_id: drive_search
    description: Tìm file (tên/nội dung) trong thư mục Drive agent được phép đọc
    connector: mcp
    params: {server_ref: "directory:google-workspace", remote_tool: drive_search, auth_ref: "env:CAI_GOOGLE_MCP_SHARED_TOKEN", risk_tier: RX}
  - tool_id: sheets_update_values        # tool ghi: chỉ qua effect kind: tool
    connector: mcp
    params: {server_ref: "directory:google-workspace", remote_tool: sheets_update_values, auth_ref: "env:CAI_GOOGLE_MCP_SHARED_TOKEN", risk_tier: X}
```

`effects.yaml`: một effect `kind: tool` mỗi tool ghi (`sheet_ghi_de_o` → `sheets_update_values`…), nhiều agent cùng khai.

### `agents/<id>.yaml` — phạm vi theo agent

```yaml
tools: [drive_search, drive_list_folder, drive_read, sheets_outline, sheets_read_rendered]
effects: [sheet_ghi_de_o, sheet_them_dong_cuoi, …]
connector_scopes:
  google-workspace:                      # connector_id của danh mục
    read: ["env:GSM_DRIVE_QUY_DINH_CHUNG", "env:GSM_DRIVE_TRAM_SAC"]   # tool R/RX
    write: ["env:GSM_DRIVE_TRAM_SAC", "env:GSM_DRIVE_BAO_CAO"]         # tool W/X (qua effect đã duyệt)
```

Giá trị: id tài nguyên (`[A-Za-z0-9_-]{1,200}`) hoặc `env:NAME`; mỗi danh sách tối đa 20, không trùng. Không khai thì field
không ghi vào nội dung version (digest Template cũ không đổi).

## 2. Phạm vi hiệu lực của một lời gọi

Đánh giá trong gate, **sau** cổng quyền hiện có (`tool.execute` + `source.read` = requester ∩ agent ∩ scope; deny →
`denied`, run chờ quyền) và **trước** khi kết nối server:

1. Chế độ theo tier Template khai (không theo annotation server): R/RX → `read`; W/X và bản xem trước của tool ghi → `write`.
2. Các lớp có khai, giao theo id đã resolve:
   - phạm vi của **agent gọi tool**: `connector_scopes[<connector>].<chế độ>`;
   - `allowed_folders` của binding (cách cũ, Spec 032).
3. Kết quả:

| Tình huống | Kết quả |
| --- | --- |
| Giao khác rỗng | Gửi header của mục danh mục với danh sách id; server tự kiểm (`folder_not_allowed`) |
| Agent khai connector nhưng danh sách của chế độ rỗng (ví dụ A05 không có `write`) | Từ chối `scope_denied` |
| Giao rỗng (agent ∩ binding, so theo id) | Từ chối `scope_denied` |
| Không lớp nào khai, mục danh mục `required: true` | Từ chối `scope_required` |
| Không lớp nào khai, Template đã khai phạm vi cho connector ở agent khác | Từ chối `scope_required` |
| Agent khai mà mục danh mục không có `resource_scope`; biến `env:` chưa đặt | Từ chối `config_error` |
| Không lớp nào khai, connector không bắt buộc, Template không khai phạm vi cho connector | Không gửi header (như trước) |

Từ chối không gọi server, ghi audit `tool_call` `deny` với mã (`scope_denied`/`scope_required`; bản xem trước
`preview_scope_*`), trả lỗi có cấu trúc cho agent (run không chết; effect thất bại mang đúng mã).

**Delegation.** Agent con chỉ dùng phạm vi của chính nó; phạm vi agent cha không truyền xuống và không cộng thêm. Người chạy
vẫn phải có `agent.execute` trên cả chuỗi (Spec 016), nên delegation không tăng quyền. Không giao phạm vi con với phạm vi
cha: id thư mục không mang cấu trúc cây ở phía cAI (A01 đọc `ROOT`, A02 đọc thư mục con của `ROOT` — giao theo id là rỗng),
và tool binding cũng không giao theo chuỗi; muốn "con không vượt cha" theo cây cần server nhận nhiều tầng giới hạn (Câu hỏi mở).

**Requester và task.** Hiện không có phạm vi tài nguyên theo requester/task: hai chiều này là cổng quyền theo tool chạy trước.
Resolver nhận danh sách lớp nên thêm lớp sau không đổi luật giao.

**Opt-in theo Template.** Khi một agent bất kỳ khai phạm vi cho connector, mọi agent khác gọi tool của connector đó mà không
khai đều bị từ chối — agent tạo từ UI (Spec 014) hay agent quên khai không được gọi không giới hạn. Template không dùng phạm vi
(ví dụ bật connector ở trang Kết nối rồi gắn tool) giữ hành vi của Spec 016.

## 3. Tương thích

- `allowed_folders` của binding vẫn nhận và áp như trước; có cả hai lớp thì giao theo id.
- Version Template/snapshot đã ghim không có `connector_scopes` đọc được, không có phạm vi theo agent (hành vi cũ). Run đã
  ghim version cũ của `green_sm_fleet` dùng binding có hậu tố của version đó.
- Export/seed round-trip `connector_scopes`.
- Validate cảnh báo (không chặn) binding `mcp` chỉ khác `allowed_folders`, và phạm vi khai cho connector agent không dùng.
- Deployment muốn dùng phạm vi theo agent phải thêm `resource_scope` vào mục danh mục (file danh mục ngoài git của môi trường
  thật cũng vậy); thiếu thì seed báo lỗi, lời gọi bị từ chối.

## 4. Validate

- Hình dạng (Pydantic): connector_id theo mẫu danh mục, giá trị id/`env:`, ≤ 20, không trùng, chỉ `read`/`write`.
- Lúc seed/validate (cần danh mục, cùng lúc discover): agent khai phạm vi cho connector nó dùng mà mục không có
  `resource_scope` → lỗi `agents/<id>.yaml: connector_scopes.<id>`; binding `allowed_folders` trên mục có header phạm vi khác
  thư mục → lỗi ở `tools[i].params.allowed_folders`.
- Cảnh báo in ở `template:validate` / `template:seed`.

## 5. Editor, API, giao diện

- Editor agent (trang Tác tử) đã sửa `tools`, nên sửa được `connector_scopes`, giữ luật "lưu trực tiếp, có validate,
  version, audit". Không mở rộng quyền ngoài Template: phạm vi **đọc** chỉ chọn trong các tham chiếu Template đã khai cho
  connector (tương đương trước đây chọn được bất kỳ binding đọc nào của `tools.yaml`); phạm vi **ghi** chỉ thu hẹp (editor
  không sửa effect, trước đây không đổi được thư mục ghi). Tham chiếu mới chỉ qua Template author (seed). Vi phạm → 422
  `invalid_configuration`.
- API: `GET /agents/{id}/configuration` thêm `connector_scopes`, `scope_options`; body lưu thêm `connector_scopes` tùy chọn
  (không gửi = giữ nguyên). `GET /connectors` thêm `scope_kind`, `scope_required`, `agent_scopes`, mỗi tool thêm
  `binding_scope`. Không thêm route.
- FE: mục "Phạm vi tài nguyên" trong editor (chỉ khi có lựa chọn); chi tiết connector ở trang Kết nối liệt kê phạm vi
  đọc/ghi theo agent.

## 6. Template `green_sm_fleet`

| | Trước | Sau |
| --- | --- | --- |
| Binding `tools.yaml` | 58 | 20 (`code_sandbox`, 8 fleet-db, 5 tool Google đọc, 6 tool ghi Sheet) |
| Effect | 26 | 8 (`trinh_phuong_an`, `canh_bao_doi_xe`, 6 `sheet_*` dùng chung) |
| Id có hậu tố `_a01`…`_a05` | 49 tool + 24 effect | 0 |

`connector_scopes.google-workspace` (đúng bảng Spec 034 §4):

| Agent | `read` | `write` |
| --- | --- | --- |
| A01 | `ROOT` | `PHUONG_AN`, `BAO_CAO` |
| A02 | `QUY_DINH_CHUNG`, `DOI_XE`, `KY_THUAT` | `DOI_XE`, `KY_THUAT`, `BAO_CAO` |
| A03 | `QUY_DINH_CHUNG`, `TRAM_SAC` | `TRAM_SAC`, `BAO_CAO` |
| A04 | `QUY_DINH_CHUNG`, `DIEU_PHOI` | `DIEU_PHOI`, `BAO_CAO` |
| A05 | `CANH_BAO` | — (không có effect ghi; khai thì cũng bị từ chối vì `write` rỗng) |

Prompt/skill đổi tên tool/effect sang id không hậu tố (chỉ thay id, không đổi nội dung khác). `_sample*` không dùng mẫu bản
sao theo agent, không đổi.

## Acceptance criteria

1. Resolver: đọc/ghi theo tier; agent con không kế thừa phạm vi cha; `scope_denied` khi chế độ rỗng hoặc giao rỗng;
   `scope_required` khi connector bắt buộc hoặc Template đã khai phạm vi cho connector; `config_error` khi danh mục không hỗ
   trợ hoặc biến chưa đặt; không khai gì → không header.
2. Gate gửi đúng header (đọc, ghi, xem trước); từ chối trước khi gọi server và có audit; cổng quyền chạy trước phạm vi.
3. `allowed_folders` của binding vẫn được server áp (luồng tích hợp như Spec 032); có cả hai lớp thì giao.
4. Validate: lỗi/cảnh báo như §4; export/seed round-trip; Template không khai giữ digest.
5. `green_sm_fleet` validate với mô hình mới, phạm vi hiệu lực mỗi agent × tool trùng bảng thư mục của binding cũ; không còn
   id `_a0x`.
6. Tích hợp: agent khai phạm vi → server chỉ cho thư mục của agent; ghi ngoài phạm vi bị từ chối trước khi gọi, effect thất
   bại `scope_denied`, audit `tool_call`; editor sửa phạm vi trong danh mục, ngoài danh mục → 422.
7. Unit, integration, web liên quan xanh; chạy đủ bộ một lần trước merge.

## Verification

- `backend/tests/unit/test_tool_scopes.py`, `backend/tests/unit/test_green_sm_template.py`,
  `backend/tests/integration/test_drive_corpus_and_sheet_preview.py` (binding-scope / agent-scope, ghi ngoài phạm vi, editor),
  `backend/tests/integration/test_green_sm_flow.py`, web `AgentsView.test.tsx`, `ConnectionsView.test.tsx`.
- Sau khi kéo về: thêm `resource_scope` vào file danh mục của môi trường đang chạy (local đã có trong
  `configs/environments/local/mcp-directory.yaml`), rồi seed lại `green_sm_fleet` (`--force-new-version`).

## Câu hỏi mở (Project Lead chốt)

1. Danh mục thật (`production`) có đặt `required: true` cho `google-workspace` không? Local để `false` để luồng Spec 016
   (bật connector ở trang Kết nối, gắn tool, không khai phạm vi) vẫn chạy.
2. Luật editor (đọc chọn trong tham chiếu Template đã có, ghi chỉ thu hẹp) có đúng ý không, hay chỉ cho xem (read-only)?
3. Form tạo agent (Spec 014) có cần chọn phạm vi (giới hạn trong phạm vi người tạo đã dùng được) không? Hiện agent mới bị
   `scope_required` trên connector đã có phạm vi tới khi chọn trong editor.
4. Có cần "con không vượt cha" theo cây thư mục (server nhận nhiều tầng giới hạn) không? Hiện chỉ áp phạm vi của agent gọi
   tool + cổng `agent.execute` trên chuỗi.
5. Có bỏ hẳn `allowed_folders` ở binding không? Không còn Template nào trong repo dùng; chỉ test tích hợp Spec 032 giữ để
   kiểm tương thích.
