"""Spec 110 §4: thread mới không mang ContextVar, nên không mang phạm vi DB (đóng khi thiếu: thread đọc DB sẽ không thấy gì).

Mọi chỗ code app tạo thread (`threading.Thread`, `ThreadPoolExecutor`) phải nằm trong bảng dưới, kèm cách thread đó mang
phạm vi hoặc lý do nó không chạm DB của app. Thêm chỗ tạo thread mới mà chưa review → test đỏ.
"""

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
SKIP_DIRS = {".venv", "tests", "migrations", "__pycache__"}

THREAD_SITES = {
    "persistence/tenancy.py": "start_thread bọc in_current_scope",
    "persistence/answer_stream.py": "LISTEN bằng kết nối psycopg riêng, không qua engine của app",
    "harness/coordination/worker.py": "heartbeat lease bọc in_current_scope",
    "harness/coordination/runner.py": "vòng tóm tắt gọi run_summary_jobs (@system_entry)",
    "harness/coordination/orchestrator.py": "dispatch song song qua copy_context().run",
    "harness/runtime/sandbox/openai_backend.py": "upload song song bọc in_current_scope",
    "observability/tracing.py": "thread export span sang LangSmith, không đọc DB",
    "observability/worker_vitals.py": "thread heartbeat chỉ ghi file, không đọc DB",
    "observability/llm_reader.py": "đọc trace từ LangSmith, không đọc DB",
    "integrations/mcp_client.py": "coroutine MCP chạy trong copy_context().run",
    "knowledge/corpus_autoload.py": "run_once là @system_entry, từng Template trong tenant_scope",
    "scripts/check_prompt_guardrails.py": "script gọi OpenAI, không đọc DB",
    "computer/cdp.py": "thread đọc websocket CDP của máy agent; listener chỉ gửi lệnh CDP, không đọc DB",
}


def _spawns_thread(node: ast.Call, from_threading: set[str]) -> bool:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr == "ThreadPoolExecutor" or (
            func.attr == "Thread" and isinstance(func.value, ast.Name) and func.value.id == "threading")
    return isinstance(func, ast.Name) and (func.id == "ThreadPoolExecutor" or func.id in from_threading)


def _thread_files() -> set[str]:
    found = set()
    for path in BACKEND.rglob("*.py"):
        relative = path.relative_to(BACKEND)
        if SKIP_DIRS & set(relative.parts):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        from_threading = {alias.asname or alias.name for node in ast.walk(tree)
                          if isinstance(node, ast.ImportFrom) and node.module == "threading"
                          for alias in node.names if alias.name == "Thread"}
        if any(isinstance(node, ast.Call) and _spawns_thread(node, from_threading) for node in ast.walk(tree)):
            found.add(relative.as_posix())
    return found


def test_every_thread_site_is_reviewed_for_db_scope():
    found = _thread_files()
    assert not found - THREAD_SITES.keys(), f"Chỗ tạo thread chưa review phạm vi DB: {sorted(found - THREAD_SITES.keys())}"
    assert not THREAD_SITES.keys() - found, f"Dòng thừa (không còn tạo thread): {sorted(THREAD_SITES.keys() - found)}"
