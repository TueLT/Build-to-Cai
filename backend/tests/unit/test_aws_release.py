"""Release lên AWS (Spec 104): deploy, rollback, đưa web lên, restore drill. AWS giả bằng moto (ECR, ECS task
definition, SSM, S3, RDS); phần moto không mô phỏng (task chạy xong, service ổn định, KeyValueStore của CloudFront) dùng
lớp giả."""

import json
import subprocess
from dataclasses import replace
from datetime import timedelta

import boto3
import pytest
from moto import mock_aws

from scripts import aws_release
from scripts.aws_release import Aws, CliKeyValueStore, ReleaseConfig, ReleaseError

REGION = "ap-southeast-1"
SHA_OLD = "a" * 40
SHA_NEW = "b" * 40
SHA_OLDEST = "c" * 40
REPO = "cai/backend"
IMAGE = f"123456789012.dkr.ecr.{REGION}.amazonaws.com/{REPO}"
OTEL = "public.ecr.aws/aws-observability/aws-otel-collector:v0.43.3"

ENV = {
    "AWS_REGION": REGION, "ECS_CLUSTER": "cai-staging", "ECS_SERVICES": "api,worker",
    "ECS_ADMIN_TASK": "cai-staging-admin", "ECS_BOOTSTRAP_TASK": "cai-staging-db-bootstrap",
    "ECS_TASK_SUBNETS": "subnet-1,subnet-2", "ECS_ADMIN_SG": "sg-admin", "ECS_BOOTSTRAP_SG": "sg-boot",
    "RELEASE_PARAMETER": "/cai-staging/release/backend", "WEB_RELEASE_PARAMETER": "/cai-staging/release/web",
    "WEB_BUCKET": "cai-staging-web", "WEB_RELEASE_KVS_ARN": "arn:aws:cloudfront::123456789012:key-value-store/x",
    "APP_URL": "https://staging.example.test/", "BACKEND_IMAGE": IMAGE, "BACKEND_REPOSITORY": REPO,
    "DB_INSTANCE": "cai-staging-postgres", "DB_SUBNET_GROUP": "cai-staging-postgres",
    "DB_PARAMETER_GROUP": "cai-staging-postgres-pg17", "DB_SECURITY_GROUP": "sg-db",
    "DB_DRILL_PREFIX": "cai-staging-drill-",
}


class FakeKvs:
    def __init__(self, release=None):
        self.values = {"release": release} if release else {}

    def get(self, key):
        return self.values.get(key)

    def put(self, key, value):
        self.values[key] = value


class FakeEcs:
    """Client ECS của moto, cộng: task một lần dừng với `exit_codes` theo thứ tự; service lên ngay revision mới, trừ
    service trong `rolled_back` (circuit breaker quay lui)."""

    def __init__(self, client, exit_codes=None, rolled_back=()):
        self._client = client
        self.exit_codes = list(exit_codes or [])
        self.rolled_back = set(rolled_back)
        self.runs: list[dict] = []
        self.previous: dict[str, str] = {}

    def __getattr__(self, name):
        return getattr(self._client, name)

    def run_task(self, **kwargs):
        self.runs.append(kwargs)
        return {"tasks": [{"taskArn": f"arn:aws:ecs:{REGION}:123456789012:task/cai-staging/t{len(self.runs)}"}],
                "failures": []}

    def describe_tasks(self, cluster, tasks):
        code = self.exit_codes.pop(0) if self.exit_codes else 0
        return {"tasks": [{"taskArn": tasks[0], "lastStatus": "STOPPED", "stoppedReason": "Essential container exited",
                           "containers": [{"name": "app", "exitCode": code}]}]}

    def update_service(self, **kwargs):
        current = self._client.describe_services(cluster=kwargs["cluster"], services=[kwargs["service"]])
        self.previous[kwargs["service"]] = current["services"][0]["taskDefinition"]
        return self._client.update_service(**kwargs)

    def describe_services(self, cluster, services):
        response = self._client.describe_services(cluster=cluster, services=services)
        for service in response["services"]:
            name, current = service["serviceName"], service["taskDefinition"]
            if name in self.rolled_back and name in self.previous:
                service["deployments"] = [
                    {"status": "PRIMARY", "taskDefinition": self.previous[name], "rolloutState": "IN_PROGRESS"},
                    {"status": "ACTIVE", "taskDefinition": current, "rolloutState": "FAILED",
                     "rolloutStateReason": "ECS deployment circuit breaker: tasks failed to start."}]
            else:
                service["deployments"] = [{"status": "PRIMARY", "taskDefinition": current, "rolloutState": "COMPLETED"}]
            service["runningCount"] = service["desiredCount"]
        return response


def _register(ecs, family, image):
    ecs.register_task_definition(
        family=family, networkMode="awsvpc", requiresCompatibilities=["FARGATE"], cpu="256", memory="512",
        executionRoleArn="arn:aws:iam::123456789012:role/exec", taskRoleArn="arn:aws:iam::123456789012:role/task",
        runtimePlatform={"cpuArchitecture": "ARM64", "operatingSystemFamily": "LINUX"},
        tags=[{"key": "Project", "value": "cai"}],
        containerDefinitions=[
            {"name": "app", "image": image, "essential": True,
             "environment": [{"name": "CAI_ENV", "value": "production"}],
             "logConfiguration": {"logDriver": "awslogs", "options": {"awslogs-group": f"/cai/{family}",
                                                                      "awslogs-region": REGION,
                                                                      "awslogs-stream-prefix": "app"}}},
            {"name": "otel-collector", "image": OTEL, "essential": False}])


def _push_image(ecr, tag):
    manifest = {"schemaVersion": 2, "mediaType": "application/vnd.docker.distribution.manifest.v2+json",
                "config": {"digest": "sha256:" + tag[:1] * 64, "size": 1, "mediaType": "application/json"},
                "layers": []}
    ecr.put_image(repositoryName=REPO, imageManifest=json.dumps(manifest), imageTag=tag)


@pytest.fixture
def world():
    with mock_aws():
        session = boto3.session.Session(region_name=REGION)
        ecs, ssm, ecr, s3 = (session.client(name) for name in ("ecs", "ssm", "ecr", "s3"))
        ecr.create_repository(repositoryName=REPO)
        for tag in (SHA_OLDEST, SHA_OLD, SHA_NEW):
            _push_image(ecr, tag)
        ecs.create_cluster(clusterName="cai-staging")
        for family in ("cai-staging-admin", "cai-staging-db-bootstrap", "cai-staging-api", "cai-staging-worker"):
            _register(ecs, family, f"{IMAGE}:{SHA_OLD}")
        for name in ("api", "worker"):
            ecs.create_service(cluster="cai-staging", serviceName=name, taskDefinition=f"cai-staging-{name}",
                               desiredCount=1, launchType="FARGATE")
        for value in (SHA_OLDEST, SHA_OLD):
            ssm.put_parameter(Name=ENV["RELEASE_PARAMETER"], Value=value, Type="String", Overwrite=True)
        ssm.put_parameter(Name=ENV["WEB_RELEASE_PARAMETER"], Value=SHA_OLD, Type="String")
        s3.create_bucket(Bucket=ENV["WEB_BUCKET"], CreateBucketConfiguration={"LocationConstraint": REGION})
        for key in ("index.html", "assets/index-old.js"):
            s3.put_object(Bucket=ENV["WEB_BUCKET"], Key=f"releases/{SHA_OLD}/{key}", Body=b"old")
        lines: list[str] = []
        aws = Aws(ecs=FakeEcs(ecs), ssm=ssm, ecr=ecr, s3=s3, rds=session.client("rds"), logs=session.client("logs"),
                  kvs=FakeKvs(SHA_OLD), sleep=lambda _: None, out=lines.append,
                  http_get=lambda url: (200, "text/html", '<div id="root"></div>' if url.endswith("/") else "{}"))
        yield aws, ReleaseConfig.from_env(ENV), lines


@pytest.fixture
def web_dir(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text('<!doctype html><div id="root"></div>')
    (tmp_path / "assets" / "index-new.js").write_text("console.log(1)")
    (tmp_path / "site.webmanifest").write_text("{}")
    return tmp_path


def _service_image(aws, name):
    arn = aws.ecs.describe_services(cluster="cai-staging", services=[name])["services"][0]["taskDefinition"]
    definition = aws.ecs.describe_task_definition(taskDefinition=arn)["taskDefinition"]
    return {c["name"]: c["image"] for c in definition["containerDefinitions"]}


def test_config_requires_every_deploy_value():
    with pytest.raises(ReleaseError) as error:
        ReleaseConfig.from_env({key: value for key, value in ENV.items() if key not in {"WEB_BUCKET", "DB_INSTANCE"}})
    assert "WEB_BUCKET" in str(error.value) and "DB_INSTANCE" in str(error.value)
    config = ReleaseConfig.from_env(ENV)
    assert config.services == ("api", "worker") and config.app_url == "https://staging.example.test"


def test_register_revision_swaps_only_the_app_image_and_keeps_tags(world):
    aws, _, _ = world
    arn = aws_release.register_revision(aws, "cai-staging-api", f"{IMAGE}:{SHA_NEW}")
    described = aws.ecs.describe_task_definition(taskDefinition=arn, include=["TAGS"])
    images = {c["name"]: c["image"] for c in described["taskDefinition"]["containerDefinitions"]}
    assert arn.endswith(":2") and images == {"app": f"{IMAGE}:{SHA_NEW}", "otel-collector": OTEL}
    assert described["taskDefinition"]["runtimePlatform"]["cpuArchitecture"] == "ARM64"
    assert described["tags"] == [{"key": "Project", "value": "cai"}]


def test_deploy_migrates_then_rolls_services_and_switches_web(world, web_dir):
    aws, config, lines = world
    aws_release.deploy(aws, config, SHA_NEW, web_dir=web_dir)

    migrate = aws.ecs.runs[0]
    assert migrate["taskDefinition"].endswith("cai-staging-admin:2")
    assert migrate["startedBy"] == f"deploy-{SHA_NEW[:12]}"
    assert migrate["networkConfiguration"]["awsvpcConfiguration"] == {
        "subnets": ["subnet-1", "subnet-2"], "securityGroups": ["sg-admin"], "assignPublicIp": "DISABLED"}
    for name in ("api", "worker"):
        assert _service_image(aws, name)["app"] == f"{IMAGE}:{SHA_NEW}"
    bootstrap = aws.ecs.describe_task_definition(taskDefinition="cai-staging-db-bootstrap")["taskDefinition"]
    assert bootstrap["containerDefinitions"][0]["image"] == f"{IMAGE}:{SHA_NEW}"
    assert aws.ssm.get_parameter(Name=config.release_parameter)["Parameter"]["Value"] == SHA_NEW

    bucket, prefix = config.web_bucket, f"releases/{SHA_NEW}/"
    index = aws.s3.head_object(Bucket=bucket, Key=prefix + "index.html")
    asset = aws.s3.head_object(Bucket=bucket, Key=prefix + "assets/index-new.js")
    manifest = aws.s3.head_object(Bucket=bucket, Key=prefix + "site.webmanifest")
    assert index["CacheControl"] == "no-cache" and index["ContentType"] == "text/html"
    assert asset["CacheControl"] == "public, max-age=31536000, immutable" and asset["ContentType"] == "text/javascript"
    assert manifest["ContentType"] == "application/manifest+json"
    # Tab đang mở bản cũ vẫn tải được chunk cũ dưới release mới.
    assert aws.s3.get_object(Bucket=bucket, Key=prefix + "assets/index-old.js")["Body"].read() == b"old"
    assert aws.kvs.get("release") == SHA_NEW
    assert aws.ssm.get_parameter(Name=config.web_release_parameter)["Parameter"]["Value"] == SHA_NEW
    assert any("sẵn sàng" in line for line in lines)


def test_fresh_environment_bootstraps_the_database_before_migrating(world):
    aws, config, _ = world
    aws_release.deploy(aws, config, SHA_NEW, bootstrap_db=True)
    bootstrap, migrate = aws.ecs.runs
    assert bootstrap["taskDefinition"].endswith("cai-staging-db-bootstrap:2")
    assert bootstrap["networkConfiguration"]["awsvpcConfiguration"]["securityGroups"] == ["sg-boot"]
    assert migrate["taskDefinition"].endswith("cai-staging-admin:2")


def test_deploy_refuses_an_image_that_was_never_built(world):
    aws, config, _ = world
    with pytest.raises(ReleaseError, match="chưa có trên ECR"):
        aws_release.deploy(aws, config, "d" * 40)
    assert aws.ecs.runs == []


def test_failed_migration_stops_before_any_service_changes(world):
    aws, config, lines = world
    aws.ecs.exit_codes = [3]
    with pytest.raises(ReleaseError, match="mã 3"):
        aws_release.deploy(aws, config, SHA_NEW)
    assert _service_image(aws, "api")["app"] == f"{IMAGE}:{SHA_OLD}"
    assert aws.ssm.get_parameter(Name=config.release_parameter)["Parameter"]["Value"] == SHA_OLD
    assert any("không đọc được log" in line for line in lines)  # log group chưa có trong moto: vẫn báo lỗi chính


def test_circuit_breaker_rollback_fails_the_deploy(world):
    aws, config, _ = world
    aws.ecs.rolled_back = {"worker"}
    with pytest.raises(ReleaseError, match="Service worker không lên được.*circuit breaker"):
        aws_release.deploy(aws, config, SHA_NEW, migrate=False)
    assert aws.ssm.get_parameter(Name=config.release_parameter)["Parameter"]["Value"] == SHA_OLD


def test_rollback_redeploys_the_previous_release_without_migrations(world, web_dir):
    aws, config, _ = world
    aws_release.deploy(aws, config, SHA_NEW, web_dir=web_dir)
    runs_before = len(aws.ecs.runs)
    assert aws_release.rollback(aws, config) == SHA_OLD
    assert len(aws.ecs.runs) == runs_before  # không migrate
    assert _service_image(aws, "api")["app"] == f"{IMAGE}:{SHA_OLD}"
    assert aws.ssm.get_parameter(Name=config.release_parameter)["Parameter"]["Value"] == SHA_OLD
    assert aws.kvs.get("release") == SHA_OLD

    # Bản không có web trên bucket: backend quay lui, web giữ nguyên.
    assert aws_release.rollback(aws, config, to=SHA_OLDEST) == SHA_OLDEST
    assert _service_image(aws, "worker")["app"] == f"{IMAGE}:{SHA_OLDEST}" and aws.kvs.get("release") == SHA_OLD


def test_rollback_needs_an_earlier_release(world):
    aws, config, _ = world
    aws.ssm.delete_parameter(Name=config.release_parameter)
    aws.ssm.put_parameter(Name=config.release_parameter, Value=SHA_OLD, Type="String")
    with pytest.raises(ReleaseError, match="Không có bản trước"):
        aws_release.rollback(aws, config)


def test_smoke_retries_until_api_ready_and_page_served():
    answers = iter([(503, "application/json", '{"status":"not_ready"}'), (200, "text/html", "<html>"),
                    (200, "application/json", '{"status":"ready"}'), (200, "text/html", '<div id="root"></div>')])
    waits: list[float] = []
    aws_release.smoke("https://app.test", get=lambda url: next(answers), sleep=waits.append, out=lambda _: None)
    assert waits == [10]
    with pytest.raises(ReleaseError, match="ready=503"):
        aws_release.smoke("https://app.test", attempts=2, get=lambda url: (503, "", "x"), sleep=lambda _: None)


def _source_instance(aws, config):
    """Instance gốc cùng subnet group, parameter group và security group thật trong moto; trả (instance, config)."""
    ec2 = boto3.client("ec2", region_name=REGION)
    vpc = ec2.create_vpc(CidrBlock="10.0.0.0/16")["Vpc"]["VpcId"]
    subnets = [ec2.create_subnet(VpcId=vpc, CidrBlock=f"10.0.{index}.0/24", AvailabilityZone=f"{REGION}{zone}")
               ["Subnet"]["SubnetId"] for index, zone in enumerate("ab")]
    group = ec2.create_security_group(GroupName="db", Description="db", VpcId=vpc)["GroupId"]
    aws.rds.create_db_subnet_group(DBSubnetGroupName=ENV["DB_SUBNET_GROUP"], DBSubnetGroupDescription="db",
                                   SubnetIds=subnets)
    aws.rds.create_db_parameter_group(DBParameterGroupName=ENV["DB_PARAMETER_GROUP"],
                                      DBParameterGroupFamily="postgres17", Description="db")
    aws.rds.create_db_instance(DBInstanceIdentifier=ENV["DB_INSTANCE"], DBInstanceClass="db.t4g.medium",
                               Engine="postgres", MasterUsername="cai_master", MasterUserPassword="not-a-real-pass",
                               AllocatedStorage=20, BackupRetentionPeriod=7, DBSubnetGroupName=ENV["DB_SUBNET_GROUP"])
    source = aws.rds.describe_db_instances(DBInstanceIdentifier=ENV["DB_INSTANCE"])["DBInstances"][0]
    return source, replace(config, db_security_group=group)


def test_restore_drill_measures_rpo_and_rto_then_deletes_the_instance(world):
    aws, config, _ = world
    source, config = _source_instance(aws, config)
    aws.now = lambda: source["LatestRestorableTime"] + timedelta(seconds=150)
    ticks = iter([0.0, 0.0, 1900.0])
    aws.clock = lambda: next(ticks)
    report = aws_release.restore_drill(aws, config)

    assert report.ok and report.rpo_seconds == pytest.approx(150, abs=5) and report.rto_seconds == 1900
    assert report.drill_instance.startswith("cai-staging-drill-")
    smoke_run = aws.ecs.runs[-1]
    command = smoke_run["overrides"]["containerOverrides"][0]["command"]
    assert command[:3] == ["python", "-m", "scripts.restore_smoke"] and command[3] == "--host"
    assert report.drill_instance in command[4] and smoke_run["startedBy"] == "restore-drill"
    remaining = [db["DBInstanceIdentifier"] for db in aws.rds.describe_db_instances()["DBInstances"]]
    assert remaining == [config.db_instance]
    assert "ĐẠT" in report.markdown() and report.as_dict()["ok"] is True


def test_restore_drill_reports_failure_and_still_cleans_up(world):
    aws, config, _ = world
    source, config = _source_instance(aws, config)
    aws.now = lambda: source["LatestRestorableTime"] + timedelta(seconds=30)
    aws.ecs.exit_codes = [1]
    report = aws_release.restore_drill(aws, config)
    assert not report.ok and "mã 1" in report.error and report.rto_seconds is None
    assert [db["DBInstanceIdentifier"] for db in aws.rds.describe_db_instances()["DBInstances"]] == [config.db_instance]
    assert "KHÔNG ĐẠT" in report.markdown()


def test_restore_drill_reports_an_aws_refusal(world):
    aws, config, _ = world
    _source_instance(aws, config)
    report = aws_release.restore_drill(aws, replace(config, db_subnet_group="missing"))
    assert not report.ok and report.error == "AWS từ chối: DBSubnetGroupNotFoundFault"


def test_cli_key_value_store_puts_with_the_current_etag():
    calls: list[list[str]] = []

    def run(args, **_):
        calls.append(args)
        if args[2] == "describe-key-value-store":
            return subprocess.CompletedProcess(args, 0, json.dumps({"ETag": "E1"}), "")
        if args[2] == "get-key":
            return subprocess.CompletedProcess(args, 254, "", "An error occurred (ResourceNotFoundException)")
        return subprocess.CompletedProcess(args, 0, "{}", "")

    store = CliKeyValueStore("arn:kvs", run=run)
    assert store.get("release") is None
    store.put("release", SHA_NEW)
    assert calls[-1][:7] == ["aws", "cloudfront-keyvaluestore", "put-key", "--key", "release", "--value", SHA_NEW]
    assert calls[-1][7:9] == ["--if-match", "E1"]


def test_cli_run_task_passes_a_command_override(world, monkeypatch):
    aws, _, _ = world
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(aws_release.Aws, "connect", classmethod(lambda cls, config: aws))
    assert aws_release.main(["run-task", "admin", "--", "python", "-m", "mailer", "stats"]) == 0
    assert aws_release.main(["run-task", "admin"]) == 0
    with_override, default = aws.ecs.runs
    assert with_override["overrides"] == {"containerOverrides": [{"name": "app",
                                                                   "command": ["python", "-m", "mailer", "stats"]}]}
    assert default["overrides"] == {}
