# ADR 010 — Knowledge: chiến lược truy xuất theo corpus

- **Legacy** — kho tri thức đã tháo khỏi sản phẩm theo [Spec 176](../specs/176-knowledge-maps-replace-knowledge-bases.md): agent không còn `knowledge_search` / `knowledge_read`, Template không nạp `corpora.yaml`; code và bảng giữ lại để tham khảo.
- Trạng thái: Accepted — Project Lead chốt trong trao đổi ngày 24/09/2026. **Sửa đổi 01/10/2026** (§5, §9: baseline
  truy xuất `indexed` là hybrid + rerank) — xem [cuối file](#sửa-đổi-01102026--baseline-hybrid--rerank).
- Ngày soạn: 24/09/2026
- Decision owner: Project Lead
- Người/ngày phê duyệt: Project Lead, 24/09/2026 (trong trao đổi); văn bản chờ Project Lead review khi mở PR
- Spec liên quan: [ADR 009](009-platform-first-scope-reset.md), [khảo sát grounding](../research/2026-09-24-org-knowledge-grounding.md), [ADR 005](005-persistence-and-rag-stack.md), [ADR 008](008-google-workspace-demo-source.md)

## Bối cảnh

Hiện trạng (code tại 41d2993):

- **Ingest:** chạy thủ công bằng `npm run google:ingest`. Drive → Markdown → chunk theo heading (tối đa 3200 ký tự) → `text-embedding-3-small` (1536 chiều) → pgvector `knowledge_chunks`. Mỗi lần ingest tạo một `index_generation` và đổi sang nó trong một transaction.
- **Retrieve:** chỉ dùng vector (cosine, ngưỡng `CAI_GOOGLE_RAG_MIN_SIMILARITY`, top-k). Chỉ có một corpus, hardcode `DEFAULT_CORPUS_REF` (`integrations/google_drive.py:51`).
- **Quyền:** grant theo corpus; ACL của Drive không được kiểm lại khi query.
- **Còn thiếu:** chunk chưa có `org_id`; chunk ID bị trùng (B6).

Khảo sát nền tảng khác (tài liệu nghiên cứu, không phải quyết định):

- Mọi nền tảng lớn đều có vector index, nhưng không nền tảng nào chỉ dùng vector. Mặc định phổ biến là hybrid (vector + keyword) kèm rerank.
- Corpus nhỏ được đưa nguyên văn vào context.
- Số liệu đi qua tool (SQL hoặc code).
- Mỗi agent được gắn nguồn riêng, kèm mô tả "khi nào dùng".

## Quyết định

1. **Truy xuất có nhiều chiến lược; Template chọn cho từng corpus.** Vector DB là một lớp nền, không phải toàn bộ KB.
   - `full_context`: corpus nhỏ, ổn định, đưa nguyên văn vào context ngay đầu run.
   - `indexed`: corpus lớn, tìm passage qua `retrieve_evidence`.
   - `live`: gọi nguồn trực tiếp lúc query (ví dụ MCP), làm sau.
2. **Nguồn và chiến lược là hai trục độc lập.** Nguồn là nơi chứa nội dung: Drive, file local/fixture, nguồn khác sau này. Chiến lược là cách phục vụ nội dung đó. Agent không biết chiến lược nằm sau corpus.
3. **Quyền theo corpus, thiết kế corpus theo audience.** Ai có grant `knowledge.retrieve` trên một corpus thì được xem mọi tài liệu trong corpus đó. Tài liệu hạn chế phải nằm ở corpus riêng. Kiểm ACL của nguồn (crawl ACL, hoặc xác minh live top-k) để sau khi có identity thật (SSO).
4. **Freshness.** Hiện giữ ingest thủ công, không xây pipeline end-to-end. Tài liệu bị xóa ở nguồn sẽ biến mất sau lần ingest kế tiếp nhờ cơ chế đổi generation. Mục tiêu sau này: sync incremental theo lịch (thêm/sửa/xóa), có ngưỡng chặn xóa hàng loạt, chu kỳ đặt theo corpus trong Template.
5. **Đo trước khi cải tiến.** *(Baseline đổi ngày 01/10/2026 — xem sửa đổi cuối file.)* Mọi thay đổi truy xuất (hybrid, reranker, chunking, embedding) phải vượt baseline trên bộ retrieval eval: câu hỏi → passage đúng, theo từng corpus. Eval runner do team AI xây ngoài scope platform. Trước khi có eval, giữ vector làm baseline.
6. **Ép grounding.** Template khai báo luật evidence theo loại claim, ví dụ:
   - mọi con số phải đến từ `read_metrics` trong run này;
   - mọi giả thuyết nguyên nhân phải cite passage KB.

   Claim bắt buộc mà thiếu evidence thì bị chặn trước phê duyệt; claim khác thì được đánh dấu cho người duyệt. Evidence ID được cite phải thực sự được trả về trong chính run đó.
7. **`org_id` và Template sở hữu** được thêm vào corpus và chunk ngay trong việc hỗ trợ nhiều corpus (bước 4 của ADR 009).
8. **Giới hạn `full_context`.** Template khai báo cap kích thước; platform có mức tối đa cứng (tính theo phần context window của model). Vượt cap là lỗi validate Template khi load, không tự chuyển sang `indexed`. Tài liệu vẫn được tách theo section heading để citation trỏ tới section.
9. **`indexed` khi được cải tiến** *(đã làm ngày 01/10/2026, kèm reranker — xem sửa đổi cuối file)* (sau khi có eval): vector + keyword trong cùng Postgres (cấu hình `simple` + `unaccent` để khớp cả câu hỏi gõ không dấu), gộp bằng RRF. Chỉ thêm reranker khi eval cho thấy có lợi.
10. **Chunking.** Giữ chunk theo heading. Thêm tiền tố tiêu đề tài liệu + đường dẫn heading trước khi embed. Locator phải duy nhất (section + số thứ tự phần), sửa B6. Context do LLM sinh cho từng chunk chỉ thêm nếu eval cho thấy có lợi.
11. **Embedding model:** giữ `text-embedding-3-small`.
    - Embedding model độc lập với model của agent; chỉ cần giống nhau giữa lúc index và lúc query.
    - Đổi model thì phải reindex; code đã chặn bằng `embedding_config_version`.
    - So sánh ứng viên trên eval tiếng Việt sau.
12. **Chọn corpus.** Tool definition chỉ liệt kê những corpus được gắn cho agent *và* được phép cho run này, kèm mô tả từ Template. Agent tự chọn `corpus_refs`; không chọn thì tìm trên tất cả. Không thêm query rewriting trong port: vòng tool loop của agent (có loop budget) đã đủ.
13. **Chia theo specialist.** Specialist bị giới hạn theo những gì nó được tiếp cận (corpus và tool của nó), không theo loại lưu trữ. Mỗi specialist nên chỉ có 1–3 corpus.

### Loại dữ liệu → nơi lưu

| Loại dữ liệu | Nơi | Lý do |
| --- | --- | --- |
| Tài liệu nhỏ, ổn định, luôn cần (glossary, định nghĩa chỉ số, policy chính) | File trong prompt (`full_context`) | Đọc trọn, không mất ngữ cảnh do chunk |
| Bộ tài liệu lớn (quy trình, sổ tay, báo cáo sự cố cũ, biên bản) | Vector DB (`indexed`) | Cần tìm đúng passage |
| Số liệu, bảng | Tool (Sheets/SQL, `read_metrics`) | Cần giá trị và phép tính chính xác |
| Dữ liệu live, thay đổi nhanh | Tool (API live) | Bản sao sẽ cũ |
| Bản ghi của một đối tượng cụ thể | Tool (tra theo ID, có kiểm quyền) | Tra cứu chính xác, thường là dữ liệu cá nhân |
| Nguồn nhạy cảm không muốn sao chép (mail, chat) | Tool live (ví dụ MCP) | Quyền của nguồn được giữ nguyên |
| Người trong tổ chức | Member profile của platform | Có quản trị quyền riêng |
| Hành động (tạo task, thông báo) | Tool/effect, qua phê duyệt | Có tác động thật |
| Quy tắc platform phải enforce | Cấu hình Template | Hành vi không được đến từ nội dung tài liệu |

**Không đưa vào KB:** secret/credential, bản nháp hoặc bản trùng, transcript chat, dữ liệu cá nhân. Tài liệu viết theo section có heading, mỗi section một chủ đề; bảng đặt trong Sheets, không đặt trong Docs.

## Lý do và hệ quả

- **Lý do** (Project Lead xác nhận từng mục trong trao đổi; phần phân tích lấy từ tài liệu nghiên cứu): corpus GSM hiện chỉ có 3 tài liệu, nên vector RAG không đem lại lợi ích truy xuất. Chiến lược theo corpus khớp platform principle, vì các tổ chức khác nhau có corpus với kích thước rất khác nhau.
- **Hệ quả:**
  - Port `retrieve_evidence` giữ chữ ký; thêm router phân phối theo `corpus_refs`.
  - Cần một registry corpus: org, Template, nguồn, chiến lược, mô tả, cap.
  - Hybrid/rerank và so sánh embedding phụ thuộc eval của team AI.
- **Rủi ro:** mô tả corpus kém sẽ làm agent chọn sai corpus. Retrieval eval kiểm được lỗi này.

## Quan hệ với quyết định khác

- Bổ sung [ADR 005](005-persistence-and-rag-stack.md): pgvector giữ nguyên; thêm keyword search trong cùng Postgres.
- Giữ [ADR 008](008-google-workspace-demo-source.md): Drive/Sheets là nguồn demo.
- Thuộc [ADR 009](009-platform-first-scope-reset.md). Connector và integrations do thành viên team phụ trách, quyết định riêng.

## Sửa đổi 01/10/2026 — baseline hybrid + rerank

- Trạng thái: Accepted — Project Lead quyết trong trao đổi ngày 01/10/2026: "Just add reranker now and treat the hybrid
  search + reranker stack as baseline." Reranker: **LLM rerank qua OpenAI** (dùng OpenAI key sẵn có; không thêm tài khoản
  hay dependency).
- **Baseline mới của corpus `indexed`** thay vector-only của §5: vector (pgvector cosine) + full-text Postgres (cấu hình
  `simple` + `unaccent`, như §9) gộp bằng RRF, rồi rerank bằng LLM. Thêm reranker ngay, không chờ eval như §9 viết.
- **§5 vẫn áp dụng cho mọi thay đổi sau:** chunking, embedding, tham số hybrid/RRF, model rerank... phải vượt baseline
  mới này trên retrieval eval (câu hỏi → passage đúng, theo corpus).
- Hành vi, tham số mặc định và cách thử: [platform core §37](../implementation/platform-core.md#37-truy-xuất-hybrid--rerank-llm-adr-010-sửa-đổi-01102026).
  Tóm tắt: mỗi corpus lấy tối đa 20 ứng viên vector (lọc `min_similarity` của corpus) + 20 ứng viên từ khóa (không lọc
  `min_similarity`), RRF k = 60; một lời gọi model chấm 0..3 tối đa 20 ứng viên, bỏ passage < 1, giữ `top_k` mỗi corpus;
  rerank lỗi/timeout thì giữ thứ tự RRF (ghi limitation), không làm hỏng run. Thông số qua env (`CAI_RETRIEVAL_*`,
  `CAI_RERANK_*`), là đề xuất khởi điểm chưa đo trên eval.
- Nguồn tham khảo (khảo sát của người dùng, 01/10/2026):
  - Canonical, *Hybrid search and reranking: a deeper look at RAG* — https://ubuntu.com/blog/hybrid-search-and-reranking-a-deeper-look-at-rag
  - dbi services, *RAG series: hybrid search with re-ranking* — https://www.dbi-services.com/blog/rag-series-hybrid-search-with-re-ranking/
  - Future AGI, *Best rerankers for RAG (2026)* — https://futureagi.com/blog/best-rerankers-for-rag-2026/
  - Rerank cho tiếng Việt — https://arxiv.org/pdf/2509.09131
  - BGE, *Reranking* tutorial — https://bge-model.com/tutorial/5_Reranking/5.2.html
- Hệ quả: mỗi lần `retrieve_evidence` có thêm một lời gọi model (token rerank ghi log + trace; chưa cộng vào ngân sách
  run — xem platform core §37). Câu hỏi còn mở: thông số tối ưu, model rerank riêng/cross-encoder, chọn chiến lược theo
  corpus trong Template (§1) — chờ retrieval eval.
