# SPEC 040 — Hội thoại chính gọn: việc của agent con chỉ ở trao đổi giữa agent

- Trạng thái: **Draft (đã cài đặt, chờ Project Lead duyệt)**.
- Nhánh: chưa tạo.
- Quyết định nền: [Spec 037](037-agent-threads.md) (trao đổi giữa agent, chỉ xem; hội thoại chính chỉ còn tin của agent
  gốc, thẻ giao việc, câu hỏi/phiếu duyệt của agent con), [Spec 025](025-run-activity-timeline.md) (dòng hoạt động),
  [Spec 024](024-agent-code-sandbox.md) (thẻ code đã chạy trong sandbox), [Spec 021](021-real-answer-streaming.md) (stream câu trả
  lời), [basic-conversation-flows](../implementation/basic-conversation-flows.md).
- Yêu cầu của Project Lead (từ một run GSM thật, A01 điều phối A02/A03/A04): "những gì xem được khi bấm vào trao đổi thì
  không hiện ở hội thoại chính".

## Vấn đề

Sau Spec 037, kết quả của agent con đã chuyển vào trao đổi, nhưng hội thoại chính vẫn còn:

1. Dưới tin xin duyệt bước / câu trả lời của A01 có hàng chục dòng "Xem kết quả tool: drive_search", "… code_sandbox",
   "… sheets_outline" — mỗi lần agent con gọi tool một dòng. Lý do: `messages.source_refs` của run cha là **lineage**
   để kiểm lại quyền nguồn (`PgRunStore._publish_message` gom mọi SourceRef trong `assignments.result` của run con, gồm
   cả `tool_results` con chưa dẫn). Ví dụ đo trên dữ liệu chạy thử: câu trả lời của A01 có 37 nguồn, A01 tự dẫn 6.
2. Dòng "Nguồn: gsm-quy-dinh-chung · Mô phỏng", "Nguồn: gsm-tram-sac …" (nguồn corpus, phần lớn của agent con), mỗi
   nguồn một dòng.
3. Thẻ "Code đã chạy trong sandbox" của từng agent con.
4. Khối hoạt động mở luôn các bước bên trong của agent con ("Đã suy nghĩ …", tool, bước lỗi) dưới dòng thu gọn kiểu
   "A04 · đang suy nghĩ · 26/48 bước".

## Mục tiêu

Hội thoại chính chỉ còn:

- tin của người;
- tin của agent gốc (câu hỏi, phiếu duyệt bước/phiếu duyệt, câu trả lời cuối);
- câu hỏi/phiếu duyệt của agent con mà người phải trả lời (nhãn "{agent} hỏi"/"xin duyệt" của Spec 037);
- mỗi lần **agent gốc** giao việc một thẻ giao việc (Spec 037: trạng thái, "đang ở chỗ ai", "Xem trao đổi →");
- khối hoạt động chỉ có **bước của chính agent gốc**; việc giao cho agent con là một dòng có "Xem trao đổi →".

Không xóa gì: mọi thứ khác chuyển vào trao đổi (và "Xem các bước" của trao đổi) hoặc sau một chip/nút mở.

## Ngoài phạm vi

- Bảng "Tiến độ" bên phải (chấm không nhãn: nhận việc + mỗi run con + kết luận): Spec 042 thay bằng các bước kế hoạch.
  Spec này không đổi bảng đó; mục "Nguồn tham chiếu" của bảng vẫn liệt kê mọi nguồn của yêu cầu.
- Đổi lineage nguồn hay cách kiểm quyền nguồn (message vẫn bị ẩn khi viewer mất `source.read` trên bất kỳ nguồn nào của
  lineage, như trước).
- Thẻ tranh luận (Spec 019): giữ như cũ (cả cây), vì phân xử là việc của requester ở hội thoại chính.
- Stream, polling: không đổi (Spec 021/025/037).

## 1. Chỗ hiển thị

| Nội dung | Hội thoại chính | Trao đổi giữa agent |
| --- | --- | --- |
| Tin của agent gốc | Có | — |
| Câu hỏi/phiếu duyệt của agent con, agent cháu | Có (nhãn của Spec 037) | Nhắc lại |
| Thẻ giao việc | Chỉ việc agent gốc giao trực tiếp | Việc agent con giao tiếp: mục `delegation` trỏ trao đổi con |
| Bước của agent (suy nghĩ, tool, code) | Chỉ của agent gốc | "Xem các bước của {agent}" |
| Thẻ "Code đã chạy trong sandbox" | Chỉ lần chạy của agent gốc (thu gọn) | Lần chạy của agent con |
| Nguồn | Chip "N nguồn" — nguồn agent gốc tự dẫn | Chip "N nguồn" ở kết quả (hoặc mục lỗi) — nguồn agent con thu thập |
| Trạng thái chờ người, nút "Mở phiếu duyệt" trên tiêu đề khối hoạt động | Tính cả cây | — |

## 2. Nguồn: chip "N nguồn"

- Mỗi tin nhắn có nguồn hiện **một chip "N nguồn"** (N = số `source_id` khác nhau), thu gọn mặc định; bấm mở danh sách
  ngay dưới tin nhắn. Mỗi mục như trước: tool MCP và sandbox có nút xem kết quả đã lưu (kiểm quyền + phiên bản ở server);
  nguồn corpus là dòng "Nguồn: {id} · Mô phỏng". Nguồn corpus nằm trong cùng chip.
- Phiếu duyệt (ApprovalPanel) và chi tiết task vẫn hiện thẳng danh sách bằng chứng (người duyệt cần thấy ngay).
- Dùng chung cho trang trao đổi.

### Phân biệt nguồn của agent gốc và nguồn của agent con

Không có dữ liệu sẵn ở web để biết nguồn thuộc run nào (`SourceRef` không mang run; nguồn corpus không có `call_id` để
đối chiếu với dòng hoạt động), nên API suy ra lúc đọc, từ dữ liệu đã lưu, không thêm cột/migration:

- **Nguồn con** của message = `source_id` có trong `assignments.result` của các run con trực tiếp của run của message
  (đúng phần lineage mà `_publish_message` gom từ kết quả con).
- **Nguồn tự dẫn** = `source_id` mà run của message dẫn trong `runs.output`: SourceRef trong output, danh sách ID dưới
  khóa `source_refs` (report, observations, hypotheses) và `citations`. Nguồn con mà agent gốc dẫn lại (vd số liệu agent
  con đọc) là nguồn của agent gốc và vẫn ở chip của nó.
- `Message.child_source_ids` = nguồn con mà agent của message không tự dẫn (thứ tự theo `source_refs`). Hội thoại chính
  ẩn các nguồn này khỏi chip. `source_refs` vẫn đủ lineage (không đổi kiểm quyền). Message của run không giao việc có
  danh sách rỗng; dữ liệu cũ có ngay (suy ra lúc đọc).
- Trao đổi (`GET .../threads/{id}`): mục `result` của agent con mang thêm lineage trong `assignments.result` của nó
  (trước đây kết quả cuối của agent con thường có 0 nguồn vì output của nó không chứa `tool_results`). Run con lỗi không
  có kết quả cuối: nguồn gắn vào mục `failure`, chỉ những nguồn viewer còn `source.read`. Mục `result` bị ẩn nội dung khi
  viewer mất quyền một nguồn, như history.
- Đã biết: message phiếu duyệt bước dùng `runs.output` hiện tại của run (sau khi run xong là output cuối), nên với phiếu
  duyệt cũ "nguồn tự dẫn" lấy theo lần dẫn cuối của run — gần đúng, không sai quyền (chỉ ảnh hưởng chỗ hiển thị).

## 3. Khối hoạt động và dòng hoạt động

- `ActivityBlock`: chỉ run con **trực tiếp** của run gốc (mỗi run một thẻ giao việc); tiến độ "x/y" tính trên các run đó.
  Trạng thái chờ người và nút mở phiếu duyệt vẫn tính cả cây (câu hỏi của agent cháu vẫn cần người).
- `RunTimeline` ở hội thoại chính (`ownStepsOnly`): cây bước chỉ có bước của run gốc; dòng "Giao việc cho B" không còn
  nhánh con, có "Xem trao đổi →". Dòng thu gọn: agent gốc + việc agent gốc đang làm (vd "A01 · đang giao việc cho A02,
  A03"), thời gian của cả yêu cầu, ngân sách bước/token **của cả cây** (vì ngân sách là của cây). "Xem các bước · N bước
  suy nghĩ" đếm bước của agent gốc.
- Trang trao đổi: "Xem các bước của {agent}" như Spec 037 (cây đầy đủ của run con); thêm thẻ "Code đã chạy trong sandbox"
  của run con (đọc `GET /runs/{child}`; `has_sandbox`).

## 4. API

- `Message.child_source_ids: list[str] = []` (`api/schemas/views.py`, `api/mappers.py`); tính trong
  `PlatformServices.list_messages` sau kiểm quyền nguồn, bằng `task_services/message_sources.py`
  (`mark_child_sources`, `source_ref_dicts`, `cited_source_ids`). Hai truy vấn mỗi trang message (assignments theo
  `parent_run_id`, runs theo `run_id`), chỉ khi trang có message của run có nguồn.
- `AgentThreadServices.get`: thêm lineage của kết quả con vào mục `result`/`failure` (§2).
- Không thêm route, event hay quyền mới; contract cập nhật bằng `api.export_contracts` + `gen:types`.

## 5. Chuẩn ngành

Sản phẩm agent nhiều bước đều giữ hội thoại chính là lời của agent chính; chi tiết của agent con/tool nằm sau một chỗ
mở rộng hoặc một khung nhìn riêng:

- Claude Code: subagent chạy trong context riêng và "returns results"; transcript của subagent lưu riêng, không thuộc
  hội thoại chính — https://code.claude.com/docs/en/sub-agents .
- Hệ thống nghiên cứu nhiều agent của Anthropic: agent con là "bộ lọc", chỉ trả phần cô đọng cho agent điều phối; trích
  dẫn được gắn ở bước cuối cho câu trả lời của agent điều phối — https://www.anthropic.com/engineering/multi-agent-research-system .
- Mẫu UI "agent activity" (ChatGPT agent mode, các hệ design system): log suy nghĩ/bước/tool hiện trong khung giới hạn
  khi đang chạy rồi "collapsed behind a summary disclosure" khi xong — https://ui.hightouch.com/components/agent-activity .
  xAI Grok Bot (tham khảo của Spec 037): phần bàn giao giữa bot là cuộc trò chuyện riêng trên sidebar.

## 6. Kiểm chứng

- Backend: `tests/unit/test_message_sources.py` (gom SourceRef lồng nhau, đọc nguồn tự dẫn từ output);
  `tests/integration/test_root_and_child_sources.py` (agent gốc không dẫn → mọi nguồn là nguồn con và trao đổi của agent
  con có đủ các nguồn đó; agent gốc dẫn lại số liệu của agent con → nguồn đó không bị đánh dấu, nguồn agent cháu thì có).
- Web: `MessageSources.test.tsx` (chip đếm nguồn khác nhau, mở danh sách, corpus trong chip, `hiddenIds`, chế độ không
  thu gọn), `ConversationView.test.tsx` (không có dòng tool/corpus của agent con; sandbox của agent con không gọi API ở
  hội thoại chính; chỉ thẻ giao việc trực tiếp; khối hoạt động chỉ có bước agent gốc; câu hỏi của agent cháu vẫn ở hội
  thoại chính), `RunTimeline.test.tsx` (`ownStepsOnly`), `AgentThreadView.test.tsx` (sandbox + chip nguồn của agent con
  trong trao đổi). E2E `run-activity.spec.ts`, `connections.spec.ts`, `mcp-tool.spec.ts` sửa theo chip/trao đổi.
- Model scripted, dữ liệu tổng hợp của Template mẫu; không phải bằng chứng chất lượng trả lời của model thật.

## Câu hỏi mở

- Q40.1: agent gốc dẫn một nguồn của chính nó mà lineage không có (ví dụ đo được: `gsm-ke-hoach` trong
  `report.source_refs` của A01 nhưng không có trong `messages.source_refs`, vì lineage chỉ gom SourceRef trong output và
  kết quả con, không gom `tool_results`/`knowledge_results` của chính run gốc). Chip chỉ đếm nguồn có trong lineage. Có
  thêm nguồn của chính run gốc vào lineage không (đổi `_publish_message`, ảnh hưởng kiểm quyền)?
- Q40.2: mục "Nguồn tham chiếu" của bảng bên phải vẫn liệt kê cả nguồn của agent con (theo yêu cầu). Giữ, hay chỉ nguồn
  của agent gốc khi Spec 042 thay bảng?
- Q40.3: thẻ tranh luận của run con (nếu agent con điều phối tranh luận) vẫn ở hội thoại chính. Giữ, hay chỉ giữ khi tranh
  luận chờ requester phân xử?
