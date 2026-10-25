# Danh mục ADR

> Bộ ADR ban đầu chờ Project Lead duyệt. Quyết định đã được xác nhận trong hội thoại được ghi riêng với trạng thái duyệt tài liệu.

| ADR | Nội dung | Quyết định trong trao đổi | Trạng thái tài liệu |
| --- | --- | --- | --- |
| [001](001-core-stack.md) | Stack lõi | Đã xác nhận | Proposed — chờ duyệt |
| [002](002-sharepoint-rag.md) | SharePoint làm demo source cho RAG | Đã xác nhận | **Superseded** bởi [ADR 008](008-google-workspace-demo-source.md) |
| [003](003-templates-and-skills.md) | Versioned template và skill synthesis | Đã xác nhận | **Superseded một phần** bởi [ADR 009](009-platform-first-scope-reset.md): team template → Template; skill synthesis sang legacy |
| [008](008-typography-system.md) | Hệ thống typography frontend (Inter + JetBrains Mono, self-host) | Chưa xác nhận với Project Lead | Proposed — chờ duyệt |
| [009](009-platform-first-scope-reset.md) | Reset scope: platform trước, Template, agent là đồng nghiệp | Đã xác nhận 24/09/2026; sửa đổi 02/10/2026 (agent chỉ xin duyệt bước rủi ro) | Accepted — văn bản chờ review PR; mục "Một cấp" ở §2 thay bởi ADR 016 (16/10/2026) |
| [010](010-knowledge-retrieval-strategies.md) | Knowledge: chiến lược truy xuất theo corpus | Đã xác nhận 24/09/2026 | Accepted — văn bản chờ review PR |
| [011](011-tool-platform-and-connector-framework.md) | Tool & connector framework (F21): connector type trong platform + binding trong Template, credential `env:`, MCP sau cổng platform, ghi ra ngoài qua effect, `tool.execute` trên `tool:<id>` | D1–D8 đã xác nhận 25/09/2026 | Accepted một phần (D1–D8); D9–D13 Proposed — văn bản chờ review PR |
| [014](014-approval-classifier-auto-mode.md) | Chế độ duyệt theo người dùng (Tự động / Duyệt kế hoạch trước); bộ duyệt tự động duyệt effect thay requester — sửa "chỉ con người phê duyệt" | Đã xác nhận 03/10/2026 | Accepted — văn bản chờ review PR |
| [015](015-rooms-and-visible-agent-dialogue.md) | Phòng nhiều người/nhiều agent; trao đổi giữa agent hiện trong hội thoại, điều hướng/dừng từng agent — thay một phần Spec 037/040 | Đã xác nhận 04/10/2026 | Accepted — văn bản chờ review PR |
| [016](016-template-definitions-and-child-orgs.md) | Định nghĩa Template tách khỏi org; org cha mở org con (space) ghim version, điền slot — thay mục "Một cấp" của ADR 009 §2 | Đã xác nhận 16/10/2026 | Accepted — văn bản chờ review PR |
| [017](017-derived-effect-approval.md) | Duyệt effect suy ra từ annotation của tool; tool ghi bind cho agent là effect ngầm; Template chỉ khai ngoại lệ `approval: human \| auto` — sửa ADR 011 D8, ADR 014 §6 | Đã xác nhận 18/10/2026 | Accepted — văn bản chờ review PR |
| [018](018-aws-runtime-platform.md) | Nền chạy production trên AWS: ECS Fargate, một image backend, CloudFront VPC origin trước ALB nội bộ, release FE bằng KeyValueStore | Phê duyệt thường trực vòng 1, 21/10/2026 | Accepted — văn bản chờ review PR |
| [019](019-small-host-before-aws.md) | Chạy trên Railway (Postgres, bucket, container, mạng riêng) trước khi lên AWS; cùng image và code, khác nhau ở cấu hình | Owner chọn "Railway only" 23/10/2026 | Accepted |
| [020](020-postgres-row-level-security.md) | Cách ly tenant bằng PostgreSQL row-level security trên database dùng chung: policy mọi bảng có org, biến transaction, vai trò app không sở hữu bảng | Phê duyệt thường trực 21/10/2026 | Accepted |
| [022](022-provider-layer-responses-items.md) | Lớp provider tự viết: item OpenAI Responses là định dạng nội bộ, adapter Anthropic và Chat Completions, dự phòng theo lượt, circuit breaker trong process | Phê duyệt thường trực của owner 21/10/2026 | Accepted |
| [024](024-connector-standard.md) | Chuẩn connector: kit dùng chung `tools/connector_kit`, nhiều tài khoản mỗi connector, token trong Secrets Manager, state OAuth tự mang, không gửi lại lệnh ghi đã gửi (`outcome_unknown` → `unconfirmed`), test bằng simulator + cassette | Ủy quyền thường trực của owner 21/10/2026 | Accepted — văn bản chờ review PR |
| [025](025-google-drive-scope.md) | Scope Google Drive: `drive.file` + Google Picker mặc định, `drive.readonly` (restricted, CASA hằng năm) chỉ sau cờ `CAI_GOOGLE_DRIVE_SCOPE=full` | Ủy quyền thường trực của owner 21/10/2026 | Accepted — văn bản chờ review PR |
| [032](032-agent-computer-architecture.md) | Máy tính của agent: mỗi agent-người một phiên trình duyệt/desktop, daemon `sessiond` có sandbox và proxy egress, driver CDP, backend local + AgentCore/ECS (tắt tới khi có AWS), hồ sơ mã hoá — thay phần trình duyệt của ADR 013 | Decided under the owner's standing approval of 21/10/2026 | Accepted — văn bản chờ review PR |

Dùng [template](template.md) cho quyết định đáng kể về framework, boundary, persistence hoặc contract. Không tạo ADR cho mọi chỉnh sửa nhỏ.

- **Proposed:** chưa duyệt văn bản quyết định.
- **Accepted:** Project Lead đã duyệt; ghi ngày và evidence phê duyệt.
- **Superseded:** đã có ADR thay thế được duyệt; liên kết hai chiều và giữ lý do cũ.

Không tự bịa benchmark, phương án từng được cân nhắc hoặc lý do lựa chọn của người dùng. Phân tích của tác giả phải được ghi rõ là lập luận để review.

## Ghi nhận quyết định trước khi hoàn thiện ADR

- [Policy framework](policy-framework-decisions.md): các quyết định đã xác nhận trong hội thoại; chưa phải bộ policy hoàn chỉnh. Ưu tiên thiết kế framework, tạm hoãn edge case và role matrix. Bổ sung 02/10/2026 (Q1): citation vẫn sai sau một lượt sửa → run `succeeded` với kết quả một phần (bỏ claim sai, kèm limitation, `model_output_invalid`), thay quy tắc T08 19/09 "vẫn sai thì run `failed`".
- [Addendum — policy cho tool connector](policy-framework-tool-addendum-draft.md): đi kèm [ADR 011](011-tool-platform-and-connector-framework.md). Đã chốt 25/09/2026: `tool.execute` trên `tool:<tool_id>` (P-A1), binding sinh grant agent (P-A3), credential `env:` một bộ mỗi deployment, OBO sau SSO (P-A5), ghi ra ngoài qua effect (P-A6). Còn draft: P-A2, `web.read` (P-A4), egress (P-A7), audit `tool_call` (P-A8).
- [Hero flow GSM tuần 1](week1-gsm-demo-reminders.md): flow đã chọn, fixture, phân chia SharePoint/KB, điểm dừng và câu hỏi cần raise trước khi làm dataset/prompt/eval.


## Quyết định tuần 1 hiện hành — 19/09/2026

- [ADR 004 — Đồng bộ contract](004-week1-contract-alignment.md): Accepted về hướng theo yêu cầu Project Lead cập nhật và approve PR #6; queue/config, SSE/outbox/replay, handoff status, caller/recipient scope, full approval payload và schema export.
- [P01/P03/P04/P06 ngày 18/09](p01-p03-p04-p06-decisions.md): bản người dùng cung cấp được giữ nguyên; ADR 004 và Spec 002–007 là bản đồng bộ tiếp theo. Đoạn nói giữ nguyên spec trong bản lưu không áp dụng cho lần cập nhật được yêu cầu ngày 19/09.
- [ADR 005 — Persistence và RAG stack](005-persistence-and-rag-stack.md): Accepted 19/09; psycopg 3, SQLAlchemy Core, Alembic, SKIP LOCKED, pgvector, pin OpenAI snapshot. Tên model, parser/format, setup còn mở.
- [ADR 006 — UI stack frontend](006-frontend-ui-stack.md): Accepted 20/09 khi duyệt PR #7; Tailwind 3, lucide, i18next, recharts, version pin cố định. Router vẫn chưa chọn.
- Các phần chưa chọn vẫn ở todo T01–T10/P01.6; việc duyệt hướng không tự duyệt physical schema/matrix/parameter hay thay team-lead review.

- [ADR 007 — Config runtime/demo](007-runtime-demo-config.md): T08 qua environment, T04 demo users/grants; T05 và T01/T02 vẫn pending.
- [ADR 008 — Google thay SharePoint làm demo source](008-google-workspace-demo-source.md): Accepted 21/09; Drive/Docs làm KB, Sheets làm bảng số liệu, supersede ADR 002, F22 đổi chủ thể, `SourceRef.provider` thêm `"google"`. Scope OAuth, giá trị T06, cách xử lý lệch quyền và hạn 7 ngày của refresh token còn mở; F23 pause.
