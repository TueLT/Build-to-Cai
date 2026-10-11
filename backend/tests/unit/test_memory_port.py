"""F16: `MemoryToolPort` — gate quyền (`source.read` trên `memory`, có audit), evidence của revision,
đủ contract `ToolCallResult` của graph. Dữ liệu tổng hợp."""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine

from governance.auth.actions import Action, ResourceType
from harness.runtime.types import ToolCallResult
from memory.model import INDEX_PATH, MemoryCommand, MemorySettings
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
# Spec 063 §3: run của scope = (org, requester); requester là chủ kho riêng /memories/user.
RUN_ROW = SimpleNamespace(org_id="org-sample", initiator_id="user-a")
AGENT = "sample-orchestrator"
SCOPE = "scope-1"
RUN = "run-1"


class Resolver:
    """`runs` lookup giả: scope → org."""

    def __init__(self, org: str | None) -> None:
        self.org = org


@pytest.fixture
def port(engine):
    # Monkeypatch lookup org theo scope_ref: port truy `runs` thật; ở unit dùng cắm thẳng.
    port = MemoryToolPort(engine, Guard(), MemoryService(MemorySettings()))
    return port


def test_run_requires_known_scope(engine, monkeypatch):
    import memory.port as port_module

    monkeypatch.setattr(port_module, "_run_of_scope", lambda engine, scope_ref: None)
    port = MemoryToolPort(engine, Guard())
    result = port.run(MemoryCommand.model_validate({"command": "view", "path": "/memories"}),
                      run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c1")
    assert result.status == "denied"


def test_run_denied_when_guard_denies(engine, monkeypatch):
    import memory.port as port_module

    monkeypatch.setattr(port_module, "_run_of_scope", lambda engine, scope_ref: RUN_ROW)
    guard = Guard()
    guard.denied = True
    port = MemoryToolPort(engine, guard)
    result = port.run(MemoryCommand.model_validate({"command": "view", "path": "/memories"}),
                      run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c1")
    assert result.status == "denied"
    assert guard.calls == [("source.read", "memory")]


def test_view_returns_evidence_of_revision(engine, monkeypatch):
    import memory.port as port_module

    monkeypatch.setattr(port_module, "_run_of_scope", lambda engine, scope_ref: RUN_ROW)
    port = MemoryToolPort(engine, Guard())
    assert port.run(MemoryCommand.model_validate({"command": "create", "path": INDEX_PATH,
                                                  "file_text": "- mục lục"}),
                    run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c1").status == "ok"
    result = port.run(MemoryCommand.model_validate({"command": "view", "path": INDEX_PATH}),
                      run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c2")
    assert isinstance(result, ToolCallResult) and result.status == "ok"
    assert len(result.evidence) == 1
    ref = result.evidence[0].source_ref
    assert ref.provider == "memory"
    assert ref.source_id == f"memory:{INDEX_PATH}@1"
    assert ref.citation_ref == ref.source_id
    assert "mục lục" in result.evidence[0].excerpt
    # Lệnh không chạm file thì không có evidence, văn bản trả qua limitations.
    deleted = port.run(MemoryCommand.model_validate({"command": "delete", "path": INDEX_PATH}),
                       run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c3")
    assert deleted.status == "ok" and not deleted.evidence
    assert "Successfully deleted" in deleted.limitations[0]


def test_command_error_is_structured_and_history_recorded(engine, monkeypatch):
    import memory.port as port_module

    monkeypatch.setattr(port_module, "_run_of_scope", lambda engine, scope_ref: RUN_ROW)
    port = MemoryToolPort(engine, Guard())
    result = port.run(MemoryCommand.model_validate({"command": "view", "path": "/memories/shared/gone.md"}),
                      run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c1")
    assert result.status == "error"
    assert "does not exist" in (result.error.message or "")
    from sqlalchemy import select
    with engine.connect() as conn:
        rows = conn.execute(select(memory_file_revisions.c.operation)).all()
    assert rows == []  # lỗi lệnh không ghi revision


def test_user_store_results_are_not_citable_evidence(engine, monkeypatch):
    """Spec 063 §3 (C6): nội dung kho riêng của requester không thành nguồn cite (không lộ qua nguồn câu trả lời)."""
    import memory.port as port_module

    monkeypatch.setattr(port_module, "_run_of_scope", lambda engine, scope_ref: RUN_ROW)
    port = MemoryToolPort(engine, Guard())
    created = port.run(MemoryCommand.model_validate({"command": "create", "path": "/memories/user/so-thich.md",
                                                     "file_text": "luôn gửi dạng bảng"}),
                       run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c1")
    assert created.status == "ok" and created.evidence == []
    viewed = port.run(MemoryCommand.model_validate({"command": "view", "path": "/memories/user/so-thich.md"}),
                      run_id=RUN, agent_id=AGENT, scope_ref=SCOPE, call_id="c2")
    assert viewed.status == "ok" and viewed.evidence == [] and "luôn gửi dạng bảng" in viewed.limitations[0]
