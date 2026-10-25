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
  `$metric_source_ids` → danh sách source_id của kết quả `metrics_query` status ok (của run và run con);
  `$tool_source_ids` → danh sách source_id evidence của kết quả tool connector status ok (run và run con; nguồn tool con
  chưa cite mà run cha chỉ thấy dạng handle `uncited_sources`, Spec 050 §7, cũng tính);
  `$attachment_source_ids` → `file:<file_id>` của file đính kèm được đưa cho run (Spec 026).
- trong chuỗi: `{objective}`, `{requested_skill}` (skill `/<id>` được yêu cầu và đang bind cho agent,
  hoặc `không có`), `{bound_skills}`, `{template_version}`, `{human_results}`, `{child_summaries}`,
  `{debate_question}`, `{debate_judgment}` (phân xử gần nhất của requester, Spec 019), `{attachments}` (mô tả file đính
  kèm: tên, số dòng/cột, tên cột; hoặc `không có`, Spec 026), `{tomorrow}` (ngày mai theo UTC, YYYY-MM-DD: lịch một lần
  của routine luôn ở tương lai, Spec 165).
- `$debate_source_ids` → mọi source_id mà các bên tranh luận đã cite (Spec 019).

Ngân sách (Spec 036): `usage` (tùy chọn) là token giả của lượt, báo vào ngân sách run/cây như usage thật; lượt cuối
không tool có `phase: finalize` (kịch bản không khai rule cho phase này → platform tự lập kết quả một phần).

Tranh luận (Spec 019): `debate_round` (tùy chọn) khớp số vòng đã xong của tranh luận trong context.

`tool_results_count` (tùy chọn) khớp đúng số kết quả tool đã có trong context, để kịch bản đi từng bước tool
(Spec 170: mở trang → đọc → điền → gửi) hay phân biệt các lượt sau từng lời gọi tool (Spec 123: model bị injection
gọi tiếp một tool khác sau lần tra đầu). Trong chuỗi, `$ref:<regex>` → `ref_N` của dòng đầu tiên khớp regex trong kết
quả `browser`/`computer` ok có nội dung (đọc trang, tìm), mới trước cũ sau, như model đọc cây trang rồi chọn phần tử.

Kế hoạch (Spec 042): outcome `plan_proposal` đi qua như outcome khác; `when`/`unless` nhận `plan` (run đã có kế hoạch),
phase `plan_decided` là lượt sau khi người duyệt quyết định kế hoạch (hoặc platform chặn vì cần kế hoạch).

Stream câu trả lời (Spec 021): khi graph mở sink cho lượt model (run gốc, streaming bật) và outcome là
`final`, `summary` được phát thành từng từ vào sink TRƯỚC khi validate (như model thật: chữ stream là bản
tạm). `stream_delay_ms` (tùy chọn, 0–2000) là khoảng nghỉ giữa các từ để E2E thấy chữ hiện dần.

Độ trễ giả (Spec 150, kiểm tải A7): `latency_ms` (tùy chọn, 0–60000) là thời gian lượt chờ trước khi trả, như model
thật đang xử lý, nên worker bận đúng như một lượt thật.

Tóm tắt suy nghĩ giả (Spec 025): `reasoning_summary` (tùy chọn) được phát từng từ vào capture tóm tắt suy nghĩ của
lượt (nếu graph mở, tức `CAI_REASONING_SUMMARY` khác `off`) rồi báo bản đầy đủ, như model thật; cùng nhịp
`stream_delay_ms`. Chữ này là dữ liệu tổng hợp của kịch bản, không vào outcome.

Câu tiến độ (Spec 054 §3b): `text` (tùy chọn) là chữ model trả cùng lời gọi function của lượt, như output item
`message` của model thật; graph dùng làm câu tiến độ (Spec 055: cả run con). Không khai = model không viết chữ (platform dựng câu).

Function calling gốc (Spec 043): rule khai `outcome` (như trên) hoặc `calls` — danh sách lời gọi function
`{"name", "arguments"}` như model trả ở protocol native (placeholder thay trong `arguments`). Port chạy với
`protocol="native"` thì mỗi lượt dựng danh mục function như port OpenAI, đổi `outcome` của rule sang lời gọi tương ứng,
rồi đọc lời gọi qua đúng parser của protocol native (song song, hành động điều khiển phải đứng một mình; vi phạm →
`model_output_invalid`). Protocol `decision` nhận rule `calls` một lời gọi (đổi sang outcome qua cùng parser).

Input chỉ nối thêm (Spec 046): mỗi lượt port dựng transcript như port OpenAI (cùng `harness.runtime.transcript`), kiểm
bất biến ghép `function_call`/`function_call_output` (protocol native) và publish transcript mới cho graph, nên mọi kịch
bản chạy qua đúng đường append-only (resume sau con, trả lời, duyệt, tạm dừng).
"""

import json
import re
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agents.catalog import effective_tools
from harness.runtime.activity import current_reasoning_sink
from harness.runtime.answer_stream import current_answer_sink
from harness.runtime.budget import report_usage
from harness.runtime.progress import publish_model_text
from harness.runtime.skills import requested_skill
from harness.runtime.source_handles import resolve_outcome
from harness.runtime.transcript import begin_turn, check_transcript, finish_turn, publish_transcript, source_ids
from harness.runtime.types import (
    BUILTIN_TOOL_IDS, COMPUTER_TOOL_IDS, LOAD_SKILL_TOOL_ID, MODEL_OUTPUT_INVALID, OUTCOME_ADAPTER, FailureOutcome, ModelContext, ModelProtocol, Outcome,
)

SCRIPTED_MODEL = "scripted"

ContextField = Literal["child_results", "metrics_results", "knowledge_results", "members", "effects",
                       "history", "proposal", "feedback", "tools", "tool_results", "delegates", "debate_option",
                       "debate", "attachments", "plan"]
_TOKEN = re.compile(r"\{(objective|requested_skill|bound_skills|template_version|human_results|child_summaries"
                    r"|debate_question|debate_judgment|attachments|tomorrow)\}")


class ScriptRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: str = Field(min_length=1)
    phase: str | list[str] | None = None
    objective_contains: str | None = Field(default=None, min_length=1)
    debate_round: int | None = Field(default=None, ge=0)
    # Spec 170, Spec 123: số kết quả tool đã có trong context của lượt (kịch bản nhiều bước tool).
    tool_results_count: int | None = Field(default=None, ge=0)
    stream_delay_ms: int = Field(default=0, ge=0, le=2000)
    # Spec 150: thời gian giả của lượt model (kiểm tải A7).
    latency_ms: int = Field(default=0, ge=0, le=60000)
    reasoning_summary: str | None = Field(default=None, min_length=1, max_length=4000)
    # Spec 036: token giả của lượt (`{"input_tokens": n, "output_tokens": m}`) báo vào ngân sách như usage thật.
    usage: dict[Literal["input_tokens", "output_tokens", "cached_input_tokens"], int] | None = None
    when: list[ContextField] = []
    unless: list[ContextField] = []
    outcome: dict[str, Any] | None = None
    # Spec 043: lời gọi function như protocol native trả (thay cho `outcome`).
    calls: list["ScriptCall"] | None = Field(default=None, min_length=1)
    # Spec 054 §3b: chữ model trả cùng lời gọi function (câu tiến độ của lượt); không có = model không viết chữ.
    text: str | None = Field(default=None, min_length=1, max_length=2000)

    @model_validator(mode="after")
    def _one_form(self) -> "ScriptRule":
        if (self.outcome is None) == (self.calls is None):
            raise ValueError("rule khai đúng một trong outcome hoặc calls")
        return self


class ScriptCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    arguments: dict[str, Any] = {}


ScriptRule.model_rebuild()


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

    def __init__(self, script: ModelScript, registry, protocol: ModelProtocol = "decision") -> None:
        self._script = script
        self._registry = registry
        self._protocol = protocol

    def decide(self, context: ModelContext) -> Outcome:
        rule = next((rule for rule in self._script.rules if _matches(rule, context)), None)
        if rule is None:
            return FailureOutcome(code="script_no_match",
                                  message=f"kịch bản không có rule cho {context.agent_id}/{context.phase}")
        from harness.runtime import native_protocol as native
        try:
            values = self._values(context)
            if self._protocol == "native" or rule.calls is not None:
                outcome = self._native_outcome(rule, context, values)
            else:
                outcome = _fill_defaults(_resolve(rule.outcome, context, values), context)
                transcript = begin_turn(context, protocol="decision", model=SCRIPTED_MODEL,
                                        step=f"Bước hiện tại: {context.phase}.")
                publish_transcript(finish_turn(transcript, [{"role": "assistant",
                                                             "content": json.dumps(outcome, ensure_ascii=False)}]))
                # Spec 050: như port thật — handle trong source_refs → source_id, cụm handle bị bỏ khỏi văn bản.
                outcome, _ = resolve_outcome(outcome, source_ids(transcript))
        except native.NativeOutputError as exc:  # như port thật: output sai → model sửa một lần
            return FailureOutcome(code=MODEL_OUTPUT_INVALID, message=str(exc)[:1000])
        except Exception as exc:
            return FailureOutcome(code="script_invalid", message=str(exc)[:200])
        if rule.latency_ms:
            time.sleep(rule.latency_ms / 1000)
        try:
            publish_model_text(rule.text)
            _stream_reasoning(rule.reasoning_summary, rule.stream_delay_ms)
            if rule.usage:
                report_usage(input_tokens=rule.usage.get("input_tokens"), output_tokens=rule.usage.get("output_tokens"),
                             cached_input_tokens=rule.usage.get("cached_input_tokens"))
            _stream_final(outcome, rule.stream_delay_ms)
            return OUTCOME_ADAPTER.validate_python(outcome)
        except Exception as exc:
            return FailureOutcome(code="script_invalid", message=str(exc)[:200])

    def _native_outcome(self, rule: ScriptRule, context: ModelContext, values: dict[str, str]) -> dict[str, Any]:
        """Lượt theo protocol native: dựng danh mục + transcript (kiểm ghép call_id), lời gọi của rule (hoặc lời gọi
        tương ứng với `outcome` của rule) → parser native → outcome nội bộ. Lời gọi được nối vào transcript như output
        của model thật."""
        from harness.runtime import native_protocol as native

        getter = getattr(self._registry, "get", None)
        bound = set(effective_tools(getter(context.agent_id)) if getter is not None else BUILTIN_TOOL_IDS)
        if self._skills(context.agent_id):  # Spec 062 (D24): như port OpenAI — agent có skill thì có skill_load
            bound.add(LOAD_SKILL_TOOL_ID)
        catalog = native.build_catalog(context, bound)
        transcript = None
        if self._protocol == "native":
            transcript = begin_turn(context, protocol="native", model=SCRIPTED_MODEL,
                                    step=f"Bước hiện tại: {context.phase}.")
            check_transcript(transcript, catalog.tools())
        if rule.calls is not None:
            pairs = [(call.name, _resolve(call.arguments, context, values)) for call in rule.calls]
        else:
            pairs = catalog.calls_for(_fill_defaults(_resolve(rule.outcome, context, values), context))
        if self._protocol == "decision" and len(pairs) != 1:
            raise ScriptError("protocol decision chỉ nhận một lời gọi mỗi lượt")
        calls = [native.FunctionCall(name=name, arguments=json.dumps(args, ensure_ascii=False, default=str),
                                     call_id=f"call_{uuid.uuid4().hex[:16]}") for name, args in pairs]
        outcome: dict[str, Any] | None = None
        try:
            outcome = _fill_defaults(catalog.parse(calls, context), context)
        finally:
            if transcript is not None:  # lời gọi (kể cả lượt sai) nối vào transcript như output của model thật
                handled = outcome is not None and outcome["outcome_kind"] != "tool_batch"
                publish_transcript(finish_turn(transcript, native.call_items(calls),
                                               native.pending_calls(calls, handled=handled)))
        if self._protocol == "decision" and outcome["outcome_kind"] == "tool_batch":
            outcome = outcome["calls"][0]
        # Spec 050: handle → source_id theo map của transcript (không có transcript: map của lớp context).
        known = (source_ids(transcript) if transcript is not None
                 else {handle: key.rpartition("@")[0] for key, handle in (context.source_handles or {}).items()})
        outcome, _ = resolve_outcome(outcome, known)
        return outcome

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
            "tomorrow": (datetime.now(UTC) + timedelta(days=1)).date().isoformat(),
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
    if rule.tool_results_count is not None and len(context.tool_results) != rule.tool_results_count:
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
    ids = {item.source_ref.source_id for result in results if result.status == "ok" for item in result.evidence}
    # View cô đọng của run cha (Spec 050 §7) bỏ evidence tool con chưa cite, chỉ giữ handle: model thật vẫn cite được.
    ids.update(source.source_id for child in context.child_results.values() for source in child.uncited_sources
               if source.provider == "mcp")
    return sorted(ids)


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
    if value.startswith("$ref:"):
        return _page_ref(context, value[len("$ref:"):])
    return _TOKEN.sub(lambda match: values[match.group(1)], value)


_REF = re.compile(r"\[(ref_\d+)\]")


def _page_ref(context: ModelContext, pattern: str) -> str:
    """`ref_N` của dòng đầu tiên khớp `pattern` trong nội dung trang của kết quả máy tính ok, mới trước cũ sau."""
    matcher = re.compile(pattern)
    for result in reversed(context.tool_results):
        if result.tool_id not in COMPUTER_TOOL_IDS or result.status != "ok" or not result.evidence:
            continue
        for line in result.evidence[0].excerpt.splitlines():
            found = _REF.search(line)
            if found and matcher.search(line):
                return found.group(1)
    raise ScriptError(f"nội dung trang trong context không có phần tử khớp {pattern!r}")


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
