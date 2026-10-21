"""Spec 110 §5: mỗi chỗ đi qua mọi tenant (`system_scope(...)`, `@system_entry(...)`) trong code của app phải nằm trong
bảng đã review `tests/rls_system_scopes.py` (file + lý do). Thêm chỗ mới mà chưa review thì test này fail; xóa chỗ cũ thì
cũng phải xóa dòng trong bảng."""

import ast
from pathlib import Path

from tests.rls_system_scopes import SYSTEM_SCOPES

BACKEND = Path(__file__).resolve().parents[2]
# Lệnh trong `tools/` chạy bằng code của backend (uv --directory backend): khóa theo đường dẫn từ gốc repo.
TOOLS = BACKEND.parent / "tools"
SKIP_DIRS = {".venv", "tests", "migrations", "__pycache__"}
NAMES = {"system_scope", "system_entry"}


def _calls() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for path in [*BACKEND.rglob("*.py"), *TOOLS.rglob("*.py")]:
        relative = path.relative_to(BACKEND if path.is_relative_to(BACKEND) else BACKEND.parent)
        if SKIP_DIRS & set(relative.parts) or relative.as_posix() == "persistence/tenancy.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", None)
            if name not in NAMES:
                continue
            assert node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str), (
                f"{relative}:{node.lineno}: {name} cần lý do là chuỗi hằng")
            found.add((relative.as_posix(), node.args[0].value))
    return found


def test_every_system_scope_is_reviewed():
    found = _calls()
    reviewed = {(path, reason) for path, reasons in SYSTEM_SCOPES.items() for reason in reasons}
    assert found - reviewed == set(), "Chỗ đi qua mọi tenant chưa khai trong tests/rls_system_scopes.py"
    assert reviewed - found == set(), "Dòng trong tests/rls_system_scopes.py không còn trong code"
