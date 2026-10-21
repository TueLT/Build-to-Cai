"""Marker `goal` và `--goal-report` (tests/goal_plugin.py, plan production 21/10/2026): report liệt kê đúng test gắn mã
check kèm kết quả, cả khi chạy song song bằng pytest-xdist (chỉ tiến trình điều phối ghi file).

Chạy pytest con trên một thư mục tạm có file test tổng hợp, nạp plugin bằng `-p` (không qua conftest của repo).
"""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
SAMPLE = textwrap.dedent('''
    import pytest

    @pytest.mark.goal("B3", "B1")
    def test_tagged_pass():
        pass

    @pytest.mark.goal("C4")
    def test_tagged_fail():
        assert False

    @pytest.mark.goal("C4")
    @pytest.mark.skip(reason="chờ owner")
    def test_tagged_skip():
        pass

    @pytest.fixture
    def broken():
        raise RuntimeError("setup hỏng")

    @pytest.mark.goal("A6")
    def test_tagged_setup_error(broken):
        pass

    def test_untagged():
        pass
''')


@pytest.mark.parametrize("workers", [[], ["-n", "2"]], ids=["one-process", "xdist"])
def test_goal_report_lists_tagged_tests_with_outcome(tmp_path, workers):
    (tmp_path / "test_sample.py").write_text(SAMPLE, encoding="utf-8")
    report = tmp_path / "out" / "goal.json"
    env = {**os.environ, "PYTHONPATH": str(BACKEND)}
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "tests.goal_plugin", "-p", "no:cacheprovider", "-q",
         f"--goal-report={report}", *workers, str(tmp_path / "test_sample.py")],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    tests = json.loads(report.read_text(encoding="utf-8"))["tests"]
    got = {(test["nodeid"].split("::")[-1], tuple(test["checks"]), test["outcome"]) for test in tests}
    assert got == {
        ("test_tagged_pass", ("B1", "B3"), "passed"),
        ("test_tagged_fail", ("C4",), "failed"),
        ("test_tagged_skip", ("C4",), "skipped"),
        ("test_tagged_setup_error", ("A6",), "failed"),
    }
    # Mỗi test một dòng: pha teardown thành công không thêm dòng trùng.
    assert len(tests) == 4


def test_no_report_without_option(tmp_path):
    (tmp_path / "test_sample.py").write_text(SAMPLE, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(BACKEND)}
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "tests.goal_plugin", "-p", "no:cacheprovider", "-q", "-m", "goal",
         str(tmp_path / "test_sample.py")],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
    )
    # `-m goal` chọn đúng bốn test gắn mã; không có `--goal-report` thì không ghi file nào.
    assert "1 deselected" in result.stdout, result.stdout
    assert not list(tmp_path.rglob("*.json"))
