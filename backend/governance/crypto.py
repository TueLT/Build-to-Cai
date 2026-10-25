"""Mã hóa phong bì cho secret của org (Spec 121 §2, Spec 170 §4): khóa API riêng của org (BYOK), hồ sơ trình duyệt,
mật khẩu đã lưu và token phiên của máy tính agent.

Mỗi secret có một data key AES-256 riêng: nội dung mã hóa AES-256-GCM bằng data key, data key được bọc bởi khóa chủ.
Ngữ cảnh mã hóa `{cai:org, cai:purpose}` gắn vào cả hai lớp (AAD của GCM và EncryptionContext của KMS), nên bản mã chép
sang org khác hoặc dùng cho mục đích khác không giải mã được.

- `KmsEnvelope`: khóa chủ là KMS key của deployment (`CAI_KMS_KEY_ID`, Terraform `aws_kms_key.envelope`); data key từ
  `GenerateDataKey`, mở bằng `Decrypt` với cùng ngữ cảnh (IAM của task chỉ cho hai lệnh này).
- `LocalEnvelope`: khóa chủ 32 byte trong env (`CAI_LOCAL_ENVELOPE_KEY`, base64) cho máy dev/test; production từ chối,
  trừ khi deployment chọn rõ `CAI_DATA_KEY_PROVIDER=env` (host không có KMS, như Railway, Spec 105 §5: khóa chủ là biến
  bí mật của host, cùng giá trị cho API và worker). Xoay khóa: khóa cũ đặt ở `CAI_LOCAL_ENVELOPE_KEY_PREVIOUS` (base64, cách nhau dấu phẩy) vẫn mở được bản mã cũ (chọn theo
  `key_id` của bản mã); bản mã mới luôn dùng khóa hiện hành. `CAI_ENV=local` không đặt khóa: dùng (và tạo lần đầu, quyền
  0600) file khóa `CAI_LOCAL_ENVELOPE_KEY_FILE` (mặc định `.local/envelope.key` ở gốc repo), để API và worker trên cùng
  máy dev dùng chung một khóa mà không cần cấu hình. KMS tự xoay khóa (bản mã mang id khóa).

`Sealed.to_json()` / `to_bytes()` là dạng lưu (cột JSONB / kho blob); `seal` / `open_sealed` / `seal_text` / `open_text`
dùng envelope của env hiện hành (`default_envelope`). Lỗi không bao giờ chứa nội dung secret hay data key.
"""

import base64
import binascii
import hashlib
import json
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KMS_KEY_ENV = "CAI_KMS_KEY_ID"
# `kms` | `env`; không đặt = KMS khi có `CAI_KMS_KEY_ID`, không thì khóa local (không ở production).
PROVIDER_ENV = "CAI_DATA_KEY_PROVIDER"
PROVIDERS = ("kms", "env")
LOCAL_KEY_ENV = "CAI_LOCAL_ENVELOPE_KEY"
PREVIOUS_KEYS_ENV = "CAI_LOCAL_ENVELOPE_KEY_PREVIOUS"
KEY_FILE_ENV = "CAI_LOCAL_ENVELOPE_KEY_FILE"
DEFAULT_KEY_FILE = Path(__file__).resolve().parents[2] / ".local" / "envelope.key"
CONTEXT_ORG = "cai:org"
CONTEXT_PURPOSE = "cai:purpose"
NONCE_BYTES = 12
_SEALED_VERSION = 1
_BLOB_MAGIC = b"CAIENV1\n"


class CryptoUnavailable(RuntimeError):
    """Deployment chưa cấu hình khóa chủ (KMS hoặc khóa local)."""


class CryptoError(RuntimeError):
    """Không mở được bản mã: sai org/mục đích, bản mã hỏng hoặc khóa chủ khác."""


@dataclass(frozen=True)
class Sealed:
    ciphertext: bytes  # nonce + AES-256-GCM (kèm tag)
    wrapped_key: bytes  # data key đã bọc bằng khóa chủ
    key_id: str  # ARN KMS key, hoặc `local:<vân tay khóa chủ>`

    def to_json(self) -> dict[str, object]:
        """Dạng cột JSONB."""
        return {"v": _SEALED_VERSION, "key_id": self.key_id, "wrapped_key": _b64(self.wrapped_key),
                "ciphertext": _b64(self.ciphertext)}

    @classmethod
    def from_json(cls, data: object) -> "Sealed":
        if not isinstance(data, dict) or data.get("v") != _SEALED_VERSION:
            raise CryptoError("bản mã không hợp lệ")
        try:
            return cls(ciphertext=_unb64(data["ciphertext"]), wrapped_key=_unb64(data["wrapped_key"]),
                       key_id=str(data["key_id"]))
        except (KeyError, TypeError, ValueError, binascii.Error):
            raise CryptoError("bản mã không hợp lệ") from None

    def to_bytes(self) -> bytes:
        """Dạng nhị phân cho kho blob: magic, độ dài header JSON (4 byte), header, ciphertext thô."""
        header = json.dumps({"v": _SEALED_VERSION, "key_id": self.key_id, "wrapped_key": _b64(self.wrapped_key)},
                            separators=(",", ":")).encode()
        return _BLOB_MAGIC + len(header).to_bytes(4, "big") + header + self.ciphertext

    @classmethod
    def from_bytes(cls, raw: bytes) -> "Sealed":
        start = len(_BLOB_MAGIC) + 4
        if not raw.startswith(_BLOB_MAGIC) or len(raw) < start:
            raise CryptoError("bản mã không hợp lệ")
        size = int.from_bytes(raw[len(_BLOB_MAGIC):start], "big")
        try:
            header = json.loads(raw[start:start + size])
        except ValueError:
            raise CryptoError("bản mã không hợp lệ") from None
        if not isinstance(header, dict):
            raise CryptoError("bản mã không hợp lệ")
        return cls.from_json({**header, "ciphertext": _b64(raw[start + size:])})


class Envelope(Protocol):
    def seal(self, plaintext: bytes, *, org_id: str, purpose: str) -> Sealed: ...

    def open(self, sealed: Sealed, *, org_id: str, purpose: str) -> bytes: ...


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _unb64(text: object) -> bytes:
    if not isinstance(text, str):
        raise ValueError("cần chuỗi base64")
    return base64.b64decode(text.encode("ascii"), validate=True)


def encryption_context(org_id: str, purpose: str) -> dict[str, str]:
    if not org_id or not purpose:
        raise ValueError("ngữ cảnh mã hóa cần org và mục đích")
    return {CONTEXT_ORG: org_id, CONTEXT_PURPOSE: purpose}


def _aad(context: Mapping[str, str]) -> bytes:
    return json.dumps(dict(context), sort_keys=True, separators=(",", ":")).encode("utf-8")


def _encrypt(key: bytes, plaintext: bytes, aad: bytes) -> bytes:
    nonce = os.urandom(NONCE_BYTES)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def _decrypt(key: bytes, blob: bytes, aad: bytes) -> bytes:
    try:
        return AESGCM(key).decrypt(blob[:NONCE_BYTES], blob[NONCE_BYTES:], aad)
    except (InvalidTag, ValueError):
        raise CryptoError("không mở được bản mã") from None


class KmsEnvelope:
    """`client` là boto3 client `kms` (test truyền client của moto)."""

    def __init__(self, client: Any, key_id: str) -> None:
        self._client = client
        self._key_id = key_id

    def seal(self, plaintext: bytes, *, org_id: str, purpose: str) -> Sealed:
        context = encryption_context(org_id, purpose)
        response = self._client.generate_data_key(KeyId=self._key_id, KeySpec="AES_256", EncryptionContext=context)
        return Sealed(ciphertext=_encrypt(response["Plaintext"], plaintext, _aad(context)),
                      wrapped_key=response["CiphertextBlob"], key_id=response.get("KeyId") or self._key_id)

    def open(self, sealed: Sealed, *, org_id: str, purpose: str) -> bytes:
        context = encryption_context(org_id, purpose)
        try:
            key = self._client.decrypt(CiphertextBlob=sealed.wrapped_key, EncryptionContext=context,
                                       KeyId=sealed.key_id)["Plaintext"]
        except Exception as exc:  # botocore ClientError: InvalidCiphertext (sai ngữ cảnh), AccessDenied…
            raise CryptoError(f"KMS từ chối mở data key ({type(exc).__name__})") from None
        return _decrypt(key, sealed.ciphertext, _aad(context))


def _local_key_id(master_key: bytes) -> str:
    return "local:" + hashlib.sha256(master_key).hexdigest()[:12]


class LocalEnvelope:
    """Khóa chủ trong env cho dev/test: data key bọc bằng AES-256-GCM dưới khóa chủ, cùng AAD. `previous`: khóa chủ cũ
    chỉ để mở bản mã cũ (xoay khóa)."""

    def __init__(self, master_key: bytes, previous: Iterable[bytes] = ()) -> None:
        keys = [master_key, *previous]
        if any(len(key) != 32 for key in keys):
            raise ValueError("khóa chủ local phải đúng 32 byte")
        self._master = master_key
        self.key_id = _local_key_id(master_key)
        self._keys = {_local_key_id(key): key for key in reversed(keys)}

    def seal(self, plaintext: bytes, *, org_id: str, purpose: str) -> Sealed:
        aad = _aad(encryption_context(org_id, purpose))
        data_key = AESGCM.generate_key(bit_length=256)
        return Sealed(ciphertext=_encrypt(data_key, plaintext, aad), wrapped_key=_encrypt(self._master, data_key, aad),
                      key_id=self.key_id)

    def open(self, sealed: Sealed, *, org_id: str, purpose: str) -> bytes:
        master = self._keys.get(sealed.key_id)
        if master is None:
            raise CryptoError("bản mã dùng khóa chủ khác")
        aad = _aad(encryption_context(org_id, purpose))
        return _decrypt(_decrypt(master, sealed.wrapped_key, aad), sealed.ciphertext, aad)


def _decode_key(raw: str, name: str) -> bytes:
    try:
        return base64.b64decode(raw.strip(), validate=True)
    except ValueError:
        raise CryptoUnavailable(f"{name} không phải base64") from None


def _dev_key_file(env: Mapping[str, str]) -> str:
    """Khóa chủ của máy dev (`CAI_ENV=local`): đọc file khóa, chưa có thì tạo (0600, ghi nguyên tử)."""
    raw = (env.get(KEY_FILE_ENV) or "").strip()
    path = Path(raw) if raw else DEFAULT_KEY_FILE
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
        temporary.write_text(base64.b64encode(os.urandom(32)).decode() + "\n", encoding="ascii")
        os.chmod(temporary, 0o600)
        try:
            os.link(temporary, path)  # tiến trình khác vừa tạo trước thì giữ file của nó
        except FileExistsError:
            pass
        finally:
            temporary.unlink(missing_ok=True)
    return path.read_text(encoding="ascii").strip()


def envelope_from_env(env: Mapping[str, str] | None = None, *, kms_client: Any = None) -> Envelope:
    """Theo `CAI_DATA_KEY_PROVIDER`: `kms` cần `CAI_KMS_KEY_ID`; `env` dùng `CAI_LOCAL_ENVELOPE_KEY` ở mọi môi trường. Không
    đặt: KMS khi có `CAI_KMS_KEY_ID`, không thì khóa local (không ở production). Thiếu khóa → `CryptoUnavailable`."""
    env = os.environ if env is None else env
    provider = (env.get(PROVIDER_ENV) or "").strip().lower()
    if provider and provider not in PROVIDERS:
        raise CryptoUnavailable(f"{PROVIDER_ENV} phải là {' hoặc '.join(PROVIDERS)}")
    key_id = (env.get(KMS_KEY_ENV) or "").strip()
    if provider == "kms" and not key_id:
        raise CryptoUnavailable(f"{PROVIDER_ENV}=kms cần {KMS_KEY_ENV}")
    if key_id and provider != "env":
        if kms_client is None:
            import boto3

            kms_client = boto3.client("kms")
        return KmsEnvelope(kms_client, key_id)
    environment = (env.get("CAI_ENV") or "").strip()
    raw = (env.get(LOCAL_KEY_ENV) or "").strip()
    if not raw and environment == "local" and provider != "env":
        raw = _dev_key_file(env)
    if not raw:
        raise CryptoUnavailable(f"chưa cấu hình {KMS_KEY_ENV} (AWS) hoặc {LOCAL_KEY_ENV} (base64 của 32 byte ngẫu nhiên, "
                                "cùng giá trị cho API và worker)")
    if environment == "production" and provider != "env":
        raise CryptoUnavailable(f"production cần {KMS_KEY_ENV}, hoặc {PROVIDER_ENV}=env để dùng {LOCAL_KEY_ENV} trên host "
                                "không có KMS")
    master = _decode_key(raw, LOCAL_KEY_ENV)
    previous = [_decode_key(item, PREVIOUS_KEYS_ENV)
                for item in (env.get(PREVIOUS_KEYS_ENV) or "").split(",") if item.strip()]
    try:
        return LocalEnvelope(master, previous)
    except ValueError as exc:
        raise CryptoUnavailable(str(exc)) from None


_ENV_NAMES = (PROVIDER_ENV, KMS_KEY_ENV, LOCAL_KEY_ENV, PREVIOUS_KEYS_ENV, KEY_FILE_ENV, "CAI_ENV")


@lru_cache(maxsize=4)
def _cached_envelope(values: tuple[str, ...]) -> Envelope:
    return envelope_from_env(dict(zip(_ENV_NAMES, values, strict=True)))


def default_envelope() -> Envelope:
    """Envelope theo env hiện hành; cache theo giá trị các biến (đổi env trong test là có envelope mới).
    `CryptoUnavailable` khi deployment chưa có khóa chủ."""
    return _cached_envelope(tuple(os.environ.get(name, "") for name in _ENV_NAMES))


def seal(org_id: str, purpose: str, plaintext: bytes, *, envelope: Envelope | None = None) -> Sealed:
    return (envelope or default_envelope()).seal(plaintext, org_id=org_id, purpose=purpose)


def open_sealed(org_id: str, purpose: str, sealed: Sealed, *, envelope: Envelope | None = None) -> bytes:
    return (envelope or default_envelope()).open(sealed, org_id=org_id, purpose=purpose)


def seal_text(org_id: str, purpose: str, text: str) -> dict[str, object]:
    """Chuỗi → bản mã dạng JSONB."""
    return seal(org_id, purpose, text.encode("utf-8")).to_json()


def open_text(org_id: str, purpose: str, data: object) -> str:
    return open_sealed(org_id, purpose, Sealed.from_json(data)).decode("utf-8")
