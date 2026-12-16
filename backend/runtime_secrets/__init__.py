"""Nạp secret của deployment vào biến môi trường trước khi process chính chạy (Spec 101 §2).

Bật bằng `CAI_SECRETS_SOURCE=aws-secretsmanager` và `CAI_SECRETS_IDS` (ARN/tên secret, cách nhau dấu phẩy). Mỗi secret
là một JSON object `{"TÊN_BIẾN": "giá trị"}`. Không đặt `CAI_SECRETS_SOURCE` thì không làm gì: local/test chạy như cũ
(uv nạp `.env`).

- Tên biến phải khớp `^[A-Z][A-Z0-9_]*$`; giá trị là chuỗi, số hoặc boolean (đổi thành chuỗi). Khóa khác bị bỏ qua.
- Biến đã có trong môi trường (đặt rõ ở task definition) thắng; chỉ ghi cảnh báo nêu **tên** khóa, không bao giờ ghi giá
  trị.
- Secret thiếu, không đọc được hoặc không phải JSON object → lỗi, process không khởi động (fail closed).

Dùng làm entrypoint của image: `python -m runtime_secrets <lệnh...>` nạp secret rồi `exec` lệnh.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, MutableMapping

SOURCE_ENV = "CAI_SECRETS_SOURCE"
IDS_ENV = "CAI_SECRETS_IDS"
AWS_SOURCE = "aws-secretsmanager"
_KEY = re.compile(r"^[A-Z][A-Z0-9_]*$")


class SecretsError(RuntimeError):
    """Không nạp được secret; thông điệp không chứa giá trị secret."""


def _secret_ids(raw: str) -> list[str]:
    return [part.strip() for part in raw.split(",") if part.strip()]


def _parse(secret_id: str, payload: str) -> dict[str, str]:
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        raise SecretsError(f"secret {secret_id} không phải JSON") from None
    if not isinstance(data, dict):
        raise SecretsError(f"secret {secret_id} phải là JSON object {{\"TÊN_BIẾN\": \"giá trị\"}}")
    values: dict[str, str] = {}
    for key, value in data.items():
        if not isinstance(key, str) or not _KEY.match(key):
            continue
        if isinstance(value, bool):
            values[key] = "true" if value else "false"
        elif isinstance(value, (str, int, float)):
            values[key] = str(value)
    return values


def fetch_aws(secret_ids: Iterable[str], *, client=None) -> list[tuple[str, dict[str, str]]]:
    """Đọc từng secret từ AWS Secrets Manager (role của task); trả (id, biến) theo thứ tự khai."""
    if client is None:
        import boto3

        client = boto3.client("secretsmanager")
    from botocore.exceptions import BotoCoreError, ClientError

    loaded = []
    for secret_id in secret_ids:
        try:
            response = client.get_secret_value(SecretId=secret_id)
        except ClientError as error:
            code = error.response.get("Error", {}).get("Code", "lỗi")
            raise SecretsError(f"không đọc được secret {secret_id}: {code}") from None
        except BotoCoreError as error:
            raise SecretsError(f"không đọc được secret {secret_id}: {type(error).__name__}") from None
        payload = response.get("SecretString")
        if payload is None:
            raise SecretsError(f"secret {secret_id} không có SecretString")
        loaded.append((secret_id, _parse(secret_id, payload)))
    return loaded


def load_into(environ: MutableMapping[str, str], *, fetch: Callable[[list[str]], list] | None = None,
              warn: Callable[[str], None] | None = None) -> list[str]:
    """Nạp secret vào `environ` theo cấu hình trong chính `environ`; trả tên các biến đã đặt."""
    source = environ.get(SOURCE_ENV, "").strip()
    if not source:
        return []
    if source != AWS_SOURCE:
        raise SecretsError(f"{SOURCE_ENV} chỉ nhận {AWS_SOURCE}")
    ids = _secret_ids(environ.get(IDS_ENV, ""))
    if not ids:
        raise SecretsError(f"{SOURCE_ENV}={AWS_SOURCE} cần {IDS_ENV}")
    warn = warn or (lambda message: print(f"runtime_secrets: {message}", file=sys.stderr))
    applied: list[str] = []
    seen: set[str] = set()
    for secret_id, values in (fetch or fetch_aws)(ids):
        for key, value in values.items():
            if key in seen:
                warn(f"{key} có trong nhiều secret; giữ giá trị của secret khai trước")
                continue
            seen.add(key)
            if key in environ:
                warn(f"{key} đã đặt trong môi trường, bỏ qua giá trị từ secret")
                continue
            environ[key] = value
            applied.append(key)
    return applied


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("cách dùng: python -m runtime_secrets <lệnh> [tham số...]", file=sys.stderr)
        return 2
    try:
        applied = load_into(os.environ)
    except SecretsError as error:
        print(f"runtime_secrets: {error}", file=sys.stderr)
        return 1
    if applied:
        print(f"runtime_secrets: đã nạp {len(applied)} biến từ Secrets Manager", file=sys.stderr)
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        if os.name == "nt":
            # Windows không có exec(2); `os.execvp` dựng lại command line và có thể
            # làm vỡ đối số chứa khoảng trắng như payload của `python -c`.
            return subprocess.run(args, env=os.environ, check=False).returncode
        os.execvp(args[0], args)
    except OSError as error:
        print(f"runtime_secrets: không chạy được {args[0]}: {error.strerror}", file=sys.stderr)
        return 127
    return 0  # không tới: execvp thay process
