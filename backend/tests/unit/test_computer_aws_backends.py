"""Backend AWS của máy tính agent (Spec 170 §3), tắt tới khi có AWS: gọi API đúng tham số (botocore Stubber)."""

import hashlib
import json

import boto3
import pytest
from botocore.credentials import Credentials
from botocore.stub import ANY, Stubber

from computer.backends import BackendUnavailable, Handle, StartRequest, backend_for
from computer.backends import ecs as ecs_module
from computer.backends.agentcore import AgentCoreBackend, _client_token, profile_name
from computer.backends.ecs import EcsBackend
from computer.netpolicy import DomainPolicy, NetworkRules

RULES = NetworkRules(policy=DomainPolicy(mode="allowlist", allow=("shop.example",)))


def _request(kind="browser", **extra) -> StartRequest:
    return StartRequest(session_id="0f1e2d3c4b5a69788796a5b4c3d2e1f0", org_id="org-a", kind=kind, rules=RULES,
                        viewport=(1280, 800), max_seconds=3600, max_download_bytes=1024, max_downloads=5,
                        profile_key="org-a|agent-1|user-1|browser", **extra)


def _client(service):
    return boto3.client(service, region_name="ap-southeast-1", aws_access_key_id="test", aws_secret_access_key="test")


def test_profile_names_are_valid_and_stable():
    name = profile_name("org-a|agent-1|user-1|browser")
    assert name == profile_name("org-a|agent-1|user-1|browser") and name.startswith("cai_") and len(name) <= 48
    assert name != profile_name("org-a|agent-1|user-2|browser")


def test_agentcore_lifecycle_calls():
    data, control = _client("bedrock-agentcore"), _client("bedrock-agentcore-control")
    backend = AgentCoreBackend(region="ap-southeast-1", browser_id="cai_browser-abc", egress_proxy=("10.0.1.5", 3128),
                               client=data, control_client=control,
                               credentials=Credentials("AKIDEXAMPLE", "secret", "session-token"))
    request = _request()
    endpoint = "wss://bedrock-agentcore.ap-southeast-1.amazonaws.com/browser-streams/cai_browser-abc/sessions/s-1/automation"
    with Stubber(data) as data_stub, Stubber(control) as control_stub:
        control_stub.add_response("create_browser_profile", {"profileId": "prof-1", "profileArn": "arn:x",
                                                             "createdAt": "2026-10-21T00:00:00Z", "status": "READY"},
                                  {"name": profile_name(request.profile_key), "description": ANY,
                                   "clientToken": _client_token(request.profile_key)})
        data_stub.add_response("start_browser_session", {
            "browserIdentifier": "cai_browser-abc", "sessionId": "s-1", "createdAt": "2026-10-21T00:00:00Z",
            "streams": {"automationStream": {"streamEndpoint": endpoint, "streamStatus": "ENABLED"}}},
            {"browserIdentifier": "cai_browser-abc", "name": f"cai-{request.session_id}",
             "sessionTimeoutSeconds": 3600, "viewPort": {"width": 1280, "height": 800},
             "profileConfiguration": {"profileIdentifier": "prof-1"},
             "clientToken": _client_token(request.session_id),
             "proxyConfiguration": {"proxies": [{"externalProxy": {"server": "10.0.1.5", "port": 3128}}]}})
        handle = backend.start(request)
        assert (handle.external_id, handle.endpoint, handle.external_profile_id) == ("s-1", endpoint, "prof-1")

        data_stub.add_response("get_browser_session", {"browserIdentifier": "cai_browser-abc", "sessionId": "s-1",
                                                       "createdAt": "2026-10-21T00:00:00Z", "status": "READY"},
                               {"browserIdentifier": "cai_browser-abc", "sessionId": "s-1"})
        assert backend.alive(handle)
        data_stub.add_response("save_browser_session_profile", {"profileIdentifier": "prof-1",
                                                                "browserIdentifier": "cai_browser-abc",
                                                                "sessionId": "s-1",
                                                                "lastUpdatedAt": "2026-10-21T00:00:00Z"},
                               {"profileIdentifier": "prof-1", "browserIdentifier": "cai_browser-abc",
                                "sessionId": "s-1"})
        assert backend.snapshot_profile(handle, close=True).external_profile_id == "prof-1"
        data_stub.add_response("stop_browser_session", {"browserIdentifier": "cai_browser-abc", "sessionId": "s-1",
                                                        "lastUpdatedAt": "2026-10-21T00:00:00Z"},
                               {"browserIdentifier": "cai_browser-abc", "sessionId": "s-1"})
        backend.stop(handle)
        control_stub.add_response("delete_browser_profile", {"profileId": "prof-1", "profileArn": "arn:x",
                                                             "status": "DELETING",
                                                             "lastUpdatedAt": "2026-10-21T00:00:00Z"},
                                  {"profileId": "prof-1"})
        backend.delete_profile("prof-1")
        # Hồ sơ đã có: không tạo lại.
        data_stub.add_response("start_browser_session", {
            "browserIdentifier": "cai_browser-abc", "sessionId": "s-2", "createdAt": "2026-10-21T00:00:00Z",
            "streams": {"automationStream": {"streamEndpoint": endpoint, "streamStatus": "ENABLED"}}}, None)
        assert backend.start(_request(external_profile_id="prof-1")).external_profile_id == "prof-1"

    url, headers = backend.cdp_endpoint(handle)
    assert url == endpoint
    assert headers["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/")
    assert "/ap-southeast-1/bedrock-agentcore/aws4_request" in headers["Authorization"]
    assert headers["X-Amz-Security-Token"] == "session-token" and headers["X-Amz-Date"]


def test_agentcore_refuses_desktop_and_reports_aws_errors():
    data, control = _client("bedrock-agentcore"), _client("bedrock-agentcore-control")
    backend = AgentCoreBackend(region="ap-southeast-1", browser_id="b", egress_proxy=None, client=data,
                               control_client=control)
    with pytest.raises(BackendUnavailable):
        backend.start(_request(kind="desktop"))
    with Stubber(control) as stub:
        stub.add_client_error("create_browser_profile", "AccessDeniedException")
        with pytest.raises(BackendUnavailable, match="AccessDeniedException"):
            backend.start(_request())


def test_backends_from_env(monkeypatch):
    for name in ("CAI_AGENTCORE_REGION", "CAI_AGENTCORE_BROWSER_ID", "CAI_COMPUTER_EGRESS_PROXY", "CAI_ECS_CLUSTER",
                 "CAI_ECS_DESKTOP_TASK_DEFINITION", "CAI_ECS_SUBNETS", "CAI_ECS_SECURITY_GROUPS"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(BackendUnavailable):
        backend_for("agentcore")
    with pytest.raises(BackendUnavailable):
        backend_for("ecs")
    monkeypatch.setenv("CAI_AGENTCORE_REGION", "ap-southeast-1")
    monkeypatch.setenv("CAI_AGENTCORE_BROWSER_ID", "b")
    monkeypatch.setenv("CAI_ENV", "production")
    with pytest.raises(BackendUnavailable, match="EGRESS_PROXY"):
        backend_for("agentcore")
    monkeypatch.setenv("CAI_COMPUTER_EGRESS_PROXY", "proxy.internal:3128")
    assert backend_for("agentcore").egress_proxy == ("proxy.internal", 3128)
    monkeypatch.setenv("CAI_ECS_CLUSTER", "cai")
    monkeypatch.setenv("CAI_ECS_DESKTOP_TASK_DEFINITION", "cai-desktop")
    monkeypatch.setenv("CAI_ECS_SUBNETS", "subnet-1, subnet-2")
    monkeypatch.setenv("CAI_ECS_SECURITY_GROUPS", "sg-1")
    assert backend_for("ecs").subnets == ["subnet-1", "subnet-2"]
    with pytest.raises(BackendUnavailable):
        backend_for("nope")


class FakeSessiond:
    calls: list[tuple[str, str, dict]] = []

    def __init__(self, endpoint, token, **_kwargs):
        self.endpoint, self.token = endpoint, token

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def call(self, method, params=None, *, timeout=60):
        FakeSessiond.calls.append((self.endpoint, method, params or {}))
        if method == "export_profile":
            return {"profile": "cHJvZmlsZQ=="}
        return {"browser_running": True}


def test_ecs_runs_a_private_task_and_hides_the_token(monkeypatch):
    monkeypatch.setattr(ecs_module, "SessiondClient", FakeSessiond)
    FakeSessiond.calls = []
    client = _client("ecs")
    backend = EcsBackend(cluster="cai", task_definition="cai-desktop", subnets=["subnet-1"],
                         security_groups=["sg-1"], client=client, sleep=lambda _s: None)
    request = _request(kind="desktop", profile_archive=b"tgz")
    arn = "arn:aws:ecs:ap-southeast-1:1:task/cai/abc"
    with Stubber(client) as stub:
        stub.add_response("run_task", {"tasks": [{"taskArn": arn, "lastStatus": "PROVISIONING"}], "failures": []}, {
            "cluster": "cai", "taskDefinition": "cai-desktop", "launchType": "FARGATE", "count": 1,
            "startedBy": "cai-computer", "clientToken": request.session_id,
            "networkConfiguration": {"awsvpcConfiguration": {"subnets": ["subnet-1"], "securityGroups": ["sg-1"],
                                                             "assignPublicIp": "DISABLED"}},
            "overrides": ANY, "tags": ANY})
        stub.add_response("describe_tasks", {"tasks": [{"taskArn": arn, "lastStatus": "PENDING"}]},
                          {"cluster": "cai", "tasks": [arn]})
        stub.add_response("describe_tasks", {"tasks": [{"taskArn": arn, "lastStatus": "RUNNING", "attachments": [
            {"type": "ElasticNetworkInterface", "details": [{"name": "privateIPv4Address", "value": "10.0.8.9"}]}]}]},
            {"cluster": "cai", "tasks": [arn]})
        handle = backend.start(request)
    assert handle.endpoint == "http://10.0.8.9:7070" and handle.external_id == arn
    methods = [method for _endpoint, method, _params in FakeSessiond.calls]
    assert methods == ["health", "start"]
    assert FakeSessiond.calls[1][2] == {"profile": "dGd6"}  # base64("tgz")
    assert backend.cdp_endpoint(handle) == ("ws://10.0.8.9:7070/cdp", {"Authorization": f"Bearer {handle.token}"})

    # Env của task chỉ có sha256 của token; luật mạng của org đi kèm.
    with Stubber(client) as stub:
        captured = {}

        def capture(**params):
            captured.update(params)
            return {"tasks": [{"taskArn": arn}], "failures": []}

        monkeypatch.setattr(client, "run_task", capture)
        monkeypatch.setattr(backend, "_wait_running", lambda _arn: "10.0.8.10")
        second = backend.start(request)
    env = {item["name"]: item["value"] for item in captured["overrides"]["containerOverrides"][0]["environment"]}
    assert env["CAI_SESSIOND_TOKEN_SHA256"] == hashlib.sha256(second.token.encode()).hexdigest()
    assert second.token not in json.dumps(captured)
    assert json.loads(env["CAI_SESSIOND_RULES"])["policy"]["allow"] == ["shop.example"]
    assert env["CAI_SESSIOND_KIND"] == "desktop"

    # Phiên chỉ trình duyệt chạy cùng image (sessiond loại browser): không cần AgentCore.
    with Stubber(client) as stub:
        captured.clear()
        monkeypatch.setattr(client, "run_task", capture)
        browser = backend.start(_request(kind="browser"))
    env = {item["name"]: item["value"] for item in captured["overrides"]["containerOverrides"][0]["environment"]}
    assert env["CAI_SESSIOND_KIND"] == "browser" and browser.kind == "browser"

    with Stubber(client) as stub:
        stub.add_response("stop_task", {"task": {"taskArn": arn}}, {"cluster": "cai", "task": arn, "reason": ANY})
        backend.stop(Handle(session_id="s", backend="ecs", kind="desktop", external_id=arn,
                            endpoint="http://10.0.8.9:7070", token="t" * 40))
    assert backend.snapshot_profile(handle, close=True).archive == b"profile"


def test_ecs_reports_stopped_tasks(monkeypatch):
    client = _client("ecs")
    backend = EcsBackend(cluster="cai", task_definition="cai-desktop", subnets=["s"], security_groups=["g"],
                         client=client, sleep=lambda _s: None)
    arn = "arn:aws:ecs:ap-southeast-1:1:task/cai/def"
    with Stubber(client) as stub:
        stub.add_response("run_task", {"tasks": [{"taskArn": arn}], "failures": []}, None)
        stub.add_response("describe_tasks", {"tasks": [{"taskArn": arn, "lastStatus": "STOPPED",
                                                        "stoppedReason": "CannotPullContainerError"}]}, None)
        stub.add_response("stop_task", {"task": {"taskArn": arn}}, None)
        with pytest.raises(BackendUnavailable, match="CannotPullContainerError"):
            backend.start(_request(kind="desktop"))
