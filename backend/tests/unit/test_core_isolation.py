"""Isolation của core (Spec 009 acceptance 1; ADR 009 §1.3, §6): core không chứa ID hay từ khóa kịch bản.

Quét mọi file text trong `backend/`, trừ `tests/` (test được phép nhắc tên cũ để kiểm fail-closed),
`migrations/` (lịch sử schema bất biến, không sửa migration cũ), `.venv/`, cache và `var/` (dữ liệu chạy của máy dev:
blob, sandbox, hồ sơ trình duyệt của agent — không phải code). Khớp phân biệt
hoa thường đúng như chuỗi trong acceptance:

- ID/tên có dấu gạch (`agent-coordinator`, `tai_xe`...) không thể trùng từ thông thường;
- `GSM` viết hoa: không bắt `gsm` trong tên biến/URL khác; tên file như `metrics.json` khớp nguyên
  chuỗi (có dấu chấm) nên không bắt `metrics` nói chung.

Khi có false positive thật (ví dụ tên thư viện chứa chuỗi), thêm vào `ALLOWED` kèm đường dẫn và lý
do; không nới danh sách từ khóa.
"""

import os
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
EXCLUDED_DIRS = {"tests", "migrations", ".venv", "__pycache__", ".pytest_cache", "var"}

FORBIDDEN = (
    "agent-headline",
    "agent-coordinator",
    "agent-sharepoint-specialist",
    "agent-kb-specialist",
    "user-nhan-luc",
    "user-van-hanh",
    "create_hr_handoff",
    "HandoffPayload",
    "RoutineHeadlineModel",
    "fixture-corpus-nghiep-vu",
    "fixture-headline-monitor",
    "tai_xe",
    "metrics.json",
    "knowledge.json",
    "headline.json",
    "GSM",
)
# (đường dẫn tương đối từ backend/, từ khóa) được phép, kèm lý do.
ALLOWED: set[tuple[str, str]] = {
    # Tên biến môi trường `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`... (thư viện LangSmith) chứa chuỗi "GSM";
    # runtime_config đọc/ép các biến này (Spec 013 §4, Spec 038), không liên quan kịch bản.
    ("runtime_config.py", "GSM"),
    # Spec 038: tài liệu exporter nhắc `LANGSMITH_TRACING` (tên biến của thư viện LangSmith), cùng lý do như trên.
    ("observability/langsmith_export.py", "GSM"),
    # Trace view admin: hằng `MAX_LANGSMITH_RUNS`, `LANGSMITH_*_CACHE…` chứa chuỗi "GSM", cùng lý do như trên.
    ("task_services/admin.py", "GSM"),
    # Registry biến môi trường (Spec 177) liệt kê `LANGSMITH_*`, cùng lý do như trên.
    ("env_registry.py", "GSM"),
}


def core_files() -> list[Path]:
    files = []
    for root, dirs, names in os.walk(BACKEND):
        dirs[:] = [name for name in dirs if name not in EXCLUDED_DIRS]  # không đi vào .venv/tests/...
        files.extend(Path(root) / name for name in names)
    return files


def test_scan_covers_core_packages():
    scanned = {path.relative_to(BACKEND).parts[0] for path in core_files()}
    assert {"agents", "api", "governance", "harness", "integrations", "knowledge", "persistence",
            "task_services", "template"} <= scanned


def test_core_has_no_scenario_ids_or_keywords():
    hits = []
    for path in core_files():
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # file nhị phân không chứa code/cấu hình kịch bản
        relative = path.relative_to(BACKEND).as_posix()
        for number, line in enumerate(text.splitlines(), start=1):
            for word in FORBIDDEN:
                if word in line and (relative, word) not in ALLOWED:
                    hits.append(f"{relative}:{number}: {word}")
    assert hits == [], "\n".join(hits)


@pytest.mark.parametrize("path", [
    "configs/agents/coordinator.json",
    "configs/agents/headline.json",
    "configs/policies/org-cai-demo.json",
    "configs/demo-users.json",
    "configs/fixtures",
    "evals/datasets/gsm-hero-flow-v1.json",
    "evals/harness/reference_check.py",
    "tools/demo/run_hero_flow.py",
    "tools/google/manual-upload",
    "tools/setup/seed_demo.py",
    "docs/guides/demo-week1.md",
    "backend/integrations/sharepoint",
    "backend/integrations/fixtures.py",
    "backend/integrations/legacy_sources.py",
    "backend/harness/runtime/legacy_effect.py",
])
def test_gsm_v0_content_is_not_in_the_tree(path):
    """Nội dung GSM v0 và đường legacy đã chuyển sang nhánh `legacy/full-scope` (Spec 009 §11)."""
    assert not (REPO / path).exists(), path
