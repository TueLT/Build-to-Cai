# Tích hợp MCP trong các sản phẩm agent: client trực tiếp hay gateway, và governance tool

| Mục | Nội dung |
| --- | --- |
| Ngày | 2026-09-25 (mọi nguồn truy cập ngày 2026-09-25) |
| Phạm vi | OpenAI Codex (CLI, IDE extension, ChatGPT desktop app, Codex cloud); Claude Code (Anthropic); "grokbot" = các sản phẩm agent của xAI: Grok Bot, Grok Build, connectors của Grok app, Remote MCP Tools trên xAI API. Bối cảnh: MCP specification 2026-07-28. Đối chiếu ngắn: MCP tool của OpenAI Responses API và MCP connector của Anthropic Messages API (hai API phía server) |
| Câu hỏi | (a) client trực tiếp hay gateway/proxy; (b) transport; (c) cấu hình và scope; (d) permission model; (e) auth/credential; (f) discovery tool, pinning/versioning; (g) hướng dẫn bảo mật về prompt injection/egress; (h) audit/logging |
| Phương pháp | Chỉ dùng nguồn chính: docs chính thức (bản Markdown của chính site docs khi có), source code chính thức (`openai/codex` tại commit `55543d8`), repo và site của MCP specification. Câu nào không đọc được trong nguồn chính được ghi "chưa xác minh từ nguồn chính" hoặc "không tìm thấy trong nguồn đã đọc" |
| Trạng thái | **Tài liệu nghiên cứu — không phải quyết định.** Không thay ADR, spec hay roadmap. Mục "Hàm ý cho cAI" là phân tích để review |

## Lưu ý đọc: đổi tên, deprecation và mơ hồ

- **Docs Codex đã chuyển nhà.** `developers.openai.com/codex/mcp` trả 308 sang `learn.chatgpt.com/docs/extend/mcp`. Các trang Codex khác cũng redirect sang `learn.chatgpt.com` ([cx-mcp], [cx-managed]). Docs Codex hiện gọi sản phẩm hosted là "ChatGPT Work" ([cx-sec]).
- **Codex bỏ `approval_policy = "untrusted"`.** Docs ghi "Codex and ChatGPT Work no longer support `approval_policy = "untrusted"`" ([cx-sec]). Không tìm thấy ngày retire.
- **Docs xAI mang thương hiệu "SpaceXAI".** Model được docs gọi là "SpaceXAI's latest model" ([x-build]). Tài liệu này chỉ ghi lại cách docs gọi tên, không xác minh cơ cấu doanh nghiệp.
- **"grokbot" khớp với một sản phẩm có thật tên "Grok Bot"** ([x-bot]). Tuy vậy docs xAI còn có Grok Build (coding agent CLI) ([x-build]), connectors trong Grok app ([x-conn]) và Remote MCP Tools trên xAI API ([x-remote]). Tài liệu này coi Grok Bot là nghĩa chính và mô tả ngắn ba sản phẩm còn lại. Theo docs xAI, Grok Bot "runs in Cursor's cloud" và đi kèm các gói trả phí của Cursor ([x-bot-teams], [x-bot]), nên governance MCP của nó chính là policy MCP của Cursor.
- **MCP spec hiện hành là 2026-07-28** (`/specification/latest` redirect về bản này) ([mcp-changelog]). Bản này bỏ session, bỏ handshake `initialize`, đổi HTTP+SSE từ "deprecated" sang trạng thái Deprecated chính thức, và deprecate Dynamic Client Registration để chuyển sang Client ID Metadata Documents ([mcp-changelog]). Claude Code cũng ghi SSE transport là deprecated ([cc-mcp]).
- **OpenAI Responses API:** `connector_id` bị deprecated với các model phát hành sau 01/09/2026 ([oai-mcp]).
- **Anthropic MCP connector** vẫn là beta: header `mcp-client-2025-11-20`, cùng header mới `mcp-client-2026-09-15` để pin danh sách tool ([a-mcpconn]).

## Tóm tắt

- **Không sản phẩm nào bắt khách hàng dựng một MCP gateway riêng. Mỗi sản phẩm có hai đường:** (1) agent chạy local (Codex CLI, Claude Code, Grok Build) tự làm MCP client và nối thẳng tới từng server. Đây đúng mô hình host → nhiều client, mỗi client nối 1:1 với một server của spec ([mcp-arch]). (2) Connector do vendor host đi qua backend của vendor: Codex nạp toàn bộ ChatGPT apps qua một MCP server dựng sẵn tên `codex_apps` tại backend chatgpt.com ([cx-src-apps]). Với claude.ai connectors trong cloud/self-hosted session, "Anthropic calls connector tools from its own infrastructure" ([cc-shdeploy]). Ở Grok Bot, "OAuth tokens stay on Cursor's connector backend, and Bots invoke tools without receiving them" ([x-bot-teams]). Ở Grok app và xAI API, server của xAI là MCP client ([x-tunnel], [x-remote]). Nói cách khác, lớp "proxy" đều nằm trong backend của chính vendor, không phải một service riêng đứng trước MCP server.
- **Governance tách làm hai lớp: allowlist server do admin quản lý, và policy theo từng tool.** Allowlist server: Codex dùng `requirements.toml` với `mcp_servers.<name>.identity` khớp theo `command` hoặc `url` ([cx-managed]). Claude Code dùng `managed-mcp.json`, `allowedMcpServers`/`deniedMcpServers` khớp theo `serverUrl`/`serverCommand` ([cc-managed]). Grok Bot dùng MCP allowlist của Cursor (chỉ gói Enterprise) ([x-bot-teams], [cursor-mcp]). Grok Business/Enterprise yêu cầu admin provision connector trên console trước khi member dùng được ([x-conn-mgmt]). Policy theo tool: Codex có `enabled_tools`/`disabled_tools` và `approval_mode` cho từng tool ([cx-mcp]). Claude Code có rule allow/ask/deny `mcp__server__tool`, xét theo thứ tự deny → ask → allow ([cc-perm]). Grok Build có rule `MCPTool(server__*)` ([x-build-ref]). xAI/OpenAI API có `allowed_tools` ([x-remote], [oai-mcp]).
- **Không định danh server bằng tên.** Claude Code cảnh báo: "A `serverName` entry, in either list, is not a security control", vì user tự đặt tên server ([cc-managed]). Codex chỉ bật server khi "both its name and identity match" ([cx-managed]).
- **Codex phân biệt read/write dựa trên annotation do server tự khai, trong khi spec yêu cầu coi annotation là không đáng tin.** Ở chế độ `writes`, Codex hỏi approval cho tool "that aren't marked read-only" ([cx-mcp]). Chế độ mặc định `auto` hỏi khi tool khai `destructiveHint`, hoặc khi thiếu `readOnlyHint` (thiếu annotation được coi như có thể ghi hoặc open-world) ([cx-src-approval]). Spec thì ghi: clients "MUST consider tool annotations to be untrusted unless they come from trusted servers" ([mcp-tools]). Claude Code không dựa vào `readOnlyHint` trong docs đã đọc. Thay vào đó nó dùng rule tường minh, `_meta["anthropic/requiresUserInteraction"]` và cấu hình tool `ask`/`blocked` ở cấp tổ chức ([cc-mcp]).
- **Không agent local nào pin manifest tool.** Claude Code tự refresh khi nhận `list_changed` ([cc-mcp]). Codex chỉ ghi log sự kiện "MCP server tool list changed" ([cx-src-listchanged]); việc có refresh catalog hay không chưa xác minh. OpenAI cảnh báo "MCP servers may update tool behavior unexpectedly" ([oai-mcp]). Tiền lệ pin duy nhất tìm thấy nằm ở phía server: Anthropic Messages API (beta `mcp-client-2026-09-15`) cho copy danh sách tool vào `tools` của toolset, khi đó API "doesn't ask the server for its tools" ([a-mcpconn]).
- **Sandbox của agent không bao phủ MCP.** Network proxy của Codex "does not filter … MCP server connections" ([cx-sec]). Claude Code chạy MCP server ngoài sandbox ([cc-sandbox]). Egress của MCP cần kiểm soát ở chỗ khác: admin allowlist, network policy của Grok Bot ([x-bot-sec]), hoặc egress proxy mà spec khuyến nghị cho MCP client chạy phía server ([mcp-bp]).
- **Spec 2026-07-28 thiết kế sẵn cho intermediary nhưng không bắt buộc gateway.** Streamable HTTP mirror metadata sang header để "intermediaries (load balancers, gateways, observability tooling) can route and inspect requests without parsing the body" ([mcp-http]). Kết quả của `tools/list` có thêm `ttlMs`/`cacheScope` ([mcp-changelog]). Tài liệu "Gateway Deployment Patterns" của Enterprise IG vẫn ở trạng thái "Planned, Q3 2026" ([mcp-ent-ig]). Nói cách khác, chưa có hướng dẫn chuẩn nào về gateway.
- **Audit đều là opt-in.** Codex có OTel ghi "tool approval decisions, and tool results", mặc định tắt ([cx-sec]). Claude Code có OTel, nhưng tên server/tool do user cấu hình bị ẩn nếu không bật `OTEL_LOG_TOOL_DETAILS=1` ([cc-otel]). Action Recording của Grok Bot ghi "connector (MCP) tool calls", chỉ có trên Enterprise và mặc định tắt ([x-bot-teams]). Spec khuyến nghị client "Log tool usage for audit purposes" ([mcp-tools]).

## Bảng so sánh

Ký hiệu: "—" = không tìm thấy trong nguồn chính đã đọc (không có nghĩa là không tồn tại).

| Sản phẩm | (a) Client/gateway | (b) Transport | (c) Cấu hình, scope | (d) Permission | (e) Auth/credential | (f) Discovery, pinning | (g) Bảo mật | (h) Audit |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Codex CLI / IDE / ChatGPT desktop** | Client trực tiếp tới server user cấu hình ([cx-mcp]). ChatGPT apps đi qua server `codex_apps` tại backend chatgpt.com ([cx-src-apps]) | stdio, Streamable HTTP ([cx-mcp], [cx-src-transport]) | `~/.codex/config.toml`; project `.codex/config.toml` chỉ khi project đã trust; chung cho CLI/IDE/desktop ([cx-mcp]). Admin: `requirements.toml` allowlist theo command/url ([cx-managed]) | `enabled_tools`/`disabled_tools`; `default_tools_approval_mode` và `tools.<t>.approval_mode` ∈ `auto\|prompt\|writes\|approve` ([cx-cfgref]); `approval_policy=never` ⇒ call cần approval bị từ chối ([cx-src-never]) | OAuth (`codex mcp login`), `bearer_token_env_var`, `env_http_headers`, `http_headers_helper` ([cx-mcp]); nơi lưu `auto\|file\|keyring` ([cx-cfgref]); enterprise IdP auth ([cx-src-ema]) | Lọc tool theo tên; `list_changed` chỉ được log ([cx-src-listchanged]); không pin | Proxy của sandbox không lọc MCP ([cx-sec]); cảnh báo prompt injection ([cx-sec], [cx-inet]) | OTel mặc định tắt, gồm approval decisions và tool results ([cx-sec]) |
| **Claude Code** | Client trực tiếp (runtime dựa trên MCP TypeScript SDK) ([cc-mcp]). claude.ai connectors trong cloud/self-hosted session do Anthropic gọi từ hạ tầng của mình ([cc-shdeploy]) | HTTP (khuyến nghị), SSE (deprecated), stdio, WebSocket ([cc-mcp]) | Scope local/project (`.mcp.json`)/user ([cc-mcp]). Admin: `managed-mcp.json` (độc quyền), `managedMcpServers`, allow/deny list ([cc-managed]) | Rule `mcp__server[__tool]`, deny → ask → allow ([cc-perm]); `requiresUserInteraction`; connector tool `ask`/`blocked` cấp org ([cc-mcp]); hooks `mcp__.*` ([cc-hooks]) | OAuth (`/mcp`, `claude mcp login`), header, `headersHelper`, `${VAR}`; không expand biến credential của chính Claude Code khi gửi sang server remote ([cc-mcp]) | Tự refresh khi có `list_changed`; discovery cache ([cc-mcp]); không pin | Server phải trust; project server cần approval; MCP chạy ngoài sandbox ([cc-sec], [cc-mcp], [cc-sandbox]) | OTel; tên MCP bị ẩn nếu không bật `OTEL_LOG_TOOL_DETAILS`; có event kết nối server ([cc-otel], [cc-managed]) |
| **Grok Build** (CLI) | Client trực tiếp ([x-build-mcp]) | stdio, HTTP/SSE ([x-build-mcp], [x-build-ref]) | `~/.grok/config.toml`, `--scope project` → `.grok/config.toml`; đọc cả config MCP của Claude/Cursor ([x-build-mcp]); `requirements.toml` pin fail-closed ([x-build-ent]) | Rule allow/ask/deny với `MCPTool(server__*)`; deny thắng ([x-build-perm], [x-build-ref]); project MCP cần trust ([x-build-hooks]) | OAuth tự động, token lưu ở `~/.grok/mcp_credentials.json`; `${VAR}`; `bearer_token_env_var` ([x-build-mcp], [x-build-ref]) | Tool search mặc định bật ([x-build-ref]); — pinning | Sandbox mặc định tắt; network trong process không bị chặn ([x-build-sandbox]) | Log stderr của MCP ([x-build-mcp]); hook `http` ([x-build-hooks]) |
| **Grok Bot** | Qua backend connector của Cursor; token không vào microVM của Bot ([x-bot-teams], [x-bot-sec]) | — | Connector cài dạng plugin, áp cho toàn account; admin kiểm soát qua Team Marketplace và MCP allowlist (Enterprise) ([x-bot-apps], [x-bot-teams]) | Auto Review: "Ask first" thắng "Allow automatically"; team rule chỉ làm chặt thêm ([x-bot-appr]) | OAuth token nằm ở backend Cursor; team connector có thể dùng service account ([x-bot-sec]) | — | Nội dung bên ngoài được đánh dấu untrusted; network policy; microVM riêng cho mỗi user ([x-bot-sec]) | Action Recording (Enterprise, mặc định tắt, giữ 90 ngày); audit log có MCP authentication ([x-bot-teams], [x-bot-sec]) |
| **Grok app connectors / xAI API** | Server của xAI là MCP client ([x-tunnel], [x-remote]) | API: "Only Streaming HTTP and SSE" ([x-remote]) | App: admin provision trên console.x.ai (Business/Enterprise) ([x-conn-mgmt]). API: khai báo trong từng request ([x-remote]) | API: `allowed_tools`; không hỗ trợ `require_approval` ([x-remote]) | App: OAuth. API: trường `authorization` và header ([x-conn], [x-remote]) | App: "Grok will discover the tools" ([x-conn]); — pinning | Từ chối URL localhost/IP private ([x-tunnel]) | — |
| *Đối chiếu: OpenAI Responses API* | OpenAI gọi server ([oai-mcp]) | Streamable HTTP, HTTP/SSE ([oai-mcp]) | Trong request ([oai-mcp]) | `require_approval` (mặc định hỏi), `allowed_tools` ([oai-mcp]) | `authorization` không được lưu ([oai-mcp]) | `mcp_list_tools` giữ trong context; cảnh báo tool có thể đổi ([oai-mcp]) | Mục "Risks and safety" ([oai-mcp]) | Log 30 ngày khi `store=true` ([oai-mcp]) |
| *Đối chiếu: Anthropic MCP connector* | Anthropic API gọi server ([a-mcpconn]) | Streamable HTTP, SSE ([a-mcpconn]) | Trong request ([a-mcpconn]) | `enabled`/`defer_loading` cho từng tool, allowlist/denylist ([a-mcpconn]); — approval | `authorization_token` ([a-mcpconn]) | **Pin được** danh sách tool (beta) ([a-mcpconn]) | — | — |

## 1. OpenAI Codex

### (a) Kiến trúc kết nối

- **Server do user cấu hình: Codex là MCP client trực tiếp.** stdio server là "Local processes started by command". Streamable HTTP server được truy cập theo URL ([cx-mcp]). Transport trong source là enum `Stdio` / `StreamableHttp` và dẫn link tới spec 2025-06-18 ([cx-src-transport]).
- **ChatGPT apps/connectors: đi qua một server tổng hợp do OpenAI host.** Source dựng server `codex_apps` với URL `{chatgpt_base_url}/backend-api/.../ps/mcp` và auth `ChatGpt` ([cx-src-apps]). Như vậy, về phía Codex, mọi connector của ChatGPT hiện ra như một MCP server duy nhất ở backend của OpenAI. Docs không mô tả cơ chế này; đây là suy luận từ source.
- **Codex cloud:** trang MCP liệt kê CLI, IDE extension, ChatGPT desktop app và ChatGPT web (qua plugin) ([cx-mcp]). Các trang cloud environment và internet access đã đọc không nhắc MCP ([cx-inet]). **Chưa xác minh** Codex cloud task có đọc `mcp_servers` hay không.
- `experimental_environment = "remote"` cho phép chạy stdio server "through remote executor environments when available" ([cx-mcp]).

### (b)–(c) Transport, cấu hình và scope

- Cấu hình nằm ở `~/.codex/config.toml`, hoặc `.codex/config.toml` "(trusted projects only)". "The ChatGPT desktop app, Codex CLI, and IDE extension share this configuration" ([cx-mcp]).
- Key chính: `command`/`args`/`env`/`env_vars`/`cwd` cho stdio; `url`/`bearer_token_env_var`/`http_headers`/`env_http_headers`/`http_headers_helper` cho HTTP; `enabled`, `required` ("fail startup/resume if this enabled MCP server cannot initialize"), `startup_timeout_sec` (mặc định 10), `tool_timeout_sec` (mặc định 60) ([cx-mcp], [cx-cfgref]).
- **Admin-managed:** requirements là "admin-enforced constraints that users can't override", áp cho cả "which MCP servers users can enable". Client "enables an MCP server only when both its name and identity match an approved entry; otherwise, the client disables it"; khớp theo `command` với stdio và theo `url` với HTTP ([cx-managed]). Source ghi thêm: "HTTP requirements intentionally authorize the complete server configuration by URL" ([cx-src-req]). Requirements có thể đến từ file hệ thống, cloud config bundle của workspace hoặc MDM. Chúng "doesn't grant workspace access or replace workspace RBAC" ([cx-managed]).

### (d) Permission model

- **Lọc tool:** `enabled_tools` là allowlist; `disabled_tools` là denylist "applied after `enabled_tools`" ([cx-cfgref]).
- **Approval theo server và theo tool:** `default_tools_approval_mode` và `tools.<tool>.approval_mode` ∈ `auto | prompt | writes | approve`. "The `writes` mode prompts for tools that aren't marked read-only" ([cx-mcp]). Theo source ([cx-src-approval]):
  - `prompt`: luôn hỏi.
  - `writes`: hỏi, trừ khi tool khai `readOnlyHint = true`.
  - `approve`: không hỏi (duyệt trước). Tóm tắt trên trang docs dễ đọc nhầm thành "luôn hỏi"; source trả `false` cho "requires approval".
  - `auto` (mặc định): hỏi khi `destructiveHint = true`. Không hỏi khi `readOnlyHint = true`. Trường hợp còn lại, hỏi nếu `destructiveHint` hoặc `openWorldHint` không khai hoặc bằng true.
- Khi gộp hai policy, `restrict_to` luôn chọn chế độ chặt hơn ("Requires approval whenever either policy could require it") ([cx-src-types]).
- **Fail-closed khi không có người duyệt:** với `approval_policy = never`, call cần approval bị trả "MCP tool call requires approval, but approval policy is never" ([cx-src-never]).
- Docs nêu nguyên tắc: "Destructive app/MCP tool calls always require approval when the tool advertises a destructive annotation (unless the tool advertises a read annotation, which takes priority)" ([cx-sec]).
- **Sandbox:** có ba mode `read-only` / `workspace-write` / `danger-full-access`. Network proxy "does not filter web search, app or connector tool calls, MCP server connections…" ([cx-sec]). `experimental_network.allowed_domains` "do not apply to web search, apps, or MCP servers" ([cx-manual]).
- **Hooks:** `PreToolUse`/`PostToolUse` nhận tên tool MCP dạng `mcp__fs__read` ([cx-manual]).

### (e) Auth và credential

- OAuth: `codex mcp login <server-name>`, hỗ trợ CIMD và DCR ([cx-mcp]); có `scopes`, `oauth_resource` ([cx-cfgref]). OAuth credential lưu theo `mcp_oauth_credentials_store = auto | file | keyring` ([cx-cfgref]).
- Bearer token lấy từ biến môi trường: "The actual secret value must be provided via the environment" ([cx-src-transport]). `http_headers_helper` là "Local-only shell command … do not embed credentials" ([cx-src-transport]).
- `auth = "chatgpt"` dùng session ChatGPT cho "trusted first-party servers" ([cx-mcp]).
- Enterprise-managed authorization: "Only host, user, or managed configuration selects the IdP. Plugin declarations and project settings may not redirect the enterprise credential source" ([cx-src-ema]).

### (f) Discovery và pinning

- Tool được lọc theo tên qua `enabled_tools`/`disabled_tools` ([cx-mcp]). Không có cơ chế pin mô tả hoặc schema của tool trong docs đã đọc.
- Handler `on_tool_list_changed` trong `rmcp-client` chỉ `info!("MCP server tool list changed")` ([cx-src-listchanged]). Source có cache catalog tool, nhưng hành vi refresh khi server đổi tool **chưa xác minh**.

### (g) Bảo mật

- "Use caution when enabling network access or web search in Codex. Prompt injection can cause the agent to fetch and follow untrusted instructions" ([cx-sec]).
- Codex cloud chặn internet ở agent phase theo mặc định. Allowlist domain và HTTP method, vì "Prompt injection can happen when the agent retrieves and follows instructions from untrusted content" ([cx-inet]).
- Không tìm thấy hướng dẫn riêng về MCP output là dữ liệu không tin cậy trên trang MCP ([cx-mcp]).

### (h) Audit

- OTel tùy chọn, bao gồm "tool approval decisions, and tool results"; "Telemetry is off by default" ([cx-sec]).

## 2. Claude Code

### (a) Kiến trúc kết nối

- **Client trực tiếp.** "Claude Code connects to MCP servers through one of two client runtimes", lần lượt dựa trên MCP TypeScript SDK 1.x và 2.0. v2 hỗ trợ revision 2026-07-28 ([cc-mcp]).
- **claude.ai connectors có ba đường khác nhau** ([cc-mcp]):
  - Terminal/IDE/Agent SDK: Claude Code tự fetch danh sách connector từ claude.ai.
  - Cloud session: host truyền connector vào, và "The session's proxy rewrites each connector's URL".
  - Desktop app: connector được giao in-process dưới dạng server `type: "sdk"`.
- Với self-hosted runner: "Anthropic calls connector tools from its own infrastructure rather than from your runner". Traffic đi qua `api.anthropic.com` với các path proxy `/v2/ccr-sessions/*`, `/v1/code/sessions/*`, `/v1/code/mcp/*`. "If tool traffic must stay inside your network, run the equivalent tools as local MCP servers" ([cc-shdeploy]). Docs có nhắc host `mcp-proxy.anthropic.com` và ghi rằng self-hosted session không dùng nó ([cc-shdeploy]).
- Ví dụ cấu hình runner trong docs có một server HTTP trỏ tới `http://mcp-gateway.svc.cluster.local:8080` ([cc-shconf]). Đây là mẫu để khách hàng tự đặt gateway, không phải thành phần của sản phẩm.
- "Claude apps gateway" là gateway cho **inference** (đứng giữa client và model provider; phân phối managed settings theo nhóm IdP). Nó không proxy MCP ([cc-gw]).

### (b)–(c) Transport, cấu hình và scope

- Transport: HTTP (khuyến nghị), SSE (deprecated), stdio, WebSocket ([cc-mcp]).
- Scope: `local` (mặc định, `~/.claude.json`, theo project, không chia sẻ), `project` (`.mcp.json` commit vào repo), `user` ([cc-mcp]).
- **Project server cần approval.** Claude Code "prompts for approval in interactive sessions before using project-scoped servers from `.mcp.json`". "A cloned repository can't approve its own servers" trong thư mục chưa trust ([cc-mcp]). Trong SDK/cloud session, server của `.mcp.json` được kết nối không cần hỏi ([cc-perm], [cc-shconf]).
- **Admin-managed** ([cc-managed]):
  - `managed-mcp.json` đặt ở đường dẫn hệ thống cho "exclusive control". User không thêm được server nào khác, kể cả server của plugin.
  - `managedMcpServers` cấp server bổ sung cho user.
  - `allowedMcpServers`/`deniedMcpServers` khớp theo `serverUrl` (có wildcard), `serverCommand` (khớp chính xác), `serverName`. "Nothing overrides a denylist match".
  - `allowManagedMcpServersOnly: true` để user không tự nới allowlist.
  - Cảnh báo: `managed-mcp.json` đọc được bởi mọi user trên máy, "so don't store API keys or other credentials in `env` blocks".
- **Tương tác giữa `${VAR}` và policy:** server trong `managed-mcp.json` dùng `${VAR}` vẫn bị kiểm tra theo allowlist, "because that server's effective configuration comes from each user's environment". Entry của policy được expand từ "a pinned environment" để settings của project/user không đổi được nghĩa của entry ([cc-managed]).

### (d) Permission model

- Rule `mcp__puppeteer`, `mcp__puppeteer__*`, `mcp__puppeteer__puppeteer_navigate` ([cc-perm]). Thứ tự "deny, then ask, then allow… An allow rule can't carve an exception out of a deny rule". Deny theo tên trần "removes the tool from Claude's context entirely" ([cc-perm]).
- Allow glob phải có tiền tố `mcp__<server>__` cụ thể; `"mcp__*"` dạng allow bị bỏ qua ([cc-perm]).
- Mode mặc định "Prompts for permission on first use of each tool". `dontAsk` "Auto-denies every call that would otherwise prompt" ([cc-perm]). "Permission rules are enforced by Claude Code, not by the model" ([cc-perm]).
- **Server tự yêu cầu approval:** `_meta["anthropic/requiresUserInteraction"] = true` buộc hỏi trên mọi call, kể cả khi hook trả `allow` ([cc-mcp], [cc-perm]).
- **Policy connector cấp tổ chức:** tool `ask` luôn hỏi, kể cả ở `bypassPermissions`; tool `blocked` bị lọc trước khi model thấy ([cc-mcp]).
- **Hooks:** matcher `mcp__memory__.*`. Từ v2.1.274, input của hook có `mcp_server.source`, và docs khuyên "Base trust decisions on `source` rather than on `name`" ([cc-hooks]).
- **Sandbox:** chỉ sandbox các lệnh Bash. Docs ghi rằng một lệnh sửa được file config có thể "add a hook or MCP server that Claude Code runs outside the sandbox", vì vậy `.mcp.json` nằm trong danh sách path được bảo vệ ([cc-sandbox]).
- Không tìm thấy trong docs đã đọc việc Claude Code dùng `readOnlyHint`/`destructiveHint` để quyết định approval.

### (e) Auth và credential

- OAuth 2.0 qua `/mcp` hoặc `claude mcp login`; "Authentication tokens are stored securely and refreshed automatically". Discovery theo RFC 9728 rồi RFC 8414; có `authServerMetadataUrl` ([cc-mcp]). Credential lưu trong macOS Keychain nếu có, trên Windows/Linux thì bảo vệ bằng quyền file ([cc-sec]).
- **Chống lộ credential của chính agent:** trong `url`/`headers` của server remote, các biến như `ANTHROPIC_API_KEY`, `AWS_BEARER_TOKEN_BEDROCK`, `NPM_TOKEN` "read as empty", để `.mcp.json` hoặc plugin không gửi credential đó đi ([cc-mcp]).
- `headersHelper` sinh header động và chỉ chạy sau khi folder đã được trust ([cc-mcp], [cc-perm]).
- Connector trong cloud session: "the session's proxy authenticates to the connector with the authorization you granted in claude.ai" ([cc-mcp]).

### (f) Discovery và pinning

- "When an MCP server sends a `list_changed` notification, Claude Code automatically refreshes the available capabilities". Nếu refresh lỗi thì giữ danh sách cũ ([cc-mcp]).
- Discovery cache cho server HTTP (`MCP_DISCOVERY_CACHE`), hiển thị dạng "cached 2h ago · connects on first use" ([cc-mcp]).
- Không có pinning. Khi server đổi tool, agent nhận danh sách mới mà không có bước review.

### (g) Bảo mật

- "Verify you trust each server before connecting it. Servers that fetch external content can expose you to prompt injection risk" ([cc-mcp]).
- Anthropic "reviews connectors against its listing criteria … but doesn't security-audit or manage any MCP server" ([cc-managed], [cc-sec]).
- Output lớn: mặc định giới hạn 25.000 token (`MAX_MCP_OUTPUT_TOKENS`); vượt giới hạn thì lưu ra file ([cc-mcp]).

### (h) Audit

- OTel: `tool_decision`/`tool_result` có `mcp_server_scope`. Tên server/tool do user cấu hình chỉ hiện khi `OTEL_LOG_TOOL_DETAILS=1`; `tool_input` bị cắt khoảng 4K ký tự. Có "MCP server connection event" ([cc-otel]).
- Request HTTP tới MCP mang `traceparent` ([cc-otel]). Docs managed-mcp gợi ý dùng OTel để biết tổ chức thực sự dùng server nào ([cc-managed]).

## 3. "grokbot": các sản phẩm agent của xAI

### 3.1 Grok Bot (nghĩa chính)

- **Là gì:** "AI teammates" chạy trên "a persistent cloud computer with a browser, filesystem, and terminal" ([x-bot]). Mỗi user có một Firecracker microVM, và mọi Bot của cùng user dùng chung máy đó ([x-bot-teams]).
- **(a) Kiến trúc: connector đi qua backend.** "Your team's Cursor MCP (Model Context Protocol) policy applies in full, allowing or blocking each connector. OAuth tokens stay on Cursor's connector backend, and Bots invoke tools without receiving them" ([x-bot-teams]). "Connector tokens are never stored on the computer" ([x-bot-sec]). Như vậy runtime của agent (microVM) và nơi giữ credential connector được tách ra. Docs không nói rõ backend hay microVM làm MCP client; **chưa xác minh**.
- **(b) Transport:** — (không tìm thấy).
- **(c) Scope:** connector cài từ Marketplace dạng plugin. "Installed connectors are account-wide. Their availability is not isolated to one Bot" ([x-bot-apps]). Admin chọn server member được dùng từ Team Marketplace; "The MCP allowlist is Enterprise only". "Pushing connectors to members … is not available" ([x-bot-teams]). MCP allowlist của Cursor gồm các entry command/URL, kèm "tool controls and network policy" cho từng server ([cursor-mcp]).
- **(d) Permission:** Auto Review đánh giá "tool calls and computer actions before they run". Rule **Ask first** thắng **Allow automatically**. Team rule bị khóa, rule cá nhân "can only make behavior stricter". "Auto Review is model-based and should complement, not replace, least privilege" ([x-bot-appr]). Connector policy và network policy là hai lớp riêng: "closing both paths takes both controls" ([x-bot-sec]).
- **(e) Credential:** mọi hành động gắn với một member cụ thể, trừ "Team-managed connectors … may use team or service-account credentials" ([x-bot-sec]).
- **(f) Pinning:** — (không tìm thấy).
- **(g) Prompt injection:** "Content a Bot reads from the outside world, like web pages, plugin results, and command output, can try to steer it… Outside content is marked as untrusted data when presented to the model", với lớp kiểm soát không phụ thuộc model (network policy, approval theo từng hành động, cô lập theo user) ([x-bot-sec]).
- **(h) Audit:** Action Recording ghi "connector (MCP) tool calls, shell commands, browser navigations…", dữ liệu được sanitize, chỉ có trên Enterprise, mặc định tắt, giữ 90 ngày, export được qua OTel. Audit log ghi cả "MCP authentication" ([x-bot-teams], [x-bot-sec]).

### 3.2 Grok Build (coding agent CLI)

- **(a)/(b):** client trực tiếp. Hỗ trợ stdio và HTTP ("OAuth handled automatically"); tool được đặt tên dạng `<server>__<tool>` ([x-build-mcp]). Trường `url` được mô tả là "HTTP/SSE MCP endpoint" ([x-build-ref]).
- **(c):** `~/.grok/config.toml`; `--scope project` ghi `.grok/config.toml`. Grok cũng nạp config MCP của Claude và Cursor (`~/.claude.json`, `.cursor/mcp.json`, `.mcp.json`) ([x-build-mcp]). `requirements.toml` "fail-closed 'pin'"; đọc được một phần `managed-settings.json` của Claude Code, gồm "MCP server allowlists" ([x-build-ent]). Không tìm thấy key allowlist MCP riêng của Grok trong `requirements.toml`.
- **(d):** rule `allow`/`deny`/`ask`, ví dụ `MCPTool(server__*)`; "`deny` always wins over `allow`" ([x-build-perm], [x-build-ref]). Hook, MCP server và LSP server của project cần trust (`/hooks-trust`) ([x-build-hooks]). Sandbox mặc định `off`; "Model API and web tools are not blocked by child-network settings" ([x-build-sandbox]).
- **(e):** OAuth token lưu ở `~/.grok/mcp_credentials.json`; `${VAR}` được expand trong `url`/`command`/`args`/`env`/`headers` ([x-build-mcp]).
- **(f):** tool search mặc định bật ([x-build-ref]). Pinning: —.
- **(h):** stderr của stdio server được ghi ra `~/.grok/logs/mcp/<server>.stderr.log` ([x-build-mcp]). Hook kiểu `http` có thể POST event đi nơi khác ([x-build-hooks]).

### 3.3 Grok app connectors và xAI API Remote MCP Tools

- **Grok app:** có connector built-in, catalog và "Custom MCP connectors". "Grok will discover the tools your MCP server exposes" ([x-conn]). Server phải ở internet công khai: "Grok's servers need to reach your MCP server… Grok will reject these URLs" với localhost/IP private ([x-tunnel]). Trên Business/Enterprise, "a team admin must add a connector in the cloud console before team members can connect and use it" ([x-conn-mgmt]).
- **xAI API:** "xAI manages the MCP server connection and interaction on your behalf". Tham số gồm `server_url`, `server_label`, `allowed_tools`, `authorization`, `headers`. "Only Streaming HTTP and SSE transports are supported". "The `require_approval` and `connector_id` parameters in the OpenAI Responses API are not currently supported" ([x-remote]). Khi không đặt `allowed_tools`, "all tool definitions exposed by the MCP server are automatically injected" ([x-remote]).

## 4. Đối chiếu phía server: MCP client nằm trong API của vendor

Hai API này là đối chiếu gần nhất với cAI, vì MCP client chạy trên server nhiều tenant chứ không trên máy dev.

- **OpenAI Responses API** ([oai-mcp]):
  - API tự lấy danh sách tool và tạo item `mcp_list_tools`. "As long as the `mcp_list_tools` item is present in the context… the API will not fetch a list of tools from the MCP server again".
  - "By default, OpenAI will request your approval before any data is shared with a connector or remote MCP server". Có thể bỏ approval theo từng tool bằng `require_approval: {never: {tool_names: [...]}}`.
  - `authorization` "does not store the value", nên phải gửi lại ở mỗi request.
  - Khuyến nghị: chọn server chính chủ, cẩn trọng với "aggregators" (bên thứ ba proxy request tới dịch vụ), log dữ liệu gửi sang server. "MCP servers may update tool behavior unexpectedly".
  - Có **Secure MCP Tunnel** cho server private.
- **Anthropic MCP connector** ([a-mcpconn]):
  - "Connect to MCP servers without implementing an MCP client"; chỉ hỗ trợ tool calls.
  - Server phải public, qua Streamable HTTP hoặc SSE.
  - Toolset có `default_config`/`configs` để allowlist hoặc denylist.
  - **Pin tool list:** "An MCP server can change its tools at any time. The `mcp-client-2026-09-15` beta header records the tool list each server returns and lets you pin it". Khi đã pin, "the toolset's tools are exactly those entries".
  - Không tìm thấy tham số approval trên trang này.

## 5. Bối cảnh MCP specification (2026-07-28)

- **Host / client / server:** host "Creates and manages multiple client instances… Enforces security policies and consent requirements… Handles user authorization decisions". Mỗi client "Communicates with exactly one server" ([mcp-arch]). Nguyên tắc: "Servers should not be able to read the whole conversation… Full conversation history stays with the host… Host process enforces security boundaries" ([mcp-arch]).
- **Transport chuẩn:** stdio và Streamable HTTP ([mcp-transports]). Từ 2026-07-28 protocol là stateless: không còn `Mcp-Session-Id`, không còn handshake `initialize`, thêm `server/discover`. HTTP+SSE bị Deprecated ([mcp-changelog]).
- **Metadata dành cho intermediary:** bắt buộc header `MCP-Protocol-Version`, `Mcp-Method`, `Mcp-Name`, mirror từ body. "Intermediaries that enforce policy based on mirrored headers (e.g., routing or rate-limiting by tenant) SHOULD verify…" ([mcp-http]). Kết quả `tools/list` có `ttlMs` và `cacheScope` (`public`/`private`), trong đó `cacheScope` quyết định "whether shared intermediaries may cache the response" ([mcp-changelog]).
- **Authorization:** OPTIONAL; áp cho HTTP, còn stdio "SHOULD NOT follow this specification" ([mcp-auth]). Theo OAuth 2.1, MCP server là resource server và phải có Protected Resource Metadata (RFC 9728); DCR bị deprecated để chuyển sang CIMD ([mcp-auth]). Client "MUST implement and use the `resource` parameter" (RFC 8707). Server "MUST NOT pass through the token it received from the MCP client" ([mcp-authsec]).
- **Extension auth:** Enterprise-Managed Authorization (IdP cấp ID-JAG, sau đó đổi lấy token của MCP server) ([mcp-ema]); OAuth Client Credentials cho machine-to-machine ([mcp-cc]).
- **Tools:** "there SHOULD always be a human in the loop with the ability to deny tool invocations". Annotation phải được coi là untrusted trừ khi đến từ server tin cậy. Client SHOULD "Validate tool results before passing to LLM… Log tool usage for audit purposes" ([mcp-tools]).
- **Hướng dẫn về proxy/gateway** (spec không có phần chuẩn hóa gateway):
  - Security best practices mô tả tấn công confused deputy với "MCP proxy servers" dùng static client ID. Proxy "MUST" lấy consent của user cho từng client ([mcp-bp], [mcp-authsec]).
  - Token passthrough bị cấm ([mcp-bp]).
  - Với "MCP clients deployed to a server": SHOULD chặn dải IP private/link-local và "consider using an egress proxy that enforces network policies" ([mcp-bp]).
  - Với "proxy architectures" spawn stdio server: SHOULD sandbox hoặc container hóa, và log mọi lần dùng stdio ([mcp-bp]).
  - Enterprise IG liệt kê "Gateway and Proxy Behavior" (header và context propagation, "authorization handoff across proxies", "policy enforcement at the gateway") là khoảng trống; tài liệu "Gateway Deployment Patterns" vẫn "Planned, Q3 2026" ([mcp-ent-ig]).
  - Interceptors WG ghi nhận "a sprawling landscape of sidecars, proxies, and gateways … largely non-reusable and non-interoperable" và đang chuẩn hóa interceptor chạy được in-process, sidecar hoặc remote ([mcp-interceptors]).

## Hàm ý cho cAI (phân tích để review, không phải quyết định)

Bối cảnh lấy theo brief:
- cAI là phần mềm server nhiều user, nhiều org.
- Governance = quyền requester ∩ agent ∩ task, fail-closed, có audit.
- Template (dữ liệu, theo org) bind tool vào connector type.
- Hướng đã duyệt (ADR 011): MCP là một connector type chạy trên Streamable HTTP; URL server là `env:` ref; manifest tool được discover lúc seed rồi lưu và pin trong phiên bản Template; một cổng tool duy nhất (`tool.execute` trên `tool:<id>`) với risk tier; làm read-only trước, write sau qua effect có approval.

Lưu ý: tại thời điểm viết chưa thấy file ADR 011 trong `docs/decisions/` của repo; nội dung ADR lấy từ brief.

### So sánh có công bằng không?

- **Agent local (Codex CLI, Claude Code, Grok Build) không phải đối chiếu công bằng cho câu (a)/(b).** Ở đó, trust boundary là máy của một dev và requester trùng với người vận hành. Client trực tiếp là lựa chọn tự nhiên, và governance chủ yếu dựa vào prompt cho người dùng cùng file policy trên máy. cAI không có người dùng tại chỗ để bấm "Allow", và nhiều requester dùng chung một process.
- **Đối chiếu gần hơn là phần hosted của các vendor:** backend `codex_apps` của ChatGPT ([cx-src-apps]), proxy connector của Anthropic ([cc-shdeploy]), backend connector của Cursor cho Grok Bot ([x-bot-teams]), và MCP client trong API của OpenAI/xAI/Anthropic ([oai-mcp], [x-remote], [a-mcpconn]). Nhìn từ phía vendor, tất cả đều đặt MCP client **trong backend của chính họ**, giữ token ở server, không đưa token cho model hoặc sandbox của agent. Không vendor nào (trong nguồn đã đọc) mô tả một service "MCP gateway" tách riêng đứng trước MCP server như một phần kiến trúc sản phẩm. cAI chính là "backend của vendor" trong bức tranh này.
- **Bài học từ phần local vẫn dùng được cho governance:** thứ tự deny → ask → allow; định danh server theo URL chứ không theo tên; fail-closed khi cần approval mà không có người duyệt; không gửi credential của platform sang server lạ; audit tool call.

### Lựa chọn (a) cAI tự làm MCP client + gate, và (b) gateway service riêng

| Tiêu chí | (a) cAI là MCP client + gate | (b) MCP gateway riêng trước các MCP server |
| --- | --- | --- |
| Có context để quyết định requester ∩ agent ∩ task | Có sẵn trong run: requester, agent, task, Template version | Phải truyền identity và context qua header/token. Đây là khoảng trống spec chưa chuẩn hóa ("authorization handoff across proxies", identity propagation) ([mcp-ent-ig]) |
| Một điểm enforce duy nhất | `tool.execute` nằm cùng chỗ với approval-gated effect và audit hiện có | Có nguy cơ thành hai gate (cAI và gateway) với hai bộ policy, hoặc gateway chỉ làm pass-through |
| Pin manifest theo Template version | Làm trực tiếp: so manifest live với bản pin, fail-closed khi lệch (Anthropic có tiền lệ pin ở phía server ([a-mcpconn])) | Gateway có thể cache/pin theo `ttlMs`/`cacheScope` ([mcp-changelog]), nhưng pin theo phiên bản Template là khái niệm của cAI |
| Credential | Vault/`env:` ref nằm trong cAI; model không thấy token (giống Grok Bot ([x-bot-sec]) và OpenAI API ([oai-mcp])) | Gateway giữ token và cAI không chạm secret. Khi đó gateway phải tránh token passthrough và confused deputy ([mcp-bp]) |
| Egress/SSRF | Phải tự chặn IP private, validate redirect, cân nhắc egress proxy ([mcp-bp]); xAI từ chối URL private ([x-tunnel]) | Gom chính sách mạng về một chỗ; phù hợp khi server nằm trong mạng riêng của từng org |
| stdio / server không tin cậy | Không áp dụng nếu chỉ dùng Streamable HTTP như ADR 011 | Cần thiết nếu sau này phải chạy server stdio: spec khuyến nghị sandbox/container cho proxy spawn stdio ([mcp-bp]) |
| Vận hành | Ít thành phần; làm được ngay | Thêm service, thêm deploy, thêm độ trễ. Hợp khi nhiều hệ thống ngoài cAI cùng dùng một bộ MCP server |
| Thay đổi sau này | Streamable HTTP stateless và header mirror cho phép chèn gateway về sau mà không đổi cAI nhiều ([mcp-http]) | Chuẩn gateway và interceptor còn đang soạn ([mcp-ent-ig], [mcp-interceptors]); làm sớm dễ phải làm lại |

**Nhận định để review:** với phạm vi hiện tại (Streamable HTTP, read-only trước, một gate), (a) khớp với cách các vendor tổ chức phần hosted của họ, và giữ được một điểm enforce có đủ context. (b) có lý do khi xuất hiện một trong các điều kiện sau:
- MCP server nằm trong mạng riêng của từng org và cần một điểm egress có kiểm soát.
- Phải chạy server stdio hoặc server không tin cậy.
- Bộ phận bảo mật của khách hàng yêu cầu một choke point độc lập với cAI.
- Có nhiều consumer ngoài cAI.

Ngay cả khi đó, phương án khớp với thực tế của vendor là gateway lo **network/credential/egress**, còn quyết định **authorization** vẫn nằm ở cổng `tool.execute` của cAI. Đây là điểm cần Project Lead xác nhận, không phải kết luận.

### Những điểm cụ thể nên cân nhắc cho implementation (không tự áp dụng)

1. **Risk tier do cAI gán, không lấy từ annotation của server.** Spec yêu cầu coi annotation là untrusted ([mcp-tools]). Chế độ `writes`/`auto` của Codex dựa trên `readOnlyHint` ([cx-src-approval]) phù hợp với dev tool, nhưng không nên là nguồn duy nhất cho "read-only first" của cAI. Annotation chỉ nên dùng làm gợi ý lúc seed, và người duyệt Template xác nhận tier.
2. **Pin manifest và phát hiện drift.** Ở agent local, khi server đổi tool, agent nhận thay đổi không qua review ([cc-mcp], [cx-src-listchanged]); OpenAI cũng cảnh báo điều này ([oai-mcp]). Hướng pin lúc seed của ADR 011 có tiền lệ ở Anthropic API ([a-mcpconn]). Cần quyết định: khi manifest live khác bản pin (tên, mô tả, schema), cAI fail-closed hay chỉ ẩn tool đổi, và quy trình re-seed tạo Template version mới.
3. **Định danh server bằng URL đã resolve.** Claude Code phải xử lý riêng server dùng `${VAR}` vì cấu hình hiệu lực phụ thuộc môi trường ([cc-managed]). Với `env:` ref, nên lưu và so khớp URL đã resolve (hoặc origin) trong Template version, không dựa vào tên.
4. **Fail-closed khi không có người duyệt.** Codex từ chối khi policy `never` mà call cần approval ([cx-src-never]); Claude Code ở `dontAsk` deny thay vì hỏi ([cc-perm]). Điều này khớp với hướng write qua effect có approval của cAI.
5. **Token không vào context model, không passthrough.** Grok Bot giữ token ở backend ([x-bot-sec]). Spec cấm passthrough và yêu cầu `resource` (RFC 8707) ([mcp-authsec]). Nếu sau này dùng OAuth theo từng user, cần xác định token gắn với requester hay service account của org. Grok Bot cho phép cả hai với connector cấp team ([x-bot-sec]). Điều này ảnh hưởng trực tiếp tới phép giao "requester ∩ agent ∩ task".
6. **Chống SSRF và kiểm soát egress** cho MCP client chạy phía server: HTTPS, chặn dải private/link-local, validate redirect, egress proxy ([mcp-bp]). Sandbox của các agent local không bao phủ MCP ([cx-sec], [cc-sandbox]), nên không có sẵn thứ gì để tái dùng.
7. **Output của tool là dữ liệu untrusted.** Đánh dấu output là untrusted khi đưa vào model ([x-bot-sec]), validate trước khi đưa vào LLM, giới hạn kích thước ([mcp-tools], [cc-mcp]).
8. **Audit từng call**, gồm server, tool, requester, agent, task, quyết định của gate và approval. Các vendor đều để audit ở chế độ opt-in ([cx-sec], [cc-otel], [x-bot-teams]). Với cAI, audit là yêu cầu bắt buộc, nên đây là chỗ cAI cần làm chặt hơn các sản phẩm đã khảo sát. Spec có quy ước `traceparent` trong `_meta` ([mcp-changelog]).

## Điều chưa xác minh

- Codex cloud task có hỗ trợ `mcp_servers` hay không: không tìm thấy trong các trang cloud đã đọc ([cx-mcp], [cx-inet]).
- Codex refresh catalog khi nhận `tools/list_changed` hay không: source chỉ cho thấy việc log ([cx-src-listchanged]).
- Cơ chế `codex_apps` (backend ChatGPT làm server tổng hợp cho apps) chỉ suy ra từ source, không có trong docs ([cx-src-apps]).
- Grok Bot: transport, và việc backend Cursor hay microVM làm MCP client, không được nêu ([x-bot-teams]). Việc pin hoặc refresh tool cũng không có trong docs đã đọc.
- Grok Build: key allowlist MCP riêng trong `requirements.toml` không có trong docs đã đọc; chỉ có đường tương thích với `managed-settings.json` của Claude Code ([x-build-ent]).
- Quan hệ doanh nghiệp giữa xAI/"SpaceXAI" và Cursor: chỉ ghi lại đúng như docs xAI nói ([x-bot-teams]); không xác minh.
- `mcp-proxy.anthropic.com` được dùng cụ thể ở đâu cho session do Anthropic host: docs chỉ nói self-hosted session không dùng nó ([cc-shdeploy]).

## Nguồn

Mọi nguồn truy cập ngày **2026-09-25**. Source Codex đọc tại commit `55543d87724bb66bdd51bde65254feb9b4c9ed10` của `openai/codex`.

**OpenAI Codex**
- `cx-mcp` — Model Context Protocol (Codex) — https://learn.chatgpt.com/docs/extend/mcp (redirect 308 từ https://developers.openai.com/codex/mcp)
- `cx-cfgref` — Configuration Reference — https://learn.chatgpt.com/docs/config-file/config-reference
- `cx-sec` — Agent approvals & security — https://learn.chatgpt.com/docs/agent-approvals-security
- `cx-managed` — Managed configuration — https://learn.chatgpt.com/docs/enterprise/managed-configuration
- `cx-inet` — Agent internet access (Codex cloud) — https://learn.chatgpt.com/docs/cloud/internet-access
- `cx-manual` — Codex Manual (trang tổng hợp, `hidden: true`) — https://learn.chatgpt.com/docs/codex-manual.md
- `cx-src-types` — `codex-rs/config/src/mcp_types.rs` (AppToolApproval) — https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/config/src/mcp_types.rs#L26-L50
- `cx-src-transport` — `mcp_types.rs` (McpServerTransportConfig) — https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/config/src/mcp_types.rs#L622-L656
- `cx-src-approval` — `codex-rs/core/src/mcp_tool_call.rs` (requires_mcp_tool_approval) — https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/core/src/mcp_tool_call.rs#L2442-L2474
- `cx-src-never` — `mcp_tool_call.rs` (approval policy never) — https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/core/src/mcp_tool_call.rs#L1616-L1620
- `cx-src-listchanged` — `codex-rs/rmcp-client/src/logging_client_handler.rs` — https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/rmcp-client/src/logging_client_handler.rs#L86-L88
- `cx-src-apps` — `codex-rs/codex-mcp/src/mcp/mod.rs` (codex_apps) — https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/codex-mcp/src/mcp/mod.rs#L600-L620
- `cx-src-req` — `codex-rs/config/src/mcp_requirements.rs` — https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/config/src/mcp_requirements.rs#L50-L52
- `cx-src-ema` — `codex-rs/config/src/mcp_ema.rs` — https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/config/src/mcp_ema.rs#L1-L4

**Claude Code (Anthropic)**
- `cc-mcp` — Connect Claude Code to tools via MCP — https://code.claude.com/docs/en/mcp
- `cc-managed` — Control MCP server access for your organization — https://code.claude.com/docs/en/managed-mcp
- `cc-perm` — Permissions — https://code.claude.com/docs/en/permissions
- `cc-sec` — Security — https://code.claude.com/docs/en/security
- `cc-sandbox` — Sandboxing — https://code.claude.com/docs/en/sandboxing
- `cc-hooks` — Hooks reference — https://code.claude.com/docs/en/hooks
- `cc-otel` — Monitoring (OpenTelemetry) — https://code.claude.com/docs/en/monitoring-usage
- `cc-shdeploy` — Self-hosted environments: deploy — https://code.claude.com/docs/en/self-hosted-environments-deploy
- `cc-shconf` — Self-hosted environments: configuration — https://code.claude.com/docs/en/self-hosted-environments-configuration
- `cc-gw` — Claude apps gateway — https://code.claude.com/docs/en/claude-apps-gateway

**xAI ("grokbot")**
- `x-bot` — Grok Bot overview — https://docs.x.ai/grok-bot/overview
- `x-bot-apps` — Use the computer and apps — https://docs.x.ai/grok-bot/computer-and-apps
- `x-bot-teams` — Grok Bot for teams and enterprises — https://docs.x.ai/grok-bot/teams-and-enterprises
- `x-bot-sec` — Grok Bot security — https://docs.x.ai/grok-bot/security
- `x-bot-appr` — Approvals, security, and privacy — https://docs.x.ai/grok-bot/approvals-security-and-privacy
- `x-build` — Grok Build overview — https://docs.x.ai/build/overview
- `x-build-mcp` — Grok Build: MCP Servers — https://docs.x.ai/build/features/mcp-servers
- `x-build-perm` — Grok Build: Permissions — https://docs.x.ai/build/features/permissions
- `x-build-sandbox` — Grok Build: Sandbox — https://docs.x.ai/build/features/sandbox
- `x-build-hooks` — Grok Build: Hooks — https://docs.x.ai/build/features/hooks
- `x-build-ent` — Grok Build: Enterprise Deployments — https://docs.x.ai/build/enterprise
- `x-build-ref` — Grok Build: Settings Reference — https://docs.x.ai/build/settings/reference
- `x-conn` — Grok Connectors — https://docs.x.ai/grok/connectors
- `x-conn-mgmt` — Connector Management (Grok Business/Enterprise) — https://docs.x.ai/grok/connector-management
- `x-tunnel` — Custom MCP Server Tunneling — https://docs.x.ai/grok/connectors/custom-mcp-tunneling
- `x-remote` — Remote MCP Tools (xAI API) — https://docs.x.ai/developers/tools/remote-mcp
- `cursor-mcp` — Cursor: Model and integration management (MCP server trust management), được docs Grok Bot dẫn tới — https://cursor.com/docs/enterprise/model-and-integration-management

**API phía server (đối chiếu)**
- `oai-mcp` — OpenAI: MCP servers (Responses API) — https://developers.openai.com/api/docs/guides/tools-connectors-mcp
- `a-mcpconn` — Anthropic: MCP connector — https://platform.claude.com/docs/en/agents-and-tools/mcp-connector

**MCP specification và cộng đồng**
- `mcp-arch` — Architecture (2026-07-28) — https://modelcontextprotocol.io/specification/2026-07-28/architecture
- `mcp-transports` — Transports overview — https://modelcontextprotocol.io/specification/2026-07-28/basic/transports
- `mcp-http` — Streamable HTTP — https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http
- `mcp-auth` — Authorization — https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization
- `mcp-authsec` — Authorization: security considerations — https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/security-considerations
- `mcp-tools` — Server: Tools — https://modelcontextprotocol.io/specification/2026-07-28/server/tools
- `mcp-changelog` — Key Changes 2026-07-28 — https://modelcontextprotocol.io/specification/2026-07-28/changelog (https://modelcontextprotocol.io/specification/latest redirect tới 2026-07-28)
- `mcp-bp` — Security Best Practices — https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices
- `mcp-ema` — Enterprise-Managed Authorization extension — https://modelcontextprotocol.io/extensions/auth/enterprise-managed-authorization
- `mcp-cc` — OAuth Client Credentials extension — https://modelcontextprotocol.io/extensions/auth/oauth-client-credentials
- `mcp-ent-ig` — Enterprise Interest Group charter — https://modelcontextprotocol.io/community/interest-groups/enterprise
- `mcp-interceptors` — Interceptors Working Group charter — https://modelcontextprotocol.io/community/working-groups/interceptors

[cx-mcp]: https://learn.chatgpt.com/docs/extend/mcp
[cx-cfgref]: https://learn.chatgpt.com/docs/config-file/config-reference
[cx-sec]: https://learn.chatgpt.com/docs/agent-approvals-security
[cx-managed]: https://learn.chatgpt.com/docs/enterprise/managed-configuration
[cx-inet]: https://learn.chatgpt.com/docs/cloud/internet-access
[cx-manual]: https://learn.chatgpt.com/docs/codex-manual.md
[cx-src-types]: https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/config/src/mcp_types.rs#L26-L50
[cx-src-transport]: https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/config/src/mcp_types.rs#L622-L656
[cx-src-approval]: https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/core/src/mcp_tool_call.rs#L2442-L2474
[cx-src-never]: https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/core/src/mcp_tool_call.rs#L1616-L1620
[cx-src-listchanged]: https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/rmcp-client/src/logging_client_handler.rs#L86-L88
[cx-src-apps]: https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/codex-mcp/src/mcp/mod.rs#L600-L620
[cx-src-req]: https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/config/src/mcp_requirements.rs#L50-L52
[cx-src-ema]: https://github.com/openai/codex/blob/55543d87724bb66bdd51bde65254feb9b4c9ed10/codex-rs/config/src/mcp_ema.rs#L1-L4
[cc-mcp]: https://code.claude.com/docs/en/mcp
[cc-managed]: https://code.claude.com/docs/en/managed-mcp
[cc-perm]: https://code.claude.com/docs/en/permissions
[cc-sec]: https://code.claude.com/docs/en/security
[cc-sandbox]: https://code.claude.com/docs/en/sandboxing
[cc-hooks]: https://code.claude.com/docs/en/hooks
[cc-otel]: https://code.claude.com/docs/en/monitoring-usage
[cc-shdeploy]: https://code.claude.com/docs/en/self-hosted-environments-deploy
[cc-shconf]: https://code.claude.com/docs/en/self-hosted-environments-configuration
[cc-gw]: https://code.claude.com/docs/en/claude-apps-gateway
[x-bot]: https://docs.x.ai/grok-bot/overview
[x-bot-apps]: https://docs.x.ai/grok-bot/computer-and-apps
[x-bot-teams]: https://docs.x.ai/grok-bot/teams-and-enterprises
[x-bot-sec]: https://docs.x.ai/grok-bot/security
[x-bot-appr]: https://docs.x.ai/grok-bot/approvals-security-and-privacy
[x-build]: https://docs.x.ai/build/overview
[x-build-mcp]: https://docs.x.ai/build/features/mcp-servers
[x-build-perm]: https://docs.x.ai/build/features/permissions
[x-build-sandbox]: https://docs.x.ai/build/features/sandbox
[x-build-hooks]: https://docs.x.ai/build/features/hooks
[x-build-ent]: https://docs.x.ai/build/enterprise
[x-build-ref]: https://docs.x.ai/build/settings/reference
[x-conn]: https://docs.x.ai/grok/connectors
[x-conn-mgmt]: https://docs.x.ai/grok/connector-management
[x-tunnel]: https://docs.x.ai/grok/connectors/custom-mcp-tunneling
[x-remote]: https://docs.x.ai/developers/tools/remote-mcp
[cursor-mcp]: https://cursor.com/docs/enterprise/model-and-integration-management
[oai-mcp]: https://developers.openai.com/api/docs/guides/tools-connectors-mcp
[a-mcpconn]: https://platform.claude.com/docs/en/agents-and-tools/mcp-connector
[mcp-arch]: https://modelcontextprotocol.io/specification/2026-07-28/architecture
[mcp-transports]: https://modelcontextprotocol.io/specification/2026-07-28/basic/transports
[mcp-http]: https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http
[mcp-auth]: https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization
[mcp-authsec]: https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/security-considerations
[mcp-tools]: https://modelcontextprotocol.io/specification/2026-07-28/server/tools
[mcp-changelog]: https://modelcontextprotocol.io/specification/2026-07-28/changelog
[mcp-bp]: https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices
[mcp-ema]: https://modelcontextprotocol.io/extensions/auth/enterprise-managed-authorization
[mcp-cc]: https://modelcontextprotocol.io/extensions/auth/oauth-client-credentials
[mcp-ent-ig]: https://modelcontextprotocol.io/community/interest-groups/enterprise
[mcp-interceptors]: https://modelcontextprotocol.io/community/working-groups/interceptors
