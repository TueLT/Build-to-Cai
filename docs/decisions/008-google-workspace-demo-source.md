# ADR 008 — Google Drive/Docs/Sheets thay SharePoint làm demo source

- Trạng thái: Proposed — chờ Project Lead duyệt
- Ngày soạn: 21/09/2026
- Decision owner: Project Lead
- Quyết định trong hội thoại: đã xác nhận hướng Google thay SharePoint; văn bản này chưa được duyệt
- Người/ngày phê duyệt: chưa có
- Spec liên quan: [002](../specs/002-gsm-week1.md), [006](../specs/006-demo-data.md), [ADR 002](002-sharepoint-rag.md), [ADR 005](005-persistence-and-rag-stack.md), [todo T05/T06](../../todo.md)
- Runbook kèm theo: [Google Workspace setup](../guides/google-workspace-setup.md)

## Bối cảnh

[ADR 002](002-sharepoint-rag.md) chọn SharePoint làm demo source của RAG; [Spec 006 §6](../specs/006-demo-data.md) liệt kê "SharePoint tenant/site/library, source allowlist, demo users, auth/token/consent/grant" là hạng mục DEVOPS + BE phải chuẩn bị, và [todo T05](../../todo.md) vẫn mở. Acceptance A03 ([Spec 002](../specs/002-gsm-week1.md) dòng 52) yêu cầu "Fetch SharePoint và ingest/embed/retrieve KB thật trên fixture", nên A03 đang bị chặn bởi T05.

Chặn thực tế: tạo tenant Microsoft 365 (kể cả bản dùng thử để có SharePoint/Teams) đòi mã số thuế doanh nghiệp và phương thức thanh toán. Dự án không có pháp nhân để cung cấp hai thứ đó, nên T05 không thể mở khóa bằng đường Microsoft trong tuần 1.

Hiện tại nhánh số liệu và nhánh KB đều chạy trên fixture: `FixtureMetricsPort` và `FixtureKnowledgePort` (`backend/integrations/fixtures.py:45` và `:125`) được cắm trong `build_worker` tại `backend/harness/coordination/runner.py:100-101`. Docstring `backend/integrations/fixtures.py:1-6` đã ghi rõ fixture "**Không thay thế real connector trong acceptance A03**".

Phần còn mở trước ADR này: T06 (parser, file format, chunking, tên embedding model) và T05 (tài khoản/nguồn thật, scope/consent/grant).

## Phương án

Chưa có thử nghiệm thực tế trên bất kỳ project Google nào. Phần dưới là phân tích của người soạn cộng với tra cứu tài liệu nhà cung cấp, không phải kết quả đo hay kết quả chạy.

| Phương án | Kết quả xem xét |
| --- | --- |
| Tiếp tục Microsoft 365 + SharePoint | Tắc: tenant đòi mã số thuế doanh nghiệp và phương thức thanh toán; dự án không có pháp nhân. Không có đường đi trong tuần 1 |
| Tenant Microsoft Entra ID miễn phí (chỉ directory) | Có SSO/OIDC nhưng **không** kèm SharePoint hay Teams; không giải quyết được nguồn dữ liệu của F19/F22, chỉ giải quyết một phần F24 |
| Google Drive/Docs/Sheets bằng tài khoản Gmail miễn phí | Chạy được không cần pháp nhân và không cần trả tiền; OAuth consent screen giữ ở chế độ Testing thì không phải qua Google verification ([nguồn](https://support.google.com/cloud/answer/13464323), kiểm 21/09/2026) |
| Google Chat làm gateway thay Teams | Loại khỏi tuần 1: build Chat app **bắt buộc** tài khoản Google Workspace, Gmail thường báo "Google Chat API is only available to Google Workspace users" ([nguồn](https://developers.google.com/workspace/chat/configure-chat-api), kiểm 21/09/2026) |

## Quyết định

### 1. Đổi demo source sang Google

| Vai trò trong demo | Trước (ADR 002) | Sau ADR này |
| --- | --- | --- |
| KB cho RAG (định nghĩa, quy trình, bản tin) | SharePoint document library | Google Drive folder + Google Docs |
| Bảng số liệu | SharePoint list/file trong site | Google Sheets |
| SSO | Microsoft Entra (F24) | Sign in with Google (OIDC) |
| Gateway chat (F23) | Microsoft Teams | **PAUSE** — ngoài scope tuần 1 |

ADR này **đề xuất supersede [ADR 002](002-sharepoint-rag.md)**. Trạng thái của ADR 002 không được đổi trong file của nó ở bước này; việc cập nhật tài liệu cũ chỉ làm sau khi ADR 008 được duyệt, theo [Document review](../document-review.md).

### 2. F22 đổi chủ thể — cần Project Lead duyệt riêng

F22 trong [roadmap](../../roadmap.md) dòng 77 và [scope](../scope.md) mục "F22 — SharePoint connector thật" định nghĩa connector theo đúng tên nhà cung cấp. Đổi sang Google không phải chỉnh sửa biên tập mà là **thay đổi scope của một feature đã liệt kê**: chủ thể của F22 trở thành "Google Drive/Docs/Sheets connector thật". Đây là điểm cần Project Lead duyệt tường minh, không được suy ra từ việc ADR này tồn tại.

Không đổi: yêu cầu "real connector, không fake adapter" trong acceptance vẫn giữ nguyên; tài liệu demo vẫn là tài liệu tổng hợp, không phải dữ liệu công ty thật.

### 3. Triển khai hai giai đoạn (phương án C)

**Giai đoạn 1 — adapter Google gắn thẳng vào port hiện có.** Không đổi chữ ký `KnowledgePort.retrieve_evidence` / `MetricsPort.read_metrics` (`backend/harness/runtime/ports.py:23-32`).

| Thành phần đề xuất thêm | Thay cho |
| --- | --- |
| `backend/integrations/google_auth.py` — nạp client credential + refresh token của tài khoản ingestion từ env, đổi lấy access token | (mới) |
| `backend/integrations/google_sheets.py` — `GoogleSheetsMetricsPort` (đọc `spreadsheets.values.get`, parse/validate, tính theo `MetricDefinition`) | `FixtureMetricsPort` (`backend/integrations/fixtures.py:45`) |
| `backend/integrations/google_drive.py` — `GoogleDriveKnowledgePort` + ingestion (liệt kê folder qua `files.list`, export Docs qua `files.export`, chunk/embed/index) | `FixtureKnowledgePort` (`backend/integrations/fixtures.py:125`) |

Chỗ cắm duy nhất phải sửa: `backend/harness/coordination/runner.py:100-101` trong `build_worker`, cùng import ở `runner.py:26`. `access_check`/`ScopeGuard.permits` giữ nguyên chữ ký `AccessCheck` (`backend/integrations/fixtures.py:42`) để adapter mới dùng lại đúng cơ chế kiểm quyền.

**Một thay đổi contract nhỏ vẫn bắt buộc, không né được:** `SourceRef.provider` hiện là `Literal["sharepoint", "fixture"]` (`backend/harness/runtime/types.py:23`), và `_Model` đặt `extra="forbid"` (`types.py:14`). Adapter Google phải thêm giá trị `"google"` (hoặc tách `"google_drive"`/`"google_sheets"`) vào Literal đó, kéo theo sửa [Spec 006 §2](../specs/006-demo-data.md) dòng mô tả `SourceRef`. Đây là điểm cần duyệt trước khi viết code, không phải chi tiết implementation.

**Giai đoạn 2 — MCP server bọc lên. CHƯA ĐƯỢC DUYỆT, cần ADR riêng.** Ghi ở đây chỉ để nói rõ giai đoạn 1 không khóa đường đi:

- `ToolRequestOutcome.tool` hiện là `Literal["read_metrics", "retrieve_evidence"]` (`backend/harness/runtime/types.py:183`) với validator `_query_matches_tool` (`types.py:187-193`) ràng buộc đúng hai tool. Để model gọi tool do MCP server công bố, Literal này phải mở và validator phải đổi.
- Kéo theo: catalog/version tool, permitted action và credential lifecycle của F21 ([scope](../scope.md) mục F21) — đều ở nhóm còn mở Q05/Q07/Q09.
- ADR này **không** quyết định giai đoạn 2. Không được bắt đầu MCP server dựa trên đoạn này.

### 4. Danh tính đọc dữ liệu và kiểm quyền

| Lớp | Quyết định |
| --- | --- |
| Đọc dữ liệu từ Google | Một tài khoản ingestion riêng, được share thư mục Drive ở quyền read-only. App giữ refresh token của tài khoản đó trong `.env` |
| Kiểm quyền lúc retrieval | **Giữ nguyên mô hình hiện tại**: requester ∩ agent ∩ task, enforce bằng access mapping trong cAI (`configs/policies/org-cai-demo.json`, `ScopeGuard.permits`) |
| Policy framework | Không đổi. [Policy decisions](policy-framework-decisions.md) giữ nguyên: quyền giới hạn bởi requester hiện tại/agent/task, kiểm access trước context |

Tài khoản ingestion **không** đại diện quyền người hỏi — giống hệt vấn đề app-only của Microsoft Graph đã ghi ở [Spec 006 §4](../specs/006-demo-data.md).

**Điểm yếu phải nói thẳng:** access mapping trong cAI chỉ là *bản sao* của quyền bên Google. Nếu quyền share trên Drive bị đổi hoặc thu hồi mà mapping chưa cập nhật, cAI sẽ tiếp tục phục vụ chunk đã index cho người đáng lẽ không còn quyền đọc. Đây là lỗ hổng thật, không phải rủi ro lý thuyết, và nó mâu thuẫn với yêu cầu "permission change/delete phải ảnh hưởng retrieval" ở [scope F19](../scope.md).

Cách xử lý đề xuất (chưa chốt, xem phần còn mở):

1. Đồng bộ lại mapping từ `permissions.list` của Drive mỗi lần ingest, ghi `access_ref` theo kết quả đồng bộ.
2. Gắn TTL cho mapping; quá TTL thì retrieval trả `limitations` "chưa xác minh permission freshness" thay vì trả nội dung — khớp [Spec 006 §4](../specs/006-demo-data.md) ("Nếu chưa chứng minh permission freshness, báo limitation và chặn dữ liệu không xác minh được").
3. Kiểm lại quyền tại thời điểm đọc chứ không chỉ tại thời điểm index.

Tuần 1 corpus nhỏ và cố định nên (1) + (2) là đủ để demo; (3) là chi phí một round-trip mỗi lần retrieval, cần Project Lead cân.

### 5. OAuth consent screen ở chế độ Testing

Consent screen giữ **Testing**, thêm 3 tài khoản Gmail làm test user. Không xin Google verification.

Hệ quả đã tra cứu (kiểm 21/09/2026):

| Sự kiện | Nguồn |
| --- | --- |
| Testing giới hạn **100 test user** và không phải qua verification | [Audience](https://support.google.com/cloud/answer/15549945), [OAuth verification FAQ](https://support.google.com/cloud/answer/13464323) — "Apps in development/testing/staging mode are not subject to verification" |
| `drive.readonly` là **restricted scope**; app chưa verified thì test user thấy màn "unverified app" trước màn consent | [Drive API scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth), [restricted scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification) |
| **Refresh token của app ở Testing hết hạn sau 7 ngày** khi app xin offline access với scope ngoài `openid email profile` | [OAuth 2.0](https://developers.google.com/identity/protocols/oauth2), [Audience](https://support.google.com/cloud/answer/15549945) |
| `openid email profile` không nhạy cảm, không dính cảnh báo và không dính hạn 7 ngày | cùng hai nguồn trên |

Mục thứ ba là **rủi ro vận hành lớn nhất của phương án này** và chưa có trong bất kỳ tài liệu nào của repo: refresh token của tài khoản ingestion sẽ chết sau 7 ngày, phải cấp lại thủ công. Với demo tuần 1 thì chấp nhận được, nhưng runbook phải nêu và người vận hành phải biết trước buổi demo. Nếu demo lùi quá 7 ngày kể từ lần cấp token, phải chạy lại luồng consent.

### 6. Giá trị T06 — ĐỀ XUẤT, chưa chốt

Phần này là **đề xuất chờ Project Lead/AI duyệt**, không phải quyết định của ADR này. [ADR 005](005-persistence-and-rag-stack.md) đã chốt pgvector và nguyên tắc pin snapshot ID + dimension trong config manifest; phần dưới điền vào chỗ trống đó.

| Hạng mục | Giá trị đề xuất | Căn cứ |
| --- | --- | --- |
| Parser Google Docs | Drive `files.export` với `mimeType=text/markdown`; fallback `text/plain` | `text/markdown` có trong danh sách export của Docs ([export formats](https://developers.google.com/workspace/drive/api/guides/ref-export-formats), kiểm 21/09/2026). Markdown giữ heading để chunk theo mục |
| Giới hạn | Nội dung export tối đa **10 MB**/file | [files.export](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/export) |
| Parser Google Sheets | `spreadsheets.values.get` với `majorDimension=ROWS`, `valueRenderOption=UNFORMATTED_VALUE` | [values.get](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/get). Không export CSV rồi parse, để tránh lệ thuộc locale định dạng số |
| Chunking | Theo heading của Markdown, mỗi chunk ~800 token, overlap ~100 token; không chunk bảng số liệu | Corpus tuần 1 là 3 tài liệu ngắn (`configs/fixtures/knowledge.json`), heading-aware đủ. [Spec 006 §1](../specs/006-demo-data.md) đã cấm đưa bảng số liệu vào vector search |
| Embedding model | OpenAI `text-embedding-3-small` | Đề xuất; ADR 005 yêu cầu pin snapshot ID, AI team điền tên chính xác |
| Dimension | 1536 | Phải khớp cột `vector(n)` của pgvector |
| Nơi pin | `configs/models.json`, key `embeddings` (hiện là `{}`) + `embedding_config_version` trên mỗi `Chunk` theo [Spec 006 §2](../specs/006-demo-data.md) | `configs/models.json` đã có chỗ trống sẵn |

**Hệ quả nếu đổi sau:** đổi embedding model, dimension, parser hay chiến lược chunking đều làm chunk cũ không so sánh được với query mới → **phải reindex toàn bộ corpus và tạo `index_generation` mới**. Vì vậy các giá trị này cần chốt *trước* khi viết ingestion, không phải sau.

### 7. F23 — PAUSE

F23 (gateway chat) ngoài scope tuần 1. Ghi nhận hai ứng viên chưa chọn: **Slack** và **Zalo**. Chưa nghiên cứu sâu, chưa so sánh.

Lưu ý một dòng: Zalo Official Account có thể đòi giấy phép kinh doanh — **chưa kiểm chứng**, không dùng làm căn cứ loại trừ.

## Lý do và hệ quả

### Lý do

- Lý do do người dùng xác nhận: không có pháp nhân để tạo tenant Microsoft 365; Google chạy được bằng tài khoản Gmail miễn phí. Google thay thế hoàn toàn SharePoint làm demo source.
- Lập luận của người soạn để review: đổi sang Google mở khóa A03 bằng real connector thật thay vì kéo dài fixture, mà không phải đổi contract port — chi phí đổi tập trung ở lớp adapter và tài liệu, không lan vào graph/runtime.

### Đánh đổi

| Mất | Thay bằng |
| --- | --- |
| `Sites.Selected` của Microsoft Graph (cấp quyền app cho đúng một site) | Cơ chế share file/folder của Drive: chỉ share đúng thư mục demo cho tài khoản ingestion, quyền Viewer. Ranh giới nguồn do *share* quyết định, không do scope quyết định |
| Delegated permission của Graph (token mang quyền người hỏi) | Không có tương đương. Tài khoản ingestion đọc bằng quyền của chính nó; quyền người hỏi hoàn toàn do access mapping trong cAI. Đây chính là điểm yếu ở §4 |
| Token dài hạn | Refresh token hết hạn 7 ngày ở chế độ Testing |

Scope `drive.readonly` cấp quyền đọc **toàn bộ** Drive của tài khoản ingestion, không chỉ thư mục demo. Vì vậy tài khoản ingestion phải là tài khoản trống, chỉ dùng cho việc này — bản thân scope không giới hạn được phạm vi, chỉ việc tài khoản đó không có gì khác mới giới hạn được.

### Tài liệu phải sửa sau khi ADR này được duyệt

Chỉ liệt kê; **không sửa trong phạm vi ADR này**, theo [Document review](../document-review.md).

| File | Mục cần sửa |
| --- | --- |
| `docs/decisions/002-sharepoint-rag.md` | Trạng thái → Superseded, liên kết hai chiều |
| `docs/decisions/README.md` | Bảng danh mục ADR; thêm dòng ADR 008 |
| `roadmap.md` | F19 (dòng 74), F22 (dòng 77), F23 (dòng 78), F24 (dòng 79), bảng nhóm dòng 119 |
| `docs/scope.md` | F19 "Kiểm chứng đề xuất", F22 toàn mục, F23 toàn mục, F24 |
| `docs/specs/006-demo-data.md` | §1 bảng input, §2 dòng `SourceRef` và đoạn `locator`, §4 đoạn Microsoft Graph (dòng 51), §6 hàng môi trường, §7 đường dẫn `tests/fixtures/sharepoint/` |
| `docs/specs/002-gsm-week1.md` | A03 (dòng 52) |
| `docs/module-contracts.md` | Dòng 16 (Teams gateway), dòng 63 (Entra claims validation), dòng 69, dòng 113 |
| `todo.md` | T05 (dòng 112), T06 (dòng 113) |
| `backend/harness/runtime/types.py` | `SourceRef.provider` Literal (dòng 23) |
| `backend/integrations/fixtures.py` | Docstring dòng 1 nhắc "chờ SharePoint thật (T05)" |
| `configs/policies/org-cai-demo.json` | `principal_id: "agent-sharepoint-specialist"` (dòng 105) thành tên không gắn nhà cung cấp |
| `docs/architecture.md`, `docs/domain-model.md`, `docs/repository-layout.md`, `docs/development.md`, `docs/testing.md`, `README.md`, `AGENTS.md` | Có nhắc SharePoint; cần rà từng chỗ |

### Acceptance

A03 ([Spec 002](../specs/002-gsm-week1.md) dòng 52) được **mở khóa** khi ADR này được duyệt và T05/T06 có giá trị chốt: fetch thật từ Google + ingest/embed/retrieve thật trở thành khả thi mà không cần pháp nhân.

**A03 chưa đạt.** Chưa có dòng code adapter nào, chưa có project Google nào được tạo, chưa chạy thử bất kỳ lệnh nào. Runbook kèm theo cũng chưa được chạy.

## Phạm vi còn mở

| Câu hỏi | Ai quyết |
| --- | --- |
| Duyệt đổi chủ thể F22 (SharePoint → Google) | Project Lead |
| Duyệt supersede ADR 002 | Project Lead |
| Mở `SourceRef.provider` thêm giá trị `"google"` | Project Lead (thay đổi contract, Spec 006 §2) |
| Chốt scope: `drive.readonly` (restricted) hay tổ hợp hẹp hơn | Project Lead + DEVOPS; xem đánh đổi trong [runbook](../guides/google-workspace-setup.md) |
| Chốt giá trị T06 (parser, chunking, embedding model, dimension) | AI + Project Lead |
| Chọn cách xử lý lệch quyền: đồng bộ lại / TTL / kiểm lại lúc đọc | Project Lead (ảnh hưởng chi phí retrieval) |
| Chấp nhận refresh token 7 ngày, hay tìm đường khác | Project Lead + DEVOPS |
| Thêm principal thứ ba (tài khoản bị từ chối) vào `configs/policies/org-cai-demo.json` | Project Lead; là task riêng |
| Giai đoạn 2 MCP server, mở `ToolRequestOutcome.tool` | ADR riêng, chưa soạn |
| F23: Slack hay Zalo | Chưa đến lúc quyết; F23 đang PAUSE |
| Sign in with Google (OIDC) cho F24: client type, mapping external subject → principal nội bộ, session/offboard | T05 + [scope F24](../scope.md); ADR này chỉ chọn nhà cung cấp, không chốt mapping |

## Quan hệ với quyết định khác

- Đề xuất supersede [ADR 002](002-sharepoint-rag.md). Chỉ đánh dấu Superseded sau khi ADR 008 được duyệt.
- Giữ nguyên [ADR 005](005-persistence-and-rag-stack.md) (pgvector, pin snapshot); ADR này điền đề xuất cho phần T06 mà ADR 005 để mở.
- Giữ nguyên [ADR 004](004-week1-contract-alignment.md) và [policy framework](policy-framework-decisions.md): không đổi queue/SSE/handoff, không đổi mô hình requester ∩ agent ∩ task.
- Không quyết định gì về giai đoạn 2 (MCP). Cần ADR riêng.
