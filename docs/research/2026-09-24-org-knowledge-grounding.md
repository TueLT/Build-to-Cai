# Grounding agent vào tri thức tổ chức: khảo sát các nền tảng

| Mục | Nội dung |
| --- | --- |
| Ngày | 2026-09-24 (mọi nguồn truy cập ngày 2026-09-24) |
| Phạm vi | Microsoft 365 Copilot / Copilot Studio; OpenAI (ChatGPT Business/Enterprise, Responses API, Agents SDK); Anthropic (Claude Projects, connectors, MCP, Contextual Retrieval); Google (Gemini Enterprise, Agent Search/RAG Engine); Amazon (Bedrock Knowledge Bases/Agents, Amazon Q Business); Glean; Salesforce Agentforce/Data 360; LangGraph/LangChain |
| Ngoài phạm vi | CrewAI, Microsoft AutoGen / Agent Framework, Dify — bỏ theo yêu cầu thu hẹp phạm vi, không được khảo sát |
| Phương pháp | Chỉ dùng nguồn chính: docs chính thức, help center, engineering blog của chính vendor, spec. Câu nào không đọc được toàn văn nguồn chính được đánh dấu "chưa xác minh từ nguồn chính" |
| Trạng thái | **Tài liệu nghiên cứu — không phải quyết định.** Không thay ADR, spec hay roadmap |

Lưu ý đọc: sản phẩm thay đổi rất nhanh. Nhiều tên gọi đã đổi trong 12 tháng qua (xem [mục đổi tên/deprecation](#lưu-ý-đổi-tên-và-deprecation)). Một số trang help (help.openai.com, help.salesforce.com, developer.salesforce.com) chặn fetch tự động nên được đọc qua trình duyệt; nội dung đã đọc là bản hiển thị ngày 2026-09-24.

## Tóm tắt

- **Hai cơ chế nối nguồn tồn tại song song: sync vào index hoặc gọi live (federated).** Microsoft chia connector thành synced (index vào Graph) và federated (gọi live qua MCP) ([ms-conn]). Gemini Enterprise cho chọn ingestion hoặc federation cho từng nguồn ([g-conn]). Glean có indexed, live và hybrid ([glean-conn]). ChatGPT tách admin-managed sync khỏi live app connection ([oai-sync]). Index cho chất lượng tìm kiếm tốt hơn. Federation không phải lưu bản sao và dữ liệu luôn mới, nhưng Google ghi rõ chất lượng tìm kiếm có thể giảm ([g-conn]).
- **Sản phẩm enterprise search đều lọc kết quả theo ACL của hệ thống nguồn tại thời điểm query.** Gồm M365 semantic index ([ms-si]), Copilot connectors với ACL trên từng item ([ms-items]), Gemini Enterprise `acl_info` + identity sync ([g-acl]), Q Business User Store ([q-conn]), Bedrock Managed KB ([b-acl]), Glean ([glean-conn]) và ChatGPT sync ([oai-sync]). Các primitive cho developer thì không làm việc này: OpenAI vector store, RAG Engine và LangChain chỉ cấp quyền theo store/corpus, còn kiểm quyền là việc của ứng dụng.
- **ACL sync có độ trễ, nên các nền tảng mạnh nhất thêm lớp kiểm quyền live.** Bedrock lọc trước bằng ACL đã crawl rồi gọi nguồn để xác minh real-time từng tài liệu trả về, và fail-closed khi lỗi ([b-acl]). Copilot Studio vẫn lưu chunk trong Dataverse nhưng kiểm quyền live với nguồn cho mỗi query ([cs-unstr]). AWS cũng cảnh báo rằng lọc theo ACL không phải là authorization: ứng dụng vẫn phải tự xác thực người dùng ([b-acl]).
- **Hybrid (vector + keyword) kèm reranking đã thành mặc định.** OpenAI kết hợp embedding và keyword bằng RRF ([oai-ret]). Bedrock có `HYBRID` và managed reranker ([b-cfg], [b-managed]). RAG Engine có ranking API/LLM reranker ([g-rerank]), Data 360 có hybrid index ([sf-hybrid]), M365 index cả lexical lẫn semantic ([ms-si]). Anthropic đo được: contextual embeddings + contextual BM25 + rerank giảm 67% lỗi truy xuất top-20 ([a-cr]).
- **Retrieval dạng agentic đang thành tính năng có sẵn.** Ví dụ: query decomposition và agentic retrieval nhiều bước trên nhiều KB của Bedrock ([b-kb], [b-cfg]), query rewriting của OpenAI ([oai-ret]), tool "project knowledge search" của Claude Projects ([a-rag]), graph agentic RAG của LangGraph (grade → rewrite → retrieve lại) ([lg-arag]). Với corpus nhỏ, đưa toàn bộ tài liệu vào context vẫn là lựa chọn hợp lệ: Anthropic khuyên làm vậy khi dưới khoảng 200k token ([a-cr]), và Claude Projects chỉ chuyển sang RAG khi gần chạm giới hạn context ([a-rag]).
- **Gán nguồn riêng cho từng agent là cấu hình hạng nhất.** Declarative agent khai báo URL SharePoint và `connection_id` ([ms-da]). Bedrock gắn KB kèm mô tả "khi nào dùng" ([b-agentkb]). Glean agent chỉ dùng nguồn được chỉ định ([glean-ks]). Ở Glean, policy của agent chỉ được thu hẹp quyền nguồn, không bao giờ mở rộng ([glean-policy]).
- **Citation có cấu trúc là chuẩn, và một số nơi còn chặn hoặc chấm điểm câu trả lời không có nguồn.** Copilot Studio có thể giữ lại câu trả lời thiếu citation ([cs-knowledge]). Google có check grounding API chấm support score cho từng claim ([g-check]). OpenAI trả `file_citation` ([oai-fs]), Anthropic có `search_result` block ([a-sr]).
- **Số liệu và bảng đi qua tool (SQL hoặc code), không qua RAG văn bản.** Ví dụ: Bedrock chuyển câu hỏi thành SQL ([b-struct]), Copilot Studio dùng code interpreter cho Excel/CSV vì "semantic search has limitations for cell indexing" ([cs-ci]), LangChain có SQL agent ([lc-sql]).

## Bảng so sánh

Ký hiệu: "—" = không tìm thấy trong nguồn chính đã đọc (không có nghĩa là không tồn tại).

| Nền tảng | Retrieval | Permissions | Freshness | Scoping theo agent | Citations | Structured data |
| --- | --- | --- | --- | --- | --- | --- |
| **M365 Copilot / Copilot Studio** | Index lexical + semantic (vector) trên Graph ([ms-si]); federated connector gọi live qua MCP ([ms-conn]); file upload vào Dataverse = vector ([cs-unstr]) | Trim theo quyền user; connector item mang ACL grant/deny ([ms-si], [ms-items]); Dataverse copy vẫn check quyền live ([cs-unstr]) | Nội dung SharePoint mới index hằng ngày, cập nhật index ngay ([ms-si]); connector crawl full/incremental, event-based hoặc theo lịch ([ms-items]); file upload sync 4–6h ([cs-unstr]) | Manifest: `items_by_url`, `connection_id`, KQL filter ([ms-da]); knowledge riêng theo agent ([cs-knowledge]) | Citation trong câu; tùy chọn chặn câu trả lời thiếu citation ([cs-knowledge]) | Code interpreter cho Excel/CSV (preview) ([cs-ci]); Dataverse tables ([ms-da]) |
| **OpenAI** | `file_search`: semantic + keyword, hybrid RRF, ranker, query rewrite, attribute filter ([oai-fs], [oai-ret]); connector live qua MCP ([oai-mcp]) | API: theo vector store, không ACL nguồn ([oai-ret]); ChatGPT sync/Company Knowledge theo quyền nguồn ([oai-sync], [oai-ck]) | Upload thủ công; expiration policy ([oai-ret]); ChatGPT sync: "can take time" ([oai-sync]) | `vector_store_ids` cho mỗi tool/agent ([oai-sdk]); admin chọn source scope ([oai-sync]) | `file_citation` (file_id, filename, index) ([oai-fs]) | CSV/XLSX qua code interpreter ([oai-ci]); không có trong danh sách file_search ([oai-fs]) |
| **Anthropic** | Projects: full context, tự chuyển sang RAG search tool khi lớn ([a-rag]); connectors live qua MCP ([a-mcp-conn]); Contextual Retrieval (hướng dẫn kỹ thuật) ([a-cr]) | Connectors theo quyền OAuth của user ([a-gws], [a-mcp-conn]) | Google Docs trong project "live sync" ([a-gdrive]) | Knowledge theo từng Project ([a-rag]); owner bật connector theo org ([a-mcp-conn]) | Citation có link nguồn ([a-gws]); `search_result` block cho RAG tự xây ([a-sr]) | — (Sheets không hỗ trợ trong Drive integration ([a-gdrive])) |
| **Google** | Agent Search = semantic + keyword ([g-apis]); RAG Engine: dense, hybrid (Weaviate), reranker ([g-rag], [g-weav], [g-rerank]); federation hoặc ingestion ([g-conn]) | Gemini Enterprise: ACL + identity sync, lọc theo IdP ([g-acl], [g-conn]); RAG Engine: — | Full sync (có xóa) và incremental (không xóa) ([g-conn]) | Corpus trong RAG Engine ([g-rag]); binding agent ↔ data store: — | Check grounding: support score + citation theo claim ([g-check]) | Kết nối BigQuery ([g-apis]); agent phân tích số liệu: chưa xác minh |
| **Amazon** | Bedrock KB: semantic/hybrid, reranker, query decomposition; Managed KB agentic multi-hop ([b-cfg], [b-kb]); GraphRAG Neptune ([b-kb]) | Managed KB: lọc trước theo ACL + xác minh real-time, fail-closed ([b-acl]); Q Business: ACL + User Store ([q-conn]) | Sync incremental có xóa; lịch on-demand/ngày/tuần/tháng ([b-sync]); Q: nhiều sync mode, cron ([q-conn]) | `AssociateAgentKnowledgeBase` + mô tả khi nào dùng ([b-agentkb]) | Citation trong RetrieveAndGenerate ([b-kb], [b-cfg]); Q: snippet + URL ([q-cite]) | NL→SQL với structured store (`GenerateQuery`) ([b-struct]) |
| **Glean** | Indexed, live, hybrid ([glean-conn]); hybrid vector + keyword + cá nhân hóa ([glean-blog]); Knowledge Graph ([glean-kg]) | Lọc theo quyền nguồn đã sync ([glean-conn]); agent policy chỉ thu hẹp quyền ([glean-policy]) | Crawl incremental, đôi khi webhook/push ([glean-conn]) | Agent chỉ dùng connectors/containers/documents được chỉ định ([glean-ks]) | Chỉ gián tiếp ([glean-access]) | — |
| **Salesforce Agentforce / Data 360** | Search index vector hoặc hybrid; retriever ([sf-dc], [sf-hybrid], [sf-web]) | Service agent chạy bằng "agent user" riêng ([sf-agentuser]); ACL nguồn cho unstructured: chưa xác minh | — | Data Library/retriever gắn vào agent ([sf-dl], [sf-web]) | "Citation Settings" trên retriever ([sf-web]) | DMO/UDMO; cách agent trả lời số liệu: chưa xác minh |
| **LangGraph/LangChain** | Primitives: loader/splitter/embedding/vector store/retriever; 2-step, agentic, hybrid RAG ([lc-ret]); EnsembleRetriever RRF ([lc-ens]) | Không có sẵn; app tự lo | Indexing API + RecordManager, cleanup incremental/full/scoped_full ([lc-idx]) | Qua việc bind retriever tool cho từng agent ([lg-arag]) | Không chuẩn hóa | SQL agent; khuyến cáo quyền DB tối thiểu ([lc-sql]) |

## Chi tiết từng nền tảng

### Microsoft 365 Copilot / Copilot Studio

- **Retrieval.** Semantic index được dựng từ nội dung trong Microsoft Graph và "search through billions of vectors" ([ms-si]). Nó chạy song song với truy vấn lexical, và Graph còn dùng tín hiệu cá nhân hóa ("personalization and social matching") ([ms-si]). Khi user đính kèm một thư viện SharePoint, column metadata được dùng để ràng buộc và xếp hạng kết quả ([ms-si]). Copilot Studio có hai đường vào SharePoint ([cs-unstr]):
  - **Upload file:** chép file vào Dataverse, chunk và vector-index.
  - **SharePoint connector:** truy vấn thẳng hạ tầng SharePoint search, real-time.
- **Connectors.** Microsoft Graph connectors đã đổi tên thành "Microsoft 365 Copilot connectors" ([ms-items]), và giờ chia làm hai loại ([ms-conn]):
  - **Synced:** index vào Graph.
  - **Federated:** "Use a Model Context Protocol (MCP) model to fetch data in real time, without indexing content" ([ms-conn]).
- **Permissions.**
  - Semantic index "only surfaces the results to a user if the user already has access to the content" ([ms-si]).
  - Mỗi `externalItem` mang ACL cho user/group/`Everyone`; `deny` thắng `grant`. Group ngoài Entra được đồng bộ bằng external groups ([ms-items]).
  - Với file upload, Copilot Studio vẫn làm "a live check on the queries to make sure the current user has access" và không lưu quyền cục bộ ([cs-unstr]).
  - Knowledge nguồn SharePoint/Dataverse/connector dùng Entra ID của chính người hỏi ([cs-knowledge]).
- **Freshness.**
  - SharePoint: tài liệu mới ở site có từ 2 người trở lên truy cập được index hằng ngày; tài liệu đã index khi cập nhật thì được index lại ngay ([ms-si]).
  - Connector: incremental hoặc full crawl, event-based hoặc theo lịch; muốn xóa thì gọi `DELETE` item ([ms-items]).
  - Upload vào Dataverse: sync 4–6 giờ một lần, có xử lý nội dung đã bị xóa ở nguồn, không trigger thủ công được ([cs-unstr]).
- **Scoping theo agent.**
  - Declarative agent giới hạn nguồn bằng `items_by_url`/`items_by_sharepoint_ids`, `connections[].connection_id`, KQL `additional_search_terms` và `items_by_container_url`. Nếu bỏ trống thì agent thấy toàn bộ tenant ([ms-da]). Schema mới nhất là 1.8; tài liệu này đọc bản 1.6 ([ms-da]).
  - Copilot Studio: các agent dùng chung một folder SharePoint thì dùng chung một instance index trong Dataverse của môi trường đó ([cs-unstr]).
- **Citations/grounding.** Khi tắt "Allow ungrounded responses", agent chỉ trả lời nếu câu trả lời có in-text citation. Nếu model quên cite, câu trả lời bị giữ lại ([cs-knowledge]).
- **Structured data.** Excel/CSV đi qua code interpreter (preview) để tính toán tất định. Microsoft ghi "Semantic search has limitations for cell indexing" ([cs-ci]). Dataverse tables có thể là knowledge ([ms-da]).

### OpenAI

- **Retrieval (API).** `file_search` "retrieve[s] information in a knowledge base of previously uploaded files through semantic and keyword search" ([oai-fs]). Guide retrieval bổ sung các chi tiết sau ([oai-ret]):
  - Query rewriting.
  - `ranking_options` (ranker, `score_threshold`).
  - Hybrid tinh chỉnh bằng `embedding_weight`/`text_weight` qua reciprocal rank fusion.
  - Attribute filter (tối đa 16 key mỗi file).
  - Chunk mặc định 800 token, overlap 400.
- **Connectors (API).** Responses API có connector do OpenAI duy trì như `connector_googledrive` và `connector_sharepoint`. Đây là MCP wrapper và developer tự cấp OAuth access token ([oai-mcp]).
- **Agents SDK.** `FileSearchTool` nhận `vector_store_ids`, `max_num_results` (1–50), `filters` và `ranking_options`; `HostedMCPTool` đưa tool của MCP server từ xa cho model ([oai-sdk]).
- **Permissions.**
  - API: quyền gắn theo vector store. Guide retrieval không mô tả cơ chế ACL theo người dùng ([oai-ret]).
  - ChatGPT admin-managed sync "does not grant members access to content they cannot view in the underlying provider"; admin còn có thể thu hẹp source scope ([oai-sync]).
  - Company Knowledge "respects permissions in the connected source" ([oai-ck]).
- **Freshness.** Vector store dùng expiration policy để tự xóa file ([oai-ret]). Với ChatGPT sync: "New content and permission changes can also take time to appear after the source refreshes" — không có con số cụ thể ([oai-sync]).
- **Scoping.** Mỗi agent/tool chỉ định `vector_store_ids` riêng ([oai-sdk]). Company Knowledge tự "discovers the knowledge sources available to you when it runs" ([oai-ck]).
- **Citations.** Annotation `file_citation` gồm `file_id`, `filename` và `index`. Muốn lấy kết quả search thô thì phải `include: ["file_search_call.results"]` ([oai-fs]).
- **Structured data.** Code interpreter nhận `.csv`/`.xlsx` ([oai-ci]); hai định dạng này không có trong bảng file type của `file_search` ([oai-fs]).
- **Deprecation.** Assistants API bị tắt ngày 2026-08-26; thay thế là Responses API + Conversations API ([oai-dep]).

### Anthropic

- **Retrieval.** Claude Projects ban đầu nạp toàn bộ knowledge vào context. Khi gần chạm giới hạn context, Projects tự bật RAG: Claude dùng "a project knowledge search tool" và tăng dung lượng "up to 10x". Khi knowledge nhỏ lại dưới ngưỡng, Projects có thể chuyển về in-context ([a-rag]).
- **Contextual Retrieval (engineering post, 2024-09-19).** Kỹ thuật là thêm 50–100 token ngữ cảnh do Claude sinh vào đầu mỗi chunk trước khi embed và trước khi dựng index BM25 ([a-cr]). Tỷ lệ lỗi truy xuất top-20 giảm dần theo từng lớp ([a-cr]):

  | Cấu hình | Giảm lỗi |
  | --- | --- |
  | Contextual embeddings | 35% |
  | + contextual BM25 | 49% |
  | + reranking | 67% |

  Bài viết cũng khuyên đưa cả knowledge base vào prompt nếu nó dưới khoảng 200.000 token ([a-cr]).
- **Connectors / MCP.**
  - Custom connector là remote MCP server. Trên Team/Enterprise chỉ Owner thêm được, sau đó từng user tự kết nối, "This ensures that Claude can only access tools and data that the individual user has access to" ([a-mcp-conn]).
  - Google Workspace connector "mirrors your existing permissions" ([a-gws]).
  - MCP định nghĩa resources, prompts và tools. Spec yêu cầu host lấy consent của user trước khi gọi tool ([mcp-spec]). Phiên bản spec hiện hành là 2026-07-28 ([mcp-ver]).
- **Freshness.** Google Docs thêm vào chat/project "continue syncing with the latest Google Drive version" ([a-gdrive]).
- **Scoping.** Knowledge gắn theo từng Project ([a-rag]). Drive chỉ thêm được vào private project ([a-gws]).
- **Citations.** Connector trả citation có link về bản gốc ([a-gws]). Trên API, block `search_result` (gồm `source`, `title`, `content`) cho Claude cite tài liệu của ứng dụng tự xây như cite web search ([a-sr]).
- **Structured data.** Drive integration không hỗ trợ Google Sheets ([a-gdrive]). Hướng dẫn chuyên cho số liệu dạng bảng: không tìm thấy trong nguồn đã đọc.
- **Chưa xác minh từ nguồn chính.** Kết quả tìm kiếm có nhắc tính năng "Google Docs cataloging" (index toàn org) cho Enterprise, nhưng trang help hiện hành không còn nội dung này ([a-gws]).

### Google (Gemini Enterprise, Agent Search, RAG Engine)

- **Đổi tên.**
  - Agentspace "is now part of Gemini Enterprise" ([g-agentspace]).
  - Vertex AI chuyển thành "Gemini Enterprise Agent Platform": "all Vertex AI services and roadmap evolutions will be delivered exclusively through the Agent Platform" ([g-gap-blog], 2026-04-23).
  - Vertex AI Search nay là "Agent Search" ([g-agentsearch]).
- **Retrieval.**
  - Agent Search là "out-of-the-box semantic & keyword search engine for RAG" ([g-apis]).
  - RAG Engine có pipeline ingestion → chunking → embedding → indexing (corpus) → retrieval → generation ([g-rag]).
  - Hybrid dense + sparse có qua Weaviate ([g-weav]).
  - Có hai reranker: Ranking API (dưới 100 ms) và LLM reranker (1–2 s) ([g-rerank]).
  - RAG Engine hỗ trợ nhiều vector DB: RagManagedDb, Vector Search 2.0, Pinecone, Weaviate… ([g-rag]).
- **Federation và ingestion.** Ingestion "copies data into the Gemini Enterprise index"; federation "directly retrieves information from the specified data source" ([g-conn]). SharePoint connector có cả hai chế độ ([g-sp]).
- **Permissions.**
  - Gemini Enterprise dùng identity provider để xác định người đang tìm và chỉ trả tài liệu người đó truy cập được. Dữ liệu tùy chỉnh mang `acl_info.readers.principals` ([g-acl]).
  - Identity sync ánh xạ user ↔ group ACL ([g-conn]).
  - RAG Engine: không tìm thấy cơ chế ACL theo người dùng trong nguồn đã đọc.
- **Freshness.** Full sync ghi nhận cả xóa; incremental sync "periodically captures entity data that has been added or updated" nhưng không ghi nhận xóa và không sync identity ([g-conn]).
- **Scoping.** Gemini Enterprise app gom "search results, actions, and agents" ([g-concepts]). Cách bind từng agent với data store thì không tìm thấy trong nguồn đã đọc. RAG Engine scope theo corpus ([g-rag]).
- **Citations/grounding.** Check grounding API trả support score 0–1 và citation cho từng claim ([g-check]).
- **Structured data.** Agent Search có connector tới BigQuery ([g-apis]). Agent phân tích số liệu của Gemini Enterprise: chưa xác minh từ nguồn chính.
- **Hạn chế.** us-central1, us-east1 và us-east4 của RAG Engine giờ cần allowlist ([g-rag]).

### Amazon (Bedrock Knowledge Bases/Agents, Q Business)

- **Hai loại KB.** Bedrock KB giờ có hai loại ([b-kb], [b-managed]):
  - **Managed KB:** Bedrock quản lý ingestion, index, embedding và reranking. Có 7 connector (S3, SharePoint, Confluence, Google Drive, OneDrive, Web Crawler, Custom), "Agentic Retrieval supports multi-hop reasoning, decomposes complex queries into sub-queries, retrieves iteratively across multiple knowledge bases", và tích hợp AgentCore Gateway (MCP).
  - **Customer-managed KB:** tự chọn vector store; không có connector bên thứ ba và không có lọc quyền theo tài liệu.
- **Retrieval.** Hybrid là "semantic search" kết hợp "searching through the raw text", chỉ có trên một số vector store. Có metadata filter, implicit filter do model sinh, reranker, và query decomposition ([b-cfg]). GraphRAG chạy trên Neptune Analytics ([b-kb]).
- **Permissions (Managed KB).** Đây là cơ chế mô tả chi tiết nhất trong khảo sát:
  - **Hai giai đoạn:** lọc trước bằng ACL crawl lúc ingest (allow/deny cho user/group), rồi xác minh real-time với nguồn cho SharePoint, OneDrive, Google Drive và Confluence ([b-acl]).
  - **Định danh:** user là email, phải khớp chính xác với nguồn. Group membership chỉ mới bằng lần sync gần nhất ([b-acl]).
  - **Lỗi:** fail-closed ([b-acl]).
  - **Google Drive:** dùng domain-wide delegation, auth type `SERVICE_ACCOUNT` ([b-acl]).
  - **Cảnh báo:** "ACL awareness is not authorization"; ứng dụng phải tự xác thực user và truyền identity đã xác minh ([b-acl]).
- **Freshness.** "Syncing is incremental, so Amazon Bedrock only processes added, modified, or deleted documents since the last sync". Lịch sync: on-demand (mặc định), hằng ngày, tuần hoặc tháng ([b-sync]).
- **Scoping.** KB được gắn vào agent bằng `AssociateAgentKnowledgeBase`. Trường `description` là chỉ dẫn "when and how to query this knowledge base" mà agent đưa vào prompt ([b-agentkb]).
- **Citations.** Bedrock RetrieveAndGenerate trả citation; placeholder `$output_format_instructions$` là bắt buộc để có citation ([b-cfg]). Q Business có citation trong câu gồm title, URL và snippet, kèm danh sách nguồn ([q-cite]).
- **Structured data.** KB nối structured store, dịch câu hỏi sang SQL; `GenerateQuery` trả SQL để dùng riêng ([b-struct]).
- **Q Business.**
  - Crawl ACL (email, group local và federated) vào User Store ([q-conn]).
  - Sync mode: full / new-modified / new-modified-deleted / change log ([q-conn]).
  - Lịch sync: hourly đến cron ([q-conn]).
  - "Document deletion safeguard" bỏ qua pha xóa khi tỷ lệ xóa vượt ngưỡng ([q-conn]).
- **Deprecation.**
  - Q Business "is no longer open to new customers"; AWS khuyên chuyển sang Amazon Quick ([q-avail]). Khi chuyển sang Quick ở chế độ non-IDC thì mất phân quyền theo user/group; workaround của AWS là tách nội dung thành nhiều KB theo vai trò truy cập ([q-avail]).
  - Bedrock Agents nay là "Agents Classic", không nhận khách hàng mới; hướng thay thế là AgentCore ([b-agentkb]).

### Glean

- **Retrieval.** Có ba kiểu truy cập: indexed, live retrieval và hybrid ("indexed results merge with targeted live fetches") ([glean-conn]). Blog vendor (2023) mô tả "combining vector search, traditional keyword search, and advanced personalization into a powerful hybrid search system" ([glean-blog]). Knowledge Graph nối content, people và activity để xếp hạng/cá nhân hóa ([glean-kg]).
- **Permissions.** "Results are filtered to what the current user is allowed to see in the source, according to synced permissions" ([glean-conn]). Agent access policy "can only further restrict what an agent can do, never expand it" ([glean-policy]).
- **Freshness.** "incremental crawls and sometimes webhooks or push APIs" ([glean-conn]). Xử lý xóa: không tìm thấy trong nguồn đã đọc.
- **Scoping.** Agent nhận connectors, containers và documents làm nguồn. Nested container chỉ hỗ trợ Confluence, Google Drive, OneDrive và SharePoint ([glean-ks]).
- **Citations.** Chỉ có bằng chứng gián tiếp: chế độ "No sources" "usually don't include citations" ([glean-access]). Cơ chế cụ thể: chưa xác minh.
- **Structured data.** Không tìm thấy trong nguồn đã đọc.

### Salesforce Agentforce / Data 360

- **Tên gọi.** Docs hiện dùng "Data 360" nhưng link Trailhead vẫn ghi "Data Cloud" ([sf-dc]). Đây là suy luận đổi tên từ cách đặt tên trong docs; chưa tìm thấy thông báo đổi tên chính thức.
- **Retrieval.** Data 360 ingest unstructured data (S3, Azure, Google Drive, SharePoint…) và có hai loại search index: vector và hybrid ([sf-dc]). Hybrid tạo cả vector index lẫn keyword index trên DMO/UDMO ([sf-hybrid]). Hướng dẫn chính thức dùng section-aware chunking 1.200 token, overlap 0, thêm title vào đầu mỗi chunk ([sf-web]).
- **Scoping.** Agentforce Data Library có các loại nguồn: Knowledge, file upload, web search và custom retriever ([sf-dl]). Retriever trỏ vào một search index và được dùng trong prompt/agent ([sf-web]).
- **Permissions.** Service agent dùng "a dedicated user record that determines what types of data it can read" ([sf-agentuser]). Lọc theo ACL tài liệu ở nguồn (ví dụ SharePoint) khi truy xuất unstructured: **chưa xác minh từ nguồn chính.** Trang setup connector SharePoint không nhắc tới ACL ([sf-sp]).
- **Citations.** Retriever có "Citation Settings"; các trường URL/Title/Chunks được trả về để cite ([sf-web]).
- **Structured data.** Chưa xác minh cách agent trả lời câu hỏi số liệu.

### LangGraph / LangChain

- **Retrieval.** LangChain cung cấp building block (loader, splitter, embedding, vector store, retriever) và ba kiến trúc: 2-step RAG, agentic RAG, hybrid RAG ([lc-ret]). Tutorial LangGraph dựng graph `generate_query_or_respond → grade_documents → rewrite_question → generate_answer`, trong đó "retrieval runs only when the model requests it" ([lg-arag]). `EnsembleRetriever` (weighted RRF) nay nằm trong package `langchain_classic` ([lc-ens]).
- **Permissions.** Framework không có cơ chế ACL theo người dùng. Trang retrieval "does not discuss... access control" ([lc-ret]).
- **Freshness.** `index()` + `RecordManager` băm tài liệu và dọn bản cũ theo các mode `incremental`, `full`, `scoped_full` và `None` ([lc-idx]).
- **Scoping.** Mỗi agent được bind retriever tool riêng ([lg-arag]).
- **Structured data.** SQL agent tự khám phá schema, sinh SQL, kiểm lại và thực thi. Khuyến cáo: "Make sure that your database connection permissions are always scoped as narrowly as possible", và có thể thêm human-in-the-loop trước khi chạy query ([lc-sql]).

## Pattern xuyên nền tảng

1. **Connector + index và federated/live không loại trừ nhau.** Index phù hợp khi cần recall rộng và xếp hạng tốt (tài liệu, wiki). Federated phù hợp khi dữ liệu nhạy cảm hoặc biến động nhanh (mail, chat), hoặc khi không muốn giữ bản sao ([ms-conn], [glean-conn], [g-conn]). Glean và Microsoft trộn cả hai trong cùng một câu trả lời ([glean-conn], [cs-knowledge]).
2. **Lọc theo quyền (permission trimming) gồm ba thành phần.**
   - Crawl ACL cùng nội dung.
   - Identity/group sync để resolve membership.
   - Lọc lúc query theo identity của người hỏi.

   Nguồn: [ms-items], [g-conn], [q-conn], [b-acl]. Hai điểm yếu phổ biến là độ trễ giữa các lần sync và việc ánh xạ identity (Bedrock yêu cầu email khớp chính xác; Q Business cảnh báo khi email bị tái sử dụng) ([b-acl], [q-conn]). Cách vá: thêm lớp kiểm quyền live cho top-k kết quả ([b-acl], [cs-unstr]).
3. **Quyền của agent là giao của quyền user, cấu hình agent và policy runtime.** Scoping của agent chỉ thu hẹp, không mở rộng quyền ([glean-policy], [ms-da]). Ngoại lệ đáng chú ý là agent phục vụ người dùng ẩn danh: khi đó quyền theo một "agent user" cố định ([sf-agentuser]), hoặc nội dung upload được dùng chung cho cả user chưa xác thực ([cs-unstr]).
4. **Hybrid + rerank là mặc định; contextual chunk là tối ưu tiếp theo.** Mặc định: [oai-ret], [b-managed], [sf-hybrid], [g-rerank]. Tối ưu tiếp theo: thêm title vào đầu chunk ([sf-web]) hoặc ngữ cảnh do LLM sinh ([a-cr]).
5. **Agentic retrieval** gồm viết lại hoặc phân rã query, retrieve nhiều lượt, và kiểm độ đủ của kết quả. Nền tảng managed đã có sẵn ([b-kb], [b-cfg]); framework để developer tự dựng ([lg-arag]).
6. **Chọn chiến lược theo kích thước corpus.** Corpus nhỏ: đưa toàn bộ vào context. Corpus lớn: RAG. Claude Projects tự chuyển giữa hai chế độ ([a-rag]); Anthropic nêu ngưỡng khoảng 200k token ([a-cr]).
7. **MCP đang thành chuẩn tích hợp phía "live".** Được dùng bởi Microsoft federated connectors ([ms-conn]), OpenAI connectors/HostedMCPTool ([oai-mcp], [oai-sdk]), Claude custom connectors ([a-mcp-conn]), Bedrock Managed KB qua AgentCore Gateway ([b-kb]) và Amazon Quick ([q-avail]). Tuy vậy MCP thường chỉ lo phần action/live, không lo index: Amazon Quick ghi rõ MCP integration "cannot be used as knowledge base data sources for document indexing" ([q-avail]). Spec vẫn đang đổi: bản 2026-07-28 bỏ cách thương lượng phiên bản bằng handshake ([mcp-ver]).
8. **Số liệu đi qua tool tất định (SQL hoặc code), không qua chunk văn bản** ([b-struct], [cs-ci], [lc-sql]).
9. **Grounding được ép ở tầng sản phẩm.** Ví dụ: chặn câu trả lời thiếu citation ([cs-knowledge]), chấm support score cho từng claim ([g-check]), đánh dấu "official source" ([cs-knowledge]).

## Hàm ý cho cAI

> **Phân tích để review, không phải quyết định.** Mọi lựa chọn dưới đây cần Project Lead duyệt theo quy trình (roadmap/spec/ADR). Phần này không mở rộng phạm vi tuần 1, và không khẳng định SharePoint/RAG thật đã hoàn tất.

### Hiện trạng cAI (theo brief và code đã đọc)

- **Port.** `KnowledgePort.retrieve_evidence(query, *, scope_ref)` ghi rõ "kiểm access trước khi đưa excerpt vào context" (`backend/harness/runtime/ports.py:29-32`). `KnowledgeQuery` có `corpus_refs` (bắt buộc ≥1) và `filter_refs`. `KnowledgeResult` có `status` (`ok`/`no_evidence`/`denied`/`error`), `index_generation` và `evidence[]` với `source_ref`, `passage_locator`, `excerpt` (`backend/harness/runtime/types.py:61-82`).
- **Adapter Google Drive** (`backend/integrations/google_drive.py:386-445`):
  - Quyền: kiểm `access_check(scope_ref, "knowledge.retrieve", "knowledge", corpus_ref)` theo từng corpus, tức là policy grant theo corpus, không theo ACL của Drive.
  - Phạm vi: chỉ phục vụ một `corpus_ref`; corpus khác trả `no_evidence`.
  - Truy xuất: cosine qua pgvector với ngưỡng `min_similarity` và `top_k`, trên `index_generation` hiện hành. Nếu embedding config đổi thì báo lỗi và buộc reindex toàn bộ.
  - Ingest: thủ công (`npm run google:ingest`, theo thông báo lỗi trong code). Chunk theo heading (theo brief).
- **Số liệu** đã tách sang `MetricsPort.read_metrics` (`ports.py:23-26`). Cách này khớp pattern 8, và khớp chốt hiện hành "SharePoint cho số liệu, KB cho diễn giải/evidence" trong AGENTS.md.

### So sánh với pattern và các khoảng trống

| # | Khoảng trống | Pattern tham chiếu | Phương án | Tradeoff |
| --- | --- | --- | --- | --- |
| G1 | **Không kiểm lại ACL của Drive lúc query**; quyền chỉ theo policy grant cho corpus | Lọc theo quyền + xác minh live ([b-acl], [cs-unstr], [g-acl]) | **(a)** Giữ grant theo corpus, nhưng định nghĩa corpus sao cho *mọi* người có grant đều được xem *mọi* tài liệu trong corpus. AWS gợi ý đúng cách này khi mất ACL chi tiết: tách KB theo vai trò truy cập ([q-avail]). **(b)** Crawl ACL Drive lúc ingest vào metadata của chunk, rồi lọc trước theo identity người hỏi. **(c)** (b) cộng xác minh live top-k với Drive, fail-closed ([b-acl]) | (a) rẻ, khớp demo với tài liệu tổng hợp, nhưng tài liệu đặt nhầm folder sẽ lộ cho cả nhóm. (b) cần ánh xạ user cAI ↔ identity Google; SSO và danh tính demo (T04) đang ở trạng thái config/pending nên chưa làm được. (c) chính xác nhất nhưng tốn latency và cần quyền domain-wide delegation. Dù chọn cách nào, ACL nguồn chỉ là **một lớp thu hẹp thêm**, vì quyền cAI vẫn là giao của requester, agent và task ([glean-policy]). Lọc theo ACL cũng không thay authorization ([b-acl]) |
| G2 | **Ingest thủ công**, chưa có lịch sync hay xử lý xóa | Sync incremental có xóa, theo lịch ([b-sync], [q-conn], [g-conn]); ngưỡng an toàn khi xóa ([q-conn]) | Sync theo lịch với delta (chỉ file thêm/sửa/xóa). Giữ cơ chế `index_generation` cho full reindex. Thêm ngưỡng chặn xóa hàng loạt. Ghi `retrieved_at`/`index_generation` vào evidence để audit độ cũ | Cần job nền và state; phải định nghĩa SLA về độ mới (hiện chưa có trong spec). *Drive có cơ chế change feed hay không chưa được xác minh trong tài liệu này* |
| G3 | **Chỉ vector** (cosine + ngưỡng), không hybrid/rerank | Hybrid + rerank là mặc định ([oai-ret], [b-cfg], [sf-hybrid], [g-rerank]); contextual chunk ([a-cr]) | Thêm keyword retrieval + RRF trong cùng Postgres. Reranker là bước tùy chọn. Thêm title/heading vào đầu chunk (rẻ, đã có chunk theo heading) | Mã, tên riêng, số hiệu (như "LaserPrinter TX 400" trong ví dụ của Salesforce ([sf-hybrid])) thường trượt ở vector thuần. Cần bộ eval truy xuất trước khi đổi, nếu không sẽ không đo được lợi ích. Dataset hiện vẫn chờ Project Lead |
| G4 | **Mỗi adapter một corpus**; chưa route nhiều corpus | Scoping theo agent + mô tả "khi nào dùng" ([b-agentkb], [ms-da], [glean-ks]) | Template (dữ liệu) khai báo: `agent → corpus_refs`, `strategy` cho mỗi corpus (`vector`/`hybrid`/`full_context`), và mô tả mục đích của corpus để model chọn. Port giữ nguyên chữ ký; một router/registry phía adapter phân phối theo `corpus_refs` | Khớp hướng Template đã nêu. Rủi ro: cấu hình bị trộn với quyền. Template chỉ nên **thu hẹp** phạm vi, không cấp quyền; grant vẫn thuộc policy (khớp nguyên tắc "delegation không tăng quyền") |
| G5 | Chiến lược `full_context` chưa có | Claude Projects tự chuyển; ngưỡng ~200k token ([a-rag], [a-cr]) | `full_context` cho corpus nhỏ, ổn định (ví dụ bộ quy định), kèm prompt caching; RAG cho corpus lớn | Tốn token mỗi lượt; khó cite chính xác tới đoạn nếu không gắn locator. Cần giới hạn kích thước cứng trong Template |
| G6 | Chưa có kiểm tra câu trả lời có grounded không | Chặn câu trả lời thiếu citation ([cs-knowledge]); support score theo claim ([g-check]) | Kiểm hậu kỳ: mọi claim trong report/HR payload phải trỏ tới `evidence_id` có thật. Nếu không thì đánh dấu, hoặc chặn ở bước handoff | Có thể chặn cả câu trả lời đúng khi model quên cite ([cs-knowledge] mô tả đúng hiện tượng này). Cần định nghĩa claim nào bắt buộc có evidence |
| G7 | Chưa có đường "live/federated" | Federated connector qua MCP ([ms-conn], [g-conn]) | Thêm adapter MCP phía sau `KnowledgePort` cho nguồn không muốn index, chọn theo từng corpus trong Template | Chất lượng tìm kiếm phụ thuộc search API của nguồn ([g-conn]); rủi ro prompt injection từ server ([a-mcp-conn]); spec MCP còn thay đổi ([mcp-ver]). Chưa có nhu cầu trong spec tuần 1 |

### Điểm cAI đã khớp pattern (nên giữ)

- Số liệu đi qua tool riêng, không qua RAG (pattern 8).
- Kết quả truy xuất có trạng thái `denied`/`no_evidence` tách biệt. Bedrock cũng khuyên tách lỗi ACL khỏi "không có kết quả" ([b-acl]).
- Evidence mang `source_ref` và `passage_locator`, tức đủ dữ liệu cho citation có cấu trúc (pattern 9).
- `index_generation` + chặn khi embedding config đổi. Tương tự việc Bedrock Managed KB cố định embedding lúc tạo ([b-managed]).

### Câu hỏi cần Project Lead quyết (không tự chốt)

1. Trong phạm vi demo/tuần kế tiếp, ACL của Drive là yêu cầu thật hay chỉ cần phương án (a)? Nếu cần (b)/(c) thì dùng identity mapping nào?
2. Freshness chấp nhận được là bao lâu (giờ/ngày)? Xóa ở nguồn phải phản ánh trong bao lâu?
3. Có đầu tư bộ eval truy xuất trước khi thêm hybrid/rerank không?
4. Template có được phép chọn `full_context` không, và giới hạn kích thước là bao nhiêu?

## Lưu ý đổi tên và deprecation

| Vendor | Thay đổi | Nguồn |
| --- | --- | --- |
| Microsoft | "Microsoft Graph connectors" → "Microsoft 365 Copilot connectors"; thêm federated connector (MCP); write actions dự kiến đầu 10/2026 | [ms-items], [ms-conn] |
| Microsoft | Declarative agent schema mới nhất là 1.8 (tài liệu này đọc 1.6) | [ms-da] |
| OpenAI | Assistants API tắt ngày 2026-08-26; docs chuyển từ platform.openai.com sang developers.openai.com (301) | [oai-dep] |
| OpenAI | ChatGPT "connectors" → "apps"/plugins; "Individually authorized app sync is no longer available"; Company Knowledge thành plugin | [oai-sync], [oai-ck] |
| Anthropic | MCP spec hiện hành 2026-07-28 (bỏ handshake-based versioning) | [mcp-ver] |
| Google | Agentspace → một phần của Gemini Enterprise; Vertex AI → Gemini Enterprise Agent Platform; Vertex AI Search → Agent Search | [g-agentspace], [g-gap-blog], [g-agentsearch] |
| Amazon | Q Business đóng với khách hàng mới → Amazon Quick; Bedrock Agents → "Agents Classic" (maintenance) → AgentCore; thêm Managed KB | [q-avail], [b-agentkb], [b-managed] |
| Salesforce | Docs dùng "Data 360" thay "Data Cloud" (suy từ tên docs) | [sf-dc] |
| LangChain | `EnsembleRetriever` nằm trong `langchain_classic` | [lc-ens] |

## Nguồn

Tất cả truy cập ngày 2026-09-24.

**Microsoft**
- [ms-si] Semantic indexing for Microsoft Copilot — https://learn.microsoft.com/en-us/microsoftsearch/semantic-index-for-copilot
- [ms-conn] Copilot connectors overview — https://learn.microsoft.com/en-us/microsoft-365/copilot/connectors/overview
- [ms-items] Create, update, and delete items in a Microsoft Graph connection — https://learn.microsoft.com/en-us/graph/connecting-external-content-manage-items
- [ms-da] Declarative agent schema 1.6 — https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/declarative-agent-manifest-1.6
- [cs-knowledge] Knowledge sources summary (Copilot Studio) — https://learn.microsoft.com/en-us/microsoft-copilot-studio/knowledge-copilot-studio
- [cs-unstr] Unstructured data as a knowledge source — https://learn.microsoft.com/en-us/microsoft-copilot-studio/knowledge-unstructured-data
- [cs-ci] Use code interpreter to analyze structured data (preview) — https://learn.microsoft.com/en-us/microsoft-copilot-studio/knowledge-code-interpreter-structured-data

**OpenAI**
- [oai-fs] File search — https://developers.openai.com/api/docs/guides/tools-file-search
- [oai-ret] Retrieval (vector stores) — https://developers.openai.com/api/docs/guides/retrieval
- [oai-ci] Code interpreter — https://developers.openai.com/api/docs/guides/tools-code-interpreter
- [oai-mcp] Connectors and MCP servers — https://developers.openai.com/api/docs/guides/tools-connectors-mcp
- [oai-dep] Deprecations — https://developers.openai.com/api/docs/deprecations
- [oai-sdk] OpenAI Agents SDK — Tools — https://openai.github.io/openai-agents-python/tools/
- [oai-sync] Administrator-managed apps with sync in ChatGPT — https://help.openai.com/en/articles/10847137-administrator-managed-apps-with-sync-in-chatgpt
- [oai-ck] Company knowledge in ChatGPT — https://help.openai.com/en/articles/12628342-company-knowledge-in-chatgpt

**Anthropic / MCP**
- [a-cr] Introducing Contextual Retrieval (2024-09-19) — https://www.anthropic.com/engineering/contextual-retrieval
- [a-rag] Retrieval augmented generation (RAG) for projects — https://support.claude.com/en/articles/11473015-retrieval-augmented-generation-rag-for-projects
- [a-gws] Use Google Workspace connectors — https://support.claude.com/en/articles/10166901-use-google-workspace-connectors
- [a-gdrive] Google Drive integration — https://claude.com/docs/connectors/google/drive
- [a-mcp-conn] Get started with custom connectors using remote MCP — https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp
- [a-sr] Search results (Claude API) — https://platform.claude.com/docs/en/build-with-claude/search-results
- [mcp-spec] MCP Specification 2025-11-25 — https://modelcontextprotocol.io/specification/2025-11-25
- [mcp-ver] MCP Versioning — https://modelcontextprotocol.io/specification/versioning

**Google**
- [g-overview] Gemini Enterprise overview — https://docs.cloud.google.com/gemini/enterprise/docs/overview
- [g-concepts] Gemini Enterprise concepts — https://docs.cloud.google.com/gemini/enterprise/docs/concepts
- [g-conn] Introduction to connectors and data stores — https://docs.cloud.google.com/gemini/enterprise/docs/connectors/introduction-to-connectors-and-data-stores
- [g-acl] Configure access controls for custom data sources — https://docs.cloud.google.com/gemini/enterprise/docs/identity
- [g-sp] Microsoft SharePoint data store — https://docs.cloud.google.com/gemini/enterprise/docs/connectors/ms-sharepoint
- [g-rag] RAG Engine overview — https://docs.cloud.google.com/vertex-ai/generative-ai/docs/rag-engine/rag-overview
- [g-rerank] Reranking for RAG Engine — https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/rag-engine/retrieval-and-ranking
- [g-weav] Use a Weaviate database with RAG Engine — https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/rag-engine/use-weaviate-db
- [g-apis] Vertex AI APIs for building search and RAG experiences (Agent Search) — https://docs.cloud.google.com/generative-ai-app-builder/docs/builder-apis
- [g-check] Check grounding with RAG — https://docs.cloud.google.com/generative-ai-app-builder/docs/check-grounding
- [g-agentsearch] Agent Search on Gemini Enterprise Agent Platform — https://cloud.google.com/products/gemini-enterprise-agent-platform/agent-search
- [g-gap-blog] Introducing Gemini Enterprise Agent Platform (2026-04-23) — https://cloud.google.com/blog/products/ai-machine-learning/introducing-gemini-enterprise-agent-platform
- [g-agentspace] Bringing AI Agents to Enterprises with Google Agentspace (editor's note) — https://cloud.google.com/blog/products/ai-machine-learning/bringing-ai-agents-to-enterprises-with-google-agentspace

**Amazon**
- [b-kb] Amazon Bedrock Knowledge Bases — https://docs.aws.amazon.com/bedrock/latest/userguide/knowledge-base.html
- [b-managed] Build a managed knowledge base — https://docs.aws.amazon.com/bedrock/latest/userguide/kb-build-managed.html
- [b-acl] Access Control Lists awareness enablement — https://docs.aws.amazon.com/bedrock/latest/userguide/kb-managed-acl.html
- [b-sync] Sync a data source (managed KB) — https://docs.aws.amazon.com/bedrock/latest/userguide/kb-managed-sync.html
- [b-cfg] Configure and customize queries and response generation — https://docs.aws.amazon.com/bedrock/latest/userguide/kb-test-config.html
- [b-struct] Build a knowledge base by connecting to a structured data store — https://docs.aws.amazon.com/bedrock/latest/userguide/knowledge-base-build-structured.html
- [b-agentkb] Augment response generation for your agent with knowledge base — https://docs.aws.amazon.com/bedrock/latest/userguide/agents-kb-add.html
- [q-conn] Amazon Q Business — Data source connector concepts — https://docs.aws.amazon.com/amazonq/latest/qbusiness-ug/connector-concepts.html
- [q-cite] Source attribution with citations in Amazon Q Business — https://docs.aws.amazon.com/amazonq/latest/qbusiness-ug/source-attribution-citations.html
- [q-avail] Amazon Q Business availability change — https://docs.aws.amazon.com/amazonq/latest/qbusiness-ug/qbusiness-availability-change.html

**Glean**
- [glean-conn] How connectors power the Glean experience — https://docs.glean.com/connectors/connectors-power-glean
- [glean-kg] Knowledge Graph — https://docs.glean.com/security/knowledge-graph
- [glean-ks] Knowledge Source Types (Agents) — https://docs.glean.com/agents/knowledge-source-types
- [glean-policy] About agent access policies — https://docs.glean.com/administration/protect/ai-security/agent-access-policies
- [glean-access] How Glean accesses information — https://docs.glean.com/user-guide/assistant/how-glean-accesses-info
- [glean-blog] Unlocking the power of vector search in enterprise (2023-02-15) — https://www.glean.com/blog/unlocking-the-power-of-vector-search-in-enterprise

**Salesforce**
- [sf-dc] Data 360 Features Brief Overview — https://developer.salesforce.com/docs/data/data-cloud-dev/guide/dc-features-overview.html
- [sf-hybrid] Hybrid Search (Data 360) — https://help.salesforce.com/s/articleView?id=data.c360_a_hybridsearch_index.htm&language=en_US&type=5
- [sf-web] Step 3 - Create Search Index and Retriever (Ground Agentforce on Your Own Website) — https://developer.salesforce.com/docs/ai/ground-agentforce-on-website/guide/aes-create-search-index-and-retriever.html
- [sf-dl] Agentforce Data Library — https://help.salesforce.com/s/articleView?id=ai.data_library_parent.htm&language=en_US&type=5
- [sf-agentuser] Configure Service Agent Access — https://help.salesforce.com/s/articleView?language=en_US&id=ai.agent_user.htm&type=5
- [sf-sp] Set Up a SharePoint Unstructured (Documents) Connection — https://developer.salesforce.com/docs/data/data-cloud-int/guide/c360-a-set-up-microsoftsharepoint-unstructured-connection.html

**LangChain / LangGraph**
- [lc-ret] Retrieval — https://docs.langchain.com/oss/python/langchain/retrieval
- [lg-arag] Custom RAG agent (LangGraph agentic RAG) — https://docs.langchain.com/oss/python/langgraph/agentic-rag
- [lc-idx] langchain_core.indexing.api.index — https://reference.langchain.com/python/langchain-core/indexing/api/index
- [lc-ens] EnsembleRetriever (langchain_classic) — https://reference.langchain.com/python/langchain-classic/retrievers/ensemble/EnsembleRetriever
- [lc-sql] Build a SQL agent — https://docs.langchain.com/oss/python/langchain/sql-agent

[ms-si]: https://learn.microsoft.com/en-us/microsoftsearch/semantic-index-for-copilot
[ms-conn]: https://learn.microsoft.com/en-us/microsoft-365/copilot/connectors/overview
[ms-items]: https://learn.microsoft.com/en-us/graph/connecting-external-content-manage-items
[ms-da]: https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/declarative-agent-manifest-1.6
[cs-knowledge]: https://learn.microsoft.com/en-us/microsoft-copilot-studio/knowledge-copilot-studio
[cs-unstr]: https://learn.microsoft.com/en-us/microsoft-copilot-studio/knowledge-unstructured-data
[cs-ci]: https://learn.microsoft.com/en-us/microsoft-copilot-studio/knowledge-code-interpreter-structured-data
[oai-fs]: https://developers.openai.com/api/docs/guides/tools-file-search
[oai-ret]: https://developers.openai.com/api/docs/guides/retrieval
[oai-ci]: https://developers.openai.com/api/docs/guides/tools-code-interpreter
[oai-mcp]: https://developers.openai.com/api/docs/guides/tools-connectors-mcp
[oai-dep]: https://developers.openai.com/api/docs/deprecations
[oai-sdk]: https://openai.github.io/openai-agents-python/tools/
[oai-sync]: https://help.openai.com/en/articles/10847137-administrator-managed-apps-with-sync-in-chatgpt
[oai-ck]: https://help.openai.com/en/articles/12628342-company-knowledge-in-chatgpt
[a-cr]: https://www.anthropic.com/engineering/contextual-retrieval
[a-rag]: https://support.claude.com/en/articles/11473015-retrieval-augmented-generation-rag-for-projects
[a-gws]: https://support.claude.com/en/articles/10166901-use-google-workspace-connectors
[a-gdrive]: https://claude.com/docs/connectors/google/drive
[a-mcp-conn]: https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp
[a-sr]: https://platform.claude.com/docs/en/build-with-claude/search-results
[mcp-spec]: https://modelcontextprotocol.io/specification/2025-11-25
[mcp-ver]: https://modelcontextprotocol.io/specification/versioning
[g-overview]: https://docs.cloud.google.com/gemini/enterprise/docs/overview
[g-concepts]: https://docs.cloud.google.com/gemini/enterprise/docs/concepts
[g-conn]: https://docs.cloud.google.com/gemini/enterprise/docs/connectors/introduction-to-connectors-and-data-stores
[g-acl]: https://docs.cloud.google.com/gemini/enterprise/docs/identity
[g-sp]: https://docs.cloud.google.com/gemini/enterprise/docs/connectors/ms-sharepoint
[g-rag]: https://docs.cloud.google.com/vertex-ai/generative-ai/docs/rag-engine/rag-overview
[g-rerank]: https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/rag-engine/retrieval-and-ranking
[g-weav]: https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/rag-engine/use-weaviate-db
[g-apis]: https://docs.cloud.google.com/generative-ai-app-builder/docs/builder-apis
[g-check]: https://docs.cloud.google.com/generative-ai-app-builder/docs/check-grounding
[g-agentsearch]: https://cloud.google.com/products/gemini-enterprise-agent-platform/agent-search
[g-gap-blog]: https://cloud.google.com/blog/products/ai-machine-learning/introducing-gemini-enterprise-agent-platform
[g-agentspace]: https://cloud.google.com/blog/products/ai-machine-learning/bringing-ai-agents-to-enterprises-with-google-agentspace
[b-kb]: https://docs.aws.amazon.com/bedrock/latest/userguide/knowledge-base.html
[b-managed]: https://docs.aws.amazon.com/bedrock/latest/userguide/kb-build-managed.html
[b-acl]: https://docs.aws.amazon.com/bedrock/latest/userguide/kb-managed-acl.html
[b-sync]: https://docs.aws.amazon.com/bedrock/latest/userguide/kb-managed-sync.html
[b-cfg]: https://docs.aws.amazon.com/bedrock/latest/userguide/kb-test-config.html
[b-struct]: https://docs.aws.amazon.com/bedrock/latest/userguide/knowledge-base-build-structured.html
[b-agentkb]: https://docs.aws.amazon.com/bedrock/latest/userguide/agents-kb-add.html
[q-conn]: https://docs.aws.amazon.com/amazonq/latest/qbusiness-ug/connector-concepts.html
[q-cite]: https://docs.aws.amazon.com/amazonq/latest/qbusiness-ug/source-attribution-citations.html
[q-avail]: https://docs.aws.amazon.com/amazonq/latest/qbusiness-ug/qbusiness-availability-change.html
[glean-conn]: https://docs.glean.com/connectors/connectors-power-glean
[glean-kg]: https://docs.glean.com/security/knowledge-graph
[glean-ks]: https://docs.glean.com/agents/knowledge-source-types
[glean-policy]: https://docs.glean.com/administration/protect/ai-security/agent-access-policies
[glean-access]: https://docs.glean.com/user-guide/assistant/how-glean-accesses-info
[glean-blog]: https://www.glean.com/blog/unlocking-the-power-of-vector-search-in-enterprise
[sf-dc]: https://developer.salesforce.com/docs/data/data-cloud-dev/guide/dc-features-overview.html
[sf-hybrid]: https://help.salesforce.com/s/articleView?id=data.c360_a_hybridsearch_index.htm&language=en_US&type=5
[sf-web]: https://developer.salesforce.com/docs/ai/ground-agentforce-on-website/guide/aes-create-search-index-and-retriever.html
[sf-dl]: https://help.salesforce.com/s/articleView?id=ai.data_library_parent.htm&language=en_US&type=5
[sf-agentuser]: https://help.salesforce.com/s/articleView?language=en_US&id=ai.agent_user.htm&type=5
[sf-sp]: https://developer.salesforce.com/docs/data/data-cloud-int/guide/c360-a-set-up-microsoftsharepoint-unstructured-connection.html
[lc-ret]: https://docs.langchain.com/oss/python/langchain/retrieval
[lg-arag]: https://docs.langchain.com/oss/python/langgraph/agentic-rag
[lc-idx]: https://reference.langchain.com/python/langchain-core/indexing/api/index
[lc-ens]: https://reference.langchain.com/python/langchain-classic/retrievers/ensemble/EnsembleRetriever
[lc-sql]: https://docs.langchain.com/oss/python/langchain/sql-agent
