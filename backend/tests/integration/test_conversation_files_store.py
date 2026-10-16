"""File của hội thoại (Spec 031 §1; Project Lead 08/10/2026 Q9, Q12, Q14, Q16–Q19) trên PostgreSQL thật.

- Store + tool: file của yêu cầu (list/read theo `source.read`), lưu file agent (`write`/`keep`) vào hội thoại với gốc và
  nguồn (trải phẳng), lấy file vào run (`origin = attachment` → được tính là "được đưa cho run"), yêu cầu sau trong
  cùng hội thoại thấy file, hội thoại khác thì không; trần byte/số file lưu.
- Quyền qua `PlatformServices` thật (Q20): hội thoại riêng → chỉ người tạo; phòng → thành viên (cả file tải lên); file
  agent từ câu trả lời chưa chia sẻ → chỉ requester tới khi chia sẻ với nhóm; hội thoại khác → không bao giờ.
- Q14: `known_produced`/`tree_digests` tính trên cả cây run. Q12: `SandboxCleaner.clean_request` dọn ngay cây vừa xong.
  Idle TTL (Spec 031 §2): container quá lâu không dùng của cây **chưa kết thúc** bị hủy (`stop_containers`, giữ run files
  area, dòng còn `active`); hủy lỗi ghi audit `sandbox.cleanup_failed` và thử lại lượt sau.

Dữ liệu tổng hợp; không gọi server/model/Docker.
"""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from harness.runtime.conversation_files import ConversationFilesTool
from harness.runtime.sandbox import ProducedFile
from harness.runtime.types import ConversationFilesQuery
from persistence.conversation_files import visible_file_ids
from persistence.sandbox import (
    SANDBOX_CLEANUP_FAILED_EVENT, PgRunConversationFiles, PgSandboxStore, RunFileRejected, SandboxCleaner,
)
from persistence.schema import (
    assignments, audit_events, conversation_files, conversations, execution_scopes, messages, principals, runs,
    sandbox_containers, turn_requests,
)

ORG = "org-conv-files"
CSV = b"ten,gia_tri\nso_don,42\n"
READABLE = "sandbox:call-readable"  # OWNER của `_sample_files` có source.read trên sandbox_run (qua file-analyst)
UNREADABLE = f"mcp:secret_tool:{'a' * 32}"  # không ai có grant trên tool này


def seed_conversation(engine, org=ORG, user=None) -> dict[str, str]:
    suffix = uuid.uuid4().hex[:8]
    user = user or f"u-{org}"
    with engine.begin() as conn:
        conn.execute(pg_insert(principals).values(principal_id=user, org_id=org, kind="user",
                                                  display_name="Trưởng xưởng").on_conflict_do_nothing(
            index_elements=["org_id", "principal_id"]))
        conversation = f"conv-{suffix}"
        conn.execute(insert(conversations).values(conversation_id=conversation, org_id=org, created_by=user,
                                                  target_agent_id="lead"))
        scope = f"scope-cf-{suffix}"
        conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=org, initiator_user_id=user))
    return {"conversation": conversation, "scope": scope, "user": user, "org": org}


def seed_run(engine, seeded: dict[str, str], *, agent: str = "lead", parent: str | None = None,
             status: str = "running") -> str:
    run_id = f"run-cf-{uuid.uuid4().hex[:10]}"
    with engine.begin() as conn:
        conn.execute(insert(runs).values(
            run_id=run_id, org_id=seeded["org"], initiator_id=seeded["user"], agent_id=agent,
            execution_scope_ref=seeded["scope"], parent_run_id=parent,
            conversation_id=None if parent else seeded["conversation"], objective="FIXTURE", status=status))
    return run_id


def make(engine, *, permits=lambda scope, source: True, readable=lambda scope, file_id, conv: True,
         max_saved: int = 5, max_bytes: int = 10_000):
    store = PgSandboxStore(engine, max_file_bytes=max_bytes, max_files=5)
    files = PgRunConversationFiles(engine, max_file_bytes=max_bytes, max_saved_per_run=max_saved)
    tool = ConversationFilesTool(store, files, permits=permits, readable=readable, max_chars=1000,
                                 agent_names={"lead": "A01 Quản lý đội xe"})
    return tool, store, files


def q(op: str, **kwargs) -> ConversationFilesQuery:
    return ConversationFilesQuery.model_validate({"op": op, **kwargs})


def call(tool, run_id, op, *, agent="lead", sources=(), **kwargs):
    return tool.run(q(op, **kwargs), run_id=run_id, agent_id=agent, scope_ref="scope", call_id=uuid.uuid4().hex,
                    sources=sources)


def test_saved_file_persists_to_next_request_in_same_conversation_only(engine):
    seeded = seed_conversation(engine)
    first = seed_run(engine, seeded)
    tool, store, files = make(engine)
    exported = store.store_tool_result(run_id=first, agent_id="lead", tool_id="fleet_export_vehicles", call_id="c1",
                                       source_id="mcp:fleet_export_vehicles:c1", content=CSV)

    # File export không tự thành file hội thoại (Q16).
    assert files.files(first) == []
    listed = call(tool, first, "list")
    assert exported.name in listed.limitations[0] and "hội thoại chưa có file" in listed.limitations[0]

    # write: file mới của hội thoại, gốc agent, nguồn = state + file run thấy; được lấy vào run (có trong /work).
    written = call(tool, first, "write", name="tổng hợp.md", content="# 42 đơn\n", sources=[READABLE])
    assert written.status == "ok"
    (row,) = files.files(first)
    assert (row["origin"], row["agent_id"], row["source_run_id"], row["kind"]) == ("agent", "lead", first, "text")
    assert row["name"] == "tổng hợp.md" and row["uploader_ref"] == seeded["user"]
    assert row["sources"] == [READABLE, "mcp:fleet_export_vehicles:c1"]
    with engine.connect() as conn:
        assert row["file_id"] in visible_file_ids(conn, first)  # đã lấy = được đưa cho run
        audit = conn.execute(select(audit_events.c.event, audit_events.c.payload_digest).where(
            audit_events.c.resource_id == row["file_id"])).one()
    assert audit.event == "file.agent_saved" and audit.payload_digest == f"sha256:{row['sha256']}"

    # keep: file code sinh ra (giả lập harvest) thành file hội thoại; nguồn gồm lần chạy code.
    produced = store.save_produced(run_id=first, agent_id="lead", call_id="call7", container_id="cai-sbx-x",
                                   produced=ProducedFile(remote_id="bao-cao.docx:abc", name="bao-cao.docx",
                                                         content=b"PK\x03\x04docx"))
    kept = call(tool, first, "keep", file_id=produced.file_id)
    assert kept.status == "ok"
    docx = next(item for item in files.files(first) if item["name"] == "bao-cao.docx")
    assert docx["kind"] == "file" and "sandbox:call7" in docx["sources"]

    # Yêu cầu sau trong cùng hội thoại: thấy hai file (gốc agent), đọc được, file được lấy vào run mới.
    with engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.run_id == first).values(status="succeeded"))
    second = seed_run(engine, seeded)
    lines = tool.recent_lines(second, "scope")
    assert [line.split(" · ")[1].split(" — ")[0] for line in lines] == ["tổng hợp.md", "bao-cao.docx"]
    assert all("agent A01 Quản lý đội xe, từ yêu cầu" in line for line in lines)
    read = call(tool, second, "read", file_id=row["file_id"])
    assert read.status == "ok" and "42 đơn" in read.evidence[0].excerpt
    assert read.evidence[0].source_ref.source_id == f"file:{row['file_id']}"
    with engine.connect() as conn:
        assert row["file_id"] in visible_file_ids(conn, second)
    assert any(item.origin == "attachment" and item.origin_source_id == f"file:{row['file_id']}"
               for item in store.visible_files(second))

    # Hội thoại khác không thấy file.
    other = seed_run(engine, seed_conversation(engine))
    assert tool.recent_lines(other, "scope") == []
    assert call(tool, other, "read", file_id=row["file_id"]).error.code == "not_allowed"


def test_unreadable_file_is_listed_unavailable_and_never_pulled(engine):
    seeded = seed_conversation(engine)
    first = seed_run(engine, seeded, status="succeeded")
    _, _, files = make(engine)
    saved = files.save(run_id=first, agent_id="lead", name="mat.md", content=b"bi mat", sources=[UNREADABLE])
    second = seed_run(engine, seeded)
    tool, _, _ = make(engine, readable=lambda scope, file_id, conv: file_id != saved["file_id"])
    (line,) = tool.recent_lines(second, "scope")
    assert line.startswith(f"{saved['file_id']} · mat.md") and "không khả dụng" in line
    result = call(tool, second, "read", file_id=saved["file_id"])
    assert result.status == "error" and not result.evidence
    with engine.connect() as conn:
        assert saved["file_id"] not in visible_file_ids(conn, second)


def test_sources_are_flattened_and_limits_enforced(engine):
    seeded = seed_conversation(engine)
    run_id = seed_run(engine, seeded)
    _, _, files = make(engine, max_saved=2, max_bytes=20)
    base = files.save(run_id=run_id, agent_id="lead", name="a.md", content=b"a",
                      sources=[READABLE, "report:asg-1", READABLE])
    assert base["sources"] == [READABLE]  # bỏ trùng, bỏ nút báo cáo
    derived = files.save(run_id=run_id, agent_id="lead", name="b.md", content=b"b",
                         sources=[f"file:{base['file_id']}", "mcp:fleet_export_kpi:c2"])
    assert derived["sources"] == [READABLE, "mcp:fleet_export_kpi:c2"]  # file agent khác → nguồn của nó, không lồng
    with pytest.raises(RunFileRejected) as full:
        files.save(run_id=run_id, agent_id="lead", name="c.md", content=b"c", sources=[])
    assert full.value.code == "not_allowed"
    other = seed_run(engine, seeded)
    with pytest.raises(RunFileRejected) as large:
        files.save(run_id=other, agent_id="lead", name="d.md", content=b"x" * 21, sources=[])
    assert large.value.code == "response_too_large"


def test_agent_saved_html_is_text_html_file(engine):
    """Spec 067 §2: dashboard `.html` sandbox sinh ra, agent giữ bằng `files_save` (`keep`) → file hội thoại
    `text/html`, kind `file` (web hiện inline theo mime, §1). Không sửa backend: `.html` không thuộc loại tải lên được nên
    đi nhánh `mimetypes`."""
    seeded = seed_conversation(engine)
    run_id = seed_run(engine, seeded)
    tool, store, files = make(engine)
    html = b'<!doctype html><html lang="vi"><body><h1>Dashboard</h1></body></html>'
    produced = store.save_produced(run_id=run_id, agent_id="lead", call_id="call-dash", container_id="cai-sbx-x",
                                   produced=ProducedFile(remote_id="dashboard-doi-xe_2026-10-12.html:1",
                                                         name="dashboard-doi-xe_2026-10-12.html", content=html))
    assert call(tool, run_id, "keep", file_id=produced.file_id).status == "ok"
    (row,) = files.files(run_id)
    assert (row["name"], row["mime_type"], row["kind"]) == ("dashboard-doi-xe_2026-10-12.html", "text/html", "file")
    assert row["size_bytes"] == len(html) and row["table_meta"] is None


def test_harvest_known_and_digests_cover_whole_run_tree(engine):
    """Q14: file run anh em đã tạo/đã materialize thuộc cây run → harvest của run khác bỏ qua."""
    seeded = seed_conversation(engine)
    root = seed_run(engine, seeded)
    child_a = seed_run(engine, seeded, agent="a", parent=root)
    child_b = seed_run(engine, seeded, agent="b", parent=root)
    store = PgSandboxStore(engine, max_file_bytes=10_000, max_files=5)
    exported = store.store_tool_result(run_id=child_a, agent_id="a", tool_id="export", call_id="c1",
                                       source_id="mcp:export:c1", content=CSV)
    made = store.save_produced(run_id=child_a, agent_id="a", call_id="call1", container_id=f"cai-sbx-{root}",
                               produced=ProducedFile(remote_id="out.csv:0123456789abcdef", name="out.csv",
                                                     content=b"x,y\n"))
    assert "out.csv:0123456789abcdef" in store.known_produced(child_b)
    assert {exported.digest, made.digest} <= store.tree_digests(child_b)


class _Backend:
    name = "docker"

    def __init__(self):
        self.cleaned: list[list[str]] = []

    def cleanup(self, *, container_ids, remote_file_ids):
        self.cleaned.append(list(container_ids))
        return []


def test_clean_request_removes_tree_container_when_root_finishes(engine):
    """Q12: request xong → container + run files area của cây xóa ngay; run gốc chưa xong thì không đụng."""
    seeded = seed_conversation(engine)
    root = seed_run(engine, seeded)
    request_id, message_id = f"req-{uuid.uuid4().hex[:8]}", f"msg-{uuid.uuid4().hex[:8]}"
    container = f"cai-sbx-{root}"
    with engine.begin() as conn:
        conn.execute(insert(messages).values(message_id=message_id, org_id=ORG, conversation_id=seeded["conversation"],
                                             sequence=1, author_ref=seeded["user"], text="FIXTURE"))
        conn.execute(insert(turn_requests).values(
            request_id=request_id, org_id=ORG, conversation_id=seeded["conversation"], requester_id=seeded["user"],
            enqueue_sequence=1, message_id=message_id, target_agent_id="lead", status="finished"))
        conn.execute(update(runs).where(runs.c.run_id == root).values(request_id=request_id))
        conn.execute(insert(sandbox_containers).values(container_id=container, org_id=ORG, root_run_id=root,
                                                       run_id=root, backend="docker", attached={}, status="active"))
    backend = _Backend()
    cleaner = SandboxCleaner(engine, backend, retention_hours=0)
    assert cleaner.clean_request(request_id) == 0 and backend.cleaned == []
    with engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.run_id == root).values(status="succeeded"))
    assert cleaner.clean_request(request_id) == 1
    assert backend.cleaned == [[container]]
    with engine.connect() as conn:
        assert conn.execute(select(sandbox_containers.c.status).where(
            sandbox_containers.c.container_id == container)).scalar_one() == "deleted"


# --- Idle TTL (Spec 031 §2): container cây run chưa kết thúc quá lâu không dùng ---


class _IdleBackend:
    """Backend giả: `stop_containers` (idle TTL) và `cleanup` (dọn khi cây kết thúc) ghi nhận riêng."""

    name = "docker"

    def __init__(self, *, fail_stop: bool = False) -> None:
        self.stopped: list[list[str]] = []
        self.cleaned: list[list[str]] = []
        self._fail_stop = fail_stop

    def stop_containers(self, container_ids):
        if self._fail_stop:
            return [(name, "RuntimeError") for name in container_ids]
        self.stopped.append(list(container_ids))
        return []

    def cleanup(self, *, container_ids, remote_file_ids):
        self.cleaned.append(list(container_ids))
        return []


def _container(engine, root: str, *, updated_minutes_ago: int) -> str:
    container = f"cai-sbx-{root}"
    with engine.begin() as conn:
        conn.execute(insert(sandbox_containers).values(
            container_id=container, org_id=ORG, root_run_id=root, run_id=root, backend="docker", attached={},
            status="active", updated_at=func.now() - timedelta(minutes=updated_minutes_ago)))
    return container


def test_sweep_idle_stops_idle_container_of_live_tree(engine):
    """Idle TTL: container của cây run **chưa kết thúc** quá TTL không có lần chạy → `stop_containers` (giữ run files
    area); dòng `sandbox_containers` giữ `active` để dọn khi cây kết thúc xóa nốt. Container mới dùng lại và container
    của cây đã kết thúc thì không đụng (cây kết thúc thuộc `clean_request`/`_due_roots`)."""
    seeded = seed_conversation(engine)
    live, done = seed_run(engine, seeded), seed_run(engine, seeded)
    idle = _container(engine, live, updated_minutes_ago=30)
    _container(engine, seed_run(engine, seeded), updated_minutes_ago=0)  # vừa dùng lại
    _container(engine, done, updated_minutes_ago=30)  # cây đã kết thúc — đường dọn khác
    with engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.run_id == done).values(status="succeeded"))
    backend = _IdleBackend()
    cleaner = SandboxCleaner(engine, backend, retention_hours=0, idle_ttl_seconds=1200)
    assert cleaner.sweep_idle() == 1
    assert backend.stopped == [[idle]]
    with engine.connect() as conn:
        assert conn.execute(select(sandbox_containers.c.status).where(
            sandbox_containers.c.container_id == idle)).scalar_one() == "active"


def test_run_once_cleans_idle_stopped_tree_when_it_finishes(engine):
    """Vòng đời đủ: container bị hủy do idle (dòng còn `active`) → cây kết thúc → `run_once` dọn nốt theo đường
    `_due_roots` (retention 0) và dòng chuyển `deleted`."""
    seeded = seed_conversation(engine)
    root = seed_run(engine, seeded)
    container = _container(engine, root, updated_minutes_ago=30)
    backend = _IdleBackend()
    cleaner = SandboxCleaner(engine, backend, retention_hours=0, idle_ttl_seconds=1200)
    assert cleaner.sweep_idle() >= 1 and backend.cleaned == []
    with engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.run_id == root).values(status="succeeded"))
    assert cleaner.run_once() >= 1
    # Dòng chuyển `deleted` qua đường `_due_roots` của chính container này (DB dùng chung giữa các test có thể còn
    # container idle của test khác — chỉ xét container của test này).
    assert container in {name for batch in backend.cleaned for name in batch}
    with engine.connect() as conn:
        assert conn.execute(select(sandbox_containers.c.status).where(
            sandbox_containers.c.container_id == container)).scalar_one() == "deleted"


def test_sweep_idle_failure_audits_and_retries(engine):
    """Hủy container lỗi hạ tầng → audit `sandbox.cleanup_failed` (call_id = tên container), dòng giữ nguyên, lượt sau
    backend khỏe lại thì hủy được."""
    seeded = seed_conversation(engine)
    container = _container(engine, seed_run(engine, seeded), updated_minutes_ago=30)
    backend = _IdleBackend(fail_stop=True)
    cleaner = SandboxCleaner(engine, backend, retention_hours=0, idle_ttl_seconds=1200)
    assert cleaner.sweep_idle() == 0 and backend.stopped == []
    with engine.connect() as conn:
        row = conn.execute(select(audit_events.c.reason_code, audit_events.c.call_id).where(
            audit_events.c.org_id == ORG, audit_events.c.event == SANDBOX_CLEANUP_FAILED_EVENT,
            audit_events.c.call_id == container)).first()
    assert (row.reason_code, row.call_id) == ("RuntimeError", container)
    backend._fail_stop = False
    assert cleaner.sweep_idle() >= 1
    assert container in {name for batch in backend.stopped for name in batch}


def test_sweep_idle_without_ttl_is_off(engine):
    """`idle_ttl_seconds=0` = tắt: không hủy container nào (hành vi cũ)."""
    seeded = seed_conversation(engine)
    _container(engine, seed_run(engine, seeded), updated_minutes_ago=30)
    backend = _IdleBackend()
    cleaner = SandboxCleaner(engine, backend, retention_hours=0, idle_ttl_seconds=0)
    assert cleaner.sweep_idle() == 0 and backend.stopped == []


# --- Quyền qua PlatformServices thật (API) — Q20: membership + câu trả lời đã chia sẻ ---

from task_services.platform import Denied  # noqa: E402
from test_effect_routing import api  # noqa: E402,F401  (fixture của `files_api`)
from test_file_upload_flow import OTHER, OWNER, files_api, new_conversation, upload  # noqa: E402,F401
from test_file_upload_flow import ORG as FILES_ORG  # noqa: E402
from test_rooms import (  # noqa: E402,F401  (fixture `room`)
    CONVERSATION as ROOM_CONVERSATION, MANAGER, ADMIN as ROOM_ADMIN, POLICY_SOURCE, REVIEWER, finish, h,
    messages_of, open_room, post, room, root_run,
)
from test_rooms import ORG as ROOM_ORG  # noqa: E402
from persistence.harness_stores import PgRunStore  # noqa: E402


def _usable(services, user, file_id, conversation_id) -> bool:
    try:
        services.authorize_history_source(services.viewer(user), f"file:{file_id}", conversation_id=conversation_id)
    except Denied:
        return False
    return True


def test_private_conversation_files_are_owner_only(files_api, engine):  # noqa: F811
    client, headers = files_api
    conversation_id = new_conversation(client, headers)
    uploaded = upload(client, headers, conversation_id, "ton-kho.csv", CSV, "text/csv").json()
    scope = f"scope-cf-{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=FILES_ORG, initiator_user_id=OWNER))
    seeded = {"org": FILES_ORG, "user": OWNER, "scope": scope, "conversation": conversation_id}
    run_id = seed_run(engine, seeded, agent="file-lead", status="succeeded")
    files = PgRunConversationFiles(engine, max_file_bytes=10_000, max_saved_per_run=5)
    # Nguồn không ai đọc được: Q20 không còn kiểm nguồn — membership là cổng.
    saved = files.save(run_id=run_id, agent_id="file-lead", name="tong-hop.md", content=b"# ok",
                       sources=[UNREADABLE, f"file:{uploaded['file_id']}"])

    listed = client.get(f"/api/v1/conversations/{conversation_id}/files", headers=headers(OWNER)).json()["items"]
    by_id = {item["file_id"]: item for item in listed}
    assert set(by_id) == {uploaded["file_id"], saved["file_id"]}
    assert (by_id[saved["file_id"]]["origin"], by_id[saved["file_id"]]["agent_id"]) == ("agent", "file-lead")
    assert by_id[uploaded["file_id"]]["origin"] == "user"
    assert client.get(f"/api/v1/files/{saved['file_id']}/content", headers=headers(OWNER)).content == b"# ok"
    # Người khác trong org: không phải thành viên hội thoại riêng → không liệt kê/tải/dùng được.
    assert client.get(f"/api/v1/conversations/{conversation_id}/files", headers=headers(OTHER)).status_code == 403
    assert client.get(f"/api/v1/files/{saved['file_id']}/content", headers=headers(OTHER)).status_code == 403
    services = client.app.state.services
    assert _usable(services, OWNER, saved["file_id"], conversation_id)
    assert not _usable(services, OTHER, saved["file_id"], conversation_id)
    # Không bao giờ phục vụ file của hội thoại khác.
    other_conversation = new_conversation(client, headers)
    assert not _usable(services, OWNER, saved["file_id"], other_conversation)
    with engine.connect() as conn:
        assert conn.execute(select(conversation_files.c.origin).where(
            conversation_files.c.file_id == saved["file_id"])).scalar_one() == "agent"


def test_room_files_follow_membership_and_agent_files_follow_answer_sharing(room, engine):  # noqa: F811
    client, services = room
    open_room(client)
    # File người tải lên trong phòng: mọi thành viên dùng được (trước đây run trong phòng bị từ chối vì chủ là hệ thống).
    upload_response = client.post(f"/api/v1/conversations/{ROOM_CONVERSATION}/files", headers=h(MANAGER),
                                  files={"file": ("lich-xuong.csv", CSV, "text/csv")})
    assert upload_response.status_code == 201, upload_response.text
    uploaded = upload_response.json()["file_id"]
    for member in (MANAGER, ROOM_ADMIN, REVIEWER):
        assert _usable(services, member, uploaded, ROOM_CONVERSATION)

    accepted = post(client, MANAGER, "FIXTURE quy định kho?").json()
    run_id = root_run(engine, services, accepted["request_id"], MANAGER)
    files = PgRunConversationFiles(engine, max_file_bytes=10_000, max_saved_per_run=5)
    saved = files.save(run_id=run_id, agent_id="rooms-orchestrator", name="bao-cao.md", content=b"# kho",
                       sources=[POLICY_SOURCE["source_id"]])["file_id"]
    # Chưa có câu trả lời → chỉ requester.
    assert _usable(services, MANAGER, saved, ROOM_CONVERSATION)
    assert not _usable(services, REVIEWER, saved, ROOM_CONVERSATION)
    # Câu trả lời "Chỉ bạn thấy" (có thành viên không đọc được nguồn) → vẫn chỉ requester.
    PgRunStore(engine).update(run_id, status="succeeded", output={
        "summary": "FIXTURE theo quy định kho", "source_refs": [POLICY_SOURCE]})
    message_id = f"msg:{run_id}:final"
    assert messages_of(client, MANAGER)[message_id]["visibility"] == "private"

    def listed(user):
        response = client.get(f"/api/v1/conversations/{ROOM_CONVERSATION}/files", headers=h(user))
        assert response.status_code == 200, response.text
        return {item["file_id"] for item in response.json()["items"]}

    assert {uploaded, saved} <= listed(MANAGER)
    for member in (ROOM_ADMIN, REVIEWER):
        assert uploaded in listed(member) and saved not in listed(member)
        assert client.get(f"/api/v1/files/{saved}/content", headers=h(member)).status_code == 403
        assert not _usable(services, member, saved, ROOM_CONVERSATION)
    # Requester chia sẻ với nhóm (chia sẻ = công bố) → mọi thành viên dùng được.
    shared = client.post(f"/api/v1/messages/{message_id}/share", headers=h(MANAGER), json={"acknowledge_disclosure": True})
    assert shared.status_code == 200, shared.text
    for member in (ROOM_ADMIN, REVIEWER):
        assert saved in listed(member)
        assert client.get(f"/api/v1/files/{saved}/content", headers=h(member)).content == b"# kho"
        assert _usable(services, member, saved, ROOM_CONVERSATION)
    with engine.connect() as conn:
        denials = conn.execute(select(audit_events.c.reason_code).where(
            audit_events.c.org_id == ROOM_ORG, audit_events.c.resource_id == f"file:{saved}",
            audit_events.c.reason_code == "answer_not_shared")).all()
    assert denials  # từ chối có audit qua PlatformServices
    finish(engine, accepted["request_id"])


# --- Spec 068 §7: `artifact_render data` đọc kết quả tool của cây run từ DB ---


def mcp_result_dump(call_id: str, text: str, *, tool_id: str = "fleet_get_readiness", reused_from: str | None = None) -> dict:
    source_id = f"mcp:{tool_id}:{call_id}"
    return {"tool_id": tool_id, "call_id": call_id, "status": "ok", "args": {"moc": ""}, "reused_from_call": reused_from,
            "evidence": [{"evidence_id": f"{call_id}:0", "passage_locator": "tool_result", "excerpt": text,
                          "retrieved_at": "2026-10-14T01:00:00Z",
                          "source_ref": {"source_id": source_id, "connection_ref": f"mcp:{tool_id}", "provider": "mcp",
                                         "locator": source_id, "source_version": "v", "content_hash": "h",
                                         "citation_ref": source_id, "synthetic": False, "access_ref": f"tool:{tool_id}"}}]}


def seed_assignment(engine, seeded, parent: str, child: str | None, agent: str, result: dict | None, *,
                    kind: str = "agent") -> None:
    with engine.begin() as conn:
        conn.execute(insert(assignments).values(
            assignment_id=f"asg-{uuid.uuid4().hex[:10]}", org_id=seeded["org"], parent_run_id=parent, child_run_id=child,
            delegation_key=uuid.uuid4().hex[:8], target_agent_id=agent, objective="FIXTURE",
            allowed_scope_ref=seeded["scope"], status="completed", result=result, assignee_kind=kind))


def test_tree_tool_calls_attribute_each_call_to_the_deepest_run_that_made_it(engine):
    """Kết quả của cha gộp cả cháu (`ChildResult.tool_results`): mỗi lời gọi quy về run sâu nhất chứa nó, không phải tổ
    tiên; assignment người nhận, chưa có kết quả hay run ngoài cây bị bỏ; kết quả tái dùng tách riêng khỏi bản gốc."""
    seeded = seed_conversation(engine)
    root = seed_run(engine, seeded, agent="a01")
    child = seed_run(engine, seeded, agent="a02", parent=root)
    grandchild = seed_run(engine, seeded, agent="a03", parent=child)
    own, deep, reused = "1" * 32, "2" * 32, "3" * 32
    seed_assignment(engine, seeded, root, child, "a02", {"tool_results": [
        mcp_result_dump(own, '{"x": 1}'), mcp_result_dump(deep, '{"y": 2}'),
        mcp_result_dump(deep, '{"y": 2}', reused_from=deep)]})
    seed_assignment(engine, seeded, child, grandchild, "a03", {"tool_results": [mcp_result_dump(deep, '{"y": 2}')]})
    seed_assignment(engine, seeded, root, None, "user-x", {"tool_results": [mcp_result_dump("4" * 32, "{}")]}, kind="user")
    seed_assignment(engine, seeded, root, seed_run(engine, seeded, agent="a04", parent=root), "a04", None)
    other = seed_run(engine, seeded, agent="a09")  # run gốc khác (cây khác)
    seed_assignment(engine, seeded, other, seed_run(engine, seeded, agent="a10", parent=other), "a10",
                    {"tool_results": [mcp_result_dump("5" * 32, "{}")]})
    _, _, files = make(engine)
    expected = {(own, "a02", False), (deep, "a03", False), (deep, "a02", True)}
    for caller in (root, child, grandchild):  # cây tính từ run gốc, dù hỏi từ run nào trong cây
        got = {(result["call_id"], agent, bool(result.get("reused_from_call"))) for agent, result in files.tree_tool_calls(caller)}
        assert got == expected, caller


def test_artifact_render_with_data_reads_children_from_the_database_and_own_results_from_state(engine):
    """Port thật trên PostgreSQL: nguồn của run con (assignments) + của chính run (state graph) đều dùng được; header file thẻ
    ghi đúng agent đã gọi từng tool."""
    from harness.runtime.types import ArtifactDataRef, parse_artifact_header, artifact_document
    from harness.runtime.artifact_data import ArtifactDataContext

    seeded = seed_conversation(engine)
    root = seed_run(engine, seeded, agent="a01")
    child = seed_run(engine, seeded, agent="a02", parent=root)
    from_child, from_self = "6" * 32, "7" * 32
    seed_assignment(engine, seeded, root, child, "a02", {"tool_results": [mcp_result_dump(from_child, '{"ready": 291}')]})
    tool, _, files = make(engine)
    context = ArtifactDataContext(own_results=[mcp_result_dump(from_self, '{"unready": 109}')],
                                source_problem=lambda agent, tool_id: None if tool_id == "fleet_get_readiness" else "không đọc được")
    query = q("artifact", name="san-sang.artifact.html", content=artifact_document("Sẵn sàng", "<p/>"), data=[
        ArtifactDataRef(key="child", source_id=f"mcp:fleet_get_readiness:{from_child}"),
        ArtifactDataRef(key="own", source_id=f"mcp:fleet_get_readiness:{from_self}")])
    result = tool.run(query, run_id=root, agent_id="a01", scope_ref="scope", call_id=uuid.uuid4().hex, artifact_data=context)
    assert result.status == "ok", result
    (card,) = [row for row in files.files(root) if row["name"] == "san-sang.artifact.html"]
    header, html = parse_artifact_header(files.content(card["file_id"]).decode())
    assert html == "<p/>" and header["data"] == {"child": {"ready": 291}, "own": {"unready": 109}}
    assert [(item["key"], item["agent_id"]) for item in header["sources"]] == [("child", "a02"), ("own", "a01")]
    # Nguồn của cây khác không dùng được: không có file mới.
    stranger = tool.run(q("artifact", name="la.artifact.html", content=artifact_document("Lạ", "<p/>"), data=[
        ArtifactDataRef(key="x", source_id=f"mcp:fleet_get_readiness:{'8' * 32}")]),
        run_id=root, agent_id="a01", scope_ref="scope", call_id=uuid.uuid4().hex, artifact_data=context)
    assert stranger.error.code == "artifact_data_invalid" and not [r for r in files.files(root) if r["name"] == "la.artifact.html"]
