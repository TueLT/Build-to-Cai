"""Biến của api, worker và task admin trên AWS (Spec 125 §1, Spec 177 §2): mọi `positive_number("X")` không truyền `default`
lấy mặc định của `env_registry.py`, nên Terraform (`app_environment`) không phải đặt thông số tinh chỉnh; Terraform không
đặt biến đã bỏ."""

import ast
import re
from pathlib import Path

from env_registry import ENV_VARS, REMOVED

BACKEND = Path(__file__).resolve().parents[2]
SERVICES_TF = BACKEND.parent / "infra/terraform/modules/platform/services.tf"


def required_settings() -> set[str]:
    names = set()
    for path in BACKEND.rglob("*.py"):
        if "tests" in path.relative_to(BACKEND).parts or ".venv" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "positive_number" and node.args
                    and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)
                    and not any(keyword.arg == "default" for keyword in node.keywords)):
                names.add(node.args[0].value)
    return names


def app_environment() -> set[str]:
    text = SERVICES_TF.read_text(encoding="utf-8")
    keys = set()
    for local in ("common_environment = {", "app_environment = merge(local.common_environment, {"):
        body = text.split(local, 1)[1].split("\n  }", 1)[0]
        keys |= set(re.findall(r"^\s+([A-Z][A-Z0-9_]*)\s+=", body, re.M))
    return keys


def test_numbers_without_a_code_default_take_the_registry_default():
    required = required_settings()
    assert {"CAI_WORKER_POLL_SECONDS", "CAI_MODEL_TIMEOUT_SECONDS", "CAI_MODEL_MAX_OUTPUT_TOKENS",
            "CAI_OUTBOX_DISPATCH_BATCH"} <= required
    assert [name for name in sorted(required) if ENV_VARS[name].default is None] == []


def test_terraform_sets_no_removed_or_tuning_variable():
    environment = app_environment()
    assert environment & set(REMOVED) == set()
    assert sorted(name for name in environment if name in ENV_VARS and ENV_VARS[name].kind == "tuning") == []
