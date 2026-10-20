"""Report của tin kết quả/chờ duyệt (Spec 054 §4): observation, giả thuyết, giới hạn tách khỏi chữ của tin.

- `message_report`: phần report lưu kèm message (`messages.report`), web hiện trong "Chi tiết & nguồn". Chỉ giữ field
  hiển thị (câu, loại claim, nguồn của claim, cơ sở/phần cần xác minh của giả thuyết, giới hạn, thứ agent còn thiếu —
  Spec 094); None khi rỗng.
- `text_with_report`: chữ của tin + report nối dòng như trước Spec 054 — dùng cho kênh chỉ có chữ (Telegram) và history
  đưa vào model ở lượt sau, để hai nơi đó không mất thông tin khi tin hiển thị chỉ còn `summary`.

Module thuần (không DB, không harness) để persistence, task services và gateway cùng dùng.
"""

from collections.abc import Mapping
from typing import Any

HYPOTHESIS_PREFIX = "Giả thuyết: "
LIMITATION_PREFIX = "Giới hạn: "


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def message_report(*reports: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Gộp các report (theo thứ tự, bỏ câu trùng) thành report của message; None khi không có mục nào."""
    observations: list[dict[str, Any]] = []
    hypotheses: list[dict[str, Any]] = []
    limitations: list[str] = []
    missing: str | None = None
    seen: set[tuple[str, str]] = set()

    def fresh(kind: str, statement: str) -> bool:
        key = (kind, statement)
        if not statement or key in seen:
            return False
        seen.add(key)
        return True

    for report in reports:
        if not report:
            continue
        for item in report.get("observations") or []:
            statement = _text(item.get("statement"))
            if fresh("observation", statement):
                observations.append({"statement": statement, "claim_type": item.get("claim_type"),
                                     "source_refs": [str(ref) for ref in item.get("source_refs") or []]})
        for item in report.get("hypotheses") or []:
            statement = _text(item.get("statement"))
            if fresh("hypothesis", statement):
                hypotheses.append({"statement": statement, "basis": _text(item.get("basis")) or None,
                                   "needs_verification": _text(item.get("needs_verification")) or None})
        for item in report.get("limitations") or []:
            statement = _text(item)
            if fresh("limitation", statement):
                limitations.append(statement)
        missing = missing or _text(report.get("missing_capability")) or None
    if not (observations or hypotheses or limitations or missing):
        return None
    merged: dict[str, Any] = {"observations": observations, "hypotheses": hypotheses, "limitations": limitations}
    if missing:
        merged["missing_capability"] = missing
    return merged


def report_lines(report: Mapping[str, Any] | None) -> list[str]:
    """Các dòng chữ của report như tin trước Spec 054: observation, "Giả thuyết: …", "Giới hạn: …"."""
    if not report:
        return []
    lines = [_text(item.get("statement")) for item in report.get("observations") or []]
    lines += [HYPOTHESIS_PREFIX + _text(item.get("statement")) for item in report.get("hypotheses") or []]
    lines += [LIMITATION_PREFIX + _text(item) for item in report.get("limitations") or []]
    return [line for line in lines if line.strip()]


def text_with_report(text: str | None, report: Mapping[str, Any] | None) -> str | None:
    """Chữ của tin + các dòng report (kênh chỉ có chữ, history của model); None khi cả hai rỗng."""
    parts = [text] if text else []
    parts += report_lines(report)
    return "\n".join(parts) if parts else None
