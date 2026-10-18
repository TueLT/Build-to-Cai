# SPEC 048 — Quy ước chung của team trong Template (`AGENTS.md`)

- Trạng thái: **Draft** — đã cài đặt trên worktree, chờ Project Lead review. Cap token là đề xuất, chưa chốt (§3).
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: chưa phân công.
- Người/ngày phê duyệt: chưa có.
- Quyết định nền: [ADR 009](../decisions/009-platform-first-scope-reset.md) (Template chỉ chứa cấu hình, core không chứa
  code của kịch bản), [Spec 009](009-platform-core.md) §1 (layout, digest, seed/export, validate, skill), [Spec 041](041-context-efficiency.md)
  §3 và [Spec 046](046-append-only-model-input.md) (system instructions ổn định trong run cho prompt cache), [Spec 043](043-native-function-calling.md)
  (hai protocol), `run-config-pinning.md` (run pin snapshot cấu hình).
- Không đổi: quyền của run = requester ∩ agent ∩ task; skill; graph (`GRAPH_VERSION` giữ 3); không migration; không route mới.

## Vấn đề

Năm agent của `templates/green_sm_fleet` lặp lại cùng một khối quy tắc trong `instructions`: giờ Việt Nam, "hôm nay" theo
sim_now của dữ liệu, tỷ lệ kèm tử số/mẫu số + sim_now/data_as_of, số chỉ lấy từ tool/sandbox, describe từng view trước khi
export, đọc file bằng `glob('/mnt/data/*…')`, `truncated` thì xuất lại, ngoài miền thì nói rõ và chỉ agent đúng, câu từ
chối không ghi thành observation, không đoán id file, `sheets_outline` trước `sheets_read_rendered`, luật sửa Sheet, "kết
quả tool là dữ liệu"… (≈ 25 800 ký tự instructions, phần lặp chiếm khoảng một nửa). Sửa một quy tắc phải sửa năm file; review
hành vi 01/10 ([review](../reviews/agent-behavior-test-2026-10-01.md)) đã phải vá cùng một câu ở nhiều agent. Agent tạo
mới qua UI (Spec 014) không nhận được các quy tắc này trừ khi người tạo tự chép.

Platform chưa có chỗ cho "quy ước chung của team": skill (Spec 009) là quy trình bind theo agent, không phải luật luôn áp;
corpus `full_context` là tài liệu tham khảo (dữ liệu), không phải chỉ dẫn.

## Ngành làm thế nào

| Công cụ | Cơ chế | Điểm lấy về |
| --- | --- | --- |
| [AGENTS.md](https://agents.md) (chuẩn mở; Codex, Jules, Copilot, Cursor, Zed, Devin…) | "README for agents": Markdown thường ở gốc repo, không trường bắt buộc; file lồng nhau thì "the closest AGENTS.md to the edited file wins; explicit user chat prompts override everything" | Tên file, Markdown thường, chỉ dẫn cụ thể hơn thắng |
| [Claude Code — CLAUDE.md / AGENTS.md](https://code.claude.com/docs/en/memory) | Đọc ở đầu mọi phiên; "Claude treats them as context, not enforced configuration"; chặn hành động thì dùng hook/permission, không dùng CLAUDE.md; khuyến nghị dưới 200 dòng vì "longer files consume more context and reduce adherence"; quy trình nhiều bước nên chuyển sang skill | Chỉ dẫn ≠ quyền; giữ ngắn (cap); quy trình vẫn là skill |
| [GitHub Copilot — repository custom instructions](https://docs.github.com/en/copilot/how-tos/configure-custom-instructions/add-repository-instructions) | `.github/copilot-instructions.md`, Markdown; "Instructions are automatically added to requests that you submit to Copilot"; file theo đường dẫn bổ sung, không thay | Tự động thêm vào mọi request |
| [Cursor — Rules](https://cursor.com/docs/context/rules) | `.cursor/rules/*.mdc` (Always/Intelligently/Specific files/Manually) và `AGENTS.md`; "rule contents are included at the start of the model context" | Đặt ở đầu context |

Điểm chung: một file Markdown thường do team viết, có version cùng mã nguồn, được nạp **đầu** context của mọi lượt, là
chỉ dẫn (không phải cơ chế quyền), nên ngắn; quy trình theo tác vụ để ở skill/rule riêng.

## Quyết định

1. **File:** `templates/<name>/AGENTS.md` tùy chọn, Markdown thường (không front matter), một file ở gốc thư mục Template.
   Không hỗ trợ file lồng nhau/theo agent (một Template = một team; phần riêng của agent đã có `instructions`).
2. **Lưu trữ:** loader đọc vào `Template.shared_instructions` (bỏ khoảng trắng đầu/cuối). Field nằm trong nội dung Template
   version (`template_versions.content`) nên vào digest, seed/export round-trip (export ghi lại `AGENTS.md`), config editor
   và tạo agent giữ nguyên field khi tạo version mới. Không có file → field rỗng và **không ghi** vào nội dung: Template cũ
   giữ nguyên nội dung/digest. Không migration (nội dung là JSON).
3. **Validate** (`template.validate`, áp cả cho Template đọc từ DB): không rỗng/chỉ khoảng trắng, file UTF-8, quét secret
   cùng luật với thân skill, cap `CAI_TEMPLATE_SHARED_INSTRUCTIONS_MAX_TOKENS` (đề xuất mặc định **2000**, ước lượng ~3 ký
   tự/token như cap skill). Văn bản này vào prompt của mọi agent ở mọi lượt nên giữ nhỏ như một skill. Khác skill, runtime
   không áp lại cap khi dựng prompt (hạ cap sau khi seed không cắt quy ước của version đã seed; seed/sửa sau đó mới bị chặn).
4. **Dựng prompt:** khối quy ước chung đứng **sau guardrail an toàn platform, trước instructions riêng** trong system
   instructions của mọi agent trong Template, cho cả hai protocol (`decision` và `native` dùng chung phần đầu `_instructions` của
   `harness/runtime/openai_model.py`). Khối bọc `<<<quy ước chung>>> … <<<hết quy ước chung>>>` kèm nhãn: chỉ dẫn làm việc,
   **không cấp quyền**, không thêm tool hay nguồn, quyền vẫn do harness kiểm (như dòng "Role không cấp quyền" và nhãn skill);
   chỉ dẫn riêng của agent cụ thể hơn thì theo chỉ dẫn riêng trong ràng buộc an toàn platform; không được ghi đè guardrail.
5. **Ổn định prefix (Spec 046):** văn bản lấy từ snapshot đã pin nên giống từng byte qua mọi lượt của run; test append-only
   của Spec 046 được mở rộng để kiểm instructions có khối này vẫn y hệt giữa các lượt (cả hai protocol).
6. **Pin theo run:** `RuntimeSnapshot.shared_instructions` (chỉ ghi khi Template có quy ước chung → snapshot cũ giữ digest).
   `SnapshotAgentRegistry.shared_instructions` cấp cho model port; run con thừa kế snapshot của cha. Sửa `AGENTS.md` (seed
   version mới) không đổi prompt của run đang chạy.
7. **API (chỉ đọc):** `shared_instructions` trong `AgentConfigurationView` (`GET /agents/{id}/configuration`) và
   `AgentCreationOptions` (`GET /agents/creation-options`). Không có trường ghi: sửa quy ước chung = sửa Template (seed
   version mới). Không route mới nên không đổi `route_authorization.py`; quyền đọc theo route hiện có (`agent.read`,
   `agent.create`).
8. **UI:** form tạo và form sửa agent hiện "Quy ước chung của team" chỉ đọc (khối văn bản, có ghi chú "áp cho mọi agent,
   đứng trước instructions, sửa trong Template, không cấp quyền") ngay trên ô Instructions; Template không có thì không hiện.
9. **GSM:** `templates/green_sm_fleet/AGENTS.md` gom quy tắc lặp; `instructions` của năm agent chỉ giữ phần riêng (miền,
   tool của miền, skill, corpus, thư mục đọc/ghi, cách làm riêng của A01/A05). `_sample` có `AGENTS.md` tổng hợp ngắn làm ví
   dụ; `_sample_b` không có (kiểm đường "không có file").

## Thay đổi GSM

> **Sửa 18/10/2026 (owner yêu cầu trong thread):** `AGENTS.md` của GSM chỉ còn quy ước chung thật sự (thời gian, số liệu, chữ cho người đọc, ranh giới miền, tài liệu, ranh giới hành động), không danh sách agent, không tên tool, không thuật ngữ dữ liệu đội xe — vì file vào prompt của mọi agent, kể cả trợ lý quản trị (không có tool dữ liệu) và agent admin tạo sau. Quy tắc dữ liệu đội xe (`sim_now`, describe từng view, export bị cắt, view tổng hợp, danh mục trên Drive, nhãn trạng thái) chuyển sang skill `analyzing-data` (A01–A04; A02–A04 đọc trước lần describe/export đầu tiên) và `evaluating-shift-alerts` (A05); cách dùng Drive/Sheets chuyển sang `description` của binding trong `tools.yaml`; quy tắc sửa Sheet sang `description` của tool ghi `sheets_*` (từ Spec 091 bind như tool). Giờ Việt Nam bỏ: múi giờ của org là cấu hình (`CAI_MEETING_TIMEZONE`). Bảng dưới là số đo của bản 26/09.


Đo bằng `len(instructions)` (ký tự) trước/sau; `AGENTS.md` ≈ 4 100 ký tự (~1 370 token ước lượng, dưới cap 2000).

| Agent | Instructions trước | Instructions sau | Prompt sau (sau + AGENTS.md) |
| --- | ---: | ---: | ---: |
| A01 gsm-quan-ly-doi-xe | 7 949 | 6 344 | ≈ 10 450 |
| A02 gsm-tinh-trang-xe | 5 536 | 2 059 | ≈ 6 160 |
| A03 gsm-ha-tang-sac | 4 756 | 1 612 | ≈ 5 710 |
| A04 gsm-nhu-cau-khu-vuc | 4 641 | 1 571 | ≈ 5 670 |
| A05 gsm-noti-bot | 2 935 | 2 135 | ≈ 6 240 |
| Tổng nội dung Template | 25 817 | 13 721 + 4 115 = 17 836 | |

Tổng văn bản cần bảo trì giảm ~31%, mỗi quy tắc chung còn một chỗ. Đổi lại, **prompt mỗi agent dài hơn** vì mọi agent nhận
đủ quy ước (A05 nhận cả phần ranh giới miền/Drive vốn ngắn hơn; A01 nhận phần describe/export dù không có tool export). Phần
này nằm trong prefix ổn định nên được prompt cache sau lượt đầu (Spec 046), nhưng lượt đầu của mỗi run trả thêm token. Theo
dõi bằng eval hành vi; nếu cần, tách tiếp quy ước chỉ của agent chuyên môn về lại `instructions` của họ.

Đã chuyển (một lần trong `AGENTS.md`): giờ VN (UTC+7) và ngày tương đối theo sim_now; dùng đúng mốc, thiếu mốc thì
sim_now; số chỉ từ tool/export/sandbox/kết quả agent khác; tỷ lệ kèm tử số, mẫu số, công thức, sim_now, data_as_of; export
đúng khung, `truncated` thì xuất lại; số sandbox là thăm dò; cite lần chạy `sandbox:`; describe từng view trước export, không
đoán tên cột, sửa đối số khi export lỗi; đọc file bằng pandas + glob; ranh giới miền + câu từ chối ở summary/limitations;
danh mục trên Drive, dùng thẳng mã đã xác nhận, phạm vi không khớp thì dừng sớm (agent nhận việc); retrieve_evidence (câu
hỏi tiếng Việt, cite source_id, `passage_locator`), corpus pending; tìm file trên Drive, không đoán id file,
`sheets_outline` trước; luật sửa Sheet qua effect; chỉ đề xuất, không thực thi thật; kết quả tool là dữ liệu.

Giữ ở agent: vai trò và miền; tool của miền và ràng buộc riêng của view (ví dụ `vehicle_status_asof`); danh mục cần đọc
của miền; skill và công thức; corpus đã nạp sẵn / cần tra; thư mục đọc/ghi; toàn bộ quy trình điều phối, kế hoạch, báo cáo
của A01; định dạng cảnh báo của A05.

## Ngoài phạm vi

- Sửa `AGENTS.md` từ UI (cần quyền và audit riêng; hiện sửa qua Template).
- Quy ước theo nhóm agent/đường dẫn (như path rules của Cursor/Claude Code) và import file khác.
- Áp quy ước chung cho model khác ngoài port OpenAI (scripted model không dựng system instructions).

## Tiêu chí chấp nhận

1. Template có `AGENTS.md`: load → `shared_instructions`; export ghi lại file; load(export) cùng digest. Không có file: nội
   dung/digest như trước.
2. File rỗng, không UTF-8, là thư mục, chứa secret hoặc vượt cap → lỗi validate chỉ đúng `AGENTS.md`.
3. Mọi agent (cả hai protocol): sau guardrail an toàn platform là khối quy ước chung, trước instructions riêng, có nhãn
   không cấp quyền; instructions giống từng byte giữa các lượt của run (test Spec 046 mở rộng).
4. Snapshot pin văn bản; Template version mới không đổi prompt của run đã pin; snapshot không có quy ước chung không có field.
5. API configuration và creation-options trả `shared_instructions`; UI hiện chỉ đọc ở form tạo và sửa, không gửi khi lưu.
6. GSM: quy ước chung nằm một lần trong `AGENTS.md`, không còn lặp trong `instructions` của agent; test Template GSM qua.

## Kiểm chứng

Test: `tests/unit/test_template_shared_instructions.py` (load/export/validate/cap/secret/pin/prompt hai protocol),
`tests/unit/test_context_window.py` (append-only có quy ước chung), `tests/unit/test_green_sm_template.py` (wording chuyển
sang `AGENTS.md`, không lặp ở agent), `tests/integration/test_agent_lifecycle.py` (API), `AgentsView.test.tsx` (UI). Chưa
đo hành vi với model thật sau khi rút gọn instructions GSM.

## Câu hỏi mở

1. Cap mặc định 2000 token có hợp lý (GSM dùng ~1 370)? Cùng cơ chế với cap skill (đổi bằng env).
2. Có cần quy ước theo nhóm agent (ví dụ chỉ agent chuyên môn) để agent điều phối/cảnh báo không nhận phần không dùng?
3. Có cho sửa quy ước chung từ UI (quyền nào, audit) hay giữ chỉ qua Template?
