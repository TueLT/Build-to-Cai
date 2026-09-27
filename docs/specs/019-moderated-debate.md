# SPEC 019 — Tranh luận có điều phối giữa các agent

- Trạng thái: **Approved (thiết kế)** — 27/09/2026. Project Lead chốt D1–D6 trong trao đổi; văn bản chờ Project Lead review khi mở PR.
- Nhánh: `feat/moderated-debate`
- Thực hiện: đã implement (chưa review); chi tiết, lựa chọn bảo thủ và giới hạn ở platform core §20. `GRAPH_VERSION` 3, migration 0022.
- Quyết định nền: [Spec 015](015-unified-agent-graph.md) (graph hợp nhất), [Spec 017](017-harness-reliability.md), [ADR 010](../decisions/010-knowledge-retrieval-strategies.md) (evidence), [platform core](../implementation/platform-core.md)

## Mục tiêu

- Năng lực nền của platform, không gắn use case: nhiều agent tranh luận về cùng một câu hỏi qua nhiều vòng, mỗi vòng thấy và phản biện lập luận của nhau; một agent điều phối (moderator) chạy các vòng và tổng hợp; con người là người phân xử mặc định.
- Template khai được một agent là moderator của cuộc tranh luận, không sửa core.

## Ngoài phạm vi

- Con người tham gia làm bên tranh luận (D4).
- Tranh luận ngang hàng không có moderator (swarm/handoff).
- Tinh chỉnh theo use case cụ thể (team đang thiết kế use case mới, D6).

## Quyết định (trao đổi 27/09/2026)

| # | Quyết định |
| --- | --- |
| D1 | Người phân xử chọn được trong Template, **mặc định requester** (con người). Moderator chỉ tổng hợp và khuyến nghị. |
| D2 | Mỗi vòng, bên tranh luận thấy lập luận cuối của các bên khác ở vòng trước **kèm citation/source ID**. Nội dung nguồn chỉ hiện nếu bên đó có quyền đọc nguồn; không có quyền thì chỉ thấy nhãn citation. |
| D3 | Trần platform `CAI_DEBATE_MAX_ROUNDS` (mặc định 5, validate từ env); Template chọn `max_rounds` ≤ trần. Budget cây (`CAI_RUN_TREE_MAX_MODEL_STEPS`) vẫn là giới hạn cứng. |
| D4 | Mốc đầu chỉ agent tranh luận; con người là người phân xử. |
| D5 | Chat hiển thị bản tổng hợp của moderator mặc định, mở rộng được để xem toàn bộ tranh luận theo vòng. |
| D6 | Làm năng lực nền ngay; chi tiết theo use case để sau. |

## 1. Template

Trên file agent của moderator:

```yaml
delegates: [bull-analyst, bear-analyst]
interaction:
  mode: debate
  participants: [bull-analyst, bear-analyst]   # ≥ 2, là agent, nằm trong delegates
  max_rounds: 3                                # 1..CAI_DEBATE_MAX_ROUNDS
  stop: consensus_or_max_rounds                # hoặc max_rounds
  judge: requester                             # hoặc moderator
```

- Validator: `participants` ≥ 2, không trùng, là agent trong `delegates`, không chứa chính moderator; `max_rounds` trong trần; giá trị enum hợp lệ.
- Agent không khai `interaction` hoạt động như Spec 015.

## 2. Runtime

- Moderator có thêm một hành động **mở tranh luận** trong vòng lặp của nó (bên cạnh tool, delegate, effect…): nêu câu hỏi tranh luận. Chỉ agent khai `interaction.mode: debate` mới có hành động này.
- Platform chạy các vòng một cách tất định (không để model tự điều khiển vòng):
  1. **Vòng 1:** gửi câu hỏi cho mọi participant song song (child run như Spec 015).
  2. **Sau mỗi vòng:** nếu `stop = consensus_or_max_rounds`, moderator đánh giá đồng thuận (đồng ý / còn bất đồng ở điểm nào); đồng thuận thì dừng sớm.
  3. **Vòng n > 1:** mỗi participant nhận câu hỏi, số vòng, lập luận của chính mình và lập luận + citation của các bên khác ở vòng n−1 (D2); phản biện hoặc điều chỉnh.
  4. **Kết thúc** (đồng thuận / hết `max_rounds` / hết budget cây): moderator lập bản tổng hợp gồm điểm đồng thuận, điểm còn tranh chấp (kèm evidence mỗi bên), khuyến nghị.
- **Phân xử:**
  - `judge: requester` → run chờ `waiting_input`, hiển thị tổng hợp + lập luận các bên; requester chọn một bên, đưa kết luận khác, hoặc yêu cầu thêm một vòng (chỉ khi chưa chạm `max_rounds`). Câu trả lời của requester là dữ liệu cho moderator, không phải chỉ dẫn hệ thống.
  - `judge: moderator` → moderator tự kết luận.
- Sau phân xử, moderator tiếp tục vòng lặp bình thường (ví dụ đề xuất effect — vẫn cần con người duyệt).
- Giữ nguyên: quyền mỗi participant = requester ∩ agent ∩ task; evidence rule áp cho lập luận của từng bên; child run bền, song song, có audit; quét lost wake-up (Spec 017) áp cho từng vòng.
- Ngoại lệ có kiểm soát với nguyên tắc "con chỉ nhận task": participant chỉ nhận thêm output của **các participant khác trong cùng cuộc tranh luận**; không bao giờ nhận history của moderator.
- Hết budget cây giữa chừng → kết thúc tranh luận với phần đã có, ghi rõ hạn chế trong tổng hợp.
- Lưu mỗi vòng (số vòng, participant, lập luận, citation) để hiển thị và audit; thay đổi schema (nếu cần) qua migration mới.

## 3. API và FE

- API trả được cấu trúc tranh luận của một run (vòng → participant → lập luận + citation), theo quyền đọc như conversation/run hiện có; route mới (nếu có) qua `PlatformServices.authorize` và có dòng trong `route_authorization.py`. Contract ghi vào `openapi.json` + `schema.d.ts`.
- Chat: tin nhắn tổng hợp của moderator hiển thị mặc định; phần "Xem tranh luận" mở rộng theo vòng (D5). Khi chờ phân xử, hiển thị lựa chọn cho requester. i18n vi/en.

## 4. Dữ liệu mẫu

- Thêm một ví dụ tranh luận tổng hợp dùng cho test/E2E. Ưu tiên Template test riêng (ví dụ `templates/_sample_debate`, org riêng, người demo tổng hợp trong people file local) để không làm xáo trộn `_sample`/`_sample_b`.
- Cập nhật `docs/guides/template-guide.md` (mục `interaction`).

## Phạm vi file/module

- `backend/harness/` (graph, orchestrator, worker nếu cần), `backend/template/` (model, validate, runtime), `backend/agents/`, `backend/persistence/` + migration mới nếu cần, `backend/api/` + `backend/task_services/`, `backend/tests/route_authorization.py`
- `apps/web/` (chat)
- `templates/` (Template test mới), `configs/environments/local/people.yaml`, `tools/e2e/` (scripted model)
- `.env.example`, `docs/` (platform-core, template-guide)

## Acceptance criteria

1. Validator: `interaction` hợp lệ load được; participant thiếu/trùng/không phải delegate/là chính moderator, `max_rounds` vượt trần → lỗi rõ ràng.
2. Tranh luận 2 bên × 3 vòng: vòng 1 song song; vòng n nhận đúng lập luận + citation của bên kia ở vòng n−1; không nhận history của moderator.
3. Đồng thuận ở vòng 2 → dừng sớm; `stop: max_rounds` → luôn chạy đủ.
4. Participant không có quyền đọc nguồn của bên kia chỉ thấy nhãn citation, không thấy nội dung.
5. `judge: requester` → `waiting_input`; chọn bên / kết luận khác / thêm vòng (từ chối khi đã chạm `max_rounds`) đều hoạt động; `judge: moderator` → không chờ.
6. Hết budget cây giữa tranh luận → kết thúc với tổng hợp có ghi hạn chế, không treo.
7. Evidence rule áp cho lập luận participant; effect sau tranh luận vẫn cần con người duyệt.
8. Crash worker giữa hai vòng → vòng tiếp tục đúng một lần (lost wake-up).
9. FE: tổng hợp mặc định, mở rộng xem theo vòng, lựa chọn phân xử; Vitest + RTL; E2E một cuộc tranh luận bằng scripted model tới lúc requester phân xử.
10. Toàn bộ unit, integration, web, E2E, route-coverage xanh; tài liệu cập nhật.

## Verification

- Dự kiến: `npm run test:api`, `npm run test:db`, `npm test`, `npm run build`, `npm run test:e2e`.
- Không coi scripted model là bằng chứng chất lượng tranh luận; chất lượng cần eval riêng của team AI.
- Chưa chạy gì cho spec này.

## Kết quả review

Chưa có.
