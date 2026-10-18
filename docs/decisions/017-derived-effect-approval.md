# ADR 017 — Duyệt effect suy ra từ annotation của tool (sửa ADR 011 D8 và ADR 014 §6)

- Trạng thái: Accepted — owner (Project Lead) quyết định trong thread ngày 18/10/2026; văn bản chờ review PR
- Ngày soạn: 18/10/2026
- Decision owner: Project Lead
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, 18/10/2026 ("yes to all" cho ba quyết định dưới)
- Spec liên quan: [Spec 091](../specs/091-derived-effect-approval.md); [Spec 022](../specs/022-mcp-write-tools-and-connector-limits.md);
  [Spec 054](../specs/054-approval-modes-and-live-progress.md)

## Bối cảnh

- Owner (18/10/2026): khai tay effect nào cần duyệt không mở rộng được.
- Hiện nay mỗi tool ghi cần bốn chỗ khai tay: `risk_tier`, một mục `effects.yaml` `kind: tool`, một dòng trong
  `effects:` của từng agent và lựa chọn `always_ask_human`. `requires_approval` luôn phải `true` nên không quyết định gì.
  Tier khai tay của GSM trùng annotation server Google đã gửi. Màn Kết nối không bật được tool ghi.
- ADR 011 D8: "Template chỉ được siết thêm tier, không được hạ"; annotation của server "không cấp hay hạ tier".
- ADR 014 §6: effect đánh dấu "luôn cần người duyệt" (`always_ask_human`) chờ người ở mọi chế độ; còn lại người hoặc bộ
  duyệt tùy chế độ.

## Phương án

Nghiên cứu 17 sản phẩm và tài liệu hướng dẫn (MCP, Claude/Claude Code, ChatGPT/Codex, OpenAI Agents SDK, Gemini CLI,
ADK, Foundry, AgentCore, LangChain, ServiceNow, Agentforce, OWASP, Google, OpenAI) — nguồn trong
`/mnt/project-files/architecture/effect-approval-research.md`. Điểm chung: mặc định theo loại tool lấy từ annotation của
tác giả tool (chỉ tin với server tin cậy), admin khai ngoại lệ, bộ duyệt AI cho vùng giữa, con người cho hành động ra
ngoài/không hoàn tác. Không sản phẩm nào bỏ hẳn override.

| Phương án | Kết quả |
| --- | --- |
| Giữ khai tay theo từng effect | Bác bỏ — không mở rộng được (yêu cầu của owner) |
| Suy ra từ annotation, Template khai ngoại lệ | **Chọn** |
| Policy engine (Cedar/OPA), luật theo đối số | Không làm ở PoC |

## Quyết định

1. **Tin annotation của server do deployment cấu hình** (mục danh mục connector hoặc `env:`) để đặt **sàn** tier:
   `readOnlyHint` true → R (`openWorldHint: false`) / RX; false → W (`destructiveHint: false`) / X. Không khai
   `readOnlyHint` → không có sàn, Template quyết, không khai thì X. `risk_tier` của Template tùy chọn, chỉ được bằng hoặc
   cao hơn sàn — phần "chỉ siết" của ADR 011 D8 giữ cho tier; phần "annotation không cấp hay hạ tier" bị thay.
2. **Tool ghi bind cho agent là effect ngầm**; `effects.yaml` chỉ còn effect task và override. Tool ghi vẫn không được
   gọi trực tiếp (ADR 011 D5 giữ nguyên).
3. **Đường duyệt suy ra:** effect tool ghi trong org (`openWorldHint: false`) → bộ duyệt tự động ở chế độ Tự động; ghi
   ra ngoài hoặc không khai `openWorldHint` → luôn người. Effect task: người nhận là requester → bộ duyệt; người khác →
   người. Ghi đè/xóa trong org **không** tự động cần người (owner chọn 18/10).
4. **Override `approval: human | auto`** trên effect hoặc binding; được **nới** từ `human` xuống `auto` (owner chọn
   18/10), không có "không duyệt". `always_ask_human` (cũ) vẫn nghĩa là `human`. Thay ADR 014 §6 ở chỗ cờ luôn cần người
   do Template khai tay cho từng effect: nay là mặc định suy ra cộng override.

Không quyết định ở ADR này: override theo đơn vị connector trong file Template, nhớ quyết định duyệt, luật theo đối số.

## Lý do và hệ quả

- Owner xác nhận ba điểm 1, 3 (ghi đè trong org qua bộ duyệt) và 4 (được nới) ngày 18/10/2026. Phần dưới là phân tích
  của tác giả để review.
- **Rủi ro annotation sai hoặc server nói dối:** danh mục connector là ranh giới tin cậy (người dùng không thêm URL server);
  `allow_write` vẫn là trần; tool không khai annotation coi là rủi ro nhất.
- **Rủi ro bộ duyệt duyệt sai một lần ghi đè trong org:** thẻ có diff trước/sau, tool Google trả dữ liệu hoàn tác; Claude
  Code công bố bộ duyệt bỏ sót 17% hành động quá đà, nên ghi ra ngoài vẫn luôn cần người.
- **Annotation theo tool không thấy đối số** (một dòng hay một nghìn dòng): chấp nhận ở PoC; bộ duyệt thấy payload.
- **Hệ quả contract:** trường tùy chọn mới trong Template (không đổi digest Template cũ), preview của màn Kết nối thêm
  `risk_tier`/`approval`. Run đã pin version cũ chạy như trước, trừ effect task cũ gửi người khác mà không khai
  `always_ask_human`: nay chờ người (đúng ý ADR 014 §7).
- **Kiểm chứng:** test cho bảng tier và từng nhánh đường duyệt; lượt trình duyệt với model scripted. Model scripted không
  chứng minh chất lượng phán đoán của bộ duyệt thật.

## Quan hệ với quyết định khác

- Sửa [ADR 011](011-tool-platform-and-connector-framework.md) D8 (annotation đặt sàn tier) và bổ sung D5 (effect ngầm).
- Sửa [ADR 014](014-approval-classifier-auto-mode.md) §6 (cờ luôn cần người thành mặc định suy ra + override).
- Giữ [ADR 009](009-platform-first-scope-reset.md): approval rule của Template là sàn.
