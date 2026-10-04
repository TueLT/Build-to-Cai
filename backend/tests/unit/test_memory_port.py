"""F16: `MemoryToolPort` — gate quyền (`source.read` trên `memory`, có audit), evidence của revision,
đủ contract `ToolCallResult` của graph. Dữ liệu tổng hợp."""

import pytest
from sqlalchemy import create_engine, select

from harness.runtime.types import ToolCallResult
from memory.model import MEMORY_PATH, MemoryCommand, MemorySettings
from memory.port import MemoryToolPort
from memory.service import MemoryService
from persistence.schema import memory_file_revisions, memory_files


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    memory_files.create(engine)
    memory_file_revisions.create(engine)
    return engine


class Guard:
    """Guard giả: ghi lại các lần kiểm; từ chối theo `denied`."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.denied = False

    def permits(self, scope_ref, action, resource_type, resource_id):
        self.calls.append((action, resource_id))
        return not self.denied


ORG = "org-sample"
AGENT = "sample-orchestrator"
SCOPE = "scope-1"
RUN = "run-1"


@pytest.fixture
def port(engine, monkeypatch):
    # Lookup org theo scope_ref cắm thẳng (port truy `runs` thật ở integration): scope-1 → ORG.
    import memory.port as port_module

    monkeypatch.setattr(port_module, "_org_of_scope", lambda engine, scope_ref: ORG)
    return MemoryToolPort(engine, Guard(), MemoryService(MemorySettings()))


def test_run_requires_known_scope(monkeypatch):
    import memory.port as port_module

    monkeypatch.setattr(port_module, "_org_of_scope", lambda engine, scope_ref: None)
    port = MemoryToolPort(create_engine("sqlite://"), Guard())
    result = port.run(MemoryCommand.model_validate({"command": "view"}),
                      run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c1")
    assert result.status == "denied"


def test_run_denied_when_guard_denies(port):
    port._guard.denied = True
    result = port.run(MemoryCommand.model_validate({"command": "view"}),
                      run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c1")
    assert result.status == "denied"
    assert port._guard.calls == [("source.read", "memory")]


def test_view_returns_evidence_of_revision(port):
    assert port.run(MemoryCommand.model_validate({"command": "append", "text": "- mục lục"}),
                    run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c1").status == "ok"
    result = port.run(MemoryCommand.model_validate({"command": "view"}),
                      run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c2")
    assert isinstance(result, ToolCallResult) and result.status == "ok"
    assert len(result.evidence) == 1
    ref = result.evidence[0].source_ref
    assert ref.provider == "memory"
    assert ref.source_id == f"memory:{MEMORY_PATH}@2"  # r1: stub tự tạo, r2: lần append
    assert ref.citation_ref == ref.source_id
    assert "mục lục" in result.evidence[0].excerpt


def test_append_returns_evidence_and_drops_redundant_text(port):
    # Lệnh ghi trả evidence (nội dung sau ghi); text mô tả là thừa nên không gửi kèm (contract cũ giữ nguyên).
    result = port.run(MemoryCommand.model_validate({"command": "append", "text": "x"}),
                      run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c1")
    assert result.status == "ok" and result.evidence and not result.limitations
    assert "x" in result.evidence[0].excerpt


def test_command_error_is_structured_and_history_recorded(port, engine):
    result = port.run(MemoryCommand.model_validate({"command": "replace", "old_str": "gone"}),
                      run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c1")
    assert result.status == "error"
    assert "did not appear verbatim" in (result.error.message or "")
    with engine.connect() as conn:
        rows = conn.execute(select(memory_file_revisions.c.operation)).all()
    assert rows == [("create",)]  # chỉ stub tự tạo; lỗi lệnh không ghi revision


def test_missing_argument_is_invalid_args(port):
    result = port.run(MemoryCommand.model_validate({"command": "append"}),
                      run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c1")
    assert result.status == "error" and result.error.code == "invalid_args"
    assert "thiếu đối số text" in (result.error.message or "")
