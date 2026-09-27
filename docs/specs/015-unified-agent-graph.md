# SPEC 015 — Graph agent hợp nhất ("agent as tool")

- Trạng thái: **Approved (thiết kế)** — 26/09/2026. Project Lead chốt Q15.1–Q15.15 trong trao đổi; văn bản chờ Project Lead review khi mở PR.
- Nhánh: chung một nhánh với Spec 014–017 (tên nhánh do Project Lead đặt khi push)
- Thực hiện: đã implement (commit `0e59300`, chưa review); chi tiết và giới hạn ở [platform core §16](../implementation/platform-core.md#16-graph-agent-hợp-nhất-spec-015). Tên outcome giữ `human_request` (đóng vai `propose_effect` và `ask`).
- Quyết định nền: [ADR 009](../decisions/009-platform-first-scope-reset.md), [ADR 011](../decisions/011-tool-platform-and-connector-framework.md) (D12 sửa theo spec này), [platform core](../implementation/platform-core.md)
- Liên quan: Spec 014 (tạo/tắt agent) xây trên spec này; debate có điều phối là spec riêng sau 014.

## Mục tiêu

- Bỏ phân biệt coordinator/specialist. Mọi agent chạy trên **một graph**: trong cùng vòng lặp, agent được gọi tool, delegate cho agent/role con người, đề xuất effect và trả kết quả.
- Template không còn bị giới hạn ở dạng supervisor → worker: agent vừa dùng tool vừa giao phần việc cho agent khác được.
- Giữ nguyên governance: quyền = requester ∩ agent ∩ task ở mọi bước; chỉ con người phê duyệt; audit mọi lời gọi.

## Ngoài phạm vi

- Chuyển sang native function-calling (giữ envelope `_Decision`, Q15.8).
- Delegate hai chiều / vòng (A ↔ B); debate nhiều vòng (spec riêng, Q10).
- Tạo/tắt agent qua UI (Spec 014).
- Tool ghi qua connector (vẫn theo ADR 011, M1 chỉ đọc).

## Hiện trạng (commit 7f5f348)

- Model trả một envelope `_Decision` mỗi lượt (`harness/runtime/openai_model.py:113-142`); `delegate`, `tool_request`, `tool_call`, effect, `final` là outcome kind.
- Hai graph tách rời (`harness/coordination/graphs.py`): coordinator (delegate, tổng hợp, effect, investigate gate, evidence rule) và specialist (tool loop). Coordinator gọi tool → `fail`; specialist delegate → `support_request`.
- Delegation bền: interrupt `WAIT_CHILDREN`, child run riêng, dispatch song song (`CAI_DISPATCH_MAX_CONCURRENCY`), resume cha bằng CAS khi mọi con xong (`orchestrator.py:334-484`). `_record_assignments` nhận cả human task.
- Con chỉ trả `summary` + evidence thô; report/citation của con bị bỏ (`graphs.py:884-886`).
- Evidence rule, effect, investigate gate chỉ ở coordinator; specialist chat trực tiếp làm root không bị kiểm evidence (`runner.py:350-355`).
- Budget model step theo run (`CAI_RUN_MAX_MODEL_STEPS`), không theo cây.
- Code graph không được pin; checkpoint resume theo tên node.
- Nhánh relay `supervisor_agent_id` / `relay_child_result` không được Template sinh ra (code chết).

## 1. Template (format_version 2)

- Bỏ `delegation.role`. Agent khai `delegates: [...]` (agent), `tools`, `corpora`, `effects`, `skills`; mọi trường tùy chọn.
- Loader từ chối `format_version: 1` với thông báo rõ; migrate `_sample` và `_sample_b` sang v2 (không giữ tương thích, chưa có dữ liệu thật).
- Validator:
  - bỏ luật "specialist không delegate", "tool connector chỉ ở specialist", "chỉ coordinator bind effect";
  - giữ: tham chiếu tồn tại, không tự delegate, đồ thị delegate không vòng;
  - thêm: độ sâu delegate tối đa `CAI_DELEGATION_MAX_DEPTH` (mặc định 3, validate từ env) (Q15.4).
- ADR 011 D12 sửa: tool connector (kể cả MCP) bind cho agent bất kỳ (Q15.6).

## 2. Graph hợp nhất

- Một graph cho mọi agent; outcome hợp lệ: `tool_request`, `tool_call`, `delegate`, `propose_effect`, `ask`, `final` (Q15.8).
- **Delegate** (Q15.1–15.3, Q15.9):
  - context liệt kê từng delegate được phép cho run này (agent trong `delegates` ∩ quyền), mỗi cái có mô tả lấy từ `responsibilities`;
  - một lượt có thể delegate nhiều đích (agent hoặc role con người) → child run / human task song song qua cơ chế hiện có; cha chờ đủ rồi tiếp tục vòng lặp của chính nó;
  - con chỉ nhận `task` do cha viết + requester + scope thu hẹp; không nhận history của cha.
- **Kết quả con** (Q15.12): `summary` + citation (source ID) của con + evidence thô.
- **Effect** (Q15.5): agent nào khai `effects` thì được đề xuất; luồng candidate/phê duyệt/`waiting_access`/revise giữ nguyên.
- **Investigate gate** (Q15.10): chỉ ở root run, như hiện tại.
- **Evidence rule** (Q15.11): kiểm ở agent đề xuất effect (mọi cấp); kiểm report cuối chỉ ở root; mọi root (kể cả agent không có delegate) đều bị kiểm.
- **Step approval** và gate corpus nhạy cảm: áp dụng ở mọi agent (trước đây gate corpus chỉ ở specialist).
- **Budget** (Q15.13): giữ `CAI_RUN_MAX_MODEL_STEPS` theo run; thêm `CAI_RUN_TREE_MAX_MODEL_STEPS` (mặc định 48, validate từ env) cho cả cây; hết budget cây → dừng cây với mã lỗi rõ.
- Bỏ nhánh relay `supervisor_agent_id` / `relay_child_result` (Q15.15).

## 3. Pin phiên bản graph

- Thêm `graph_version` vào `RuntimeSnapshot` (Q15.14).
- Run có snapshot khác `graph_version` hiện hành (gồm mọi run đang mở lúc migrate) → worker kết thúc run với `graph_version_retired`, người dùng tạo request mới (Q15.7), theo tiền lệ `MissingRunConfiguration`.

## Phạm vi file/module

- `backend/harness/coordination/` (`graphs.py`, `orchestrator.py`, `runner.py`, `worker.py`)
- `backend/harness/runtime/` (types, model port, context builder, evidence/effect/step approval khi cần)
- `backend/agents/` (`registry.py`, `catalog.py`, `snapshot.py`), `backend/template/` (model, validate, runtime, loader)
- `backend/persistence/` chỉ phần snapshot/run config nếu cần
- `templates/_sample`, `templates/_sample_b`; `tools/e2e/` (scripted model); `.env.example`
- Docs: `docs/implementation/platform-core.md`, ADR 011 (D12), Spec 009 (định dạng Template)

## Dependency và contract

- API và event SSE không đổi. `AgentConfig.delegation_role` bị bỏ; FE nếu hiển thị trường này phải bỏ theo.
- Scripted model của E2E phải phát outcome theo graph mới.

## Acceptance criteria

1. Template v2: `_sample`, `_sample_b` load/seed được; v1 bị từ chối rõ ràng; validator có test cho: vòng delegate, quá độ sâu, tham chiếu sai.
2. Một agent vừa gọi tool vừa delegate trong cùng run (test unit + integration với Template test mới), quyền con = requester ∩ agent ∩ task.
3. Delegate song song nhiều agent và human task trong một lượt; cha tiếp tục vòng lặp sau khi đủ kết quả; không resume trùng.
4. Con trả citation; evidence rule ở cha chấp nhận source ID của con, từ chối ID không được trả trong cây.
5. Agent không delegate chat trực tiếp làm root bị kiểm evidence rule report cuối.
6. Effect do agent không phải root đề xuất đi đúng luồng phê duyệt.
7. Investigate gate chỉ hỏi ở root.
8. Hết `CAI_RUN_TREE_MAX_MODEL_STEPS` → cây dừng với mã lỗi rõ.
9. Run có `graph_version` cũ → `graph_version_retired`.
10. Toàn bộ unit, integration, web, E2E và route-coverage xanh; `platform-core.md`, ADR 011 D12, `.env.example` cập nhật.

## Verification

- Dự kiến: `npm run test:api`, `npm run test:db` (cần `npm run db:up`), `npm test`, `npm run build`, `npm run test:e2e`.
- Test hiện có cần viết lại/điều chỉnh: `unit/test_harness_topology.py`, `test_followup_delegation.py`, `test_assignment_runtime.py`, `test_step_approval.py`, `test_evidence_rules.py`, `test_effect_catalog.py`, `test_mcp_connector.py`; `integration/test_step_approval_flow.py`, `test_effect_routing.py`, `test_human_task.py`, `test_investigation_task.py`, `test_mcp_tool_flow.py`, `test_run_config_pinning.py`.
- Chưa chạy gì cho spec này.

## Kết quả review

Chưa có.
