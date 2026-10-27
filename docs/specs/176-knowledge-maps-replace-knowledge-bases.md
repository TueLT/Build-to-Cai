# SPEC 176 — Bản đồ tài liệu thay kho tri thức: skill chỉ đường, agent đọc tài liệu khi cần

- Trạng thái: **Draft, đã cài trên nhánh của PR** — owner (Project Lead) đã chốt hướng trong thread "Grill me to spec
  changes" và bảo bắt đầu cài; chờ owner review PR và full suite trên laptop.
- Issue/PR: PR spec của thread "Grill me to spec changes" (cùng Spec 174, 175, 177, 178).
- Owner và nhóm phối hợp: BE (tháo kho tri thức) + FE (gỡ màn kho tri thức) + Template (Template khởi đầu, skill trợ lý
  quản trị).
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead — duyệt hướng trong thread; văn bản chờ review PR.
- Nền: [ADR 010](../decisions/010-knowledge-retrieval-strategies.md) (chiến lược kho tri thức),
  [Spec 053](053-outline-corpus-strategy.md) (`outline`), [Spec 063](063-tools-skills-naming-and-capabilities.md) §3 (skill là
  thư mục, `skill_load` đọc thân và tệp kèm), [Spec 088](088-creating-skills.md), [Spec 090](090-admin-assistant-template-files.md)
  (`template_update`, thẻ diff), [Spec 093](093-space-documents-status-and-autoload.md) (tài liệu của space),
  [Spec 175](175-personal-or-shared-connectors.md) (agent đọc Drive bằng tài khoản người hỏi).
- **Thay** [Spec 163](163-admin-assistant-org-drive.md) §"kho tri thức từ thư mục Drive" và đưa ADR 010, Spec 053, Spec 093
  (phần corpus) về trạng thái Legacy.
- Nghiên cứu: `/mnt/project-files/architecture/connections-and-knowledge-research.md` §2–§3.

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `e8ee634`.

## Hiện trạng (trước spec này)

- Kho tri thức (corpus) khai ở `corpora.yaml` của Template; nguồn duy nhất ngoài fixture test là `workspace_drive`, đọc bằng
  **tài khoản Google của tổ chức** (`templates/green_sm_fleet/corpora.yaml`). Nội dung nạp thành snapshot, `indexed` vào
  pgvector, `outline` và `full_context` vào context đầu run (`backend/knowledge/`, `backend/harness/runtime/corpus_context.py`).
- Agent tìm bằng built-in `knowledge_search` / `knowledge_read` (`backend/agents/tool_catalog.py`); rerank là một lời gọi model.
- Nạp lại bằng nút Làm mới (`POST /api/v1/corpora/{corpus_id}/refresh`), tự nạp trong worker
  (`backend/knowledge/corpus_autoload.py`, `CAI_CORPUS_AUTOLOAD_SECONDS`) và CLI (`npm run google:ingest`). Màn: phần Kho tài
  liệu của trang Kết nối (`CorporaSection.tsx`), trạng thái tài liệu của space (`SpacesTab.tsx`, Spec 093), chọn corpus khi
  tạo agent và ở màn Template.
- Kho tri thức không theo quyền từng người: ai được cAI cho đọc corpus thì đọc mọi đoạn đã nạp, dù trên Google họ không mở
  được file gốc. Điều đó ngược với Spec 175 (agent chỉ thấy những gì người hỏi thấy).
- Template khởi đầu bind `knowledge_search` / `knowledge_read`; skill `using-org-drive` dạy trợ lý quản trị đề xuất
  `corpora.yaml` (Spec 163).

## Cách ngành làm

| Nguồn | Cách giữ tri thức | Tươi bằng cách nào | Link |
|---|---|---|---|
| Grok Bot Team Bots (north star) | Owner tải **file** (.txt, .md, .csv, .json, .yaml, tối đa 256.000 ký tự) và **skill**; dữ liệu sống qua connector của người hỏi; không đồng bộ Drive | Owner thay file; skill lưu từ chat ("Save the process … as a skill") | `/mnt/project-files/research/north-star/grok-bot-docs.md` |
| Claude (Projects, connector Google) | Kiến thức project nằm trong context; RAG chỉ tự bật khi gần trần context; connector đọc khi được hỏi, không index hàng loạt | "Google Docs added to chats and projects sync directly from Google Drive" | [RAG for projects](https://support.claude.com/en/articles/11473015-retrieval-augmented-generation-rag-for-projects), [Google connectors](https://support.claude.com/en/articles/10166901) |
| Claude Code | Bỏ index embedding, dùng **agentic search** | "It outperformed everything else by a lot"; index "drifts out of sync" | [OfficeChai (Boris Cherny)](https://officechai.com/ai/claude-researcher-explains-how-agentic-search-performed-better-than-rag-for-code-generation/) |
| Anthropic, context engineering | Agent giữ "lightweight identifiers" (đường dẫn, link) và nạp chi tiết bằng tool lúc cần | File đầu (CLAUDE.md) người hoặc agent sửa | [anthropic.com](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) |
| llms.txt | Một file Markdown nhỏ: tóm tắt + danh sách `[tên](url): ghi chú`; agent theo link lấy chi tiết | Nền tảng tài liệu sinh tự động hoặc viết tay | [llmstxt.org](https://llmstxt.org/index.md) |
| Corpus2Skill (nghiên cứu) | Biên dịch corpus thành thư mục skill: SKILL.md, INDEX.md có id + tiêu đề, `get_document` lấy nguyên văn; không vector index | Biên dịch một lần, "does not yet support incremental updates", cũ cho tới khi biên dịch lại | [arXiv 2604.14572](https://arxiv.org/pdf/2604.14572) |
| Agent Skills | Tệp kèm chỉ đọc khi cần; lượng context gói được "effectively unbounded" | Skill là file có version | [anthropic.com](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills) |
| ChatGPT Business/Enterprise | App đồng bộ có index, đồng bộ cả quyền để mỗi người "only discover content … they can already access" | Đồng bộ quyền định kỳ; nặng | [help.openai.com](https://help.openai.com/en/articles/10847137-chatgpt-apps-with-sync) |

Điểm chung của nền tảng cho nhóm nhỏ: bản đồ nhỏ nạp trước, chi tiết đọc đúng lúc bằng quyền của người hỏi; index đồng bộ
theo quyền là lựa chọn của nền tảng doanh nghiệp lớn. Bản đồ trỏ tới **thư mục** chỉ cũ khi thư mục bị dời, vì agent liệt kê
thư mục lúc đọc.

## Mục tiêu

1. Tháo kho tri thức khỏi sản phẩm (như Telegram, ADR 012): agent không còn tool kho tri thức, Template không nạp
   `corpora.yaml`, không màn và không nạp nền; code và bảng giữ lại.
2. Thay bằng **bản đồ tài liệu**: một skill cho mỗi chủ đề, nói tài liệu nào nằm ở thư mục Drive nào và khi nào đọc; agent
   liệt kê và đọc thư mục ngay lúc cần bằng tài khoản theo chế độ của connector (Cá nhân: của người hỏi, Spec 175).
3. Trợ lý quản trị dựng và làm mới bản đồ từ thư mục admin chỉ, qua thẻ diff như mọi thay đổi Template; không có làm mới
   theo lịch.

## Ngoài phạm vi

- Index theo quyền từng người (đồng bộ ACL như ChatGPT Enterprise, Glean): thiết kế mới nếu cần sau.
- Làm mới bản đồ theo lịch (routine) hoặc tự phát hiện thay đổi thư mục.
- Xóa code `backend/knowledge/` hay bảng `knowledge_*` (chỉ tháo).
- File đính kèm trong hội thoại (Spec 169): không đổi.

## Thiết kế

```mermaid
flowchart LR
  admin["Admin: dựng bản đồ từ thư mục này"] --> assistant["Trợ lý quản trị liệt kê thư mục"]
  assistant --> diff["Thẻ diff: skill bản đồ + gắn cho agent"]
  diff -->|"admin duyệt"| skill["Skill bản đồ trong Template"]
  ask["Người hỏi agent"] --> load["skill_load bản đồ"]
  skill --> load
  load --> list["drive_list thư mục, drive_read tệp"]
  list -->|"bằng tài khoản người hỏi"| answer["Trả lời, kèm link nguồn"]
  list -->|"không thấy"| stale["Nói bản đồ có thể cũ, nhờ admin làm mới"]
  list -->|"không có quyền"| noaccess["Nói người hỏi chưa có quyền trên Google"]
```

### §1 Tháo kho tri thức

Như Telegram: chức năng ngừng hoạt động, code còn để tham khảo. Mọi chỗ tháo đọc một công tắc
`backend/knowledge/legacy.py` (`WIRED = False`); test cũ dùng corpus làm nguồn bằng chứng bật lại bằng fixture
`legacy_knowledge` (như test Telegram tự gắn router), test mới chạy với công tắc tắt.

- **Agent:** bỏ `knowledge_search` / `knowledge_read` khỏi danh mục built-in đưa cho model; không nạp `outline` /
  `full_context` vào context đầu run (`corpus_context.py` không được gọi từ runner); bỏ hàng đợi tự nạp corpus của runner và
  space (`corpus_autoload`). Registry không ghim snapshot corpus cho run (`corpus_snapshots` của run rỗng).
- **Template:** loader vẫn đọc được `corpora.yaml`, field `corpora` của agent và binding `knowledge_*` trong Template version
  cũ (không vỡ version đã ghim) nhưng bỏ qua chúng; màn Template ghi "Kho tri thức đã ngừng; dùng bản đồ tài liệu". Validator
  báo cảnh báo (không chặn) khi Template còn các phần này; Template trong repo không còn chúng. Fixture test `_sample` /
  `_sample_b` giữ `corpora.yaml` làm ca "version cũ" (tiêu chí 2). Trình sửa Template chỉ hiện mục Kho tri thức khi version
  còn corpus (xem và xóa, không thêm mới).
- **API:** `backend/api/corpora.py` không gắn vào `api.main` (`GET /api/v1/corpora`, `POST /api/v1/corpora/{id}/refresh` →
  404); gỡ khỏi `test_api_v1_routes.py` và `route_authorization.py`. Cùng lý do: gỡ `POST /api/v1/admin/spaces/{org_id}/corpora/refresh`
  và field `corpora` của dòng space; Tổng quan quản trị không còn mục "tài liệu chưa nạp"; cảnh báo quyền đọc corpus
  (Spec 095) của thẻ `template_update` và ticket tắt.
- **Web:** gỡ phần Kho tài liệu (`CorporaSection.tsx`), trạng thái tài liệu của space trong `SpacesTab.tsx`, chọn corpus ở
  `AgentCreateForm.tsx` và form Template, dòng corpus ở Inspector, Thư viện và thống kê Template.
- **Script:** bỏ `npm run google:ingest` và `npm run knowledge:search` khỏi `package.json`; `tools/google/ingest_demo_corpus.py`
  và luồng nạp cũ bằng refresh token (`backend/integrations/google_auth.py`, ADR 008) giữ code, không còn đường gọi.
- **Cấu hình:** biến kho tri thức rời `.env.example` theo Spec 177 (`CAI_RETRIEVAL_*`, `CAI_RERANK_*`,
  `CAI_OUTLINE_MAX_SECTIONS_PER_CALL`, `CAI_CORPUS_AUTOLOAD_SECONDS`, `CAI_TEMPLATE_FULL_CONTEXT_MAX_TOKENS`,
  `CAI_GOOGLE_CLIENT_ID`, `CAI_GOOGLE_CLIENT_SECRET`, `CAI_GOOGLE_INGESTION_REFRESH_TOKEN`).
- **Tài liệu:** ADR 010, Spec 053 và phần corpus của Spec 093 thêm dòng trạng thái **Legacy** trỏ về spec này.

### §2 Bản đồ tài liệu

Bản đồ là **skill thường** (Spec 063 §3), không có loại skill mới và không có code nền tảng mới:

- `skills/ban-do-<chủ-đề>/SKILL.md`, front matter: `skill_id: ban-do-<chủ-đề>`, `name`, `description` = khi nào dùng
  ("Khi cần quy định, quy trình hoặc biểu mẫu về <chủ đề>"), `required_tools: [drive_list, drive_read, drive_export_text,
  drive_search]`.
- Thân, bố cục cố định:
  - **Nội dung:** vài câu về chủ đề và ai thường hỏi.
  - **Nguồn:** bảng `Thư mục hoặc tệp | Link | Chứa gì | Khi nào đọc`; trỏ **thư mục** là chính, chỉ ghi tệp cho vài tài liệu
    gốc. Link chứa id Drive để đọc thẳng, khỏi tìm (`drive_search` chậm 9–20 giây mỗi lần, chỉ tìm theo từ khóa).
  - **Cách đọc:** liệt kê thư mục bằng `drive_list`, đọc bằng `drive_read` (dài: `drive_export_text`), dẫn link nguồn trong câu
    trả lời. Không thấy thư mục hoặc tệp → `drive_search` trong thư mục cha, rồi nói với người hỏi bản đồ có thể đã cũ và nhờ
    admin làm mới. Không có quyền → nói người hỏi chưa có quyền xem thư mục đó trên Google Drive, nhờ người quản lý thư mục
    chia sẻ; không đoán hay gợi ý nội dung.
- Bản đồ lớn hơn trần một skill (`CAI_TEMPLATE_SKILL_MAX_TOKENS`) thì bảng Nguồn chuyển sang `references/nguon.md`, thân
  SKILL.md giữ phần Nội dung và Cách đọc và nói đọc tệp kèm bằng `skill_load(path)`.
- Agent dùng bản đồ phải có các tool Drive trong `required_tools` (validator có sẵn) và phạm vi thư mục
  (`connector_scopes`, Spec 039/047) bao các thư mục trong bản đồ; trợ lý đề xuất phạm vi trong cùng thẻ diff.

### §3 Trợ lý quản trị dựng và làm mới bản đồ

- Skill mới của Template khởi đầu `building-knowledge-maps` (thay phần corpus của `using-org-drive`, nay là
  `using-google-drive`, Spec 175 §6):
  1. Admin chỉ thư mục (link hoặc tên) và nói agent nào cần.
  2. Trợ lý `drive_list` từng thư mục (bằng tài khoản theo chế độ connector: Cá nhân là Drive của chính admin), đọc vài tài
     liệu tiêu biểu để viết cột "Chứa gì" và "Khi nào đọc".
  3. Một `template_update`: thêm `skills/ban-do-<chủ-đề>/`, thêm skill vào `skills` của agent, bind tool Drive còn thiếu, thêm
     phạm vi thư mục. Thẻ diff như mọi thay đổi Template (Spec 090).
  4. Làm mới: admin nói "cập nhật bản đồ <chủ đề>" → trợ lý liệt kê lại thư mục, đề xuất diff của bảng Nguồn.
- Skill nhắc: bản đồ hiện cho mọi người dùng agent, nên chỉ ghi tên thư mục và mô tả ai cũng được biết; không chép nội dung
  tài liệu vào skill (chép thì người không có quyền trên Google vẫn đọc được).

## Quyết định

1. **Tháo kho tri thức, giữ code và bảng** (owner: "unwire it"), như Telegram.
2. **Bản đồ tài liệu là skill thường**, trỏ thư mục, agent đọc lúc cần bằng tài khoản theo chế độ connector (owner: skill
   cho agent hình dạng của kho, agent tự mở đúng file khi cần).
3. **Trợ lý quản trị làm mới khi admin nhờ**, qua thẻ diff; không làm mới theo lịch (owner).
4. **Template version cũ còn `corpora.yaml` vẫn nạp được nhưng bỏ qua kho tri thức**, để org đang chạy không vỡ.
5. Sản phẩm khả dụng trước: không index theo quyền; thêm sau là thiết kế mới (cần đồng bộ quyền), không dựa vào code đã tháo.

## Tiêu chí chấp nhận

1. Danh mục tool của agent không còn `knowledge_search` / `knowledge_read`; context đầu run không có mục lục corpus;
   `GET /api/v1/corpora` → 404; web không còn màn kho tri thức.
2. Org có Template version cũ với `corpora.yaml` và agent bind corpus: run chạy bình thường, không lỗi, không nạp corpus.
3. Admin nhờ trợ lý dựng bản đồ từ hai thư mục Drive → thẻ diff có `skills/ban-do-*/SKILL.md` đúng bố cục, skill gắn cho agent
   được chọn, tool Drive và phạm vi thư mục đủ; duyệt xong agent đó dùng được.
4. Người có quyền trên thư mục hỏi agent → agent đọc tệp trong thư mục và dẫn link; người không có quyền hỏi cùng câu → agent
   nói chưa có quyền, không lộ nội dung.
5. Đổi tên một thư mục trong bản đồ → agent báo bản đồ có thể cũ; admin nhờ làm mới → thẻ diff sửa bảng Nguồn.

## Test

- Unit: danh mục built-in không có tool kho tri thức; loader bỏ qua `corpora.yaml` và field `corpora` của version cũ kèm cảnh
  báo; route corpus không gắn (`test_api_v1_routes.py`); Template khởi đầu hợp lệ với `building-knowledge-maps`.
- DB: test runner của version cũ có corpus (`backend/tests/integration/`): run xong, không có snapshot mới, không có job tự nạp.
- Web: test của các màn đã gỡ xóa theo; màn Template hiện dòng "Kho tri thức đã ngừng" khi version còn `corpora.yaml`.
- E2E: `tests/e2e/documents.spec.ts` là file đính kèm (Spec 169), không có ca kho tài liệu; `connections.spec.ts` bỏ khối
  Corpus (kiểm khối không còn); thêm bước trợ lý quản trị dựng bản đồ từ hai thư mục bằng model scripted và server Google
  fake, duyệt thẻ diff, rồi dùng `/ban-do-xe-dien` (`tests/e2e/admin-drive.spec.ts`). Tiêu chí 4 (người không có quyền) cần
  kết nối Cá nhân của Spec 175, test cùng spec đó.

## Việc của owner

Không có (kết nối cá nhân xin `drive.readonly`, owner đã chọn ở Spec 175 §7).

## Hạn chế

- Bản đồ cũ khi thư mục bị dời hoặc đổi tên cho tới khi admin nhờ làm mới.
- Không có tìm theo nghĩa: agent dựa vào bảng Nguồn, tên thư mục, tên tệp và tìm theo từ khóa của Drive.
- Đọc trực tiếp tốn thời gian và token hơn một lần tìm trong index; câu hỏi cần nhiều tài liệu sẽ chậm hơn trước.
