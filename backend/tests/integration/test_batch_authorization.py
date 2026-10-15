"""Kiểm quyền theo lô cho các màn đọc (Spec 059) trên PostgreSQL thật.

`authorize_many` (allow/deny/approval, chuẩn hóa nguồn, nguồn file, trùng id) và bốn đường đọc (messages, threads, tasks,
notifications): kết quả giữ nguyên (redact, lọc, thứ tự), mỗi resource khác nhau đúng một dòng audit giống hệt
`authorize` đơn, policy lấy ≤ 1 lần và audit ghi trong một transaction mỗi request; thu hồi quyền có hiệu lực ngay request
sau. Lượt dựng context của worker (`ContextBuildModel`): như trên cho mỗi lượt model, audit ghi trước lời gọi model. Policy viết tay trong thư mục tạm (owner rule S2 như policy sinh từ Template); org/ID riêng, dữ liệu tổng hợp.
"""

import json
from uuid import uuid4

import pytest
from sqlalchemy import insert, select, update

from governance.auth.actions import Action, ResourceType
from governance.auth.decision import ApprovalRequirement, Authorization, Decision
from governance.auth.repository import FilePolicyRepository
from harness.runtime.messages import platform_message
from persistence.audit import PgAuditSink
from persistence.schema import (
    assignments, audit_events, conversation_files, conversations, messages, notifications, runs, tasks,
)
from task_services.agent_threads import AgentThreadServices
from task_services.platform import Denied, PlatformServices, permitted

REDACTED = platform_message("content.withheld")
TOOL = "kb_tool"
COMPARED = ("org_id", "actor_id", "agent_id", "run_id", "event", "resource_type", "resource_id", "decision",
            "policy_version", "reason_code", "payload_digest")


def hex32() -> str:
    return uuid4().hex


@pytest.fixture
def env(engine, tmp_path, monkeypatch):
    org, viewer, other, agent = [f"{kind}-{uuid4().hex[:12]}" for kind in ("org-batch", "user", "user", "agent")]

    def grant(action, resource_type, resource_id, principal=viewer):
        return dict(grant_id=f"g:{principal}:{action}:{resource_id}", principal_type="user", principal_id=principal,
                    action=action, resource_type=resource_type, resource_id=resource_id)

    grants = [grant("conversation.read", "conversation", viewer), grant("notification.read", "notification", viewer),
              grant("task.read", "task", viewer), grant("source.read", "source", "src-ok"),
              grant("source.read", "source", TOOL), grant("source.read", "source", "src-approval"),
              grant("agent.execute", "agent", agent)]
    path = tmp_path / f"{org}.json"

    def write_policy(drop=()):
        document = {"org_id": org, "approval_rules": [
            {"rule_id": "approve-src", "action": "source.read", "resource_id": "src-approval"}],
            "grants": [item for item in grants if item["resource_id"] not in drop]}
        path.write_text(json.dumps(document), encoding="utf-8")

    write_policy()
    policies = FilePolicyRepository(tmp_path)
    platform = PlatformServices(engine, policies=policies)
    for principal, kind in [(viewer, "user"), (other, "user"), (agent, "agent")]:
        platform.identities.ensure_principal(org_id=org, principal_id=principal, kind=kind, display_name=principal)

    conversation_id = f"conv_{hex32()}"
    with engine.begin() as conn:
        conn.execute(insert(conversations).values(conversation_id=conversation_id, org_id=org, created_by=viewer,
                                                  target_agent_id=agent))

    # Spy: số lần lấy policy và số transaction audit (mỗi `record_rows` có dòng = một transaction).
    calls = {"policy": 0, "audit_transactions": 0}
    load = policies.current_policy

    def counted_policy(org_id):
        calls["policy"] += 1
        return load(org_id)

    monkeypatch.setattr(policies, "current_policy", counted_policy)
    record_rows = PgAuditSink.record_rows

    def counted_rows(self, rows):
        if rows:
            calls["audit_transactions"] += 1
        return record_rows(self, rows)

    monkeypatch.setattr(PgAuditSink, "record_rows", counted_rows)

    def reset():
        calls.update(policy=0, audit_transactions=0)

    return dict(org=org, viewer=viewer, other=other, agent=agent, platform=platform, engine=engine,
                conversation_id=conversation_id, write_policy=write_policy, calls=calls, reset=reset, grants=grants)


def add_file(env, *, deleted=False) -> str:
    file_id = f"cf_{hex32()}"
    with env["engine"].begin() as conn:
        conn.execute(insert(conversation_files).values(
            file_id=file_id, org_id=env["org"], conversation_id=env["conversation_id"], uploader_ref=env["viewer"],
            name="bang-tong-hop.csv", mime_type="text/csv", kind="table", size_bytes=3, sha256="0" * 64,
            content=b"a,b", deleted_by=env["viewer"] if deleted else None))
        if deleted:
            conn.execute(update(conversation_files).where(conversation_files.c.file_id == file_id)
                         .values(deleted_at=conn.execute(select(conversation_files.c.created_at).where(
                             conversation_files.c.file_id == file_id)).scalar_one()))
    return f"file:{file_id}"


def add_messages(env, source_lists) -> list[str]:
    ids = []
    with env["engine"].begin() as conn:
        for sequence, sources in enumerate(source_lists, start=1):
            message_id = f"msg_{hex32()}"
            ids.append(message_id)
            conn.execute(insert(messages).values(
                message_id=message_id, org_id=env["org"], conversation_id=env["conversation_id"], sequence=sequence,
                author_ref=env["agent"], text=f"Câu trả lời {sequence} (tổng hợp)",
                source_refs=[{"source_id": source_id, "provider": "test"} for source_id in sources]))
    return ids


def audit_since(env, mark: int) -> list[dict]:
    with env["engine"].connect() as conn:
        return [dict(row) for row in conn.execute(select(audit_events).where(
            audit_events.c.org_id == env["org"], audit_events.c.created_seq > mark)
            .order_by(audit_events.c.created_seq)).mappings()]


def audit_mark(env) -> int:
    with env["engine"].connect() as conn:
        rows = conn.execute(select(audit_events.c.created_seq).where(audit_events.c.org_id == env["org"])
                            .order_by(audit_events.c.created_seq.desc()).limit(1)).scalars().all()
    return rows[0] if rows else 0


def keyed(rows) -> dict[tuple, dict]:
    """Dòng audit theo (event, resource, decision): mỗi khóa đúng một dòng."""
    result = {}
    for row in rows:
        key = (row["event"], row["resource_type"], row["resource_id"])
        assert key not in result, f"audit trùng {key}"
        result[key] = row
    return result


# --- authorize_many ---


def test_authorize_many_matches_single_authorize_with_one_policy_load_and_one_transaction(env):
    platform, viewer = env["platform"], env["viewer"]
    context = platform.viewer(viewer)
    ok_file, gone_file = add_file(env), add_file(env, deleted=True)
    first_call, second_call = f"mcp:{TOOL}:{hex32()}", f"mcp:{TOOL}:{hex32()}"
    ids = ["src-ok", "src-denied", "src-approval", first_call, second_call, ok_file, gone_file, "src-ok"]

    env["reset"]()
    mark = audit_mark(env)
    outcomes = platform.authorize_many(context, Action.SOURCE_READ, ResourceType.SOURCE, ids)
    batch_rows = audit_since(env, mark)
    assert env["calls"] == {"policy": 1, "audit_transactions": 1}

    assert list(outcomes) == ids[:-1]  # trùng id → một kết quả, giữ thứ tự gặp đầu
    assert permitted(outcomes["src-ok"]) and permitted(outcomes[first_call]) and permitted(outcomes[second_call])
    assert outcomes[first_call] is outcomes[second_call]  # cùng resource sau chuẩn hóa → một decision
    assert isinstance(outcomes["src-denied"], Decision) and not outcomes["src-denied"].allowed
    approval = outcomes["src-approval"]
    assert approval.allowed and approval.approval is ApprovalRequirement.REQUIRED and not permitted(approval)
    assert permitted(outcomes[ok_file]) and outcomes[ok_file].authorization is Authorization.ALLOW
    assert isinstance(outcomes[gone_file], Denied) and outcomes[gone_file].reason_code == "file_unavailable"

    batch = keyed(batch_rows)
    assert set(batch) == {
        ("authorization:source.read", "source", "src-ok"), ("authorization:source.read", "source", "src-denied"),
        ("authorization:source.read", "source", "src-approval"), ("authorization:source.read", "source", TOOL),
        ("authorization:conversation.read", "conversation", viewer),  # nguồn file: quyền đọc hội thoại chứa file
        ("authorization:source.read", "source", gone_file),
    }

    # Từng dòng giống hệt dòng của `authorize` đơn cho cùng resource (trừ ID sự kiện/decision và thời điểm).
    mark = audit_mark(env)
    for source_id in ids[:-1]:
        try:
            platform.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source_id)
        except Denied:
            pass
    single = {}
    for row in audit_since(env, mark):
        single.setdefault((row["event"], row["resource_type"], row["resource_id"]), row)
    assert set(single) == set(batch)
    for key, row in batch.items():
        assert {field: row[field] for field in COMPARED} == {field: single[key][field] for field in COMPARED}, key
    assert batch[("authorization:source.read", "source", "src-approval")]["reason_code"] == "approval_required"
    assert batch[("authorization:source.read", "source", gone_file)]["reason_code"] == "file_unavailable"
    decision_ids = {row["decision_id"] for row in batch.values() if row["decision_id"]}
    assert outcomes["src-ok"].decision_id in decision_ids


def test_authorize_many_without_ids_writes_nothing(env):
    context = env["platform"].viewer(env["viewer"])
    env["reset"]()
    assert env["platform"].authorize_many(context, Action.SOURCE_READ, ResourceType.SOURCE, []) == {}
    assert env["calls"] == {"policy": 0, "audit_transactions": 0}


# --- Bốn đường đọc ---


def test_messages_redact_like_before_with_one_audit_row_per_resource(env):
    platform, viewer = env["platform"], env["viewer"]
    ok_file, gone_file = add_file(env), add_file(env, deleted=True)
    ids = add_messages(env, [
        ["src-ok", f"mcp:{TOOL}:{hex32()}"], ["src-ok", "src-denied"], [f"mcp:{TOOL}:{hex32()}"], [], [ok_file],
        [gone_file], ["src-ok"], ["src-approval"],
    ])
    env["reset"]()
    mark = audit_mark(env)
    page = platform.list_messages(viewer, conversation_id=env["conversation_id"])
    assert env["calls"] == {"policy": 1, "audit_transactions": 1}
    assert [row["message_id"] for row in page.items] == ids  # thứ tự giữ nguyên
    redacted = {row["message_id"] for row in page.items if row["text"] == REDACTED}
    assert redacted == {ids[1], ids[5], ids[7]}
    # Plan UI/UX 14/10: tin bị ẩn vì thiếu quyền nguồn mang cờ để FE hiện khối riêng (kèm cách xin quyền).
    assert all(row["withheld"] and row["withheld_reason"] == "access" for row in page.items if row["message_id"] in redacted)
    for row in page.items:
        if row["message_id"] in redacted:
            assert row["source_refs"] == [] and row["content_ref"] is None and row["report"] is None
        else:
            assert row["text"].startswith("Câu trả lời")
    rows = keyed(audit_since(env, mark))
    assert {key: row["decision"] for key, row in rows.items()} == {
        ("authorization:conversation.read", "conversation", viewer): "allow",
        ("authorization:source.read", "source", "src-ok"): "allow",
        ("authorization:source.read", "source", TOOL): "allow",
        ("authorization:source.read", "source", "src-denied"): "deny",
        ("authorization:source.read", "source", gone_file): "deny",
        ("authorization:source.read", "source", "src-approval"): "allow",  # allow cần duyệt: đọc vẫn bị ẩn
    }

    # Thu hồi quyền đọc một nguồn → request kế tiếp redact ngay (không cache decision giữa request).
    env["write_policy"](drop=("src-ok",))
    page = platform.list_messages(viewer, conversation_id=env["conversation_id"])
    assert {row["message_id"] for row in page.items if row["text"] == REDACTED} == {
        ids[0], ids[1], ids[5], ids[6], ids[7]}


def test_denied_conversation_read_is_audited_in_the_batch(env):
    platform = env["platform"]
    env["reset"]()
    mark = audit_mark(env)
    with pytest.raises(Denied):
        platform.list_messages(env["other"], conversation_id=env["conversation_id"])
    assert env["calls"]["audit_transactions"] == 1
    [row] = audit_since(env, mark)
    assert (row["event"], row["reason_code"], row["actor_id"]) == (
        "authorization:membership", "conversation_not_member", env["other"])


def seed_tasks(env) -> dict[str, str]:
    viewer, other = env["viewer"], env["other"]
    names = {}
    with env["engine"].begin() as conn:
        for name, requester, assignee, sources in [
            ("own", viewer, viewer, None), ("denied_source", viewer, viewer, ["src-denied"]),
            ("delegated", viewer, other, ["src-ok"]), ("foreign", other, other, None),
        ]:
            task_id = f"task_{hex32()}"
            names[name] = task_id
            payload = None if sources is None else {"effect_payload": {"source_refs": sources}}
            conn.execute(insert(tasks).values(task_id=task_id, org_id=env["org"], requester_id=requester,
                                              assignee_ref=assignee, objective=f"Việc {name} (tổng hợp)",
                                              result_payload=payload))
    return names


def test_tasks_filter_like_before_with_one_policy_load_and_transaction(env):
    platform, viewer = env["platform"], env["viewer"]
    names = seed_tasks(env)
    env["reset"]()
    mark = audit_mark(env)
    page = platform.list_tasks(viewer)
    assert env["calls"] == {"policy": 1, "audit_transactions": 1}
    assert [item["task_id"] for item in page.items] == [names["delegated"], names["own"]]  # mới nhất trước
    rows = keyed(audit_since(env, mark))
    assert {key: row["decision"] for key, row in rows.items()} == {
        ("authorization:task.read", "task", viewer): "allow",  # task giao người khác: grant owner của requester
        ("authorization:source.read", "source", "src-ok"): "allow",
        ("authorization:source.read", "source", "src-denied"): "deny",
    }
    # Trang nhỏ + cursor vẫn như cũ.
    first = platform.list_tasks(viewer, limit=1)
    assert [item["task_id"] for item in first.items] == [names["delegated"]] and first.next_cursor
    second = platform.list_tasks(viewer, limit=1, cursor=first.next_cursor)
    assert [item["task_id"] for item in second.items] == [names["own"]]


def test_notifications_hide_like_before_with_one_policy_load_and_transaction(env):
    platform, viewer = env["platform"], env["viewer"]
    names = seed_tasks(env)
    entries = [("task.assigned", names["own"]), ("task.assigned", names["denied_source"]),
               ("task.assigned", f"task_{hex32()}"), ("task.cancelled", names["foreign"]),
               ("approval.requested", "prop_x"), ("task.assigned", names["own"])]
    with env["engine"].begin() as conn:
        for sequence, (kind, target) in enumerate(entries, start=1):
            conn.execute(insert(notifications).values(
                notification_id=f"ntf_{hex32()}", org_id=env["org"], recipient_id=viewer, sequence=sequence,
                kind=kind, target_ref=target, summary="Thông báo (tổng hợp)"))
    env["reset"]()
    mark = audit_mark(env)
    visible = platform.list_notifications(viewer)
    assert env["calls"] == {"policy": 1, "audit_transactions": 1}
    assert [(item["kind"], item["target_ref"], item["sequence"]) for item in visible] == [
        ("task.assigned", names["own"], 1), ("approval.requested", "prop_x", 5), ("task.assigned", names["own"], 6)]
    rows = keyed(audit_since(env, mark))
    assert {key: (row["decision"], row["reason_code"]) for key, row in rows.items()} == {
        ("authorization:notification.read", "notification", viewer): ("allow", "allowed"),
        ("authorization:task.read", "task", viewer): ("allow", "allowed"),
        ("authorization:source.read", "source", "src-denied"): ("deny", "viewer_denied"),
        ("authorization:membership", "task", names["foreign"]): ("deny", "task_not_member"),
    }


def test_threads_hide_unreadable_results_with_one_policy_load_and_transaction(env):
    platform, viewer, agent, org = env["platform"], env["viewer"], env["agent"], env["org"]
    scope = platform.prepare_execution_scope(org_id=org, requester_id=viewer, agent_id=agent)
    parent = f"run_{hex32()}"
    children = [f"run_{hex32()}" for _ in range(3)]
    with env["engine"].begin() as conn:
        for run_id, parent_run in [(parent, None), *[(child, parent) for child in children]]:
            conn.execute(insert(runs).values(run_id=run_id, org_id=org, conversation_id=env["conversation_id"],
                                             initiator_id=viewer, agent_id=agent, execution_scope_ref=scope,
                                             parent_run_id=parent_run, objective="Việc (tổng hợp)",
                                             status="succeeded"))
        for index, (child, sources) in enumerate(zip(children, [["src-ok"], ["src-denied"], ["src-ok"]])):
            conn.execute(insert(assignments).values(
                assignment_id=f"asg_{child}", org_id=org, parent_run_id=parent, child_run_id=child,
                delegation_key=f"k{index}", target_agent_id=agent, objective=f"Việc con {index} (tổng hợp)",
                allowed_scope_ref=scope, status="completed"))
            conn.execute(insert(messages).values(
                message_id=f"msg:{child}:final", org_id=org, conversation_id=env["conversation_id"],
                sequence=100 + index, author_ref=agent, run_id=child, thread_id=f"asg_{child}",
                text=f"Kết quả {index} (tổng hợp)",
                source_refs=[{"source_id": source_id, "provider": "test"} for source_id in sources]))
    env["reset"]()
    mark = audit_mark(env)
    threads = AgentThreadServices(platform).list_for_conversation(viewer, env["conversation_id"])
    assert env["calls"] == {"policy": 1, "audit_transactions": 1}
    assert [item["thread_id"] for item in threads] == [f"asg_{child}" for child in children]
    assert [item["result_preview"] for item in threads] == ["Kết quả 0 (tổng hợp)", None, "Kết quả 2 (tổng hợp)"]
    rows = keyed(audit_since(env, mark))
    assert {key: row["decision"] for key, row in rows.items()} == {
        ("authorization:conversation.read", "conversation", viewer): "allow",
        ("authorization:source.read", "source", "src-ok"): "allow",
        ("authorization:source.read", "source", "src-denied"): "deny",
    }


# --- Lượt dựng context của worker: một phạm vi kiểm quyền mỗi lượt model ---

STEP_TOOLS = ("tool-a", "tool-b", "tool-c")  # a: user + agent; b: chỉ user (agent bị từ chối); c: thu hồi giữa hai lượt
STEP_CORPORA = ("corpus-ok", "corpus-denied")


def step_env(env):
    """Run của agent (scope sinh từ policy hiện hành) và chuỗi Context Builder như worker: tool (như
    `McpGateway.tool_options`), effect tool (`tool_effect_permits`), corpus (`corpus_permitted`) qua `CurrentToolAccess`."""
    from harness.coordination.runner import CurrentToolAccess, tool_effect_permits
    from harness.runtime.context_access import AuthorizedContextModel
    from harness.runtime.context_build import ContextBuildBoundary, ContextBuildModel
    from harness.runtime.corpus_context import CorpusContextModel
    from harness.runtime.tool_context import ToolContextModel
    from harness.runtime.types import CorpusOption, FinalOutcome, ModelContext, ToolOption
    from knowledge.router import corpus_permitted

    platform, viewer, agent, org = env["platform"], env["viewer"], env["agent"], env["org"]

    def grant(principal_type, principal, action, resource_type, resource_id):
        env["grants"].append(dict(grant_id=f"g:{principal}:{action}:{resource_id}", principal_type=principal_type,
                                  principal_id=principal, action=action, resource_type=resource_type,
                                  resource_id=resource_id))

    for tool in STEP_TOOLS:
        principals = [("user", viewer)] + ([] if tool == "tool-b" else [("agent", agent)])
        for principal_type, principal in principals:
            grant(principal_type, principal, "tool.execute", "tool", tool)
            grant(principal_type, principal, "source.read", "source", tool)
    for principal_type, principal in [("user", viewer), ("agent", agent)]:
        grant(principal_type, principal, "knowledge.retrieve", "knowledge", "corpus-ok")
        grant(principal_type, principal, "source.read", "source", "corpus-ok")
    env["write_policy"]()
    scope = platform.prepare_execution_scope(org_id=org, requester_id=viewer, agent_id=agent)
    run_id = f"run_{hex32()}"
    with env["engine"].begin() as conn:
        conn.execute(insert(runs).values(run_id=run_id, org_id=org, conversation_id=env["conversation_id"],
                                         initiator_id=viewer, agent_id=agent, execution_scope_ref=scope,
                                         objective="Việc (tổng hợp)", status="running"))

    guard = CurrentToolAccess(platform)
    effect_permits = tool_effect_permits(env["engine"], guard)

    def tool_options(agent_id, scope_ref):
        return [ToolOption(tool_id=tool, description=tool, input_schema={}, risk_tier="R") for tool in STEP_TOOLS
                if guard.permits(scope_ref, "tool.execute", "tool", tool)
                and guard.permits(scope_ref, "source.read", "source", tool)]

    def corpus_options(agent_id, scope_ref):
        return [CorpusOption(corpus_id=corpus, description=corpus) for corpus in STEP_CORPORA
                if corpus_permitted(guard.permits, scope_ref, corpus)]

    class EffectProbe:
        """Như catalog effect (`MemberContextModel`): quyền dùng tool của effect tool, kiểm trùng với tool đọc."""

        def __init__(self, model):
            self.model = model
            self.seen = []

        def decide(self, context):
            self.seen.append([tool for tool in STEP_TOOLS if effect_permits(context.run_id, tool)])
            return self.model.decide(context)

    class SpyModel:
        """Port model: ghi lại context và dòng audit đã có trong DB lúc được gọi."""

        def __init__(self):
            self.calls = []
            self.mark = 0

        def decide(self, context):
            self.calls.append(dict(tools=[item.tool_id for item in context.tools],
                                   corpora=[item.corpus_id for item in context.corpora],
                                   audit=audit_since(env, self.mark), calls=dict(env["calls"])))
            return FinalOutcome(summary="ok")

    spy = SpyModel()
    probe = EffectProbe(CorpusContextModel(ContextBuildBoundary(spy), corpus_options))
    traced = []
    model = ContextBuildModel(
        AuthorizedContextModel(ToolContextModel(probe, tool_options), platform), platform,
        trace=lambda name, inputs, outputs, **extra: traced.append((name, dict(outputs), extra)))
    context = ModelContext(run_id=run_id, agent_id=agent, phase="act", objective="Việc (tổng hợp)", scope_ref=scope)
    return dict(model=model, spy=spy, probe=probe, traced=traced, context=context, run_id=run_id, scope=scope,
                tool_options=tool_options, corpus_options=corpus_options, effect_permits=effect_permits)


def count_resolver(env, monkeypatch):
    """Đếm lần đọc DB của resolver (run context, viewer, org, scope)."""
    counts = {}
    resolver = env["platform"].resolver
    for name in ("resolve_run_context", "resolve_viewer_context", "org_of_user", "resolve_scope"):
        original = getattr(resolver, name)

        def counted(*args, _name=name, _original=original):
            counts[_name] = counts.get(_name, 0) + 1
            return _original(*args)

        monkeypatch.setattr(resolver, name, counted)
    return counts


def test_worker_context_build_batches_checks_per_model_step(env, monkeypatch):
    step = step_env(env)
    spy = step["spy"]

    # Kiểm đơn như trước (ngoài phạm vi lượt): kết quả + dòng audit làm mốc so sánh.
    env["reset"]()
    mark = audit_mark(env)
    expected_tools = [item.tool_id for item in step["tool_options"](env["agent"], step["scope"])]
    expected_effects = [tool for tool in STEP_TOOLS if step["effect_permits"](step["run_id"], tool)]
    expected_corpora = [item.corpus_id for item in step["corpus_options"](env["agent"], step["scope"])]
    single_rows = audit_since(env, mark)
    single_calls = dict(env["calls"])
    assert expected_tools == ["tool-a", "tool-c"] and expected_effects == ["tool-a", "tool-c"]
    assert expected_corpora == ["corpus-ok"]

    # Một lượt model qua chuỗi Context Builder.
    env["reset"]()
    counts = count_resolver(env, monkeypatch)
    mark = spy.mark = audit_mark(env)
    assert step["model"].decide(step["context"]).outcome_kind == "final"
    [call] = spy.calls
    assert call["tools"] == expected_tools and call["corpora"] == expected_corpora
    assert step["probe"].seen == [expected_effects]
    # Policy lấy một lần, audit một transaction và đã ghi xong trước lời gọi model.
    assert call["calls"] == env["calls"] == {"policy": 1, "audit_transactions": 1}
    step_rows = audit_since(env, mark)
    assert call["audit"] == step_rows
    # Run context, viewer và scope đọc một lần mỗi lượt.
    assert counts == {"resolve_run_context": 1, "org_of_user": 1, "resolve_viewer_context": 1, "resolve_scope": 1}

    # Cùng tập dòng audit như kiểm đơn (kiểm trùng trong lượt — tool đọc và effect tool — audit một lần), cùng nội dung.
    batch = keyed(step_rows)
    single = {}
    for row in single_rows:
        single.setdefault((row["event"], row["resource_type"], row["resource_id"]), row)
    assert single_calls["audit_transactions"] == single_calls["policy"] == len(single_rows) > len(step_rows)
    assert set(batch) == set(single)
    for key, row in batch.items():
        assert {field: row[field] for field in COMPARED} == {field: single[key][field] for field in COMPARED}, key
    assert batch[("authorization:tool.execute", "tool", "tool-b")]["reason_code"] == "agent_denied"
    assert batch[("authorization:knowledge.retrieve", "knowledge", "corpus-denied")]["decision"] == "deny"

    [(name, outputs, extra)] = step["traced"]
    assert name == "context:build" and "started_at" in extra and "error" not in extra
    assert outputs["reached_model"] is True and outputs["policy_loads"] == 1
    assert outputs["audit_rows"] == len(step_rows) < outputs["authorization_checks"]

    # Thu hồi giữa hai lượt: lượt sau đọc lại policy, tool bị thu hồi biến mất ngay.
    env["grants"][:] = [item for item in env["grants"]
                        if not (item["principal_id"] == env["agent"] and item["resource_id"] == "tool-c")]
    env["write_policy"]()
    env["reset"]()
    mark = spy.mark = audit_mark(env)
    step["model"].decide(step["context"])
    assert spy.calls[-1]["tools"] == ["tool-a"] and step["probe"].seen[-1] == ["tool-a"]
    assert env["calls"] == {"policy": 1, "audit_transactions": 1}
    rows = keyed(audit_since(env, mark))
    assert rows[("authorization:tool.execute", "tool", "tool-c")]["reason_code"] == "agent_denied"


def test_worker_context_build_audits_denial_that_stops_the_step(env):
    """Deny ở `AuthorizedContextModel` (lượt dừng chờ quyền, không gọi model) vẫn được audit khi phạm vi đóng."""
    from harness.runtime.types import MetricsResult, MetricWindow
    from integrations.file_source import file_source_ref

    step = step_env(env)
    ref = file_source_ref("src-denied", json.dumps({"x": 1}), version="v1")
    context = step["context"].model_copy(update={"metrics_results": [MetricsResult(
        status="ok", metric_id="metric", window=MetricWindow(start="2026-09-01", end="2026-09-02"), dimensions={},
        unit="count", formula_ref="formula", source_refs=[ref], value=1)]})
    env["reset"]()
    mark = audit_mark(env)
    outcome = step["model"].decide(context)
    assert outcome.outcome_kind == "human_request" and outcome.wait_reason == "access"
    assert step["spy"].calls == []
    assert env["calls"] == {"policy": 1, "audit_transactions": 1}
    [row] = audit_since(env, mark)
    assert (row["event"], row["resource_id"], row["decision"]) == ("authorization:source.read", "src-denied", "deny")
    [(name, outputs, _)] = step["traced"]
    assert name == "context:build" and outputs["reached_model"] is False and outputs["audit_rows"] == 1


def test_checks_outside_a_model_step_audit_immediately(env):
    """Ngoài phạm vi lượt (tool lúc gọi): mỗi kiểm tra lấy policy và ghi audit ngay như trước."""
    from harness.coordination.runner import CurrentToolAccess

    step = step_env(env)
    guard = CurrentToolAccess(env["platform"])
    env["reset"]()
    assert guard.permits(step["scope"], "tool.execute", "tool", "tool-a")
    assert guard.permits(step["scope"], "tool.execute", "tool", "tool-a")
    assert env["calls"] == {"policy": 2, "audit_transactions": 2}
