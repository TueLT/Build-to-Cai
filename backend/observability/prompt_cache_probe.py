"""Đo prompt cache theo lượt (Spec 046, AB-06) bằng request thật tới OpenAI — harness kịch bản nhỏ, không dùng DB/stack.

Một run giả lập: graph hợp nhất + `OpenAIModelPort` thật, tool connector giả trả kết quả tổng hợp (FIXTURE), corpus nạp
sẵn tổng hợp đủ lớn (> 1024 token) để cache có hiệu lực. Mỗi lượt in `input_tokens`, `cached_tokens`.

- `--mode append` (mặc định): input chỉ nối thêm (Spec 046).
- `--mode rebuild`: mô phỏng trước Spec 046 — bỏ transcript mỗi lượt nên mỗi lượt dựng lại input từ đầu.
- `--mode conversation` (Spec 046 §7): bốn run nối nhau của cùng agent — A1 (người dùng A), B1 (người dùng B: memory
  khác, thiếu quyền một agent con), A2 và A3 (A hỏi tiếp trong cùng hội thoại, history dài thêm, memory A đổi sau A1).
  Lượt đầu của B1 đo prefix dùng chung giữa người dùng; lượt đầu của A2/A3 đo phần history cũ dùng lại được.
- `--protocol native|decision`.

Cần `OPENAI_API_KEY` trong môi trường (`npm run cache:probe` nạp `.env` qua `uv --env-file`). Ví dụ (từ root):

    npm run cache:probe -- --protocol native --mode append
    npm run cache:probe -- --protocol native --mode rebuild
    npm run cache:probe -- --protocol native --mode conversation

Chi phí: khoảng 4–6 request mỗi run, mỗi request ~6–12k token vào (`conversation`: bốn run). Dữ liệu hoàn toàn tổng
hợp. Không import gì riêng của Spec 046 §7 nên chạy được trên commit trước đó để so trước/sau.
"""

import argparse
import json
import os
from datetime import UTC, datetime
from types import SimpleNamespace

from langgraph.checkpoint.memory import InMemorySaver
from openai import OpenAI

from harness.coordination import graphs
from harness.coordination.graphs import build_agent_graph, thread_config
from harness.runtime.context_window import ContextPolicy
from harness.runtime.openai_model import OpenAIModelPort
from harness.runtime.tool_context import ToolContextModel
from harness.runtime.types import Evidence, KnowledgeResult, SourceRef, ToolCallResult, ToolOption

NOW = datetime(2026, 1, 1, tzinfo=UTC)
TOOL = "fixture_lookup"


def source(source_id: str) -> SourceRef:
    return SourceRef(source_id=source_id, connection_ref="fixture", provider="fixture", locator=source_id,
                     source_version="1", content_hash="h", citation_ref=source_id, synthetic=True, access_ref="a")


def corpus() -> KnowledgeResult:
    lines = [f"Mục {i}: kho K{i % 7} tuần {i % 5} có chỉ số {i * 37 % 101}; ghi chú vận hành tổng hợp số {i}."
             for i in range(600)]
    return KnowledgeResult(corpus_refs=["FIXTURE_corpus"], strategy="full_context", status="ok", query_id="q",
                           evidence=[Evidence(evidence_id="c:0", source_ref=source("corpus:FIXTURE"),
                                              passage_locator="all", excerpt="\n".join(lines), retrieved_at=NOW)])


class Tools:
    def bound_tools(self, agent_id):
        return [TOOL]

    def call_tool(self, request, *, run_id, agent_id, scope_ref, verify_manifest):
        kho = str(request.args.get("kho", "?"))
        rows = "\n".join(f"{kho} ngày {d}: {d * 13 % 97} đơn trễ (tổng hợp)" for d in range(1, 60))
        return ToolCallResult(tool_id=TOOL, call_id=f"g-{kho}", status="ok", evidence=[Evidence(
            evidence_id=f"g-{kho}:0", source_ref=source(f"mcp:{TOOL}:{kho}"), passage_locator="rows", excerpt=rows,
            retrieved_at=NOW)])


class Loader:
    def load(self, agent_id, scope_ref):
        return [corpus()]


# --mode conversation: (người dùng, memory của agent cho người đó, agent con thiếu quyền, câu hỏi).
CONVERSATION = (
    ("A1", "Memory: FIXTURE người dùng A — ưu tiên kho K1.\n", [], "Đơn xuất trễ ở K1–K3 tuần này?"),
    ("B1", "Memory: FIXTURE người dùng B — báo cáo ngắn.\n", ["Agent FIXTURE dự báo"],
     "Kho nào trong K1–K3 trễ nhiều nhất tuần này?"),
    ("A2", "Memory: FIXTURE người dùng A — ưu tiên kho K1; thích bảng.\n", [], "So sánh lại K1 với K3 giúp tôi."),
    ("A3", "Memory: FIXTURE người dùng A — ưu tiên kho K1; thích bảng.\n", [], "Tóm tắt một câu cho K2."),
)


class Inject:
    """Thêm phần theo requester vào context (như MemoryContextModel/DelegateContextModel của runtime)."""

    def __init__(self, model):
        self.model = model
        self.fields: dict = {}

    def decide(self, context):
        return self.model.decide(context.model_copy(update=self.fields))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="gpt-5.6-luna")
    parser.add_argument("--protocol", choices=("native", "decision"), default="native")
    parser.add_argument("--mode", choices=("append", "rebuild", "conversation"), default="append")
    parser.add_argument("--effort", default=None, help="reasoning effort (minimal|low|medium|high), mặc định không gửi")
    args = parser.parse_args()
    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit("Cần OPENAI_API_KEY trong môi trường.")
    client = OpenAI()
    usage: list[dict] = []
    original = client.responses

    class Recording:
        def __getattr__(self, name):
            return getattr(original, name)

        def _wrap(self, method, **request):
            response = getattr(original, method)(**request)
            details = getattr(response.usage, "input_tokens_details", None)
            usage.append({"input": response.usage.input_tokens, "cached": getattr(details, "cached_tokens", 0),
                          "output": response.usage.output_tokens, "items": len(request["input"])})
            return response

        def create(self, **request):
            return self._wrap("create", **request)

        def parse(self, **request):
            return self._wrap("parse", **request)

    client.responses = Recording()
    registry = SimpleNamespace(
        get=lambda agent_id: SimpleNamespace(
            instructions="Bạn là agent phân tích đơn xuất trễ (dữ liệu tổng hợp). Gọi fixture_lookup lần lượt cho kho "
                         "K1, K2, K3 (mỗi lượt một kho), sau đó trả kết quả cuối ngắn gọn cite source_id.",
            role="phân tích", model_ref="m", tool_ids=(TOOL,), skill_ids=[], delegate_agent_ids=[]),
        model_binding=lambda ref: SimpleNamespace(model=args.model, reasoning_effort=args.effort))
    option = ToolOption(tool_id=TOOL, description="Tra cứu đơn trễ theo kho (dữ liệu tổng hợp).", risk_tier="R",
                        input_schema={"type": "object", "properties": {"kho": {"type": "string"}}, "required": ["kho"]})
    port = OpenAIModelPort(client, registry, max_output_tokens=4000, request_timeout_seconds=120,
                           protocol=args.protocol)
    model = Inject(ToolContextModel(port, lambda agent_id, scope_ref: [option]))
    if args.mode == "rebuild":  # trước Spec 046: không mang input lượt trước sang lượt sau
        original_init = graphs._Meter.__init__

        def forget(self, state, budgets):
            original_init(self, state, budgets)
            self.transcript = None

        graphs._Meter.__init__ = forget
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), tools=Tools(), context_loader=Loader(),
                              max_model_steps=6, context_policy=ContextPolicy())
    if args.mode == "conversation":
        conversation(graph, model, usage, args)
        return
    run = f"measure-{args.protocol}-{args.mode}"
    graph.invoke({"run_id": run, "agent_id": "fixture-agent", "objective": "Đơn xuất trễ ở K1–K3 tuần này?",
                  "scope_ref": "s", "is_root": False}, thread_config(run, 40))
    values = graph.get_state(thread_config(run)).values
    print(json.dumps({"protocol": args.protocol, "mode": args.mode, "model": args.model,
                      "status": values.get("status"), "turns": usage}, ensure_ascii=False, indent=1))


def conversation(graph, model, usage: list[dict], args) -> None:
    """Bốn run nối nhau (`CONVERSATION`); history của A gồm câu hỏi + câu trả lời các run trước của A."""
    stamp = datetime.now(UTC).strftime("%H%M%S")  # run_id mới mỗi lần chạy (checkpointer trong bộ nhớ)
    history: list[dict] = []
    runs = []
    for name, memory, unavailable, objective in CONVERSATION:
        model.fields = {"memory_block": memory, "unavailable_delegates": unavailable}
        start = len(usage)
        run = f"measure-{args.protocol}-{name}-{stamp}"
        mine = history if name.startswith("A") else []
        graph.invoke({"run_id": run, "agent_id": "fixture-agent", "objective": objective, "scope_ref": "s",
                      "is_root": False, "history": list(mine)}, thread_config(run, 40))
        values = graph.get_state(thread_config(run)).values
        outcome = values.get("last_outcome") or {}
        if name.startswith("A"):
            history += [{"author_ref": "user-a", "text": objective},
                        {"author_ref": "fixture-agent", "text": str(outcome.get("summary") or "")}]
        turns = usage[start:]
        runs.append({"run": name, "status": values.get("status"), "history_messages": len(mine),
                     "first_call": turns[0] if turns else None,
                     "input": sum(turn["input"] for turn in turns), "cached": sum(turn["cached"] for turn in turns),
                     "turns": turns})
    total_input = sum(run["input"] for run in runs)
    total_cached = sum(run["cached"] for run in runs)
    print(json.dumps({"protocol": args.protocol, "mode": args.mode, "model": args.model, "runs": runs,
                      "hit_rate": round(total_cached / total_input, 3) if total_input else None},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
