# Flow cơ bản — chat và human input

> **Legacy / tham khảo GSM v0.** Tài liệu này mô tả flow giai đoạn GSM v0 (trước Spec 009). Nội dung GSM (agent, policy, fixture trong `configs/`, headline, handoff HR, luật T10, đường cấu hình file-based) đã bị gỡ khỏi `main` ở Spec 009 Phase F và còn ở nhánh `legacy/full-scope`. Tên file, lệnh và ID nêu dưới đây có thể không còn tồn tại. Cơ chế hiện hành: [platform-core.md](platform-core.md).

> 20/09/2026 · Implementation để review theo yêu cầu “hoàn thiện từng flow cơ bản trước”. Phạm vi F02/F04/F05/F25, Spec 003–005. Branch dựa trên PR #17; không tự merge PR hoặc coi toàn hero flow đã hoàn tất.

## Đã nối

- **Chat:** tạo/chọn conversation → POST message → queue FIFO → worker → model → trạng thái run, message trả lời và outbox cùng transaction → FE đọc history. Refresh mở lại được conversation. Chỉ root run công bố câu trả lời; child results không tự đưa vào chat.
- **Context lượt sau:** các message của lượt trước đã finished, cùng conversation và target agent; không nạp message của lượt tương lai còn queued. Tin @ nhiều agent (một request mỗi agent, cùng một message — sửa đổi Spec 055, 04/10/2026) vào history của từng agent đó đúng một lần; tin phòng không @ agent không thuộc lượt nào nên không vào history. History chỉ mang SourceRef thuần (không nút báo cáo của agent con, không field hiển thị — sửa đổi Spec 050). Không tự copy history sang specialist. Budget cấu hình `CAI_CONTEXT_HISTORY_MESSAGES=40`, `CAI_CONTEXT_HISTORY_CHARS=40000` (Spec 050 §8; trước đó 20 / 12000) là giá trị khởi điểm kỹ thuật chỉnh được, chưa phải auto-compaction hoặc SLA đã đo. Trần ký tự đếm mọi thứ gửi model của message: text + handle nguồn + dòng chú giải lần đầu do message đưa vào. Message không vừa phần trần còn lại không bị cắt giữa nội dung: được thay bằng một dòng ghi chú (tác giả, số ký tự, "vượt trần history, không đưa vào") và vòng lặp tiếp tục với message cũ hơn (không dừng ở message dài). Lượt hiện tại vẫn là objective riêng. Spec 054: câu tiến độ (message `progress`) không bao giờ vào history; tin kết quả/chờ duyệt vào history dạng summary + report nối dòng (observation, "Giả thuyết: …", "Giới hạn: …") như trước, dù web hiện report riêng trong "Chi tiết & nguồn" (xem [platform-core §47](platform-core.md#47-điều-người-dùng-thấy-tiến-độ-trực-tiếp-câu-trả-lời-đầy-đủ-phiếu-duyệt-nói-rõ-việc-spec-054-slice-1)).
- **Human input:** model trả `human_request/input` với câu hỏi trong `summary` → adapter chuyển thành `question` → graph lưu revision, interrupt → lưu câu hỏi và wait → human gửi reply đúng wait → API lưu bền → worker kiểm lại quyền và resume cùng `run_id/thread_id`. Reply không tạo turn request mới. Hai lần hỏi dùng hai wait khác nhau.
- **Approval hiện có:** FE dùng `proposal_id` do API trả, không suy đoán `<run_id>:proposal`. Sau decision, FE tiếp tục theo dõi run. Notification chủ động cho approver vẫn chưa bổ sung trong task này.

## Contract và quyền

`RunView` bổ sung các field nullable `wait_id`, `wait_revision`, `proposal_id`; schema nguồn vẫn ở Pydantic, OpenAPI và FE types được sinh lại. Reply dùng route đã có `POST /api/v1/runs/{id}/replies`. Decision vẫn qua endpoint approval riêng.

POST message kiểm membership, `conversation.write` và `agent.execute`; GET requests kiểm membership và `request.read`; history/run và conversation events kiểm `conversation.read`. Worker kiểm lại quyền đọc history trước model, và quyền reply/execute trước resume. History có source lineage kiểm lại quyền nguồn khi nạp vào model. Policy file hiện cache theo process: thay grant cần restart như ADR 007.

Câu hỏi trắc nghiệm (Spec 086): `ask_requester`/`ask_member` có thể kèm `choices` (1–4 câu, 2–4 phương án); câu hỏi lưu `runs.output.choices` và `messages.choices`, chữ tin chỉ là câu dẫn. Reply gửi `text` hoặc `choice_answers` (không cả hai); server kiểm `choice_answers` theo đúng wait (sai → 422 `invalid_choice_answer`), dựng chữ tin trả lời, digest bind `choice_answers` thay cho chữ. History của model nhận câu hỏi có phương án đánh số và câu trả lời dạng "câu hỏi → phương án".

Message kết quả có ID ổn định theo run; câu hỏi theo run/wait/revision. Khóa conversation serialize sequence giữa user message, human reply và agent output. Reply replay cùng key/payload trả logical receipt cũ cả sau resume; key/payload khác trả conflict. Điều này không phải cam kết recovery tự động mọi crash hoặc exactly-once model call.

## Chạy và review

1. Áp migration hiện có, seed demo, chạy API + worker + FE theo `docs/development.md`; không có migration mới trong thay đổi này. Cần config/grant của PR #17.
2. Chọn **Chat mới**, gửi “Tên dự án là Sao Mai”, hỏi tiếp tên dự án. Refresh, mở lại conversation và đối chiếu hai lượt.
3. Yêu cầu agent hỏi thành phố trước khi trả lời; khi chờ input, trả lời “Hà Nội”. UI dùng nút **Trả lời agent** và run tiếp tục, không tạo request mới.
4. Đổi persona: không được còn nội dung của persona trước. Khi không có grant, UI hiển thị lỗi quyền thay vì dữ liệu mô phỏng.

## Bằng chứng và giới hạn

- Kiểm chứng: 302 unit tests BE, 56 integration tests PostgreSQL, 20 test FE pass; production build, TypeScript và contract drift check pass. Reply tests được chạy lại sau khi bổ sung replay sau resume.
- Unit/component tests, integration tests chạy PostgreSQL thật; model scripted chỉ nằm trong tests. Có test context không lấy message tương lai, lưu không trùng, restart worker giữa wait/reply, stale reply và thu hồi quyền.
- Browser smoke riêng đã chạy qua FE → API → worker → OpenAI `gpt-5.6-luna` → PostgreSQL: chat nhiều lượt, mở lại history sau refresh, hỏi thêm và resume sau reply; không có browser page error. Dữ liệu thử là nội dung tổng hợp; không chứng minh SharePoint/RAG.
- FE vẫn polling; SSE FE/reconnect, approver notification, audit sink DB, generic recovery/lease, routine tin tức và connector/RAG thật là các task tiếp theo. Không đổi T01/T02 hoặc T05.
- UI giữ shell desktop hiện có; mobile layout chưa đáp ứng, phần mock Agents/Studio/Tools/Inspector vẫn được gắn nhãn. Membership hiện chỉ người tạo conversation; không coi đây là group-chat implementation.
- Chưa triển khai lịch sử không giới hạn, summary/compaction, attachment hoặc memory dài hạn; không dùng live chat smoke để chứng nhận toàn hero flow.

## Căn cứ triển khai

[React: Effect cleanup](https://react.dev/reference/react/useEffect#fetching-data-with-effects) hướng dẫn loại response cũ khi thay lựa chọn; [LangGraph interrupt](https://reference.langchain.com/python/langgraph/types/interrupt) yêu cầu resume đúng thread và tránh side effect trước interrupt. Áp dụng cơ chế hiện có, không thêm dependency.

## Cập nhật Spec 037

Kết quả cuối của run con không còn hiện ở hội thoại của người mà ở **trao đổi giữa agent** (chỉ xem), mở từ thẻ giao việc
hoặc sidebar; câu hỏi/phiếu duyệt của run con vẫn ở hội thoại chính, có nhãn agent hỏi, trả lời như trên. Message kết quả
vẫn nằm trong dãy message của hội thoại nhưng có `messages.thread_id` và **không vào history của model**
(`history_for_request` lọc `thread_id IS NULL`); agent gốc nhận kết quả con qua `ChildResult` trong run đã giao việc. Chi tiết:
[Spec 037](../specs/037-agent-threads.md), [platform-core §33](platform-core.md#33-trao-đổi-giữa-agent-chỉ-xem-với-con-người-spec-037).
