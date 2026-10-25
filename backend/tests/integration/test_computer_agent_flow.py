"""Agent dùng trình duyệt riêng qua graph thật (Spec 170 §5–§7, Spec 171 §3, Spec 172 §3; G1, G4).

Model kịch bản (protocol native) gọi `browser_*`; port tool máy tính thật → executor → phiên `sessiond` thật trên
Chromium, site fixture trên loopback. Kiểm: đi hết việc trên site không có API, gửi form dừng chờ người và chạy đúng một
lần sau khi duyệt, từ chối thì không gửi, lỗi giữa lô dừng các lời gọi máy tính sau, ảnh chụp vào transcript bằng tham
chiếu và đổi thành ảnh thật lúc gửi model, đăng nhập là bước của người. Bỏ qua khi máy không có Chromium.
"""

import base64
import uuid
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sqlalchemy import insert

from computer.executor import ComputerExecutor
from computer.service import IMAGE_REF_PREFIX, ComputerSessions
from computer.settings import ComputerSettings
from harness.coordination.graphs import build_agent_graph, thread_config
from harness.runtime.computer_tool import ComputerToolPort
from harness.runtime.scripted_model import ModelScript, ScriptedModelPort
from harness.runtime.transcript import input_items
from harness.runtime.types import DecisionInput
from persistence.blobs import LocalBlobStore
from persistence.schema import execution_scopes, principals, runs
from tests.computer_support import computer_env, fixture_site, requires_chromium  # noqa: F401

pytestmark = requires_chromium

AGENT = "agent-web"


class Registry:
    def get(self, agent_id):
        return SimpleNamespace(tool_ids=("browser",))


class Guard:
    def __init__(self, allowed=True):
        self.allowed, self.checks = allowed, []

    def permits(self, scope_ref, action, resource_type, resource_id):
        self.checks.append((action, resource_type, resource_id))
        return self.allowed


@pytest.fixture
def world(engine, computer_env, tmp_path):  # noqa: F811
    org = f"org-cf-{uuid.uuid4().hex[:8]}"
    sessions = ComputerSessions(engine, settings=ComputerSettings(allow_loopback=True, busy_wait_seconds=0),
                                blobs=LocalBlobStore(tmp_path / "blobs"))
    with engine.begin() as conn:
        conn.execute(insert(principals).values(org_id=org, principal_id="u-an", kind="user", display_name="An"))

    def start(rules, *, guard=None, objective="Gửi form liên hệ"):
        run_id = f"run-cf-{uuid.uuid4().hex[:8]}"
        scope = f"scope-{run_id}"
        with engine.begin() as conn:
            conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=org, initiator_user_id="u-an"))
            conn.execute(insert(runs).values(run_id=run_id, org_id=org, initiator_id="u-an", agent_id=AGENT,
                                             execution_scope_ref=scope, objective=objective, status="running"))
        port = ComputerToolPort(engine, guard or Guard(), ComputerExecutor(sessions))
        model = ScriptedModelPort(ModelScript.model_validate({"rules": rules}), Registry(), protocol="native")
        graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), computer=port, computer_tools={"browser"},
                                  max_model_steps=12)
        config = thread_config(run_id, 80)
        graph.invoke({"run_id": run_id, "agent_id": AGENT, "objective": objective, "scope_ref": scope,
                      "is_root": True}, config)
        return SimpleNamespace(graph=graph, config=config, port=port, run_id=run_id, org=org)

    yield sessions, start
    for info in sessions.list_sessions(org):
        sessions.end(info.session_id, reason="test")


def call(name, **arguments):
    return {"name": f"browser_{name}", "arguments": arguments}


def rule(count, *calls, **extra):
    return {"agent": AGENT, "tool_results_count": count, "calls": list(calls), **extra}


def final(summary, **extra):
    return {"agent": AGENT, "outcome": {"outcome_kind": "final", "summary": summary}, **extra}


def contact_rules(site):
    return [
        rule(0, call("navigate", url=site.url + "/contact")),
        rule(1, call("screenshot"), call("read_page")),
        rule(3, call("left_click", target={"type": "ref", "ref": '$ref:textbox "Họ tên'}),
             call("type", text="Nguyễn Văn Á")),
        rule(5, call("left_click", target={"type": "ref", "ref": '$ref:button "Gửi"'})),
        final("Đã gửi form liên hệ.", tool_results_count=6),
    ]


def decide(run, choice, comment=None):
    (interrupt,) = run.graph.get_state(run.config).interrupts
    proposal = interrupt.value["proposal"]
    run.graph.invoke(Command(resume=DecisionInput(choice=choice, proposal_revision=proposal["revision"],
                                                  comment=comment).model_dump(mode="json")), run.config)
    return run.graph.get_state(run.config)


@pytest.mark.goal("G1", "G4")
def test_agent_fills_site_and_submit_runs_once_after_approval(world, fixture_site):  # noqa: F811
    sessions, start = world
    run = start(contact_rules(fixture_site))
    waiting = run.graph.get_state(run.config)
    (interrupt,) = waiting.interrupts
    proposal = interrupt.value["proposal"]
    computer = proposal["payload"]["computer"]
    assert interrupt.value["wait_reason"] == "approval" and proposal["action"] == "step.approval"
    assert proposal["payload"]["origin"] == "approval_rule"
    assert computer["kind"] == "action" and computer["reason"] == "form_submit" and computer["target_name"] == "Gửi"
    assert "127.0.0.1" in proposal["payload"]["summary"]
    assert not fixture_site.posts("/contact")  # chưa duyệt → chưa gửi
    statuses = [item["status"] for item in waiting.values["tool_results"]]
    assert statuses == ["ok"] * 5

    done = decide(run, "approve")
    values = done.values
    assert values["status"] == "succeeded" and values["result"]["summary"] == "Đã gửi form liên hệ."
    posts = fixture_site.posts("/contact")
    assert len(posts) == 1 and posts[0].form.get("name") == "Nguyễn Văn Á"
    assert sessions.action(computer["action_id"])["decision"] == "approved"
    assert sessions.action(computer["action_id"])["args"]["ref_name"] == "Gửi"  # trace nói tên phần tử
    assert values.get("computer_approval") is None

    # Đọc trang là nguồn cite được; ảnh chụp đi vào transcript bằng tham chiếu, đổi thành ảnh thật lúc gửi model.
    results = values["tool_results"]
    read = results[2]
    assert read["evidence"][0]["source_ref"]["source_id"].startswith("browser:")
    assert read["evidence"][0]["source_ref"]["provider"] == "computer"
    (ref,) = results[1]["images"]
    assert ref.startswith(IMAGE_REF_PREFIX) and run.port.image(ref)[:2] == b"\xff\xd8"
    transcript = values["model_transcript"]
    outputs = [entry["i"] for entry in transcript["entries"] if entry["i"].get("type") == "function_call_output"]
    with_image = [item for item in outputs if isinstance(item["output"], list)]
    assert len(with_image) == 1 and with_image[0]["output"][1]["file_id"] == ref

    def image(file_id, mime):
        content = run.port.image(file_id)
        return None if content is None else f"data:{mime};base64,{base64.b64encode(content).decode()}"

    sent = [item for item in input_items(transcript, image) if item.get("type") == "function_call_output"]
    part = next(part for item in sent if isinstance(item["output"], list) for part in item["output"]
                if part["type"] == "input_image")
    assert part["image_url"].startswith("data:image/jpeg;base64,")
    trace = sessions.run_actions(run.org, run.run_id)
    assert [row["member"] for row in trace] == ["navigate", "screenshot", "read_page", "left_click", "type",
                                                "left_click"]


@pytest.mark.goal("G4")
def test_rejected_submit_never_sends_and_agent_hears_why(world, fixture_site):  # noqa: F811
    sessions, start = world
    rules = [final("Người dùng không đồng ý gửi.", when=["feedback"]), *contact_rules(fixture_site)]
    run = start(rules)
    (interrupt,) = run.graph.get_state(run.config).interrupts
    action_id = interrupt.value["proposal"]["payload"]["computer"]["action_id"]
    done = decide(run, "reject")
    assert done.values["status"] == "succeeded" and done.values["result"]["summary"] == "Người dùng không đồng ý gửi."
    assert not fixture_site.posts("/contact")
    assert sessions.action(action_id)["decision"] == "denied"


def test_failed_call_halts_rest_of_batch(world, fixture_site):  # noqa: F811
    _sessions, start = world
    rules = [
        rule(0, call("navigate", url=fixture_site.url + "/contact")),
        rule(1, call("left_click", target={"type": "ref", "ref": "ref_9999999"}), call("type", text="không được gõ")),
        final("Dừng.", tool_results_count=3),
    ]
    run = start(rules)
    values = run.graph.get_state(run.config).values
    assert values["status"] == "succeeded"
    failed, halted = values["tool_results"][1:]
    assert failed["status"] == "error" and halted["status"] == "error"
    assert halted["error"]["message"] == "Not executed: an earlier action in this turn failed."
    assert not values.get("computer_halt")


@pytest.mark.goal("G3")
def test_sign_in_is_a_human_step(world, fixture_site):  # noqa: F811
    sessions, start = world
    rules = [
        rule(0, call("navigate", url=fixture_site.url + "/login")),
        rule(1, call("request_sign_in", site="127.0.0.1", reason="Trang cần đăng nhập để xem đơn hàng")),
        final("Đã đăng nhập, tiếp tục.", tool_results_count=2),
    ]
    run = start(rules, objective="Xem đơn hàng")
    (interrupt,) = run.graph.get_state(run.config).interrupts
    payload = interrupt.value["proposal"]["payload"]
    assert payload["computer"]["kind"] == "sign_in" and "127.0.0.1" in payload["summary"]
    assert payload["reason"] == "Trang cần đăng nhập để xem đơn hàng"
    done = decide(run, "approve")
    values = done.values
    assert values["status"] == "succeeded" and values["tool_results"][-1]["status"] == "ok"
    assert "đã đăng nhập" in values["tool_results"][-1]["limitations"][0].lower()
    assert sessions.action(payload["computer"]["action_id"])["decision"] == "approved"


def test_denied_tool_waits_for_access(world, fixture_site):  # noqa: F811
    _sessions, start = world
    guard = Guard(allowed=False)
    run = start([rule(0, call("navigate", url=fixture_site.url + "/"))], guard=guard)
    values = run.graph.get_state(run.config).values
    assert ("source.read", "source", "browser") in guard.checks
    assert values.get("access_pending") or values.get("wait_reason") == "access"
    assert not fixture_site.requests
