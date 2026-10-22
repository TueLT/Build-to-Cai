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


@pytest.fixture(autouse=True)
def host_aws_config(tmp_path, monkeypatch):
    """Không đọc ~/.aws của máy chạy test. Giống máy owner: profile mặc định ở us-east-1, không đặt AWS_REGION."""
    config = tmp_path / "aws-config"
    config.write_text("[default]\nregion = us-east-1\n")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(config))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "aws-credentials"))
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    for name in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE", "AWS_REGION"):
        monkeypatch.delenv(name, raising=False)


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


# --- Build từ máy owner, cấu hình từ SSM, web từ image ---

ACCOUNT_REGISTRY = f"123456789012.dkr.ecr.{REGION}.amazonaws.com"


GIT_TEST_CONFIG = ("-c", "user.name=t", "-c", "user.email=t@example.test", "-c", "commit.gpgsign=false")


def _git(cwd, *args):
    return subprocess.run(["git", *GIT_TEST_CONFIG, *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture
def source_repo(tmp_path):
    """Repo có remote `origin` (bare) với một commit trên main, cộng file chưa commit và file gitignore như máy owner
    vừa chạy app local."""
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    subprocess.run(["git", "init", "--quiet", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "init", "--quiet", "-b", "main", str(work)], check=True)
    (work / "backend").mkdir()
    (work / "Dockerfile.backend").write_text("FROM scratch\n")
    (work / "Dockerfile.web-bundle").write_text("FROM scratch\n")
    (work / "backend" / "app.py").write_text("COMMITTED = True\n")
    (work / ".gitignore").write_text("var/\n.env\n")
    _git(work, "add", "-A")
    _git(work, "commit", "--quiet", "-m", "base")
    _git(work, "remote", "add", "origin", str(origin))
    _git(work, "push", "--quiet", "origin", "main")
    (work / "backend" / "app.py").write_text("COMMITTED = False\n")
    (work / "backend" / "var" / "data").mkdir(parents=True)
    (work / "backend" / "var" / "data" / "customer.pdf").write_text("private")
    (work / ".env").write_text("CAI_SESSION_SECRET=local")
    (work / "notes.txt").write_text("draft")
    return work


class FakeDocker:
    """`docker` giả: build ghi lại context (danh sách file và nội dung app.py lúc build) rồi đẩy manifest lên ECR của
    moto; lệnh khác (git) chạy thật."""

    def __init__(self, ecr, fail=None):
        self.ecr = ecr
        self.fail = fail
        self.calls: list[tuple[list[str], dict]] = []
        self.contexts: dict[str, dict] = {}

    def __call__(self, args, **kwargs):
        if args[0] != "docker":
            check = kwargs.pop("check", False)
            return subprocess.run(args, check=check, **kwargs)
        self.calls.append((args, kwargs))
        if args[1:3] == ["buildx", "build"]:
            context = aws_release.Path(args[-1])
            repository, tag = args[args.index("--tag") + 1].split("/", 1)[1].rsplit(":", 1)
            files = sorted(path.relative_to(context).as_posix() for path in context.rglob("*") if path.is_file())
            self.contexts[repository.split("/")[-1]] = {"files": files,
                                                         "app": (context / "backend" / "app.py").read_text().strip()}
            if repository.endswith(f"/{self.fail}"):
                return subprocess.CompletedProcess(args, 1, "", "")
            manifest = {"schemaVersion": 2, "mediaType": "application/vnd.docker.distribution.manifest.v2+json",
                        "config": {"digest": "sha256:" + "d" * 64, "size": 1, "mediaType": "application/json"},
                        "layers": []}
            self.ecr.put_image(repositoryName=repository, imageManifest=json.dumps(manifest), imageTag=tag)
        return subprocess.CompletedProcess(args, 0, "", "")

    def builds(self):
        return {args[args.index("--tag") + 1].split("/")[2].split(":")[0]: args
                for args, _ in self.calls if args[1:3] == ["buildx", "build"]}


@pytest.fixture
def registry():
    with mock_aws():
        ecr = boto3.client("ecr", region_name=REGION)
        for name in ("backend", "web", "desktop"):
            ecr.create_repository(repositoryName=f"cai/{name}")
        yield ecr


def test_build_pushes_main_head_from_the_committed_tree_only(source_repo, registry):
    docker = FakeDocker(registry)
    lines: list[str] = []
    head = _git(source_repo, "rev-parse", "origin/main")
    assert aws_release.build_images(registry, prefix="cai", run=docker, out=lines.append, cwd=source_repo) == head

    builds = docker.builds()
    assert set(builds) == {"backend", "web"}
    backend, web = builds["backend"], builds["web"]
    assert backend[backend.index("--tag") + 1] == f"{ACCOUNT_REGISTRY}/cai/backend:{head}"
    assert backend[backend.index("--platform") + 1] == "linux/arm64"
    assert {"--push", "--provenance=false", "--sbom=false"} <= set(backend)
    assert "--platform" not in web and web[web.index("--build-arg") + 1] == f"CAI_BUILD_SHA={head}"
    # Context là commit: không có file chưa commit, .env, file người dùng; app.py là bản đã commit.
    assert docker.contexts["backend"] == {"files": [".gitignore", "Dockerfile.backend", "Dockerfile.web-bundle",
                                                    "backend/app.py"], "app": "COMMITTED = True"}
    # Mật khẩu ECR chỉ đi qua stdin của `docker login`, không nằm trên dòng lệnh nào.
    password = next(kwargs["input"] for args, kwargs in docker.calls if args[1] == "login")
    assert password and not any(password in part for args, _ in docker.calls for part in args)
    assert any("desktop: commit chưa có" in line for line in lines)
    for name in ("backend", "web"):
        registry.describe_images(repositoryName=f"cai/{name}", imageIds=[{"imageTag": head}])


def test_build_skips_images_on_ecr_and_adds_desktop_once_it_exists(source_repo, registry):
    (source_repo / "infra" / "computer").mkdir(parents=True)
    (source_repo / "infra" / "computer" / "Dockerfile.desktop").write_text("FROM scratch\n")
    _git(source_repo, "add", "infra")
    _git(source_repo, "commit", "--quiet", "-m", "desktop")
    _git(source_repo, "push", "--quiet", "origin", "main")
    head = _git(source_repo, "rev-parse", "HEAD")
    FakeDocker(registry).ecr.put_image(
        repositoryName="cai/backend", imageTag=head,
        imageManifest=json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.docker.distribution.manifest.v2+json",
                                  "config": {"digest": "sha256:" + "e" * 64, "size": 1,
                                             "mediaType": "application/json"}, "layers": []}))
    docker = FakeDocker(registry)
    aws_release.build_images(registry, prefix="cai", run=docker, out=lambda _: None, cwd=source_repo)
    builds = docker.builds()
    assert set(builds) == {"web", "desktop"}
    assert builds["desktop"][builds["desktop"].index("--platform") + 1] == "linux/arm64"

    again = FakeDocker(registry)
    aws_release.build_images(registry, prefix="cai", run=again, out=lambda _: None, cwd=source_repo)
    assert again.calls == []
    only = FakeDocker(registry)
    older = _git(source_repo, "rev-parse", "HEAD~1")
    aws_release.build_images(registry, prefix="cai", sha=older[:10], only=["web"], run=only, out=lambda _: None,
                             cwd=source_repo)
    web = only.builds()["web"]
    assert set(only.builds()) == {"web"} and web[web.index("--tag") + 1].endswith(f"/cai/web:{older}")


def test_build_refuses_a_commit_that_is_not_on_main(source_repo, registry):
    _git(source_repo, "switch", "--quiet", "-c", "feature")
    _git(source_repo, "commit", "--quiet", "-am", "not merged")
    docker = FakeDocker(registry)
    with pytest.raises(ReleaseError, match="chưa có trên main"):
        aws_release.build_images(registry, prefix="cai", sha="HEAD", run=docker, cwd=source_repo)
    assert docker.calls == []


def test_build_failure_stops_and_reports_the_image(source_repo, registry):
    with pytest.raises(ReleaseError, match="Build backend lỗi"):
        aws_release.build_images(registry, prefix="cai", run=FakeDocker(registry, fail="backend"), out=lambda _: None,
                                 cwd=source_repo)


def test_build_needs_the_shared_stack_repositories(source_repo):
    with mock_aws():
        ecr = boto3.client("ecr", region_name=REGION)
        with pytest.raises(ReleaseError, match="Chưa có repository ECR cai/backend"):
            aws_release.build_images(ecr, prefix="cai", run=FakeDocker(ecr), cwd=source_repo)


def test_config_from_the_ssm_parameter_terraform_writes():
    with mock_aws():
        ssm = boto3.client("ssm", region_name=REGION)
        with pytest.raises(ReleaseError, match="chưa dựng"):
            aws_release.load_config("production", ssm=ssm)
        ssm.put_parameter(Name="/cai-production/deploy-config", Type="String",
                          Value=json.dumps({**ENV, "WEB_IMAGE": f"{ACCOUNT_REGISTRY}/cai/web", "CLOUDFRONT_ID": "E1"}))
        config = aws_release.load_config("production", ssm=ssm)
    assert config.cluster == "cai-staging" and config.web_image == f"{ACCOUNT_REGISTRY}/cai/web"
    assert ReleaseConfig.from_env(ENV).web_image == ""


def test_region_is_cai_region_not_the_profile_default(monkeypatch):
    # Profile và AWS_DEFAULT_REGION của máy ở us-east-1 (fixture host_aws_config) không kéo lệnh sang region khác.
    assert aws_release.default_region() == "ap-southeast-1"
    monkeypatch.setenv("AWS_REGION", "eu-west-1")
    assert aws_release.default_region() == "eu-west-1"


def test_fetch_web_copies_the_bundle_and_removes_the_container(tmp_path, registry):
    calls: list[list[str]] = []

    def run(args, **_):
        calls.append(args)
        if args[1] == "create":
            return subprocess.CompletedProcess(args, 0, "c0ffee\n", "")
        if args[1] == "cp":
            (aws_release.Path(args[3]) / "index.html").write_text("<div id=root></div>")
        return subprocess.CompletedProcess(args, 0, "", "")

    image = f"{ACCOUNT_REGISTRY}/cai/web"
    assert aws_release.fetch_web(registry, image, SHA_NEW, tmp_path, run=run) == tmp_path
    assert [args[1] for args in calls] == ["login", "pull", "create", "cp", "rm"]
    assert calls[1][-1] == f"{image}:{SHA_NEW}" and calls[3][2] == "c0ffee:/web/." and calls[4][2] == "c0ffee"

    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ReleaseError, match="không có /web/index.html"):
        aws_release.fetch_web(registry, image, SHA_NEW, empty,
                              run=lambda args, **_: subprocess.CompletedProcess(args, 0, "c0ffee", ""))


def test_cli_release_builds_then_deploys_with_the_web_from_its_image(world, monkeypatch):
    aws, _, _ = world
    aws.ssm.put_parameter(Name="/cai-staging/deploy-config", Type="String",
                          Value=json.dumps({**ENV, "WEB_IMAGE": f"{ACCOUNT_REGISTRY}/cai/web"}))
    monkeypatch.setattr(aws_release.Aws, "connect", classmethod(lambda cls, config: aws))
    built: list[dict] = []

    def build_images(ecr, **kwargs):
        built.append(kwargs)
        return SHA_NEW

    def fetch_web(ecr, image, sha, dest, **_):
        (dest / "index.html").write_text('<div id="root"></div>')
        return dest

    monkeypatch.setattr(aws_release, "build_images", build_images)
    monkeypatch.setattr(aws_release, "fetch_web", fetch_web)
    assert aws_release.main(["release", "--env", "staging"]) == 0
    assert built[0]["prefix"] == "cai" and built[0]["sha"] is None
    assert aws.ssm.get_parameter(Name=ENV["RELEASE_PARAMETER"])["Parameter"]["Value"] == SHA_NEW
    assert aws.kvs.get("release") == SHA_NEW
    # Nạp lại secret: deploy lại đúng release đang chạy, không migrate.
    runs = len(aws.ecs.runs)
    assert aws_release.main(["deploy", "--env", "staging", "--sha", "current", "--skip-migrations"]) == 0
    assert len(aws.ecs.runs) == runs and _service_image(aws, "api")["app"] == f"{IMAGE}:{SHA_NEW}"
    # `--env` sau tên task, trước `--`, vẫn là tùy chọn của run-task.
    assert aws_release.main(["run-task", "admin", "--env", "staging", "--", "python", "-m", "mailer", "stats"]) == 0
    assert aws.ecs.runs[-1]["overrides"]["containerOverrides"][0]["command"] == ["python", "-m", "mailer", "stats"]
