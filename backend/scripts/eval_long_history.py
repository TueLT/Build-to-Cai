"""Eval hội thoại dài (Spec 055 §7, acceptance 24): đo model trả lời câu hỏi xuyên lượt khi history chiếm 10/25/50/75% cửa
sổ context — dữ liệu để chỉnh ngưỡng tóm tắt mềm/cứng của org.

**Chạy tay, gọi model thật (tốn phí), không chạy trong CI hay test.** Dữ liệu hoàn toàn tổng hợp (trạm sạc/xe giả, số
sinh theo seed), không có dữ liệu công ty hay người thật.

Cách làm:
- Dựng một hội thoại tổng hợp: rải các "dữ kiện" (ví dụ "Trạm T-07 có 13 cổng, 4 cổng hỏng") ở các lượt khác nhau, xen
  lượt đệm (hỏi đáp vận hành không chứa dữ kiện) cho tới khi history đạt % cửa sổ cần đo (ước lượng token theo
  `CHARS_PER_TOKEN` của platform, như bộ tóm tắt).
- Hỏi câu xuyên lượt dạng S10 (cần ghép ≥ 2 dữ kiện ở hai lượt xa nhau), chấm đúng/sai: đáp án số phải xuất hiện trong câu
  trả lời.
- `--mode raw`: gửi nguyên history; `--mode summary`: tóm các lượt cũ bằng `model-history-summarizer` (như platform) tới
  dưới ngưỡng mềm rồi hỏi trên bản tóm tắt + lượt còn lại.
- In bảng: % cửa sổ, token history ước lượng, token vào thật (provider báo), số câu đúng/tổng, tỉ lệ.

Chạy (từ root, cần `OPENAI_API_KEY` trong `.env`):
    uv run --env-file ../.env --directory backend python scripts/eval_long_history.py --questions 5
    uv run --directory backend python scripts/eval_long_history.py --dry-run     # chỉ dựng history + đếm token, không gọi API
"""

import argparse
import json
import os
import random
import re
import sys
from dataclasses import dataclass
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from agents.registry import AgentRegistry  # noqa: E402
from harness.runtime.rate_limit import CHARS_PER_TOKEN  # noqa: E402
from persistence.conversation_summaries import HistoryItem, HistoryTurn  # noqa: E402
from task_services.history_compaction import (  # noqa: E402
    HistoryBudget, estimate, estimate_tokens, summary_history_items, turns_to_summarize,
)

MODELS_FILE = BACKEND.parent / "configs" / "models.json"
REQUESTER = "user-eval-synthetic"
AGENT = "agent-eval-synthetic"
INSTRUCTIONS = ("Bạn là agent vận hành đội xe (dữ liệu tổng hợp). Trả lời câu hỏi cuối dựa trên hội thoại trước. "
                "Trả lời ngắn, nêu con số cuối cùng.")


@dataclass(frozen=True)
class Fact:
    station: str
    ports: int
    broken: int


@dataclass(frozen=True)
class Question:
    text: str
    answer: int


def fact_turn(index: int, fact: Fact) -> tuple[str, str]:
    return (f"Kiểm tra giúp trạm {fact.station}.",
            f"Trạm {fact.station} có {fact.ports} cổng sạc, trong đó {fact.broken} cổng đang hỏng (ghi nhận lượt {index}).")


def filler_turn(rng: random.Random, index: int) -> tuple[str, str]:
    topics = ["lịch bảo dưỡng định kỳ", "quy trình bàn giao ca", "mẫu báo cáo cuối ngày", "kênh liên lạc khi sự cố",
              "thứ tự ưu tiên sạc", "cách ghi chú hành trình"]
    topic = rng.choice(topics)
    body = " ".join(f"Bước {step}: thực hiện {topic} theo hướng dẫn chung, kiểm tra lại và ghi nhận vào sổ."
                    for step in range(1, rng.randint(6, 12)))
    return f"Nhắc lại {topic} (lượt {index}).", body


def build_conversation(target_tokens: int, rng: random.Random, facts: list[Fact]) -> list[HistoryTurn]:
    """Lượt dữ kiện rải đều trong hội thoại; lượt đệm lấp tới `target_tokens` (ước lượng)."""
    pairs: list[tuple[str, str]] = []
    total_chars = 0
    target_chars = int(target_tokens * CHARS_PER_TOKEN)
    while total_chars < target_chars:
        pair = filler_turn(rng, len(pairs) + 1)
        pairs.append(pair)
        total_chars += len(pair[0]) + len(pair[1])
    slots = sorted(rng.sample(range(len(pairs) + len(facts)), len(facts)))
    for slot, fact in zip(slots, facts):
        pairs.insert(slot, fact_turn(slot + 1, fact))
    turns, sequence = [], 0
    for number, (question, answer) in enumerate(pairs, start=1):
        sequence += 2
        turns.append(HistoryTurn(request_id=f"r{number}", requester_id=REQUESTER, enqueue_sequence=number, items=(
            HistoryItem(message_id=f"q{number}", sequence=sequence - 1, author_ref=REQUESTER, text=question),
            HistoryItem(message_id=f"a{number}", sequence=sequence, author_ref=AGENT, text=answer))))
    return turns


def questions_for(facts: list[Fact], rng: random.Random, count: int) -> list[Question]:
    out = []
    for _ in range(count):
        first, second = rng.sample(facts, 2)
        if rng.random() < 0.5:
            out.append(Question(f"Tổng số cổng đang hỏng ở trạm {first.station} và trạm {second.station} là bao nhiêu?",
                                first.broken + second.broken))
        else:
            out.append(Question(f"Trạm {first.station} và trạm {second.station} có tổng cộng bao nhiêu cổng còn chạy "
                                "được (tổng cổng trừ cổng hỏng)?",
                                first.ports - first.broken + second.ports - second.broken))
    return out


def model_input(items: list[dict], question: str) -> list[dict]:
    messages = [{"role": "assistant" if item["author_ref"] in (AGENT, "platform:history_summary") else "user",
                 "content": item["text"]} for item in items]
    return messages + [{"role": "user", "content": question}]


def raw_items(turns: list[HistoryTurn]) -> list[dict]:
    return [{"author_ref": item.author_ref, "text": item.text} for turn in turns for item in turn.items]


def summarized_items(turns: list[HistoryTurn], window: int, soft_pct: int, hard_pct: int, summarizer) -> list[dict]:
    """Như platform: tóm các lượt cũ nhất tới khi phần còn lại dưới ngưỡng mềm, rồi bản tóm tắt + lượt còn lại."""
    from harness.coordination.history_summarizer import SummaryInput
    budget = HistoryBudget(window_tokens=window, input_limit_tokens=window, soft_pct=soft_pct, hard_pct=hard_pct)
    current = estimate(turns, None, {}, overhead_tokens=0)
    count = turns_to_summarize(current, budget, {})
    if count == 0:
        return raw_items(turns)
    result = summarizer.summarize(SummaryInput(previous_lines=(), turns=tuple(turns[:count]), handles={}))
    return summary_history_items(result.lines) + raw_items(turns[count:])


def score(text: str, expected: int) -> bool:
    numbers = {int(value.replace(".", "").replace(",", "")) for value in re.findall(r"\d[\d.,]*", text or "")
               if value.replace(".", "").replace(",", "").isdigit()}
    return expected in numbers


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model-ref", default="model-coordinator", help="mục catalog models.json của model được đo")
    parser.add_argument("--window", type=int, help="cửa sổ context (token); mặc định context_window_tokens của model")
    parser.add_argument("--fractions", default="10,25,50,75", help="% cửa sổ của history, phân cách bằng dấu phẩy")
    parser.add_argument("--questions", type=int, default=5, help="số câu hỏi xuyên lượt mỗi mức")
    parser.add_argument("--facts", type=int, default=8, help="số dữ kiện rải trong hội thoại")
    parser.add_argument("--mode", choices=("raw", "summary"), default="raw")
    parser.add_argument("--soft", type=int, default=50, help="ngưỡng mềm (%%) cho --mode summary")
    parser.add_argument("--hard", type=int, default=75, help="ngưỡng cứng (%%) cho --mode summary")
    parser.add_argument("--seed", type=int, default=55)
    parser.add_argument("--dry-run", action="store_true", help="chỉ dựng history và đếm token; không gọi API")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # console Windows mặc định cp1252

    registry = AgentRegistry(MODELS_FILE)
    binding = registry.model_binding(args.model_ref)
    window = args.window or binding.context_window_tokens
    if not window:
        parser.error(f"{args.model_ref} không khai context_window_tokens; truyền --window")
    fractions = [int(value) for value in args.fractions.split(",") if value.strip()]

    client = summarizer = None
    if not args.dry_run:
        if not os.environ.get("OPENAI_API_KEY"):
            parser.error("cần OPENAI_API_KEY (hoặc chạy --dry-run)")
        from openai import OpenAI
        client = OpenAI()
        if args.mode == "summary":
            from harness.coordination.history_summarizer import HISTORY_SUMMARIZER_MODEL_REF, OpenAIHistorySummarizer
            summarizer = OpenAIHistorySummarizer(client, registry.model_binding(HISTORY_SUMMARIZER_MODEL_REF),
                                                 max_output_tokens=16000, request_timeout_seconds=600)

    rows = []
    for fraction in fractions:
        rng = random.Random(f"{args.seed}:{fraction}")
        facts = [Fact(station=f"T-{index:02d}", ports=rng.randint(6, 20), broken=0) for index in range(1, args.facts + 1)]
        facts = [Fact(fact.station, fact.ports, rng.randint(1, fact.ports - 1)) for fact in facts]
        turns = build_conversation(window * fraction // 100, rng, facts)
        questions = questions_for(facts, rng, args.questions)
        items = raw_items(turns)
        if summarizer is not None:
            items = summarized_items(turns, window, args.soft, args.hard, summarizer)
        history_tokens = estimate_tokens(sum(len(item["text"]) for item in items))
        correct, input_tokens = 0, []
        for question in questions if client is not None else []:
            response = client.responses.create(model=binding.model, instructions=INSTRUCTIONS,
                                               input=model_input(items, question.text), max_output_tokens=2000)
            usage = getattr(response, "usage", None)
            input_tokens.append(int(getattr(usage, "input_tokens", 0) or 0))
            correct += score(getattr(response, "output_text", "") or "", question.answer)
        rows.append({"fraction": fraction, "turns": len(turns), "history_tokens_est": history_tokens,
                     "input_tokens": max(input_tokens) if input_tokens else None,
                     "correct": correct if client is not None else None, "total": len(questions)})

    print(f"model={binding.model} ({args.model_ref}) window={window} mode={args.mode}"
          f"{' dry-run' if args.dry_run else ''}")
    header = f"{'% cửa sổ':>9} | {'lượt':>6} | {'token history (ước)':>20} | {'token vào (thật)':>16} | {'đúng/tổng':>9} | {'tỉ lệ':>6}"
    print(header)
    print("-" * len(header))
    for row in rows:
        ratio = "—" if row["correct"] is None else f"{row['correct'] / row['total']:.0%}"
        verdict = "—" if row["correct"] is None else f"{row['correct']}/{row['total']}"
        actual = "—" if row["input_tokens"] is None else str(row["input_tokens"])
        print(f"{row['fraction']:>8}% | {row['turns']:>6} | {row['history_tokens_est']:>20} | {actual:>16} | "
              f"{verdict:>9} | {ratio:>6}")
    if os.environ.get("CAI_EVAL_JSON"):
        print(json.dumps(rows, ensure_ascii=False))


if __name__ == "__main__":
    main()
