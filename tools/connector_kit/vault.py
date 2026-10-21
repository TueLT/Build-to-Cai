"""Kho token của connector (Spec 130 §2, ADR 024 D1): credential chỉ nằm phía MCP server, không bao giờ đi qua cAI.

Ba backend cùng giao diện `TokenVault` (`get`/`put`/`delete`/`keys(prefix)`), giá trị là dict JSON:

- `MemoryVault`: trong bộ nhớ process (chế độ fake, test).
- `FileVault`: một file mã hóa Fernet (AES-128-CBC + HMAC-SHA256), ghi nguyên tử; local/dev. Khóa sai hoặc file hỏng →
  lỗi lúc khởi động, không in nội dung.
- `SecretsManagerVault`: AWS Secrets Manager, **một secret cho mỗi tài khoản** (`<prefix><namespace>/<key>`), mã hóa bằng
  KMS key của deployment (`kms_key_id`, mặc định key AWS-managed), gắn tag `cai:namespace`. Xóa = xóa ngay không chờ
  (token đã thu hồi; không giữ bản sao). Đọc có cache ngắn trong process để không gọi AWS mỗi lần làm mới token.

Key là chuỗi do `accounts.account_path` dựng (`<product>/<org>[/u/<subject>]/a/<account>`), chỉ gồm `[a-z0-9_.@/+=-]`
nên hợp lệ làm tên secret. `vault_from_env` chọn backend theo env (`CAI_CONNECTOR_VAULT=memory|file|aws`).
"""

import json
import os
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from connector_kit.errors import OAuthFlowError

KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_.@/+=-]{0,400}$")
VAULT_ENV = "CAI_CONNECTOR_VAULT"
VAULT_PREFIX_ENV = "CAI_CONNECTOR_VAULT_PREFIX"
VAULT_KMS_ENV = "CAI_CONNECTOR_VAULT_KMS_KEY_ID"
VAULT_REGION_ENV = "AWS_REGION"
DEFAULT_PREFIX = "cai/local/connectors/"
# Cache đọc của Secrets Manager (giây): token làm mới vài lần mỗi giờ; cache ngắn giữ chi phí API thấp mà vẫn thấy
# thay đổi của replica khác nhanh.
SECRETS_CACHE_SECONDS = 30.0
MAX_RECORD_BYTES = 60_000  # dưới trần 64 KB của một secret


def check_key(key: str) -> str:
    if not KEY_RE.match(key) or "//" in key or key.endswith("/"):
        raise ValueError("key kho token không hợp lệ")
    return key


class TokenVault(Protocol):
    def get(self, key: str) -> dict[str, Any] | None: ...

    def put(self, key: str, record: dict[str, Any]) -> None: ...

    def delete(self, key: str) -> None: ...

    def keys(self, prefix: str = "") -> tuple[str, ...]: ...


class MemoryVault:
    """Token trong bộ nhớ process (fake, test)."""

    def __init__(self) -> None:
        self._data: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            record = self._data.get(check_key(key))
            return json.loads(json.dumps(record)) if record is not None else None

    def put(self, key: str, record: dict[str, Any]) -> None:
        with self._lock:
            self._data[check_key(key)] = json.loads(json.dumps(record))

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(check_key(key), None)

    def keys(self, prefix: str = "") -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(key for key in self._data if key.startswith(prefix)))


class FileVault:
    """Mọi bản ghi trong một file mã hóa Fernet; khóa (`Fernet.generate_key()`) đọc từ env của server."""

    def __init__(self, path: Path, key: str) -> None:
        from cryptography.fernet import Fernet, InvalidToken

        try:
            self._fernet = Fernet(key.encode("ascii"))
        except (ValueError, UnicodeEncodeError):
            raise OAuthFlowError("store_key_invalid") from None
        self._invalid = InvalidToken
        self._path = path
        self._lock = threading.Lock()
        self._data = self._load()

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self._path.exists():
            return {}
        try:
            data = json.loads(self._fernet.decrypt(self._path.read_bytes()).decode("utf-8"))
        except (self._invalid, ValueError, OSError):
            raise OAuthFlowError("store_unreadable") from None
        if not isinstance(data, dict):
            raise OAuthFlowError("store_unreadable")
        return data

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(self._path.suffix + ".tmp")
        temporary.write_bytes(self._fernet.encrypt(json.dumps(self._data, sort_keys=True).encode("utf-8")))
        os.chmod(temporary, 0o600)
        os.replace(temporary, self._path)

    def get(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            record = self._data.get(check_key(key))
            return json.loads(json.dumps(record)) if record is not None else None

    def put(self, key: str, record: dict[str, Any]) -> None:
        with self._lock:
            self._data[check_key(key)] = json.loads(json.dumps(record))
            self._save()

    def delete(self, key: str) -> None:
        with self._lock:
            if self._data.pop(check_key(key), None) is not None:
                self._save()

    def keys(self, prefix: str = "") -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(key for key in self._data if key.startswith(prefix)))


class SecretsManagerVault:
    """Một secret AWS Secrets Manager cho mỗi tài khoản. `client` là boto3 client `secretsmanager` (test truyền client
    của moto). Lỗi AWS → `OAuthFlowError("vault_unavailable")` (không chứa nội dung secret)."""

    def __init__(self, client: Any, *, prefix: str, namespace: str, kms_key_id: str | None = None,
                 cache_seconds: float = SECRETS_CACHE_SECONDS, clock: Callable[[], float] = time.monotonic) -> None:
        if not prefix.endswith("/") or not KEY_RE.match(prefix.rstrip("/")):
            raise ValueError("prefix kho Secrets Manager phải kết thúc bằng '/' và chỉ gồm ký tự hợp lệ")
        if not re.match(r"^[a-z][a-z0-9-]{0,40}$", namespace):
            raise ValueError("namespace kho Secrets Manager không hợp lệ")
        self._client = client
        self._base = f"{prefix}{namespace}/"
        self._namespace = namespace
        self._kms = kms_key_id
        self._ttl = cache_seconds
        self._clock = clock
        self._cache: dict[str, tuple[float, dict[str, Any] | None]] = {}
        self._lock = threading.Lock()

    def _name(self, key: str) -> str:
        return self._base + check_key(key)

    def _errors(self) -> tuple[type[BaseException], ...]:
        from botocore.exceptions import BotoCoreError, ClientError

        return BotoCoreError, ClientError

    @staticmethod
    def _code(error: BaseException) -> str:
        response = getattr(error, "response", None) or {}
        return str((response.get("Error") or {}).get("Code", ""))

    def get(self, key: str) -> dict[str, Any] | None:
        name = self._name(key)
        now = self._clock()
        with self._lock:
            cached = self._cache.get(name)
        if cached is not None and cached[0] > now:
            return json.loads(json.dumps(cached[1])) if cached[1] is not None else None
        try:
            raw = self._client.get_secret_value(SecretId=name)["SecretString"]
            record = json.loads(raw)
        except self._errors() as error:
            if self._code(error) == "ResourceNotFoundException":
                record = None
            else:
                raise OAuthFlowError("vault_unavailable") from None
        except (KeyError, ValueError):
            raise OAuthFlowError("vault_unavailable") from None
        with self._lock:
            self._cache[name] = (now + self._ttl, record)
        return json.loads(json.dumps(record)) if record is not None else None

    def put(self, key: str, record: dict[str, Any]) -> None:
        name = self._name(key)
        body = json.dumps(record, sort_keys=True)
        if len(body.encode("utf-8")) > MAX_RECORD_BYTES:
            raise OAuthFlowError("vault_record_too_large")
        try:
            try:
                self._client.put_secret_value(SecretId=name, SecretString=body)
            except self._errors() as error:
                if self._code(error) != "ResourceNotFoundException":
                    raise
                extra = {"KmsKeyId": self._kms} if self._kms else {}
                self._client.create_secret(Name=name, SecretString=body,
                                           Description="cAI connector credential (MCP server)",
                                           Tags=[{"Key": "cai:namespace", "Value": self._namespace}], **extra)
        except self._errors():
            raise OAuthFlowError("vault_unavailable") from None
        with self._lock:
            self._cache[name] = (self._clock() + self._ttl, json.loads(body))

    def delete(self, key: str) -> None:
        name = self._name(key)
        try:
            self._client.delete_secret(SecretId=name, ForceDeleteWithoutRecovery=True)
        except self._errors() as error:
            if self._code(error) != "ResourceNotFoundException":
                raise OAuthFlowError("vault_unavailable") from None
        with self._lock:
            self._cache[name] = (self._clock() + self._ttl, None)

    def keys(self, prefix: str = "") -> tuple[str, ...]:
        wanted = self._base + prefix
        found: list[str] = []
        token: str | None = None
        try:
            while True:
                page = self._client.list_secrets(Filters=[{"Key": "name", "Values": [wanted]}], MaxResults=100,
                                                 **({"NextToken": token} if token else {}))
                for item in page.get("SecretList", []):
                    name = str(item.get("Name", ""))
                    # Bộ lọc `name` của AWS khớp tiền tố theo từ; kiểm lại tiền tố chính xác và bỏ secret chờ xóa.
                    if name.startswith(wanted) and not item.get("DeletedDate"):
                        found.append(name[len(self._base):])
                token = page.get("NextToken")
                if not token:
                    break
        except self._errors():
            raise OAuthFlowError("vault_unavailable") from None
        with self._lock:
            hidden = {name[len(self._base):] for name, (_, value) in self._cache.items()
                      if value is None and name.startswith(wanted)}
        return tuple(sorted(set(found) - hidden))


def vault_from_env(namespace: str, *, file_env: str, key_env: str, default_file: Path,
                   repo_root: Path) -> TokenVault:
    """Backend theo `CAI_CONNECTOR_VAULT` (mặc định `file`): `file` dùng `file_env` (đường dẫn, tương đối tính từ gốc
    repo) + `key_env` (khóa Fernet); `aws` dùng `CAI_CONNECTOR_VAULT_PREFIX`, `CAI_CONNECTOR_VAULT_KMS_KEY_ID`,
    `AWS_REGION` và credential AWS chuẩn của task (IAM role); `memory` chỉ cho test."""
    kind = os.environ.get(VAULT_ENV, "file").strip().lower() or "file"
    if kind == "memory":
        return MemoryVault()
    if kind == "aws":
        import boto3

        region = os.environ.get(VAULT_REGION_ENV, "").strip() or None
        prefix = os.environ.get(VAULT_PREFIX_ENV, "").strip() or DEFAULT_PREFIX
        client = boto3.client("secretsmanager", region_name=region)
        return SecretsManagerVault(client, prefix=prefix, namespace=namespace,
                                   kms_key_id=os.environ.get(VAULT_KMS_ENV, "").strip() or None)
    if kind != "file":
        raise SystemExit(f"{VAULT_ENV} phải là file, aws hoặc memory")
    key = os.environ.get(key_env, "").strip()
    if not key:
        raise SystemExit(f"Thiếu {key_env} (khóa Fernet của kho token; tạo bằng `python -c \"from cryptography.fernet "
                         "import Fernet; print(Fernet.generate_key().decode())\"`)")
    raw = os.environ.get(file_env, "").strip()
    path = Path(raw) if raw else default_file
    path = path if path.is_absolute() else repo_root / path
    try:
        return FileVault(path, key)
    except OAuthFlowError as error:
        hint = {"store_key_invalid": f"{key_env} không phải khóa Fernet hợp lệ",
                "store_unreadable": f"không giải mã được {path.name} bằng {key_env} (sai khóa hoặc file hỏng)"}
        raise SystemExit(hint.get(error.code, error.code)) from None
