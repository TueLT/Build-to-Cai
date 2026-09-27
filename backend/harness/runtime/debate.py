"""Tranh luận có điều phối (Spec 019): hàm thuần dùng trong graph của moderator.

Platform điều khiển các vòng một cách tất định (không để model tự điều khiển vòng): vòng n gửi cho mọi
participant song song bằng child run như delegate (Spec 015); objective của vòng n > 1 mang câu hỏi, số
vòng, lập luận của chính participant và lập luận + citation của các bên khác ở vòng n−1 (D2). Nội dung
nguồn chỉ đi kèm khi participant có quyền đọc nguồn đó; không có quyền thì chỉ có nhãn citation.
Participant không bao giờ nhận history của moderator.

Không đọc DB, không có side effect; quyền đọc nguồn do port `DebateSourceAccessPort` trả lời.
"""

from collections.abc import Callable, Iterable
from typing import Any, Protocol

from harness.runtime.messages import platform_message
from harness.runtime.types import (
    DEBATE_KEY_PREFIX, ChildResult, DebateArgument, DebateCitation, DebateJudgment, DebatePosition, DebateState,
    DebateSummary, DelegationRequest, DisputedPoint,
)

# Trần ký tự nội dung một nguồn đưa vào objective của participant (cắt phần vượt); giữ objective gọn.
SOURCE_CONTENT_MAX_CHARS = 1500
# Wait phân xử tranh luận là wait `input` có wait_id dạng `<run>:debate-judgment:<revision>`.
DEBATE_JUDGMENT_WAIT = ":debate-judgment:"


def is_debate_judgment_wait(wait_id: str | None) -> bool:
    return bool(wait_id) and DEBATE_JUDGMENT_WAIT in (wait_id or "")


class DebateSourceAccessPort(Protocol):
    """Participant `agent_id` (run con của `run_id`) có được đọc nguồn `source_id` không.

    Adapter tính theo scope con sẽ cấp cho participant (scope của run moderator ∩ grant của agent
    participant, như `narrow_child_scope`) và quyền hiện hành của requester. Lỗi/không rõ → False.
    """

    def readable(self, run_id: str, agent_id: str, source_id: str) -> bool: ...


def round_key(round_number: int, participant: str) -> str:
    return f"{DEBATE_KEY_PREFIX}r{round_number}:{participant}"


def parse_round_key(key: str) -> tuple[int, str] | None:
    if not key.startswith(DEBATE_KEY_PREFIX):
        return None
    head, _, participant = key[len(DEBATE_KEY_PREFIX):].partition(":")
    if not head.startswith("r") or not head[1:].isdigit() or not participant:
        return None
    return int(head[1:]), participant


def _evidence_items(result: ChildResult) -> Iterable[tuple[str, str, str]]:
    """(source_id, nhãn citation, nội dung) của mọi evidence thô trong nhánh con."""
    for metrics in result.metrics_results:
        for ref in metrics.source_refs:
            value = "" if metrics.value is None else f"{metrics.value:g} {metrics.unit}".strip()
            yield ref.source_id, ref.citation_ref, f"{metrics.metric_id}: {value or metrics.status}"
    for knowledge in result.knowledge_results:
        for item in knowledge.evidence:
            yield item.source_ref.source_id, item.source_ref.citation_ref, item.excerpt
    for tool in result.tool_results:
        for item in tool.evidence:
            yield item.source_ref.source_id, item.source_ref.citation_ref, item.excerpt


def citation_label(result: ChildResult, source_id: str) -> str:
    return next((label for sid, label, _ in _evidence_items(result) if sid == source_id and label), source_id)


def source_content(result: ChildResult, source_id: str) -> str:
    parts = list(dict.fromkeys(content for sid, _, content in _evidence_items(result) if sid == source_id and content))
    text = "\n".join(parts)
    return text if len(text) <= SOURCE_CONTENT_MAX_CHARS else text[:SOURCE_CONTENT_MAX_CHARS] + "…"


def argument_from_result(participant: str, result: ChildResult) -> DebateArgument:
    """Lập luận cuối của participant: summary + citation (đã lọc về ID trả về trong cây của nó)."""
    return DebateArgument(
        participant_id=participant, status=result.status, argument=(result.summary or "").strip(),
        citations=[DebateCitation(source_id=source_id, label=citation_label(result, source_id))
                   for source_id in result.citations],
        child_run_id=result.child_run_id,
        failure_code=result.failure.code if result.failure else None,
    )


def _argument_text(argument: DebateArgument, round_number: int) -> str:
    if argument.status == "succeeded" and argument.argument:
        return argument.argument
    return platform_message("debate.no_argument", round=str(round_number), code=argument.failure_code or "không rõ")


def participant_objective(
    debate: DebateState, participant: str, round_number: int, previous: dict[str, ChildResult],
    readable: Callable[[str], bool],
) -> str:
    """Objective của participant ở vòng `round_number`.

    `previous`: participant → ChildResult của vòng trước (rỗng ở vòng 1). `readable(source_id)`: participant
    này có được đọc nguồn không; chỉ khi True thì nội dung nguồn của bên khác mới đi kèm nhãn citation.
    """
    lines = [
        platform_message("debate.round_header", round=str(round_number), max_rounds=str(debate.config.max_rounds)),
        platform_message("debate.question", question=debate.question),
        platform_message("debate.role", participant=participant),
    ]
    if round_number > 1 and previous:
        last = round_number - 1
        own = previous.get(participant)
        if own is not None:
            lines += ["", platform_message("debate.own_previous", round=str(last)),
                      _argument_text(argument_from_result(participant, own), last)]
        lines += ["", platform_message("debate.others_previous", round=str(last))]
        for other in debate.config.participants:
            if other == participant or other not in previous:
                continue
            result = previous[other]
            argument = argument_from_result(other, result)
            lines += [f"<<<{other}>>>", _argument_text(argument, last), f"<<<hết {other}>>>"]
            if argument.citations:
                lines.append(platform_message("debate.citations", participant=other))
                for citation in argument.citations:
                    content = source_content(result, citation.source_id) if readable(citation.source_id) else ""
                    key = "debate.citation_content" if content else "debate.citation_label_only"
                    lines.append(platform_message(key, label=citation.label, source_id=citation.source_id,
                                                  content=content))
        lines += ["", platform_message("debate.rebut")]
    return "\n".join(lines)


def round_delegations(
    debate: DebateState, round_number: int, previous: dict[str, ChildResult], run_id: str,
    access: DebateSourceAccessPort | None,
) -> list[DelegationRequest]:
    """Delegation của một vòng cho mọi participant (song song). Không có port quyền → chỉ nhãn (fail closed)."""
    delegations = []
    for participant in debate.config.participants:
        def readable(source_id: str, participant=participant) -> bool:
            if access is None:
                return False
            try:
                return bool(access.readable(run_id, participant, source_id))
            except Exception:
                return False
        delegations.append(DelegationRequest(
            delegation_key=round_key(round_number, participant), target_agent_id=participant,
            objective=participant_objective(debate, participant, round_number, previous, readable),
            allowed_scope_ref="debate",
        ))
    return delegations


def platform_summary(debate: DebateState, limitation: str | None = None) -> DebateSummary:
    """Tổng hợp tất định khi moderator không lập được (hết budget, output không hợp lệ): lập luận cuối của
    mỗi bên làm điểm còn tranh chấp, kèm citation."""
    positions: list[DebatePosition] = []
    if debate.rounds:
        last = debate.rounds[-1]
        for argument in last.arguments:
            positions.append(DebatePosition(
                participant_id=argument.participant_id, position=_argument_text(argument, last.round),
                source_refs=[citation.source_id for citation in argument.citations]))
    disputed = [DisputedPoint(point=platform_message("debate.summary.last_arguments"), positions=positions)] if positions else []
    agreed = debate.assessments[-1].agreed_points if debate.assessments else []
    return DebateSummary(agreed_points=list(agreed), disputed_points=disputed,
                         limitations=[limitation] if limitation else [], platform_generated=True)


def limitation_for(debate: DebateState) -> str | None:
    reason = debate.end_reason
    if reason == "tree_budget":
        return platform_message("debate.limit.tree_budget", rounds=str(debate.rounds_completed))
    if reason == "run_budget":
        return platform_message("debate.limit.run_budget", rounds=str(debate.rounds_completed))
    if reason == "participants_failed":
        return platform_message("debate.limit.participants_failed", round=str(debate.rounds_completed))
    return None


def filter_summary_sources(summary: DebateSummary, known: set[str]) -> DebateSummary:
    """Moderator chỉ được cite source_id có trong cây của nó; ID khác bị bỏ (không sửa nội dung)."""
    disputed = [point.model_copy(update={"positions": [
        position.model_copy(update={"source_refs": [ref for ref in position.source_refs if ref in known]})
        for position in point.positions]}) for point in summary.disputed_points]
    return summary.model_copy(update={"disputed_points": disputed})


def render_summary(debate: DebateState) -> str:
    """Văn bản tổng hợp cho chat/history/kết quả run (hiển thị mặc định, D5)."""
    summary = debate.summary or DebateSummary()
    lines = [platform_message("debate.summary.title", question=debate.question)]
    if summary.agreed_points:
        lines.append(platform_message("debate.summary.agreed"))
        lines += [f"- {point}" for point in summary.agreed_points]
    if summary.disputed_points:
        lines.append(platform_message("debate.summary.disputed"))
        for point in summary.disputed_points:
            lines.append(f"- {point.point}")
            lines += [platform_message("debate.summary.position", participant=position.participant_id,
                                       position=position.position) for position in point.positions]
    if summary.recommendation:
        lines.append(platform_message("debate.summary.recommendation", text=summary.recommendation))
    if summary.conclusion:
        lines.append(platform_message("debate.summary.conclusion", text=summary.conclusion))
    lines += [platform_message("debate.summary.limitation", text=item) for item in summary.limitations]
    return "\n".join(lines)


def judge_question(debate: DebateState, notice: str | None = None) -> str:
    reason = platform_message(f"debate.end.{debate.end_reason or 'max_rounds'}")
    question = platform_message("debate.judge_question", rounds=str(debate.rounds_completed), reason=reason,
                                max_rounds=str(debate.config.max_rounds))
    parts = [render_summary(debate), "", question]
    if notice:
        parts.insert(0, notice)
    return "\n".join(parts)


def more_round_allowed(debate: DebateState) -> bool:
    return debate.rounds_completed < debate.config.max_rounds


def parse_judgment(debate: DebateState, reply: dict[str, Any]) -> tuple[DebateJudgment | None, str | None]:
    """(judgment, None) khi hợp lệ; (None, thông báo) khi phải hỏi lại.

    Reply không kèm phân xử có cấu trúc (ví dụ gõ tay trong ô chat) là "kết luận khác" với chính văn bản
    đó. Câu trả lời luôn là dữ liệu cho moderator, không phải chỉ dẫn hệ thống.
    """
    raw = reply.get("judgment") or {}
    text = str(reply.get("text") or "").strip()
    choice = raw.get("choice") or "conclusion"
    participant = raw.get("participant_id")
    actor = str(reply.get("actor_id") or "")
    invalid = platform_message("debate.judgment_invalid")
    if choice == "side":
        if participant not in debate.config.participants:
            return None, invalid
    elif choice == "more_round":
        if not more_round_allowed(debate):
            return None, platform_message("debate.more_round_refused", max_rounds=str(debate.config.max_rounds))
        participant = None
    elif choice == "conclusion":
        participant = None
        if not text:
            return None, invalid
    else:
        return None, invalid
    return DebateJudgment(choice=choice, participant_id=participant, text=text, actor_id=actor,
                          after_round=debate.rounds_completed), None


def judgment_history_text(judgment: DebateJudgment) -> str:
    if judgment.choice == "side":
        text = platform_message("debate.judgment.side", participant=judgment.participant_id or "")
        if judgment.text:
            text += " " + platform_message("debate.judgment.note", text=judgment.text)
        return text
    if judgment.choice == "more_round":
        return platform_message("debate.judgment.more_round")
    return platform_message("debate.judgment.conclusion", text=judgment.text)
