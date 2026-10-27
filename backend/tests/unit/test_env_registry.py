"""Registry biến môi trường (Spec 177 §2): code, registry, `.env.example` và tài liệu vận hành khớp nhau."""

import ast
import logging
import re
from pathlib import Path

import pytest

import env_registry
from env_registry import ENV_VARS, REMOVED, warn_removed
from runtime_config import positive_number
from scripts import env_docs

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
# Tên biến môi trường trong chuỗi của code; tiền tố kết thúc bằng `_` (vd "CAI_DB_" của db_bootstrap) không phải tên biến.
NAME = re.compile(r"^(CAI|LANGSMITH|OPENAI|ANTHROPIC|MCP|AWS)_[A-Z0-9_]*[A-Z0-9]$")
SKIP_PARTS = {"tests", ".venv", "__pycache__"}
# Tiến trình có env riêng (Spec 177 §Ngoài phạm vi) và chính registry.
SKIP_FILES = {"env_registry.py", "computer/sessiond.py", "computer/helper.py", "scripts/db_bootstrap.py"}
# `computer/backends/ecs.py` ghi env cho task desktop (sessiond), không đọc.
OTHER_PROCESS_PREFIXES = ("CAI_SESSIOND_",)
EXAMPLE_LINE = re.compile(r"^#? ?([A-Z][A-Z0-9_]+)=", re.M)


def names_in_code(root: Path = BACKEND) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in root.rglob("*.py"):
        relative = path.relative_to(root)
        if SKIP_PARTS & set(relative.parts) or relative.as_posix() in SKIP_FILES:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(relative))):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str) and NAME.match(node.value)
                    and not node.value.startswith(OTHER_PROCESS_PREFIXES)):
                found.setdefault(node.value, set()).add(relative.as_posix())
    return found


def test_every_name_the_code_reads_is_in_the_registry():
    missing = {name: sorted(files) for name, files in names_in_code().items() if name not in ENV_VARS}
    assert not missing, f"thêm vào backend/env_registry.py: {missing}"


def test_removed_names_are_no_longer_read():
    still_read = {name: sorted(files) for name, files in names_in_code().items() if name in REMOVED}
    assert not still_read
    assert not set(REMOVED) & set(ENV_VARS)


def test_env_example_lists_exactly_the_deployment_variables():
    listed = set(EXAMPLE_LINE.findall((REPO / ".env.example").read_text(encoding="utf-8")))
    deployment = {name for name, var in ENV_VARS.items() if var.kind == "deployment"}
    assert sorted(listed - deployment) == [], "chỉ biến `deployment` nằm trong .env.example"
    assert sorted(deployment - listed) == [], "biến `deployment` thiếu trong .env.example (biến tùy chọn để dạng comment)"


def test_limits_and_tuning_have_defaults_and_secrets_are_deployment():
    assert [name for name, var in ENV_VARS.items() if var.kind in ("limit", "tuning") and var.default is None] == []
    assert [name for name, var in ENV_VARS.items() if var.secret and var.kind != "deployment"] == []
    assert [name for name, var in ENV_VARS.items() if var.required and var.kind != "deployment"] == []
    assert {var.kind for var in ENV_VARS.values()} == {"deployment", "limit", "tuning", "test", "legacy"}


def test_deployment_doc_matches_registry():
    assert env_docs.OUTPUT.read_text(encoding="utf-8") == env_docs.render(), (
        "chạy `uv run --directory backend python -m scripts.env_docs`")


def test_scan_catches_a_new_unregistered_name(tmp_path):
    (tmp_path / "feature.py").write_text('import os\nVALUE = os.environ.get("CAI_FOO")\n', encoding="utf-8")
    assert names_in_code(tmp_path) == {"CAI_FOO": {"feature.py"}}
    assert "CAI_FOO" not in ENV_VARS


def test_positive_number_takes_the_registry_default(monkeypatch):
    monkeypatch.delenv("CAI_WORKER_POLL_SECONDS", raising=False)
    monkeypatch.delenv("CAI_OUTBOX_DISPATCH_BATCH", raising=False)
    assert positive_number("CAI_WORKER_POLL_SECONDS") == 1.0
    assert positive_number("CAI_OUTBOX_DISPATCH_BATCH", integer=True) == 100
    monkeypatch.setenv("CAI_OUTBOX_DISPATCH_BATCH", "7")
    assert positive_number("CAI_OUTBOX_DISPATCH_BATCH", integer=True) == 7


def test_removed_variables_only_warn(caplog):
    with caplog.at_level(logging.WARNING, logger="cai.config"):
        found = warn_removed({"CAI_MEETING_TIMEZONE": "Asia/Tokyo", "CAI_ORG_ID": "", "CAI_ENV": "test"})
    assert found == ["CAI_MEETING_TIMEZONE"]
    assert len(caplog.records) == 1
    message = caplog.records[0].getMessage()
    assert "CAI_MEETING_TIMEZONE" in message and env_registry.ORG_SETTINGS in message
    assert "Asia/Tokyo" not in message


@pytest.mark.parametrize("name", ["CAI_STREAM_POLL_SECONDS", "CAI_MODEL_TIMEOUT_SECONDS", "CAI_MODEL_MAX_OUTPUT_TOKENS",
                                  "CAI_WORKER_POLL_SECONDS", "CAI_OUTBOX_DISPATCH_BATCH"])
def test_formerly_required_tuning_has_a_default(name):
    assert ENV_VARS[name].kind == "tuning" and ENV_VARS[name].default
