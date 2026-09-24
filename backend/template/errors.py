"""Lỗi validate Template/people file: mỗi lỗi chỉ rõ file và đường dẫn trường.

Định dạng một dòng: `<file>: <field path>: <message>`, ví dụ
`agents/orchestrator.yaml: delegation.delegates[1]: member 'x' không tồn tại`.
Vi phạm là lỗi, loader không tự sửa (Spec 009 §1).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from governance.auth.repository import PolicyNotFound


@dataclass(frozen=True)
class Issue:
    file: str
    path: str
    message: str

    def __str__(self) -> str:
        return f"{self.file}: {self.path or '<root>'}: {self.message}"


class TemplateError(ValueError):
    """Tập lỗi validate; `issues` giữ từng lỗi để test/CLI in đủ, không dừng ở lỗi đầu."""

    def __init__(self, issues: Sequence[Issue]) -> None:
        self.issues = tuple(issues)
        super().__init__("\n".join(str(issue) for issue in self.issues))


def field_path(loc: Iterable[object]) -> str:
    """Chuyển loc kiểu Pydantic ('delegation', 'delegates', 1) → 'delegation.delegates[1]'."""
    path = ""
    for part in loc:
        if isinstance(part, int):
            path += f"[{part}]"
        else:
            path += f".{part}" if path else str(part)
    return path


def pydantic_issues(file: str, exc, prefix: Iterable[object] = ()) -> list[Issue]:
    return [
        Issue(file, field_path((*prefix, *error["loc"])), error["msg"])
        for error in exc.errors(include_url=False)
    ]


class TemplateNotConfigured(PolicyNotFound):
    """Org chưa có Template hiện hành: platform fail closed, không có fallback file.

    Là `PolicyNotFound` để mọi caller đang deny khi thiếu policy vẫn deny; API map sang lỗi 409
    `template_not_configured`, worker kết thúc request với lý do rõ ràng.
    """

    def __init__(self, org_id: str) -> None:
        self.org_id = org_id
        super().__init__(f"Org {org_id} chưa có Template hiện hành; seed Template trước (npm run template:seed).")
