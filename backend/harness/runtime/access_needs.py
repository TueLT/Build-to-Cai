"""Câu chờ quyền nêu thiếu gì và ai cấp được (review UX 04/10/2026 #4, quyết định U-03).

Run dừng chờ quyền (`wait_reason = access`) khi một lần kiểm quyền bị từ chối. Graph/orchestrator ghi ref của resource bị
từ chối (`knowledge:<corpus>`, `tool:<tool_id>`, `source:<resource>`, `agent:<agent_id>` — dạng `Denied.resource`); hàm ở
đây đổi các ref đó thành câu cho requester theo dữ liệu của Template version run đã pin:

- tên đọc được của nguồn: corpus và tool theo `description` (mệnh đề đầu, bỏ phần trong ngoặc), agent theo
  `display_name` — không bao giờ in ID;
- ai cấp được: `title` của các role có `connector.manage` (quản lý connector/corpus và Template version của org — Spec
  016, Spec 032). Không có role nào thì câu chung trong catalog.

Ref không đổi được thành tên (nguồn lạ, tệp) được nêu chung là "một nguồn dữ liệu của việc này" nhưng vẫn kèm ai cấp được
(plan UI/UX 14/10/2026, D1); không có ref nào thì caller dùng câu chung cũ. Văn bản nằm ở catalog thông báo
(`harness.runtime.messages`), không theo use case.
"""

import re
from collections.abc import Iterable, Sequence
from typing import Any

from governance.auth.actions import Action
from harness.runtime.messages import platform_message

TITLE_MAX_CHARS = 60
_PARENTHETICAL = re.compile(r"\s*\([^)]*\)")


def readable_title(description: str) -> str | None:
    """Tên ngắn từ mô tả: bỏ phần trong ngoặc, lấy mệnh đề đầu (tách theo " — ", ";", ". ") có ít nhất 5 ký tự (bỏ
    mã ngắn như "A02")."""
    text = _PARENTHETICAL.sub("", " ".join((description or "").split()))
    for part in re.split(r"\s+—\s+|;\s+|\.\s+", text):
        title = part.strip(" .;:")
        if len(title) >= 5:
            if len(title) > TITLE_MAX_CHARS:
                title = title[: TITLE_MAX_CHARS - 1].rsplit(" ", 1)[0] + "…"
            return title
    return None


def _label(template: Any, ref: str) -> str | None:
    kind, _, value = ref.partition(":")
    if kind == "knowledge":
        corpus = next((item for item in getattr(template, "corpora", ()) if item.corpus_id == value), None)
        title = readable_title(corpus.description) if corpus is not None else None
        return platform_message("access.label.corpus", title=title) if title else None
    if kind in {"tool", "source"}:
        tool = next((item for item in getattr(template, "tools", ()) if item.tool_id == value), None)
        title = readable_title(tool.description) if tool is not None else None
        return platform_message("access.label.tool", title=title) if title else None
    if kind == "agent":
        agent = next((item for item in getattr(template, "agents", ()) if item.member_id == value), None)
        return platform_message("access.label.agent", title=agent.display_name) if agent is not None else None
    return None


def _granters(template: Any) -> list[str]:
    return [role.title for role in getattr(template, "roles", ())
            if any(permission.action == Action.CONNECTOR_MANAGE for permission in role.permissions)]


def _join(items: Sequence[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + platform_message("access.and") + items[-1]


def access_question(template: Any, refs: Iterable[str]) -> str | None:
    """Câu chờ quyền nêu nguồn thiếu (tên đọc được) và role cấp được; None khi không có ref nào."""
    labels: list[str] = []
    unnamed = False
    for ref in refs:
        label = _label(template, ref) if ref else None
        if label and label not in labels:
            labels.append(label)
        elif ref and not label:
            unnamed = True
    if unnamed and not labels:
        labels.append(platform_message("access.label.unknown"))
    if not labels:
        return None
    granters = _granters(template)
    who = (platform_message("access.granters", roles=_join(granters)) if granters
           else platform_message("access.default_granter"))
    return platform_message("access.question", sources=_join(labels), granters=who)
