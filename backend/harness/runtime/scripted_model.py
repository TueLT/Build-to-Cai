"""ModelPort giả lập tất định cho E2E (Spec 011 §5): không gọi model/network thật.

Chỉ dùng khi `CAI_ENV=test` và `CAI_MODEL_PROVIDER=scripted` (runner kiểm lúc khởi động). Kịch bản là
file JSON (hoặc thư mục các file JSON) ngoài core, đường dẫn qua `CAI_MODEL_SCRIPT`; core không chứa
ID agent hay câu chữ của Template nào.

Mỗi rule khớp theo `agent` (bắt buộc), `phase` (tùy chọn, chuỗi hoặc danh sách), `objective_contains`
(tùy chọn: objective phải chứa chuỗi này), `when` (các field context phải khác rỗng) và `unless` (các
field phải rỗng); rule đầu tiên khớp trả `outcome` sau khi
thay placeholder, rồi validate bằng `OUTCOME_ADAPTER` như outcome của model thật. Không rule nào khớp
→ `failure` (`script_no_match`), không đoán.

Placeholder lấy từ context do harness dựng, không từ kịch bản:

- giá trị chuỗi đúng bằng `$effect_candidate` → ứng viên đầu tiên của effect cùng `proposal.action`;
  `$task_candidate` → member đầu tiên có relation `task_candidate`;
  `$metric_source_ids` → danh sách source_id của kết quả `read_metrics` status ok (của run và run con);
  `$tool_source_ids` → danh sách source_id evidence của kết quả tool connector status ok (run và run con);
  `$attachment_source_ids` → `file:<file_id>` của file đính kèm được đưa cho run (Spec 026).
- trong chuỗi: `{objective}`, `{requested_skill}` (skill `/<id>` được yêu cầu và đang bind cho agent,
  hoặc `không có`), `{bound_skills}`, `{template_version}`, `{human_results}`, `{child_summaries}`,
  `{debate_question}`, `{debate_judgment}` (phân xử gần nhất của requester, Spec 019), `{attachments}` (mô tả file đính
  kèm: tên, số dòng/cột, tên cột; hoặc `không có`, Spec 026).
- `$debate_source_ids` → mọi source_id mà các bên tranh luận đã cite (Spec 019).

Ngân sách (Spec 036): `usage` (tùy chọn) là token giả của lượt, báo vào ngân sách run/cây như usage thật; lượt cuối
không tool có `phase: finalize` (kịch bản không khai rule cho phase này → platform tự lập kết quả một phần).

Tranh luận (Spec 019): `debate_round` (tùy chọn) khớp số vòng đã xong của tranh luận trong context.

Kế hoạch (Spec 042): outcome `plan_proposal` đi qua như outcome khác; `when`/`unless` nhận `plan` (run đã có kế hoạch),
phase `plan_decided` là lượt sau khi người duyệt quyết định kế hoạch (hoặc platform chặn vì cần kế hoạch).

Stream câu trả lời (Spec 021): khi graph mở sink cho lượt model (run gốc, streaming bật) và outcome là
`final`, `summary` được phát thành từng từ vào sink TRƯỚC khi validate (như model thật: chữ stream là bản
tạm). `stream_delay_ms` (tùy chọn, 0–2000) là khoảng nghỉ giữa các từ để E2E thấy chữ hiện dần.

Tóm tắt suy nghĩ giả (Spec 025): `reasoning_summary` (tùy chọn) được phát từng từ vào capture tóm tắt suy nghĩ của
lượt (nếu graph mở, tức `CAI_REASONING_SUMMARY` khác `off`) rồi báo bản đầy đủ, như model thật; cùng nhịp
`stream_delay_ms`. Chữ này là dữ liệu tổng hợp của kịch bản, không vào outcome.
"""

import json
import re
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from harness.runtime.activity import current_reasoning_sink
from harness.runtime.answer_stream import current_answer_sink
from harness.runtime.budget import report_usage
from harness.runtime.skills import requested_skill
from harness.runtime.types import OUTCOME_ADAPTER, FailureOutcome, ModelContext, Outcome

ContextField = Literal["child_results", "metrics_results", "knowledge_results", "members", "effects",
                       "history", "proposal", "feedback", "tools", "tool_results", "delegates", "debate_option",
                       "debate", "attachments", "plan"]
_TOKEN = re.compile(r"\{(objective|requested_skill|bound_skills|template_version|human_results|child_summaries"
                    r"|debate_question|debate_judgment|attachments)\}")


class ScriptRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: str = Field(min_length=1)
    phase: str | list[str] | None = None
    objective_contains: str | None = Field(default=None, min_length=1)
    debate_round: int | None = Field(default=None, ge=0)
    stream_delay_ms: int = Field(default=0, ge=0, le=2000)
    reasoning_summary: str | None = Field(default=None, min_length=1, max_length=4000)
    # Spec 036: token giả của lượt (`{"input_tokens": n, "output_tokens": m}`) báo vào ngân sách như usage thật.
    usage: dict[Literal["input_tokens", "output_tokens", "cached_input_tokens"], int] | None = None
    when: list[ContextField] = []
    unless: list[ContextField] = []
    outcome: dict[str, Any]


class ModelScript(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format_version: Literal[1] = 1
    rules: list[ScriptRule] = Field(min_length=1)


class ScriptError(ValueError):
    pass


def load_model_script(path: Path) -> ModelScript:
    """Đọc một file JSON hoặc mọi `*.json` trong thư mục (theo tên file); rule nối theo thứ tự đó."""
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    if not files or not all(item.is_file() for item in files):
        raise ScriptError(f"Không tìm thấy kịch bản model tại {path}")
    rules: list[ScriptRule] = []
    for item in files:
        try:
            script = ModelScript.model_validate(json.loads(item.read_text(encoding="utf-8")))
        except Exception as exc:
            raise ScriptError(f"{item.name}: kịch bản model không hợp lệ: {exc}") from exc
        rules.extend(script.rules)
    return ModelScript(rules=rules)


class ScriptedModelPort:
    """ModelPort đọc kịch bản; cùng context thì cùng outcome."""

    def __init__(self, script: ModelScript, registry) -> None:
        self._script = script
        self._registry = registry

    def decide(self, context: ModelContext) -> Outcome:
        rule = next((rule for rule in self._script.rules if _matches(rule, context)), None)
        if rule is None:
            return FailureOutcome(code="script_no_match",
                                  message=f"kịch bản không có rule cho {context.agent_id}/{context.phase}")
        try:
            outcome = _resolve(rule.outcome, context, self._values(context))
            outcome = _fill_defaults(outcome, context)
            _stream_reasoning(rule.reasoning_summary, rule.stream_delay_ms)
            if rule.usage:
                report_usage(input_tokens=rule.usage.get("input_tokens"), output_tokens=rule.usage.get("output_tokens"),
                             cached_input_tokens=rule.usage.get("cached_input_tokens"))
            _stream_final(outcome, rule.stream_delay_ms)
            return OUTCOME_ADAPTER.validate_python(outcome)
        except Exception as exc:
            return FailureOutcome(code="script_invalid", message=str(exc)[:200])

    def _values(self, context: ModelContext) -> dict[str, str]:
        bound = [skill_id for skill_id, _ in self._skills(context.agent_id)]
        requested = requested_skill(context.objective)
        pin = getattr(self._registry, "template_pin", None)
        human = [result.human_result for result in context.child_results.values() if result.human_result is not None]
        return {
            "objective": context.objective,
            "requested_skill": requested if requested in bound else "không có",
            "bound_skills": ", ".join(bound) or "không có",
            "template_version": str(pin.version) if pin is not None else "không pin",
            "human_results": "; ".join(f"{item.outcome} - {item.summary}" for item in human) or "không có",
            "child_summaries": "; ".join(result.summary for result in context.child_results.values()
                                         if result.summary) or "không có",
            "debate_question": context.debate.question if context.debate else "không có",
            "debate_judgment": _judgment_text(context),
            "attachments": _attachments_text(context),
        }

    def _skills(self, agent_id: str) -> list[tuple[str, str]]:
        getter = getattr(self._registry, "skills_for_agent", None)
        return getter(agent_id) if getter is not None else []


_WORDS = re.compile(r"\s*\S+\s*|\s+")


def _stream_reasoning(summary: str | None, delay_ms: int) -> None:
    """Phát tóm tắt suy nghĩ giả vào capture hiện hành (nếu có), từng từ một, rồi báo bản đầy đủ."""
    sink = current_reasoning_sink()
    if sink is None or not summary:
        return
    for index, word in enumerate(_WORDS.findall(summary)):
        if index and delay_ms:
            time.sleep(delay_ms / 1000)
        sink.emit(word)
    sink.complete(summary)


def _stream_final(outcome: dict[str, Any], delay_ms: int) -> None:
    """Phát `summary` của outcome final vào sink hiện hành (nếu có), từng từ một."""
    sink = current_answer_sink()
    summary = outcome.get("summary")
    if sink is None or outcome.get("outcome_kind") != "final" or not isinstance(summary, str):
        return
    for index, word in enumerate(_WORDS.findall(summary)):
        if index and delay_ms:
            time.sleep(delay_ms / 1000)
        try:
            sink.emit(word)
        except Exception:  # chữ tạm không được làm hỏng lượt model
            return


def _matches(rule: ScriptRule, context: ModelContext) -> bool:
    if rule.agent != context.agent_id:
        return False
    phases = [rule.phase] if isinstance(rule.phase, str) else rule.phase
    if phases is not None and context.phase not in phases:
        return False
    if rule.objective_contains is not None and rule.objective_contains not in context.objective:
        return False
    if rule.debate_round is not None and (context.debate is None or context.debate.rounds_completed != rule.debate_round):
        return False
    return (all(getattr(context, name) for name in rule.when)
            and not any(getattr(context, name) for name in rule.unless))


def _metric_source_ids(context: ModelContext) -> list[str]:
    results = [*context.metrics_results,
               *(item for child in context.child_results.values() for item in child.metrics_results)]
    return sorted({source.source_id for result in results if result.status == "ok" for source in result.source_refs})


def _tool_source_ids(context: ModelContext) -> list[str]:
    results = [*context.tool_results,
               *(item for child in context.child_results.values() for item in child.tool_results)]
    return sorted({item.source_ref.source_id for result in results if result.status == "ok" for item in result.evidence})


def _attachments_text(context: ModelContext) -> str:
    parts = []
    for item in context.attachments:
        shape = f", {item.row_count} dòng, {item.column_count} cột ({', '.join(item.columns)})" if item.kind == "table" else ""
        parts.append(f"{item.name} [{item.kind}{shape}]")
    return "; ".join(parts) or "không có"


def _judgment_text(context: ModelContext) -> str:
    if context.debate is None or not context.debate.judgments:
        return "không có"
    judgment = context.debate.judgments[-1]
    return " ".join(part for part in (judgment.choice, judgment.participant_id or "", judgment.text) if part)


def _debate_source_ids(context: ModelContext) -> list[str]:
    if context.debate is None:
        return []
    return sorted({citation.source_id for item in context.debate.rounds for argument in item.arguments
                   for citation in argument.citations})


def _resolve(value: Any, context: ModelContext, values: dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {key: _resolve(item, context, values) for key, item in value.items()}
    if isinstance(value, list):
        return [_resolve(item, context, values) for item in value]
    if not isinstance(value, str):
        return value
    if value == "$task_candidate":
        candidates = [member.principal_id for member in context.members if "task_candidate" in member.relations]
        if not candidates:
            raise ScriptError("context không có task_candidate")
        return candidates[0]
    if value == "$metric_source_ids":
        return _metric_source_ids(context)
    if value == "$tool_source_ids":
        return _tool_source_ids(context)
    if value == "$debate_source_ids":
        return _debate_source_ids(context)
    if value == "$attachment_source_ids":
        return [item.source_id for item in context.attachments]
    return _TOKEN.sub(lambda match: values[match.group(1)], value)


def _fill_defaults(outcome: dict[str, Any], context: ModelContext) -> dict[str, Any]:
    """Field harness tự thay (scope con) và ứng viên effect lấy từ context, không ghi cứng trong kịch bản."""
    for assignment in outcome.get("assignments", []) or []:
        assignment.setdefault("allowed_scope_ref", "scripted")
    proposal = outcome.get("proposal")
    if isinstance(proposal, dict) and proposal.get("recipient_ref") == "$effect_candidate":
        effect = next((item for item in context.effects if item.effect_type == proposal.get("action")), None)
        if effect is None or not effect.candidates:
            raise ScriptError(f"effect {proposal.get('action')} không có ứng viên trong context")
        proposal["recipient_ref"] = effect.candidates[0].principal_id
    return outcome
