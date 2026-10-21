"""Mã hoá phong bì (envelope encryption) cho dữ liệu nhạy cảm theo org (Spec 170 §4, ADR 032 §5).

- Mỗi lần `seal` sinh một data key AES-256 mới; nội dung mã hoá AES-256-GCM với AAD `cai:<org>:<purpose>`, data key được
  bọc bởi provider: `local` (khóa chủ `CAI_DATA_KEY`, AES-256-GCM) hoặc `kms` (AWS KMS `GenerateDataKey`/`Decrypt` với
  `EncryptionContext {"cai:org", "cai:purpose"}`; bước 2 gắn điều kiện `kms:EncryptionContextKeys` trên hai khóa này).
- Envelope không bao giờ chứa plaintext; mở sai org/purpose → `DecryptionError` (AAD và context không khớp).
- `CAI_DATA_KEY_PROVIDER=local|kms` (mặc định `local`). `CAI_DATA_KEY`: base64 của 32 byte. Thiếu ở `local`/`test` → tự
  sinh một lần vào `<CAI_DATA_DIR>/data-key` (quyền 0600); `demo`/`production` bắt buộc đặt. `CAI_DATA_KEY_PREVIOUS`
  (danh sách base64, cách nhau dấu phẩy) cho phép mở envelope bọc bằng khóa cũ khi xoay khóa.
- Không log, không echo khóa hay plaintext vào lỗi.
"""

import base64
import binascii
import hashlib
import json
import os
import secrets
import threading
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from runtime_config import ConfigurationError, data_dir, deployment_environment

PROVIDER_ENV = "CAI_DATA_KEY_PROVIDER"
DATA_KEY_ENV = "CAI_DATA_KEY"
PREVIOUS_KEYS_ENV = "CAI_DATA_KEY_PREVIOUS"
KMS_KEY_ID_ENV = "CAI_KMS_KEY_ID"
KMS_REGION_ENV = "CAI_KMS_REGION"
DATA_KEY_FILE = "data-key"
# Môi trường được tự sinh khóa chủ local khi thiếu `CAI_DATA_KEY` (máy dev, pytest).
_AUTOGEN_ENVIRONMENTS = frozenset({"local", "test"})

# Mục đích đã biết; thêm mục đích mới ở đây để không ai mở nhầm dữ liệu của tính năng khác.
PURPOSES = frozenset({
    "computer.profile",   # hồ sơ trình duyệt / thư mục desktop (Spec 170 §4)
    "computer.login",     # mật khẩu đã lưu (Spec 171 §4)
    "computer.session",   # token của sessiond (Spec 170 §3)
    "computer.live",      # vé một phút của websocket live view (Spec 171 §2)
    "model.key",          # key model BYOK (bước 4)
})

_ENVELOPE_VERSION = 1
_BLOB_MAGIC = b"CAIENV1\n"
_NONCE_BYTES = 12
_KEY_BYTES = 32


class DecryptionError(Exception):
    """Envelope hỏng, sai org/purpose, hoặc khóa bọc không còn."""


@dataclass(frozen=True)
class Envelope:
    provider: str
    key_id: str
    wrapped_key: bytes
    nonce: bytes
    ciphertext: bytes
    v: int = _ENVELOPE_VERSION

    def to_json(self) -> dict:
        return {"v": self.v, "provider": self.provider, "key_id": self.key_id,
                "wrapped_key": _b64(self.wrapped_key), "nonce": _b64(self.nonce),
                "ciphertext": _b64(self.ciphertext)}

    @classmethod
    def from_json(cls, data: object) -> "Envelope":
        if not isinstance(data, dict) or data.get("v") != _ENVELOPE_VERSION:
            raise DecryptionError("envelope không hợp lệ")
        try:
            return cls(provider=str(data["provider"]), key_id=str(data["key_id"]),
                       wrapped_key=_unb64(data["wrapped_key"]), nonce=_unb64(data["nonce"]),
                       ciphertext=_unb64(data["ciphertext"]))
        except (KeyError, TypeError, ValueError, binascii.Error):
            raise DecryptionError("envelope không hợp lệ") from None

    def to_bytes(self) -> bytes:
        """Dạng nhị phân cho kho blob: magic, độ dài header JSON (4 byte), header, ciphertext thô."""
        header = json.dumps({"v": self.v, "provider": self.provider, "key_id": self.key_id,
                             "wrapped_key": _b64(self.wrapped_key), "nonce": _b64(self.nonce)},
                            separators=(",", ":")).encode()
        return _BLOB_MAGIC + len(header).to_bytes(4, "big") + header + self.ciphertext

    @classmethod
    def from_bytes(cls, raw: bytes) -> "Envelope":
        if not raw.startswith(_BLOB_MAGIC) or len(raw) < len(_BLOB_MAGIC) + 4:
            raise DecryptionError("envelope không hợp lệ")
        start = len(_BLOB_MAGIC) + 4
        size = int.from_bytes(raw[len(_BLOB_MAGIC):start], "big")
        try:
            header = json.loads(raw[start:start + size])
        except ValueError:
            raise DecryptionError("envelope không hợp lệ") from None
        if not isinstance(header, dict):
            raise DecryptionError("envelope không hợp lệ")
        return cls.from_json({**header, "ciphertext": _b64(raw[start + size:])})


class DataKeyProvider(Protocol):
    name: str

    def generate(self, org_id: str, purpose: str) -> tuple[bytes, bytes, str]:
        """(data key thô, data key đã bọc, key_id của khóa bọc)."""

    def unwrap(self, org_id: str, purpose: str, key_id: str, wrapped: bytes) -> bytes: ...


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _unb64(text: object) -> bytes:
    if not isinstance(text, str):
        raise ValueError
    return base64.b64decode(text.encode("ascii"), validate=True)


def _check(org_id: str, purpose: str) -> None:
    if not isinstance(org_id, str) or not org_id:
        raise ValueError("org_id bắt buộc khi mã hoá")
    if purpose not in PURPOSES:
        raise ValueError(f"purpose không hợp lệ: {purpose}")


def _aad(org_id: str, purpose: str) -> bytes:
    return f"cai:{org_id}:{purpose}".encode()


def _decode_key(raw: str, name: str) -> bytes:
    try:
        key = base64.b64decode(raw.strip().encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError):
        raise ConfigurationError(f"{name} phải là base64 của 32 byte") from None
    if len(key) != _KEY_BYTES:
        raise ConfigurationError(f"{name} phải là base64 của 32 byte")
    return key


def _local_key_id(key: bytes) -> str:
    return "local:" + hashlib.sha256(b"cai-data-key:" + key).hexdigest()[:16]


class LocalDataKeyProvider:
    """Bọc data key bằng khóa chủ AES-256-GCM trong process. Dùng cho dev/test và deployment một máy."""

    name = "local"

    def __init__(self, master: bytes, previous: tuple[bytes, ...] = ()) -> None:
        if len(master) != _KEY_BYTES or any(len(key) != _KEY_BYTES for key in previous):
            raise ValueError("khóa chủ phải dài 32 byte")
        self._master = master
        self._key_id = _local_key_id(master)
        self._keys = {_local_key_id(key): key for key in (*previous, master)}

    @property
    def key_id(self) -> str:
        return self._key_id

    def generate(self, org_id: str, purpose: str) -> tuple[bytes, bytes, str]:
        data_key = AESGCM.generate_key(bit_length=256)
        nonce = secrets.token_bytes(_NONCE_BYTES)
        wrapped = nonce + AESGCM(self._master).encrypt(nonce, data_key, _aad(org_id, purpose))
        return data_key, wrapped, self._key_id

    def unwrap(self, org_id: str, purpose: str, key_id: str, wrapped: bytes) -> bytes:
        master = self._keys.get(key_id)
        if master is None or len(wrapped) <= _NONCE_BYTES:
            raise DecryptionError("không mở được data key")
        try:
            return AESGCM(master).decrypt(wrapped[:_NONCE_BYTES], wrapped[_NONCE_BYTES:], _aad(org_id, purpose))
        except InvalidTag:
            raise DecryptionError("không mở được data key") from None


class KmsDataKeyProvider:
    """AWS KMS (bước 2 tạo khóa `<env>-app-envelope`, cấp `kms:GenerateDataKey` + `kms:Decrypt` cho API và worker).
    Tắt tới khi có AWS (`CAI_DATA_KEY_PROVIDER=kms`)."""

    name = "kms"

    def __init__(self, key_id: str, *, region: str | None = None, client=None) -> None:
        if not key_id:
            raise ConfigurationError(f"Chưa đặt {KMS_KEY_ID_ENV} cho {PROVIDER_ENV}=kms")
        self._key_id = key_id
        self._region = region
        self._client = client
        self._lock = threading.Lock()

    def _kms(self):
        with self._lock:
            if self._client is None:
                import boto3  # chỉ cần khi bật KMS

                self._client = boto3.client("kms", region_name=self._region)
            return self._client

    @staticmethod
    def _context(org_id: str, purpose: str) -> dict[str, str]:
        return {"cai:org": org_id, "cai:purpose": purpose}

    def generate(self, org_id: str, purpose: str) -> tuple[bytes, bytes, str]:
        response = self._kms().generate_data_key(KeyId=self._key_id, KeySpec="AES_256",
                                                 EncryptionContext=self._context(org_id, purpose))
        return response["Plaintext"], response["CiphertextBlob"], str(response.get("KeyId") or self._key_id)

    def unwrap(self, org_id: str, purpose: str, key_id: str, wrapped: bytes) -> bytes:
        try:
            response = self._kms().decrypt(CiphertextBlob=wrapped, KeyId=key_id,
                                           EncryptionContext=self._context(org_id, purpose))
        except Exception as exc:  # botocore ClientError (InvalidCiphertextException, AccessDenied…)
            raise DecryptionError("KMS không mở được data key") from exc
        return response["Plaintext"]


def _local_master() -> bytes:
    raw = os.environ.get(DATA_KEY_ENV, "").strip()
    if raw:
        return _decode_key(raw, DATA_KEY_ENV)
    if deployment_environment() not in _AUTOGEN_ENVIRONMENTS:
        raise ConfigurationError(f"Chưa đặt {DATA_KEY_ENV} (base64 32 byte); bắt buộc ngoài local/test")
    path = os.path.join(data_dir(), DATA_KEY_FILE)
    try:
        with open(path, encoding="ascii") as handle:
            return _decode_key(handle.read(), path)
    except FileNotFoundError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    key = secrets.token_bytes(_KEY_BYTES)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:  # process khác vừa tạo: dùng khóa của nó
        with open(path, encoding="ascii") as handle:
            return _decode_key(handle.read(), path)
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        handle.write(_b64(key))
    return key


@lru_cache(maxsize=1)
def _provider_from_env(provider: str, key_hint: str, previous: str, kms_key: str, region: str) -> DataKeyProvider:
    if provider == "local":
        old = tuple(_decode_key(item, PREVIOUS_KEYS_ENV) for item in previous.split(",") if item.strip())
        return LocalDataKeyProvider(_local_master(), old)
    if provider == "kms":
        return KmsDataKeyProvider(kms_key, region=region or None)
    raise ConfigurationError(f"{PROVIDER_ENV} phải là local hoặc kms")


def data_key_provider() -> DataKeyProvider:
    """Provider theo environment hiện hành (cache theo giá trị các biến, đổi env trong test là có provider mới)."""
    return _provider_from_env(os.environ.get(PROVIDER_ENV, "local").strip() or "local",
                              os.environ.get(DATA_KEY_ENV, "") + "|" + data_dir(),
                              os.environ.get(PREVIOUS_KEYS_ENV, ""), os.environ.get(KMS_KEY_ID_ENV, "").strip(),
                              os.environ.get(KMS_REGION_ENV, "").strip())


def seal(org_id: str, purpose: str, plaintext: bytes, *, provider: DataKeyProvider | None = None) -> Envelope:
    _check(org_id, purpose)
    keys = provider or data_key_provider()
    data_key, wrapped, key_id = keys.generate(org_id, purpose)
    nonce = secrets.token_bytes(_NONCE_BYTES)
    ciphertext = AESGCM(data_key).encrypt(nonce, plaintext, _aad(org_id, purpose))
    return Envelope(provider=keys.name, key_id=key_id, wrapped_key=wrapped, nonce=nonce, ciphertext=ciphertext)


def open_sealed(org_id: str, purpose: str, envelope: Envelope, *, provider: DataKeyProvider | None = None) -> bytes:
    _check(org_id, purpose)
    keys = provider or data_key_provider()
    if envelope.provider != keys.name:
        raise DecryptionError("envelope được bọc bằng provider khác")
    data_key = keys.unwrap(org_id, purpose, envelope.key_id, envelope.wrapped_key)
    try:
        return AESGCM(data_key).decrypt(envelope.nonce, envelope.ciphertext, _aad(org_id, purpose))
    except (InvalidTag, ValueError):
        raise DecryptionError("không giải mã được nội dung") from None


def seal_text(org_id: str, purpose: str, text: str) -> dict:
    """Tiện ích cho cột JSONB: chuỗi → envelope JSON."""
    return seal(org_id, purpose, text.encode()).to_json()


def open_text(org_id: str, purpose: str, data: object) -> str:
    return open_sealed(org_id, purpose, Envelope.from_json(data)).decode()
