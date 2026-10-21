"""Nạp secret từ AWS Secrets Manager vào môi trường (Spec 101 §2) trên Secrets Manager giả lập (moto): không cấu hình
thì không làm gì, biến đặt sẵn thắng, khóa sai bị bỏ, lỗi không lộ giá trị, wrapper `python -m runtime_secrets` exec
lệnh với biến đã nạp."""

import json
import os
import subprocess
import sys
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

import runtime_secrets
from runtime_secrets import SecretsError, fetch_aws, load_into

BACKEND = Path(__file__).resolve().parents[2]


@pytest.fixture
def secrets(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-southeast-1")
    with mock_aws():
        yield boto3.client("secretsmanager", region_name="ap-southeast-1")


def test_no_source_is_a_no_op():
    environ = {"PATH": "/bin"}
    assert load_into(environ, fetch=lambda ids: pytest.fail("không được gọi AWS")) == []
    assert environ == {"PATH": "/bin"}


def test_loads_json_map_and_explicit_environment_wins(secrets):
    app = secrets.create_secret(Name="cai-test/app", SecretString=json.dumps({
        "OPENAI_API_KEY": "sk-live-value", "CAI_SESSION_SECRET": "s3cr3t", "CAI_PORT": 8000, "CAI_FLAG": True,
        "lowercase": "skip", "BAD-KEY": "skip", "NESTED": {"x": 1},
    }))["ARN"]
    extra = secrets.create_secret(Name="cai-test/extra", SecretString=json.dumps({
        "OPENAI_API_KEY": "second-wins-not", "CAI_EXTRA": "e"}))["ARN"]
    environ = {"CAI_SECRETS_SOURCE": "aws-secretsmanager", "CAI_SECRETS_IDS": f"{app}, {extra}",
               "CAI_SESSION_SECRET": "from-task-definition"}
    warnings = []
    applied = load_into(environ, fetch=lambda ids: fetch_aws(ids, client=secrets), warn=warnings.append)
    assert sorted(applied) == ["CAI_EXTRA", "CAI_FLAG", "CAI_PORT", "OPENAI_API_KEY"]
    assert environ["OPENAI_API_KEY"] == "sk-live-value" and environ["CAI_PORT"] == "8000"
    assert environ["CAI_FLAG"] == "true" and environ["CAI_EXTRA"] == "e"
    assert environ["CAI_SESSION_SECRET"] == "from-task-definition"
    assert "lowercase" not in environ and "BAD-KEY" not in environ and "NESTED" not in environ
    # Cảnh báo chỉ nêu tên khóa, không bao giờ nêu giá trị.
    assert any("CAI_SESSION_SECRET" in line for line in warnings)
    assert any("OPENAI_API_KEY" in line for line in warnings)
    assert not any("s3cr3t" in line or "sk-live" in line or "second-wins" in line for line in warnings)


@pytest.mark.parametrize("payload", ["not json", json.dumps(["A", "B"])])
def test_invalid_payload_fails_closed_without_echoing(secrets, payload):
    arn = secrets.create_secret(Name="cai-test/bad", SecretString=payload)["ARN"]
    environ = {"CAI_SECRETS_SOURCE": "aws-secretsmanager", "CAI_SECRETS_IDS": arn}
    with pytest.raises(SecretsError) as error:
        load_into(environ, fetch=lambda ids: fetch_aws(ids, client=secrets))
    assert payload not in str(error.value)


def test_missing_secret_and_bad_configuration(secrets):
    with pytest.raises(SecretsError, match="ResourceNotFoundException"):
        load_into({"CAI_SECRETS_SOURCE": "aws-secretsmanager", "CAI_SECRETS_IDS": "cai-test/missing"},
                  fetch=lambda ids: fetch_aws(ids, client=secrets))
    with pytest.raises(SecretsError, match="CAI_SECRETS_IDS"):
        load_into({"CAI_SECRETS_SOURCE": "aws-secretsmanager", "CAI_SECRETS_IDS": " , "})
    with pytest.raises(SecretsError, match="aws-secretsmanager"):
        load_into({"CAI_SECRETS_SOURCE": "vault"})


def test_wrapper_execs_command_with_loaded_environment(tmp_path):
    """`python -m runtime_secrets` trong process riêng: không cấu hình nguồn thì exec lệnh nguyên vẹn; nguồn sai thì
    thoát mã 1 trước khi chạy lệnh."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("CAI_SECRETS")}
    env["PYTHONPATH"] = str(BACKEND)
    marker = tmp_path / "ran"
    command = [sys.executable, "-m", "runtime_secrets", sys.executable, "-c",
               f"import pathlib; pathlib.Path({str(marker)!r}).write_text('ok')"]
    assert subprocess.run(command, env=env, cwd=tmp_path, timeout=60).returncode == 0
    assert marker.read_text() == "ok"
    marker.unlink()
    bad = subprocess.run(command, env={**env, "CAI_SECRETS_SOURCE": "vault"}, cwd=tmp_path, timeout=60,
                         capture_output=True, text=True)
    assert bad.returncode == 1 and "runtime_secrets" in bad.stderr and not marker.exists()
    usage = subprocess.run([sys.executable, "-m", "runtime_secrets"], env=env, cwd=tmp_path, timeout=60)
    assert usage.returncode == 2


def test_main_reports_unknown_command(monkeypatch, capsys):
    monkeypatch.delenv("CAI_SECRETS_SOURCE", raising=False)
    assert runtime_secrets.main(["/nonexistent/cai-command"]) == 127
    assert "không chạy được" in capsys.readouterr().err
