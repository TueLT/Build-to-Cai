"""Thông số bắt buộc trên AWS (Spec 125 §1): mọi `positive_number("X")` không có `default` trong code backend làm api/worker
dừng khi khởi động nếu thiếu X, nên Terraform phải đặt X cho api, worker và task admin (`app_environment`)."""

import ast
import re
from pathlib import Path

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


def test_terraform_sets_every_setting_the_backend_requires():
    required = required_settings()
    assert {"CAI_WORKER_POLL_SECONDS", "CAI_MODEL_TIMEOUT_SECONDS", "CAI_MODEL_MAX_OUTPUT_TOKENS",
            "CAI_APPROVAL_TTL_HOURS", "CAI_OUTBOX_DISPATCH_BATCH"} <= required
    assert required - app_environment() == set()
