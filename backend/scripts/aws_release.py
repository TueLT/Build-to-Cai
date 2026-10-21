"""Release lên AWS (Spec 104): deploy, rollback, đưa web lên, chạy task một lần, restore drill.

Chạy trong workflow GitHub Actions bằng role deploy của môi trường (OIDC), hoặc từ máy owner với credential quản trị
(runbook docs/deployment/aws/deploy.md):

    python -m scripts.aws_release deploy --sha SHA [--skip-migrations] [--bootstrap-db] [--web-dir DIR]
    python -m scripts.aws_release rollback [--to SHA]
    python -m scripts.aws_release run-task {admin,db-bootstrap} [-- LỆNH ...]   # vd: run-task admin -- python -m mailer stats
    python -m scripts.aws_release restore-drill [--report FILE] [--instance-class CLASS]
    python -m scripts.aws_release smoke

Cấu hình là output `deploy_config` của Terraform, đặt làm biến của GitHub environment (hoặc export khi chạy tay).

Deploy: image `BACKEND_IMAGE:SHA` phải có sẵn trên ECR. Mỗi task definition (task một lần và service) được đăng ký
revision mới từ revision mới nhất của family (nên mang theo thay đổi Terraform), chỉ đổi image của container `app`.
Migrate chạy trước khi đổi service; service chờ ổn định, circuit breaker tự quay lui thì deploy báo lỗi. Sau cùng ghi
tag vào SSM (Terraform đọc lại), đưa web lên `releases/<sha>/` rồi đổi khóa `release` của KeyValueStore.
Rollback = deploy bản trước (lịch sử SSM) không migrate, đổi khóa web về bản đó; migration phải tương thích ngược.
"""

from __future__ import annotations

import argparse
import copy
import json
import mimetypes
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

APP_CONTAINER = "app"
RPO_TARGET_SECONDS = 5 * 60
RTO_TARGET_SECONDS = 60 * 60
# Trường của DescribeTaskDefinition được RegisterTaskDefinition nhận lại.
REGISTER_FIELDS = (
    "family", "taskRoleArn", "executionRoleArn", "networkMode", "containerDefinitions", "volumes",
    "placementConstraints", "requiresCompatibilities", "cpu", "memory", "pidMode", "ipcMode", "proxyConfiguration",
    "inferenceAccelerators", "ephemeralStorage", "runtimePlatform", "enableFaultInjection",
)
CACHE_IMMUTABLE = "public, max-age=31536000, immutable"
CACHE_HTML = "no-cache"
CACHE_STATIC = "public, max-age=3600"
CONTENT_TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
                 ".webmanifest": "application/manifest+json", ".json": "application/json", ".html": "text/html",
                 ".woff2": "font/woff2", ".map": "application/json"}

CONFIG_KEYS = {
    "region": "AWS_REGION", "cluster": "ECS_CLUSTER", "services": "ECS_SERVICES", "admin_task": "ECS_ADMIN_TASK",
    "bootstrap_task": "ECS_BOOTSTRAP_TASK", "subnets": "ECS_TASK_SUBNETS", "admin_sg": "ECS_ADMIN_SG",
    "bootstrap_sg": "ECS_BOOTSTRAP_SG", "release_parameter": "RELEASE_PARAMETER",
    "web_release_parameter": "WEB_RELEASE_PARAMETER", "web_bucket": "WEB_BUCKET", "kvs_arn": "WEB_RELEASE_KVS_ARN",
    "app_url": "APP_URL", "backend_image": "BACKEND_IMAGE", "backend_repository": "BACKEND_REPOSITORY",
    "db_instance": "DB_INSTANCE", "db_subnet_group": "DB_SUBNET_GROUP", "db_parameter_group": "DB_PARAMETER_GROUP",
    "db_security_group": "DB_SECURITY_GROUP", "db_drill_prefix": "DB_DRILL_PREFIX",
}


class ReleaseError(RuntimeError):
    """Release dừng lại; thông điệp nói bước nào hỏng (không chứa secret)."""


@dataclass(frozen=True)
class ReleaseConfig:
    region: str
    cluster: str
    services: tuple[str, ...]
    admin_task: str
    bootstrap_task: str
    subnets: tuple[str, ...]
    admin_sg: str
    bootstrap_sg: str
    release_parameter: str
    web_release_parameter: str
    web_bucket: str
    kvs_arn: str
    app_url: str
    backend_image: str
    backend_repository: str
    db_instance: str
    db_subnet_group: str
    db_parameter_group: str
    db_security_group: str
    db_drill_prefix: str

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> ReleaseConfig:
        source = os.environ if environ is None else environ
        missing = [name for name in CONFIG_KEYS.values() if not source.get(name, "").strip()]
        if missing:
            raise ReleaseError(f"Thiếu biến cấu hình: {', '.join(missing)} (output deploy_config của Terraform)")
        values = {key: source[name].strip() for key, name in CONFIG_KEYS.items()}
        values["services"] = tuple(item.strip() for item in values["services"].split(",") if item.strip())
        values["subnets"] = tuple(item.strip() for item in values["subnets"].split(",") if item.strip())
        values["app_url"] = values["app_url"].rstrip("/")
        return cls(**values)


class CliKeyValueStore:
    """KeyValueStore của CloudFront qua AWS CLI: API của nó ký SigV4A, boto3 cần thêm awscrt còn CLI v2 có sẵn."""

    def __init__(self, arn: str, run: Callable[..., subprocess.CompletedProcess] = subprocess.run):
        self.arn = arn
        self._run = run

    def _aws(self, *args: str) -> dict:
        result = self._run(["aws", "cloudfront-keyvaluestore", *args, "--kvs-arn", self.arn, "--output", "json"],
                           capture_output=True, text=True, check=False)
        if result.returncode != 0:
            raise ReleaseError(f"KeyValueStore lỗi: {result.stderr.strip()[:300]}")
        return json.loads(result.stdout or "{}")

    def get(self, key: str) -> str | None:
        result = self._run(["aws", "cloudfront-keyvaluestore", "get-key", "--key", key, "--kvs-arn", self.arn,
                            "--output", "json"], capture_output=True, text=True, check=False)
        if result.returncode != 0:
            if "ResourceNotFound" in result.stderr:
                return None
            raise ReleaseError(f"KeyValueStore lỗi: {result.stderr.strip()[:300]}")
        return json.loads(result.stdout).get("Value")

    def put(self, key: str, value: str) -> None:
        etag = self._aws("describe-key-value-store")["ETag"]
        self._aws("put-key", "--key", key, "--value", value, "--if-match", etag)


@dataclass
class Aws:
    """Client AWS của một lần chạy; test truyền client moto hoặc giả."""

    ecs: object
    ssm: object
    ecr: object
    s3: object
    rds: object
    logs: object
    kvs: object
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    now: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    out: Callable[[str], None] = print
    http_get: Callable[[str], tuple[int, str, str]] | None = None

    @classmethod
    def connect(cls, config: ReleaseConfig) -> Aws:
        import boto3

        session = boto3.session.Session(region_name=config.region)
        return cls(ecs=session.client("ecs"), ssm=session.client("ssm"), ecr=session.client("ecr"),
                   s3=session.client("s3"), rds=session.client("rds"), logs=session.client("logs"),
                   kvs=CliKeyValueStore(config.kvs_arn))


# --- Image và task definition ---


def require_image(aws: Aws, config: ReleaseConfig, sha: str) -> None:
    try:
        aws.ecr.describe_images(repositoryName=config.backend_repository, imageIds=[{"imageTag": sha}])
    except aws.ecr.exceptions.ImageNotFoundException:
        raise ReleaseError(f"Image {config.backend_image}:{sha} chưa có trên ECR (workflow build chưa chạy?)") from None


def register_revision(aws: Aws, family: str, image: str) -> str:
    """Revision mới của `family` từ revision mới nhất, chỉ đổi image của container `app`; trả ARN."""
    described = aws.ecs.describe_task_definition(taskDefinition=family, include=["TAGS"])
    current = described["taskDefinition"]
    spec = {key: copy.deepcopy(current[key]) for key in REGISTER_FIELDS if key in current}
    app = next((c for c in spec["containerDefinitions"] if c["name"] == APP_CONTAINER), None)
    if app is None:
        raise ReleaseError(f"Task definition {family} không có container `{APP_CONTAINER}`")
    app["image"] = image
    if described.get("tags"):
        spec["tags"] = described["tags"]
    return aws.ecs.register_task_definition(**spec)["taskDefinition"]["taskDefinitionArn"]


def family_of(task_definition_arn: str) -> str:
    return task_definition_arn.rsplit("/", 1)[-1].rsplit(":", 1)[0]


def _chunks(items: list[str], size: int = 10) -> Iterable[list[str]]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


def describe_services(aws: Aws, config: ReleaseConfig, names: Iterable[str]) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for chunk in _chunks(list(names)):
        response = aws.ecs.describe_services(cluster=config.cluster, services=chunk)
        found.update({service["serviceName"]: service for service in response["services"]})
        for failure in response.get("failures", []):
            raise ReleaseError(f"Không thấy service {failure.get('arn')}: {failure.get('reason')}")
    return found


# --- Task một lần ---


def run_task(aws: Aws, config: ReleaseConfig, task_definition: str, security_group: str, *, started_by: str,
             command: list[str] | None = None, timeout: float = 1800, poll: float = 6) -> None:
    """RunTask trong subnet app, chờ dừng, lỗi nếu container `app` không thoát 0 (kèm đuôi log)."""
    overrides = {"containerOverrides": [{"name": APP_CONTAINER, "command": command}]} if command else {}
    response = aws.ecs.run_task(
        cluster=config.cluster, taskDefinition=task_definition, launchType="FARGATE", count=1,
        startedBy=started_by[:128], overrides=overrides,
        networkConfiguration={"awsvpcConfiguration": {"subnets": list(config.subnets),
                                                      "securityGroups": [security_group],
                                                      "assignPublicIp": "DISABLED"}})
    if response.get("failures") or not response.get("tasks"):
        raise ReleaseError(f"RunTask {family_of(task_definition)} thất bại: {response.get('failures')}")
    task_arn = response["tasks"][0]["taskArn"]
    deadline = aws.clock() + timeout
    while True:
        task = aws.ecs.describe_tasks(cluster=config.cluster, tasks=[task_arn])["tasks"][0]
        if task["lastStatus"] == "STOPPED":
            break
        if aws.clock() > deadline:
            aws.ecs.stop_task(cluster=config.cluster, task=task_arn, reason="aws_release timeout")
            raise ReleaseError(f"Task {family_of(task_definition)} chạy quá {int(timeout)} giây")
        aws.sleep(poll)
    container = next((c for c in task.get("containers", []) if c["name"] == APP_CONTAINER), {})
    exit_code = container.get("exitCode")
    if exit_code != 0:
        _print_task_log(aws, task_definition, task_arn)
        reason = container.get("reason") or task.get("stoppedReason") or "không rõ"
        raise ReleaseError(f"Task {family_of(task_definition)} dừng với mã {exit_code}: {reason}")
    aws.out(f"task {family_of(task_definition)}: xong (mã 0)")


def _print_task_log(aws: Aws, task_definition: str, task_arn: str, lines: int = 60) -> None:
    try:
        definition = aws.ecs.describe_task_definition(taskDefinition=task_definition)["taskDefinition"]
        app = next(c for c in definition["containerDefinitions"] if c["name"] == APP_CONTAINER)
        options = app["logConfiguration"]["options"]
        stream = f"{options['awslogs-stream-prefix']}/{APP_CONTAINER}/{task_arn.rsplit('/', 1)[-1]}"
        events = aws.logs.get_log_events(logGroupName=options["awslogs-group"], logStreamName=stream, limit=lines,
                                         startFromHead=False)["events"]
    except Exception as error:  # log chỉ để chẩn đoán, không che lỗi chính
        aws.out(f"(không đọc được log của task: {type(error).__name__})")
        return
    aws.out(f"--- {lines} dòng log cuối của task ---")
    for event in events:
        aws.out(event["message"])


def one_off(aws: Aws, config: ReleaseConfig, name: str, *, command: list[str] | None = None,
            started_by: str = "aws_release") -> None:
    family, security_group = {"admin": (config.admin_task, config.admin_sg),
                              "db-bootstrap": (config.bootstrap_task, config.bootstrap_sg)}[name]
    arn = aws.ecs.describe_task_definition(taskDefinition=family)["taskDefinition"]["taskDefinitionArn"]
    run_task(aws, config, arn, security_group, started_by=started_by, command=command)


# --- Service ---


def wait_services(aws: Aws, config: ReleaseConfig, expected: Mapping[str, str], *, timeout: float = 1800,
                  poll: float = 15) -> None:
    """Chờ mọi service chạy đúng revision `expected` và ổn định; circuit breaker quay lui thì báo lỗi ngay."""
    pending = dict(expected)
    deadline = aws.clock() + timeout
    while pending:
        for name, service in describe_services(aws, config, pending).items():
            target = pending[name]
            deployments = service.get("deployments", [])
            primary = next((d for d in deployments if d["status"] == "PRIMARY"), {})
            ours = next((d for d in deployments if d["taskDefinition"] == target), None)
            if primary.get("taskDefinition") != target or (ours and ours.get("rolloutState") == "FAILED"):
                reason = (ours or primary).get("rolloutStateReason", "")
                raise ReleaseError(f"Service {name} không lên được {family_of(target)}: {reason or 'đã bị thay'}")
            if (primary.get("rolloutState") == "COMPLETED" and len(deployments) == 1
                    and service.get("runningCount") == service.get("desiredCount")):
                aws.out(f"service {name}: ổn định trên {target.rsplit('/', 1)[-1]}")
                del pending[name]
        if not pending:
            return
        if aws.clock() > deadline:
            raise ReleaseError(f"Service chưa ổn định sau {int(timeout)} giây: {', '.join(sorted(pending))}")
        aws.sleep(poll)


# --- Web ---


def _content_type(path: Path) -> str:
    return CONTENT_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def _cache_control(relative: str) -> str:
    if relative.endswith(".html"):
        return CACHE_HTML
    if relative.startswith("assets/"):
        return CACHE_IMMUTABLE
    return CACHE_STATIC


def _release_has_index(aws: Aws, config: ReleaseConfig, sha: str) -> bool:
    from botocore.exceptions import ClientError

    try:
        aws.s3.head_object(Bucket=config.web_bucket, Key=f"releases/{sha}/index.html")
        return True
    except ClientError:
        return False


def publish_web(aws: Aws, config: ReleaseConfig, sha: str, web_dir: Path) -> int:
    """Đưa bản build vào `releases/<sha>/`; mang theo asset của release đang chạy để tab đang mở không gặp 404 chunk.
    `index.html` lên sau cùng nên release chỉ "có" khi đủ file."""
    if not (web_dir / "index.html").is_file():
        raise ReleaseError(f"{web_dir} không có index.html (chưa build web?)")
    prefix = f"releases/{sha}/"
    files = sorted(path for path in web_dir.rglob("*") if path.is_file())
    uploaded: set[str] = set()
    for path in sorted(files, key=lambda p: p.name == "index.html"):
        relative = path.relative_to(web_dir).as_posix()
        aws.s3.put_object(Bucket=config.web_bucket, Key=prefix + relative, Body=path.read_bytes(),
                          ContentType=_content_type(path), CacheControl=_cache_control(relative))
        uploaded.add(relative)
    carried = 0
    previous = current_web_release(aws, config)
    if previous and previous != sha:
        paginator = aws.s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=config.web_bucket, Prefix=f"releases/{previous}/assets/"):
            for item in page.get("Contents", []):
                relative = item["Key"][len(f"releases/{previous}/"):]
                if relative in uploaded:
                    continue
                aws.s3.copy_object(Bucket=config.web_bucket, Key=prefix + relative,
                                   CopySource={"Bucket": config.web_bucket, "Key": item["Key"]})
                carried += 1
    aws.out(f"web {sha}: {len(uploaded)} file, mang theo {carried} asset của {previous or 'không có'}")
    return len(uploaded)


def current_web_release(aws: Aws, config: ReleaseConfig) -> str | None:
    value = aws.kvs.get("release")
    return value if value and value != "none" else None


def switch_web(aws: Aws, config: ReleaseConfig, sha: str) -> None:
    if not _release_has_index(aws, config, sha):
        raise ReleaseError(f"Bucket web chưa có releases/{sha}/index.html")
    aws.kvs.put("release", sha)
    aws.ssm.put_parameter(Name=config.web_release_parameter, Value=sha, Type="String", Overwrite=True)
    aws.out(f"web: khóa release = {sha}")


# --- Deploy, rollback ---


def current_release(aws: Aws, config: ReleaseConfig) -> str:
    return aws.ssm.get_parameter(Name=config.release_parameter)["Parameter"]["Value"]


def release_history(aws: Aws, config: ReleaseConfig) -> list[str]:
    values: list[str] = []
    paginator = aws.ssm.get_paginator("get_parameter_history")
    for page in paginator.paginate(Name=config.release_parameter):
        values.extend(item["Value"] for item in page["Parameters"])
    return values


def previous_release(aws: Aws, config: ReleaseConfig) -> str:
    history = release_history(aws, config)
    current = history[-1] if history else None
    for value in reversed(history):
        if value != current and value != "none":
            return value
    raise ReleaseError("Không có bản trước để quay lui (lịch sử SSM chỉ có một release)")


def deploy(aws: Aws, config: ReleaseConfig, sha: str, *, migrate: bool = True, web_dir: Path | None = None,
           smoke_check: bool = True, bootstrap_db: bool = False) -> None:
    require_image(aws, config, sha)
    image = f"{config.backend_image}:{sha}"
    started_by = f"deploy-{sha[:12]}"
    admin = register_revision(aws, config.admin_task, image)
    bootstrap = register_revision(aws, config.bootstrap_task, image)
    if bootstrap_db:
        aws.out("db-bootstrap: role, extension, database connector")
        run_task(aws, config, bootstrap, config.bootstrap_sg, started_by=started_by)
    if migrate:
        aws.out("migrate: alembic, checkpoint, app role")
        run_task(aws, config, admin, config.admin_sg, started_by=started_by)

    expected: dict[str, str] = {}
    for name, service in describe_services(aws, config, config.services).items():
        arn = register_revision(aws, family_of(service["taskDefinition"]), image)
        aws.ecs.update_service(cluster=config.cluster, service=name, taskDefinition=arn)
        expected[name] = arn
    wait_services(aws, config, expected)
    aws.ssm.put_parameter(Name=config.release_parameter, Value=sha, Type="String", Overwrite=True)
    aws.out(f"backend: release = {sha}")

    if web_dir is not None:
        publish_web(aws, config, sha, web_dir)
        switch_web(aws, config, sha)
    if smoke_check:
        smoke(config.app_url, get=aws.http_get or _get, sleep=aws.sleep, out=aws.out)


def rollback(aws: Aws, config: ReleaseConfig, to: str | None = None) -> str:
    target = to or previous_release(aws, config)
    aws.out(f"rollback: {current_release(aws, config)} → {target} (không migrate)")
    deploy(aws, config, target, migrate=False, smoke_check=False)
    if _release_has_index(aws, config, target):
        switch_web(aws, config, target)
    else:
        aws.out(f"web: không có releases/{target}/, giữ web hiện hành")
    smoke(config.app_url, get=aws.http_get or _get, sleep=aws.sleep, out=aws.out)
    return target


# --- Smoke ---


def _get(url: str, timeout: float = 10) -> tuple[int, str, str]:
    request = urllib.request.Request(url, headers={"User-Agent": "cai-release-smoke"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 — URL https của app
            body = response.read(65536).decode(errors="replace")
            return response.status, response.headers.get("Content-Type", ""), body
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Content-Type", ""), error.read(4096).decode(errors="replace")


def smoke(app_url: str, *, attempts: int = 30, delay: float = 10, get=_get, sleep=time.sleep, out=print) -> None:
    """Readiness của API qua CloudFront trả 200 và trang chủ là HTML của SPA."""
    last = ""
    for attempt in range(attempts):
        try:
            status, _, body = get(f"{app_url}/api/health/ready")
            page_status, page_type, page = get(f"{app_url}/")
        except OSError as error:
            last = f"{type(error).__name__}"
        else:
            if status == 200 and page_status == 200 and "text/html" in page_type and "<div id=\"root\"" in page:
                out(f"smoke: {app_url} sẵn sàng")
                return
            last = f"ready={status} {body[:120]!r}, trang chủ={page_status}"
        if attempt + 1 < attempts:
            sleep(delay)
    raise ReleaseError(f"Smoke {app_url} không đạt: {last}")


# --- Restore drill (check A5) ---


@dataclass
class DrillReport:
    environment_instance: str
    drill_instance: str
    requested_at: str
    restore_point: str
    rpo_seconds: float
    available_at: str | None = None
    verified_at: str | None = None
    rto_seconds: float | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return (self.error is None and self.rpo_seconds <= RPO_TARGET_SECONDS and self.rto_seconds is not None
                and self.rto_seconds <= RTO_TARGET_SECONDS)

    def as_dict(self) -> dict:
        return {**self.__dict__, "rpo_target_seconds": RPO_TARGET_SECONDS, "rto_target_seconds": RTO_TARGET_SECONDS,
                "ok": self.ok}

    def markdown(self) -> str:
        rto = "—" if self.rto_seconds is None else f"{self.rto_seconds / 60:.1f} phút"
        rows = [("Instance gốc", self.environment_instance), ("Instance drill", self.drill_instance),
                ("Yêu cầu khôi phục", self.requested_at), ("Điểm khôi phục", self.restore_point),
                ("RPO", f"{self.rpo_seconds / 60:.1f} phút (mục tiêu ≤ {RPO_TARGET_SECONDS // 60})"),
                ("RTO", f"{rto} (mục tiêu ≤ {RTO_TARGET_SECONDS // 60})"),
                ("Kết quả", "ĐẠT" if self.ok else f"KHÔNG ĐẠT {self.error or ''}".strip())]
        return "\n".join(["## Restore drill", "", "| | |", "| --- | --- |", *(f"| {k} | {v} |" for k, v in rows)])


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def restore_drill(aws: Aws, config: ReleaseConfig, *, instance_class: str | None = None, timeout: float = 3600,
                  poll: float = 30) -> DrillReport:
    """Khôi phục PITR bản mới nhất sang instance tạm, kiểm schema bằng task admin, đo RPO/RTO, luôn xóa instance tạm."""
    from botocore.exceptions import ClientError

    source = aws.rds.describe_db_instances(DBInstanceIdentifier=config.db_instance)["DBInstances"][0]
    requested = aws.now()
    restore_point = source["LatestRestorableTime"]
    target = f"{config.db_drill_prefix}{requested:%Y%m%d%H%M%S}"
    report = DrillReport(config.db_instance, target, _iso(requested), _iso(restore_point),
                         (requested - restore_point).total_seconds())
    started = aws.clock()
    created = False
    try:
        options = dict(SourceDBInstanceIdentifier=config.db_instance, TargetDBInstanceIdentifier=target,
                       UseLatestRestorableTime=True, DBSubnetGroupName=config.db_subnet_group,
                       DBParameterGroupName=config.db_parameter_group, VpcSecurityGroupIds=[config.db_security_group],
                       MultiAZ=False, PubliclyAccessible=False, DeletionProtection=False,
                       AutoMinorVersionUpgrade=False, Tags=[{"Key": "cai:purpose", "Value": "restore-drill"}])
        if instance_class:
            options["DBInstanceClass"] = instance_class
        aws.rds.restore_db_instance_to_point_in_time(**options)
        created = True
        aws.out(f"drill: khôi phục {config.db_instance} về {report.restore_point} sang {target}")
        while True:
            drill = aws.rds.describe_db_instances(DBInstanceIdentifier=target)["DBInstances"][0]
            if drill["DBInstanceStatus"] == "available":
                break
            if drill["DBInstanceStatus"] in {"failed", "incompatible-restore", "incompatible-parameters"}:
                raise ReleaseError(f"Instance drill ở trạng thái {drill['DBInstanceStatus']}")
            if aws.clock() - started > timeout:
                raise ReleaseError(f"Instance drill chưa sẵn sàng sau {int(timeout)} giây")
            aws.sleep(poll)
        report.available_at = _iso(aws.now())
        host = drill["Endpoint"]["Address"]
        one_off(aws, config, "admin", command=["python", "-m", "scripts.restore_smoke", "--host", host],
                started_by="restore-drill")
        report.verified_at = _iso(aws.now())
        report.rto_seconds = aws.clock() - started
    except ReleaseError as error:
        report.error = str(error)
    except ClientError as error:
        report.error = f"AWS từ chối: {error.response.get('Error', {}).get('Code', type(error).__name__)}"
    finally:
        if created:
            aws.rds.delete_db_instance(DBInstanceIdentifier=target, SkipFinalSnapshot=True,
                                       DeleteAutomatedBackups=True)
            aws.out(f"drill: đã yêu cầu xóa {target}")
    return report


# --- CLI ---


def _summary(text: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Release cAI lên AWS (Spec 104).")
    commands = parser.add_subparsers(dest="command", required=True)
    deploy_cmd = commands.add_parser("deploy", help="deploy một git sha đã có image")
    deploy_cmd.add_argument("--sha", required=True)
    deploy_cmd.add_argument("--skip-migrations", action="store_true")
    deploy_cmd.add_argument("--bootstrap-db", action="store_true", help="chạy task db-bootstrap trước migrate")
    deploy_cmd.add_argument("--web-dir", type=Path)
    rollback_cmd = commands.add_parser("rollback", help="quay lui về bản trước hoặc --to SHA")
    rollback_cmd.add_argument("--to")
    task_cmd = commands.add_parser("run-task", help="chạy task một lần với image hiện hành")
    task_cmd.add_argument("name", choices=["admin", "db-bootstrap"])
    task_cmd.add_argument("override", nargs=argparse.REMAINDER,
                          help="lệnh thay cho lệnh mặc định của task, sau `--`")
    drill_cmd = commands.add_parser("restore-drill", help="restore drill PITR, đo RPO/RTO")
    drill_cmd.add_argument("--report", type=Path)
    drill_cmd.add_argument("--instance-class")
    commands.add_parser("smoke", help="kiểm readiness và trang chủ qua CloudFront")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", line_buffering=True)

    try:
        config = ReleaseConfig.from_env()
        if args.command == "smoke":
            smoke(config.app_url)
            return 0
        aws = Aws.connect(config)
        if args.command == "deploy":
            deploy(aws, config, args.sha, migrate=not args.skip_migrations, web_dir=args.web_dir,
                   bootstrap_db=args.bootstrap_db)
            _summary(f"Deploy `{args.sha}` lên {config.app_url}: xong.")
        elif args.command == "rollback":
            target = rollback(aws, config, args.to)
            _summary(f"Rollback {config.app_url} về `{target}`: xong.")
        elif args.command == "run-task":
            override = [part for part in args.override if part != "--"] or None
            one_off(aws, config, args.name, command=override)
        else:
            report = restore_drill(aws, config, instance_class=args.instance_class)
            print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
            _summary(report.markdown())
            if args.report:
                args.report.write_text(json.dumps(report.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
            return 0 if report.ok else 1
    except ReleaseError as error:
        print(f"aws_release: {error}", file=sys.stderr)
        _summary(f"**Lỗi:** {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
