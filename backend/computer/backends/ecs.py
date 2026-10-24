"""Backend ECS Fargate cho máy tính của agent (Spec 170 §3). **Tắt** tới khi có AWS (`CAI_COMPUTER_DESKTOP_BACKEND=ecs`,
và `CAI_COMPUTER_BROWSER_BACKEND=ecs` để trình duyệt cũng chạy ở đây thay vì AgentCore).

Mỗi phiên (desktop hoặc chỉ trình duyệt) một task `cai-desktop` (image `infra/computer/Dockerfile.desktop`, `sessiond --from-env`, cổng 7070) trong
subnet riêng của bước 2 (không public IP, NACL chặn dải riêng, SG chỉ cho worker/API vào 7070 và ra 80/443). Task Fargate
là sandbox (microVM). Token: task chỉ nhận sha256 của token (`CAI_SESSIOND_TOKEN_SHA256`) nên `DescribeTasks` không lộ
token; worker giữ token đã mã hoá trong DB.
"""

import base64
import hashlib
import json
import os
import secrets
import time

from computer.backends import (
    BackendUnavailable,
    ComputerBackend,
    Handle,
    ProfileSnapshot,
    StartRequest,
)
from computer.client import SessiondClient, SessiondError

SESSIOND_PORT = 7070
CONTAINER_NAME = "sessiond"
RUNNING_TIMEOUT = 180.0
HEALTH_TIMEOUT = 60.0


def _csv(name: str) -> list[str]:
    return [item.strip() for item in os.environ.get(name, "").split(",") if item.strip()]


class EcsBackend(ComputerBackend):
    name = "ecs"
    kinds = frozenset({"browser", "desktop"})

    def __init__(self, *, cluster: str, task_definition: str, subnets: list[str], security_groups: list[str],
                 region: str | None = None, client=None, sleep=time.sleep) -> None:
        self.cluster = cluster
        self.task_definition = task_definition
        self.subnets = subnets
        self.security_groups = security_groups
        self.region = region
        self._client = client
        self._sleep = sleep

    @classmethod
    def from_env(cls) -> "EcsBackend":
        cluster = os.environ.get("CAI_ECS_CLUSTER", "").strip()
        task_definition = os.environ.get("CAI_ECS_DESKTOP_TASK_DEFINITION", "").strip()
        subnets, groups = _csv("CAI_ECS_SUBNETS"), _csv("CAI_ECS_SECURITY_GROUPS")
        if not (cluster and task_definition and subnets and groups):
            raise BackendUnavailable("Chưa cấu hình ECS (CAI_ECS_CLUSTER, CAI_ECS_DESKTOP_TASK_DEFINITION, "
                                     "CAI_ECS_SUBNETS, CAI_ECS_SECURITY_GROUPS)")
        return cls(cluster=cluster, task_definition=task_definition, subnets=subnets, security_groups=groups,
                   region=os.environ.get("CAI_ECS_REGION", "").strip() or None)

    def _ecs(self):
        if self._client is None:
            import boto3
            self._client = boto3.client("ecs", region_name=self.region)
        return self._client

    def _aws(self, call, **params):
        try:
            return call(**params)
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", type(exc).__name__)
            raise BackendUnavailable(f"ECS lỗi: {code}") from None

    def start(self, request: StartRequest) -> Handle:
        if request.kind not in self.kinds:
            raise BackendUnavailable(f"Backend ECS không chạy loại {request.kind}")
        token = secrets.token_urlsafe(32)
        environment = [
            {"name": "CAI_SESSIOND_TOKEN_SHA256", "value": hashlib.sha256(token.encode()).hexdigest()},
            {"name": "CAI_SESSIOND_KIND", "value": request.kind},
            {"name": "CAI_SESSIOND_RULES", "value": json.dumps(request.rules.to_json(), separators=(",", ":"))},
            {"name": "CAI_SESSIOND_VIEWPORT", "value": f"{request.viewport[0]}x{request.viewport[1]}"},
            {"name": "CAI_SESSIOND_MAX_SECONDS", "value": str(request.max_seconds)},
            {"name": "CAI_SESSIOND_MAX_DOWNLOAD_BYTES", "value": str(request.max_download_bytes)},
            {"name": "CAI_SESSIOND_MAX_DOWNLOADS", "value": str(request.max_downloads)},
        ]
        result = self._aws(self._ecs().run_task, cluster=self.cluster, taskDefinition=self.task_definition,
                           launchType="FARGATE", count=1, startedBy="cai-computer",
                           networkConfiguration={"awsvpcConfiguration": {
                               "subnets": self.subnets, "securityGroups": self.security_groups,
                               "assignPublicIp": "DISABLED"}},
                           overrides={"containerOverrides": [{"name": CONTAINER_NAME, "environment": environment}]},
                           tags=[{"key": "cai:computer-session", "value": request.session_id},
                                 {"key": "cai:org", "value": request.org_id}],
                           clientToken=request.session_id)
        if result.get("failures") or not result.get("tasks"):
            reason = (result.get("failures") or [{}])[0].get("reason", "không có task")
            raise BackendUnavailable(f"ECS không chạy được task: {reason}")
        task_arn = result["tasks"][0]["taskArn"]
        try:
            address = self._wait_running(task_arn)
            handle = Handle(session_id=request.session_id, backend=self.name, kind=request.kind, external_id=task_arn,
                            endpoint=f"http://{address}:{SESSIOND_PORT}", token=token)
            self._wait_healthy(handle)
            params = {"profile": base64.b64encode(request.profile_archive).decode()} if request.profile_archive else {}
            with SessiondClient(handle.endpoint, token) as client:
                client.call("start", params, timeout=90)
        except (BackendUnavailable, SessiondError) as exc:
            self._stop_task(task_arn, "cai: start failed")
            if isinstance(exc, BackendUnavailable):
                raise
            raise BackendUnavailable(f"máy tính không khởi động được: {exc.code}") from None
        return handle

    def _wait_running(self, task_arn: str) -> str:
        deadline = time.monotonic() + RUNNING_TIMEOUT
        while time.monotonic() < deadline:
            described = self._aws(self._ecs().describe_tasks, cluster=self.cluster, tasks=[task_arn])
            task = (described.get("tasks") or [{}])[0]
            status = task.get("lastStatus")
            if status == "STOPPED":
                raise BackendUnavailable(f"task dừng: {task.get('stoppedReason', '')[:200]}")
            if status == "RUNNING":
                for attachment in task.get("attachments") or []:
                    for detail in attachment.get("details") or []:
                        if detail.get("name") == "privateIPv4Address" and detail.get("value"):
                            return detail["value"]
            self._sleep(2)
        raise BackendUnavailable("task ECS không chạy kịp")

    def _wait_healthy(self, handle: Handle) -> None:
        deadline = time.monotonic() + HEALTH_TIMEOUT
        while time.monotonic() < deadline:
            try:
                with SessiondClient(handle.endpoint, handle.token, open_timeout=3) as client:
                    client.call("health", timeout=5)
                return
            except SessiondError:
                self._sleep(1)
        raise BackendUnavailable("sessiond trong task không trả lời")

    def alive(self, handle: Handle) -> bool:
        try:
            with SessiondClient(handle.endpoint, handle.token, open_timeout=3) as client:
                return bool(client.call("health", timeout=5).get("browser_running"))
        except SessiondError:
            return False

    def snapshot_profile(self, handle: Handle, *, close: bool) -> ProfileSnapshot:
        try:
            with SessiondClient(handle.endpoint, handle.token, open_timeout=3) as client:
                result = client.call("export_profile", {"close": close}, timeout=120)
        except SessiondError:
            return ProfileSnapshot()  # task đã mất: không còn gì để lưu
        return ProfileSnapshot(archive=base64.b64decode(result["profile"]))

    def stop(self, handle: Handle) -> None:
        try:
            with SessiondClient(handle.endpoint, handle.token, open_timeout=3) as client:
                client.call("shutdown", timeout=5)
        except SessiondError:
            pass
        self._stop_task(handle.external_id, "cai: session ended")

    def _stop_task(self, task_arn: str, reason: str) -> None:
        try:
            self._ecs().stop_task(cluster=self.cluster, task=task_arn, reason=reason)
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
            if code not in ("InvalidParameterException", "ResourceNotFoundException"):
                raise BackendUnavailable(f"ECS lỗi khi dừng: {code or type(exc).__name__}") from None

    def cdp_endpoint(self, handle: Handle) -> tuple[str, dict[str, str]]:
        return handle.endpoint.replace("http://", "ws://", 1) + "/cdp", {"Authorization": f"Bearer {handle.token}"}
