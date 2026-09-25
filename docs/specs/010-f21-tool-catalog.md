# SPEC 010 — F21: ToolDefinition chuẩn cho tool built-in và lộ trình connector

- Trạng thái: Draft — chờ review theo PR
- Issue/PR: nhánh `f21/tool-platform`, PR vào `feat/platform-core` (thay `be/integration` / PR #54 đã đóng)
- Owner và nhóm phối hợp: BE integrations; Project Lead + team lead review
- Người/ngày phê duyệt: chưa có
- Căn cứ: [ADR 011](../decisions/011-tool-platform-and-connector-framework.md) — D1–D8 Accepted 25/09/2026, D9–D13 Proposed; [addendum policy tool](../decisions/policy-framework-tool-addendum-draft.md); [Spec 009](009-platform-core.md)
- Nguồn code: dựa trên `9253e5c` của Hina (chỉ phần định nghĩa tool, xem "Không mang sang")

## Mục tiêu

Mọi nơi nhìn tool qua một định nghĩa chuẩn, chuẩn bị cho connector type đầu tiên mà không đổi hành vi hiện tại:

1. `ToolDefinition` (Pydantic, frozen, `extra="forbid"`): `schema_version`, `tool_id`, `name`, `description`, `parameters` (JSON Schema kiểu object), `risk_tier` (`ToolRiskTier`: R/RX/W/X), `required_actions` (`ToolActionRequirement`: action trong registry + đúng `resource_type` của action + `resource_id` hoặc `None` khi resource xác định lúc gọi).
2. Hai tool built-in (`read_metrics`, `retrieve_evidence`) khai lại thành `BUILTIN_TOOL_DEFINITIONS`; JSON Schema sinh từ `MetricQuery`/`KnowledgeQuery`. `required_actions` khớp grant sinh từ binding trong `template/policy.py`.
3. `TOOL_IDS` (`agents/catalog.py`) dẫn xuất từ `BUILTIN_TOOL_DEFINITIONS`; giá trị và thứ tự không đổi, nên `template.model.ToolId` và `ToolRequestOutcome.tool` vẫn khớp.

## Ngoài phạm vi

- Connector type mới (MCP, OpenAPI…), family tool mới, discover manifest — thuộc M1 trở đi (ADR 011 D4, D10), chỉ làm sau cổng platform và khi có spec được duyệt.
- Action `tool.execute` trong `ACTION_REGISTRY`, event audit `tool_call`, egress gateway — thêm cùng tool connector đầu tiên.
- Envelope model tổng quát (`tool_id` + args); `ToolRequestOutcome` giữ nguyên.
- Catalog tool trong DB, migration, route API, UI.

### Không mang sang từ `9253e5c` và lý do

| Phần | Lý do |
| --- | --- |
| `persistence/schema.py` bảng `org_tool_catalog`, migration `0011_org_tool_catalog.py` | ADR 011 D1/D2: không có catalog tool theo org trong DB; revision `0011` đã là `template_versions` |
| `persistence/tool_catalog.py` (`PgToolCatalog`) và `tests/integration/test_tool_catalog.py` | Theo cùng lý do; module này còn làm `persistence` import `agents`/`harness` |
| `ToolCatalogEntry`, `ToolOrigin` | Chỉ phục vụ catalog DB |
| `ToolDefinition.auth_ref` | ADR 011 D3: credential chỉ là `env:NAME` trong tham số binding; không có nơi dùng |

Thay đổi so với bản gốc: `ToolActionRequirement.action`/`resource_type` dùng enum của registry và kiểm khớp nhau (bản gốc là chuỗi tự do); `tool_id` theo pattern chữ thường + gạch dưới; `required_actions` của built-in khai đúng grant hiện hành (`read_metrics` → `source.read` trên `read_metrics`; `retrieve_evidence` → `knowledge.retrieve` + `source.read` trên corpus).

## Phạm vi file/module

- `backend/agents/tool_catalog.py` (mới)
- `backend/agents/catalog.py` (`TOOL_IDS`)
- `backend/tests/unit/test_tool_catalog.py` (mới)
- `docs/decisions/011-tool-platform-and-connector-framework.md`, `docs/decisions/policy-framework-tool-addendum-draft.md`, `docs/decisions/README.md`, `docs/specs/010-f21-tool-catalog.md`, `docs/scope.md` (dòng O2)

## Dependency và contract

- Không đổi API, event, schema DB hay contract export. `agents.tool_catalog` chỉ import `governance.auth.actions` và `harness.runtime.types` (không import `template`, `persistence`), nên `template.model` → `agents.catalog` → `agents.tool_catalog` không tạo vòng import.
- Được dùng bởi M1: manifest tool connector lưu trong Template version theo hình dạng `ToolDefinition`; gateway đọc `risk_tier`/`required_actions` khi authorize.

## Acceptance criteria

1. `ToolDefinition` từ chối: `parameters` không phải JSON Schema object, tier ngoài R/RX/W/X, field thừa (kể cả `auth_ref`), `tool_id` sai pattern.
2. `ToolActionRequirement` từ chối action không có trong registry (ví dụ `tool.execute` lúc này), `resource_type` không khớp action, `resource_id` rỗng.
3. `TOOL_IDS == ("read_metrics", "retrieve_evidence")`, bằng khóa của `BUILTIN_TOOL_DEFINITIONS`, bằng `get_args(ToolId)` và `get_args(ToolRequestOutcome.tool)`.
4. `parameters` của built-in bằng `model_json_schema()` của `MetricQuery`/`KnowledgeQuery`; round-trip JSON ổn định.
5. Tập (action, resource) suy từ `required_actions` của agent bind cả hai tool và hai corpus bằng đúng `template.policy.agent_read_resources`.
6. `test_core_isolation` và route-coverage test vẫn xanh; không có migration mới.

## Lộ trình sau spec này (ADR 011 D10, Proposed)

- **M1** — sau cổng platform (ADR 009 §6): connector type `mcp` trong `backend/template/connectors.py` (risk tier do connector type khai), một family MCP chỉ đọc; discover → validate → lưu manifest trong Template version; binding trong `tools.yaml` với `env:NAME`; `tool.execute` trên `tool:<tool_id>` vào registry, grant agent sinh từ binding, requester từ `roles.yaml`; envelope model tổng quát; fixture MCP server tất định cho test. Cần spec riêng được duyệt trước khi code.
- Sau M1: đọc web (P-A4), ghi ra ngoài qua effect + tổng quát hóa receipt (ADR 011 D5), adapter OpenAPI, OBO sau SSO.

## Verification

Đã chạy trên nhánh `f21/tool-platform` ngày 25/09/2026 (`CAI_ENV=test`):

- `uv run --directory backend pytest tests/unit`: **600 passed, 3 skipped** — gồm 8 test của `test_tool_catalog.py`, `test_core_isolation.py`, `test_route_authorization_table.py`.
- `pytest tests/integration` trên PostgreSQL compose local (database test riêng): **223 passed**.
- `python -m api.export_contracts --check`: contract khớp.
- `npm run build`: pass. `npm test`: 2 file, 8 test pass.

Chưa kiểm chứng: mọi hành vi của connector type/MCP (chưa có code, thuộc M1).

## Kết quả review

Chưa có — chờ Project Lead và team lead review theo CONTRIBUTING.
