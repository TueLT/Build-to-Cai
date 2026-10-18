# ADR 011 — Nền tảng tool & connector framework (F21)

- Trạng thái: **Accepted một phần** — D1–D8 Project Lead chốt trong trao đổi ngày 25/09/2026; D9–D13 còn Proposed
- Ngày soạn: 24/09/2026 (bản đầu, thành viên integrations); sửa lại theo platform ngày 25/09/2026
- Decision owner: Project Lead
- Người/ngày phê duyệt: Project Lead, 25/09/2026 (trong trao đổi) cho D1–D8; văn bản chờ Project Lead review khi mở PR
- Spec liên quan: [Spec 010 — ToolDefinition chuẩn và lộ trình F21](../specs/010-f21-tool-catalog.md); [Spec 009](../specs/009-platform-core.md) (Template, `tools.yaml`, effect); [ADR 009](009-platform-first-scope-reset.md); [ADR 010](010-knowledge-retrieval-strategies.md)

## Bối cảnh

Nhu cầu: mở rộng tool của agent (đọc hệ thống khác, tìm web, ghi ra hệ thống ngoài…) mà không phá policy framework và không phá isolation rule của ADR 009. Bản đầu của ADR này (24/09) được viết trên kiến trúc trước platform reset; code đi kèm (`9253e5c` trên `be/integration`, PR #54 đã đóng) được push trước khi ADR được duyệt.

Hiện trạng (kiểm trên `feat/platform-core` tại `8634bda`, 25/09/2026):

- **Template khai binding, platform giữ connector.** `tools.yaml` (`ToolBinding` trong `backend/template/model.py`) nối tool built-in tới connector + tham số. Connector library là `backend/template/connectors.py` (`fixture_file`, `google_drive`, `google_sheets`), mỗi loại có model tham số riêng và phạm vi dùng (`corpus`/`metrics`); tham chiếu môi trường chỉ dạng `env:NAME`. Validate (`backend/template/validate.py`) từ chối connector lạ và giá trị giống secret (`backend/template/secret_scan.py`).
- **Source registry** (`backend/integrations/source_registry.py`) dựng adapter từ binding của Template version run đã pin; không đọc cứng file.
- **Hai tool built-in** `read_metrics`, `retrieve_evidence` (`backend/agents/catalog.py`); `ToolId` trong `template/model.py` là `Literal` dẫn từ `TOOL_IDS`. Model chọn tool qua structured output: `ToolRequestOutcome.tool` là `Literal` hai tool (`backend/harness/runtime/types.py`), danh sách tool đưa vào prompt (`backend/harness/runtime/openai_model.py`). Chưa có function calling schema động.
- **Grant sinh từ Template** (`backend/template/policy.py`): agent bind `read_metrics` → `source.read` trên `read_metrics`; corpus bind → `knowledge.retrieve` + `source.read`; requester lấy quyền từ `roles.yaml` (resource `tool:<id>` hiện map sang `source`). Quyền run = requester ∩ agent ∩ scope; delegation chỉ thu hẹp.
- **Kiểm quyền trước context:** adapter kiểm qua `access_check` của source registry (`backend/harness/coordination/runner.py`), deny → `waiting_human` `wait_reason="access"` (`backend/harness/coordination/orchestrator.py`, `graphs.py`), kiểm lại `source.read` trên toàn context trước mỗi lượt model (`backend/harness/runtime/context_access.py`).
- **Pin:** run pin Template version (`TemplatePin` gồm `digest`, `backend/agents/snapshot.py`); Template version bất biến.
- **Effect:** `effects.yaml` + `backend/harness/runtime/effects.py` + `PgEffectPort` (`backend/persistence/effect.py`): phê duyệt của con người trước effect, ba gate, idempotent theo `effect_key`; `receipts` hiện bắt buộc task + notification.
- Config editor (`backend/task_services/agent_configuration.py`) chỉ cho gắn tool vào leaf specialist.
- Migration tới `0016`; `0011` đã là `template_versions`.

### Review bản đầu (25/09/2026)

| # | Xung đột với platform | Xử lý trong bản này |
| --- | --- | --- |
| C1 | Catalog tool theo org trong DB, sửa được, nằm ngoài Template | Bỏ. Connector type là code; binding + manifest nằm trong Template version (D1, D2) |
| C2 | Migration trùng revision `0011` | Bỏ migration; không có bảng mới (D1) |
| C3 | Grant viết tay, resource = tool family | Grant agent sinh từ binding; resource `tool:<tool_id>` (D7) |
| C4 | Catalog 8 family, rollout R → RX → W → X | Cắt thành lộ trình; M1 là một family MCP chỉ đọc sau cổng platform (D4, D10) |
| C5 | Đường duyệt riêng cho tier X | Ghi ra ngoài đi qua effect có sẵn (D5) |
| C6 | `auth_ref` tự do lưu trong DB | Chỉ `env:NAME` trong tham số binding; bỏ `auth_ref` khỏi định nghĩa tool (D3) |
| C7 | Đường dẫn cũ (`agent_configuration.py`, SharePoint, `graphs.py` cho deny) | Cập nhật theo `feat/platform-core` ở mục Bối cảnh |
| C8 | `persistence` import `agents`/`harness` | Không port `persistence/tool_catalog.py` |
| C9 | Code trước khi ADR được duyệt | D6: ADR duyệt trước, code theo PR vào `feat/platform-core` |

## Phương án đã xem xét

Bản đầu đã xem xét (trao đổi nội bộ 24/09/2026):

- **Định vị:** (a) nền tảng agent doanh nghiệp, độ phủ tool đến từ connector library, governance giữ nguyên — chọn; (b) trợ lý kiểu consumer, governance lỏng — loại vì trái policy framework; (c) chỉ thêm vài tool demo — loại vì không giải quyết "thêm tool không hardcode".
- **Cơ chế nối tool ngoài:** (A) MCP qua Streamable HTTP, platform là client — chọn làm giao thức chính; (B) OpenAPI import — để sau; (C) schema đăng ký riêng — loại.

Project Lead cân nhắc thêm ngày 25/09/2026:

| Câu hỏi | Phương án | Chọn |
| --- | --- | --- |
| Tool ngoài khai ở đâu | Catalog DB theo org; connector type trong code + binding trong Template | Connector type + binding Template |
| Manifest tool phát hiện được | Bảng DB riêng; nội dung Template version | Nội dung Template version |
| Credential | Theo org/người (OBO) ngay; một bộ env mỗi deployment | Một bộ env mỗi deployment, OBO sau SSO |
| Ghi ra hệ thống ngoài | Đường duyệt tier X riêng; effect | Effect |

## Quyết định

### Đã chốt — Project Lead, 25/09/2026

- **D1 — Connector library = connector type + binding.** Connector type tổng quát (ví dụ `mcp`, sau này `openapi`) là code của platform trong `backend/template/connectors.py`; thêm connector type là ngoại lệ duy nhất của isolation rule (ADR 009 §1.3) nên được phép sửa core. Template chỉ *binding* trong `tools.yaml`: chọn connector type, khai tham số. **Không có catalog tool theo org trong DB.**
- **D2 — Tool ngoài hai built-in.** Khi đã có connector type, Template được khai tool ID ngoài `read_metrics`/`retrieve_evidence`. Manifest tool (mô tả, JSON Schema đối số, risk tier…) sau khi discover và validate được lưu **trong nội dung Template version**, tính vào digest. Run pin Template version nên cũng pin manifest; manifest đổi = Template version mới.
- **D3 — Credential.** Hiện một bộ env cho mỗi deployment. Template chỉ tham chiếu `env:NAME` trong tham số binding (cùng `EnvRef` của `template/connectors.py`); secret scan áp dụng như mọi phần Template. Không có `auth_ref` tự do trong định nghĩa tool. OBO (on-behalf-of requester) hoãn tới khi có SSO.
- **D4 — MCP.** Làm sau cổng kết thúc giai đoạn platform (ADR 009 §6), bắt đầu bằng **một family chỉ đọc**. MCP là một connector type, không phải kênh riêng. Chiến lược `live` của ADR 010 có thể dùng connector này về sau.
- **D5 — Ghi ra hệ thống ngoài = effect.** Effect type khai trong `effects.yaml`; sau khi con người duyệt, effect được thực thi bởi một connector qua cơ chế effect hiện có (gate, idempotent theo `effect_key`, event). Receipt được tổng quát hóa sau (hiện bắt buộc task + notification). **Không có đường duyệt tier X riêng.**
- **D6 — Quy trình.** Code push không qua review trên `be/integration` được xử lý bằng cách dựng lại trên nhánh `f21/tool-platform` để review qua PR; `be/integration` bị supersede. Từ nay: PR vào `feat/platform-core`, ADR được duyệt trước khi viết code.
- **D7 — Quyền gọi tool.** Action `tool.execute` trên resource `tool:<tool_id>` là từ vựng đã duyệt cho tool connector đầu tiên. Grant của agent sinh từ binding (như `read_metrics` hiện nay); grant của requester khai trong `roles.yaml`; quyền hiệu lực = requester ∩ agent ∩ scope. Ghi chú thực hiện: PR này chưa thêm action vào registry (`backend/governance/auth/actions.py`) vì chưa có tool nào cần; thêm cùng tool connector đầu tiên (M1).
- **D8 — Risk tier.** Connector type khai risk tier (R: đọc nội bộ, RX: đọc từ ngoài, W: ghi nội bộ, X: ghi ra ngoài org); Template chỉ được siết thêm, không được hạ.
  - *Sửa đổi 18/10/2026 ([ADR 017](017-derived-effect-approval.md)):* annotation của server do deployment cấu hình đặt sàn tier (`readOnlyHint`/`destructiveHint`/`openWorldHint`); `risk_tier` của Template tùy chọn, vẫn chỉ được bằng hoặc cao hơn sàn. Tool ghi bind cho agent là effect ngầm (D5 không đổi: vẫn không gọi trực tiếp).

### Còn Proposed — chờ Project Lead

- **D9 — Định nghĩa tool chuẩn.** Mọi tool (built-in và connector) quy về một `ToolDefinition` (`backend/agents/tool_catalog.py`): `tool_id`, `name`, `description`, `parameters` (JSON Schema object), `risk_tier`, `required_actions`. PR này chỉ khai lại hai built-in theo hình dạng đó, `TOOL_IDS` dẫn xuất từ định nghĩa; hành vi runtime không đổi. Hình dạng manifest lưu trong Template version (D2) theo spec của M1.
- **D10 — Lộ trình (thay catalog 8 family).** Không kèm lịch; mỗi mốc cần spec riêng được duyệt:
  - **M1** (sau cổng platform): connector type `mcp` + một family MCP chỉ đọc (tier R hoặc RX), discover → validate → lưu manifest vào Template version; `tool.execute` vào registry; envelope model tổng quát (`tool_id` + args validate theo schema đã pin); fixture MCP server tất định cho test.
  - Sau M1, theo nhu cầu Template: đọc web (RX, cần addendum P-A4); ghi nội bộ/ra ngoài qua effect (D5) cùng tổng quát hóa receipt; adapter OpenAPI; OBO sau SSO.
- **D11 — Onboarding connector (thay D7/D8 bản đầu).** Ba chốt độc lập: (1) connector type có trong code (qua PR review); (2) tùy chọn: allowlist connector type theo deployment qua env (tên biến và mặc định chưa chọn); (3) Template bind tool, manifest đã validate nằm trong Template version. Quyền chạy vẫn cần grant (D7). Không marketplace, không tool-retrieval tự động.
- **D12 — Topology.** Giữ tool chỉ ở leaf specialist như hiện nay; coordinator không gọi tool trực tiếp.
- **D13 — Egress, drift, audit.** Theo addendum P-A7/P-A8: chỉ gọi connector đã bind, không nhận URL tự do từ model, chặn địa chỉ nội bộ, bắt TLS; schema lệch manifest đã pin → fail closed; connector không phản hồi → kết quả lỗi có cấu trúc, không làm chết run; event audit `tool_call`.

### Bổ sung 26/09/2026 — Project Lead

- **D14 — cAI là MCP client và là gate.** Backend cAI kết nối trực tiếp tới từng MCP server (Streamable HTTP); mọi quyết định quyền, audit và kiểm soát egress nằm ở gate `tool.execute` trong cAI. **Không dựng MCP gateway/proxy riêng.** Chỉ thêm gateway về sau nếu có server nằm trong mạng riêng của org, server stdio/không tin cậy, hoặc yêu cầu điểm kiểm soát độc lập; khi đó gateway chỉ lo mạng, credential và egress, quyết định quyền vẫn ở cAI. Cơ sở: [khảo sát MCP 25/09](../research/2026-09-25-mcp-integration-in-agent-products.md): bên host của Codex, Claude và Grok Bot đều đặt MCP client trong backend của chính họ.
- **M1 chỉ đọc**, theo [Spec 012](../specs/012-mcp-m1.md). D9, D10 (mốc M1), D11 (allowlist theo URL server, tên biến chốt trong Spec 012), D12 và D13 được duyệt cùng Spec 012.

### Bổ sung 26/09/2026 (2) — Project Lead

- **D12 sửa:** bỏ giới hạn tool chỉ ở leaf specialist. Theo [Spec 015](../specs/015-unified-agent-graph.md), mọi agent chạy trên một graph và được bind tool connector (kể cả MCP); quyền vẫn là requester ∩ agent ∩ task, gate `tool.execute` giữ nguyên.

### Ghi chú thực hiện — D5 (Spec 022)

- D5 đã thực hiện theo [Spec 022](../specs/022-mcp-write-tools-and-connector-limits.md): tool MCP ghi (tier W/X) chỉ chạy qua effect `kind: tool` sau khi con người duyệt đúng payload; platform ghi `executing` trước khi gọi, gọi đúng một lần qua gate `tool.execute`, lưu receipt (tool, `call_id`, status, digest kết quả). Receipt được tổng quát hóa: `receipts` nhận receipt của tool (migration 0023). Kết quả không rõ sau khi đã gửi → `effect_outcome_unconfirmed`, không gọi lại. Mục danh mục connector khai `allow_write` (trần của deployment) và giới hạn riêng (output, byte, timeout) trong trần của platform. Chi tiết: [platform core §22](../implementation/platform-core.md#22-tool-mcp-ghi-qua-effect-và-giới-hạn-theo-connector-spec-022).

### Ghi chú thực hiện — built-in `code_sandbox` và `result: file` (Spec 024)

- [Spec 024](../specs/024-agent-code-sandbox.md) thêm tool built-in thứ ba `code_sandbox` vào `BUILTIN_TOOL_DEFINITIONS` (D9): model gọi qua tool hosted của OpenAI trong chính lượt model, không qua outcome; `required_actions` = `source.read` trên `code_sandbox` (grant sinh từ binding, `DERIVATION_VERSION` 10). Không có connector type mới; backend sandbox là code platform sau interface `SandboxBackend`.
- Binding tool connector nhận `result: file` (chỉ tool đọc R/RX): kết quả qua cùng gate `tool.execute` (D13, D14) nhưng lưu thành file của run thay vì vào context. Chi tiết: [platform core §24](../implementation/platform-core.md#24-sandbox-chạy-code-cho-agent-spec-024).

**Không được quyết định bởi ADR này:** spec và allowed paths của M1; family MCP cụ thể; hình dạng file manifest trong Template; tên biến allowlist; tổng quát hóa receipt; lịch.

## Lý do và hệ quả

**Lý do do Project Lead xác nhận (25/09/2026):** giữ Template là nguồn sự thật duy nhất của một use case (ADR 009 §2); connector là code platform, Template chỉ binding; một cơ chế phê duyệt cho mọi effect; làm platform trước, mở tool sau cổng.

**Phân tích để review:**

- Manifest trong Template version cho pin/drift miễn phí: run đã pin digest nên không thể thấy schema mới giữa chừng; không cần bảng, migration hay optimistic concurrency riêng.
- `tool:<tool_id>` dùng lại tiền tố resource đã có trong Template; khi thêm `tool.execute` cần thêm `ResourceType` tương ứng và cho tiền tố `tool` nhận loại đó trong `RESOURCE_TYPES_BY_PREFIX` (`template/validate.py`), đồng thời tăng `DERIVATION_VERSION` của `template/policy.py`.
- Credential một bộ mỗi deployment nghĩa là hệ thống đích không phân biệt người; kiểm soát chỉ ở gateway (requester ∩ agent ∩ scope). Chấp nhận được cho family chỉ đọc; family mang dữ liệu nhạy cảm nên chờ OBO.
- Rủi ro còn mở: MCP server bên thứ ba (supply chain), MCP spec thay đổi (pin version SDK/transport theo mốc), độ trễ/khả dụng connector.
- `required_actions` của built-in được test đối chiếu với grant sinh từ binding (`agent_read_resources`) để không lệch policy.

## Quan hệ với quyết định khác

- **ADR 009:** cụ thể hóa ngoại lệ "loại connector mới" của isolation rule và phần integrations mà ADR 009 để quyết riêng; Scope v1.0 O2 trỏ về ADR này.
- **ADR 010:** chiến lược `live` có thể dùng connector `mcp` (D4).
- **ADR 004 D11:** không mâu thuẫn — MCP là client đi ra từ backend, không thêm webhook vào API.
- **ADR 007:** secret qua env, không hardcode (D3).
- **ADR 008:** Google vẫn là nguồn demo qua connector `google_drive`/`google_sheets`; không đổi.
- **[Policy framework](policy-framework-decisions.md)** và **[addendum tool](policy-framework-tool-addendum-draft.md):** addendum ghi các mục đã chốt (P-A1, P-A3, P-A5, P-A6) và các mục còn draft (P-A2, P-A4, P-A7, P-A8); file policy hiện hành không đổi.
