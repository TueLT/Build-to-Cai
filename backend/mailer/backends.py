"""Nơi gửi email (Spec 102 §3), chọn bằng `CAI_EMAIL_BACKEND`:

- `console` (mặc định, local): in cả email ra stderr để lấy link khi phát triển.
- `file`: ghi mỗi email thành file `.eml` (RFC 5322) vào `CAI_EMAIL_FILE_DIR` (mặc định `<CAI_DATA_DIR>/mail`); test E2E
  đọc link trong đó.
- `ses`: Amazon SES v2 `SendEmail` từ `CAI_EMAIL_FROM` qua configuration set `CAI_EMAIL_SES_CONFIGURATION_SET` (bounce,
  complaint vào SNS và suppression list của SES).
- `disabled`: không gửi; outbox đánh dấu email `skipped` (môi trường AWS chưa có domain gửi).

Lỗi gửi là `EmailError(code, retryable)`: nội dung email sai (`MessageRejected`, `BadRequestException`) không thử lại;
giới hạn tốc độ, lỗi mạng/5xx và tài khoản SES tạm dừng gửi thì thử lại theo lịch của outbox.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from pathlib import Path
from typing import Mapping, Protocol, TextIO

from runtime_config import ConfigurationError, data_dir

BACKEND_ENV = "CAI_EMAIL_BACKEND"
FROM_ENV = "CAI_EMAIL_FROM"
FILE_DIR_ENV = "CAI_EMAIL_FILE_DIR"
SES_CONFIGURATION_SET_ENV = "CAI_EMAIL_SES_CONFIGURATION_SET"
LOCAL_SENDER = "cAI <no-reply@localhost>"
BACKENDS = ("console", "file", "ses", "disabled")
# Lỗi do chính email (địa chỉ/nội dung sai): gửi lại vẫn lỗi.
PERMANENT_CODES = frozenset({"MessageRejected", "BadRequestException", "InvalidParameterValue", "ValidationError"})
_ID = re.compile(r"[^A-Za-z0-9_-]")


@dataclass(frozen=True)
class OutgoingEmail:
    email_id: str
    to: str
    subject: str
    text: str
    html: str
    template: str


class EmailError(Exception):
    def __init__(self, code: str, *, retryable: bool) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


class EmailBackend(Protocol):
    name: str
    sender: str

    def send(self, email: OutgoingEmail) -> str | None:
        """Gửi; trả id của nhà cung cấp (nếu có). Lỗi → `EmailError`."""


def mime_message(email: OutgoingEmail, sender: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = sender
    message["To"] = email.to
    message["Subject"] = email.subject
    message["Date"] = format_datetime(datetime.now(UTC))
    message["Message-ID"] = make_msgid(idstring=_ID.sub("", email.email_id)[:40] or None, domain="cai.local")
    message.set_content(email.text)
    message.add_alternative(email.html, subtype="html")
    return message


class ConsoleBackend:
    name = "console"

    def __init__(self, sender: str = LOCAL_SENDER, stream: TextIO | None = None) -> None:
        self.sender = sender
        self._stream = stream

    def send(self, email: OutgoingEmail) -> str | None:
        stream = self._stream or sys.stderr
        stream.write(f"--- email {email.email_id} ({email.template}) ---\nFrom: {self.sender}\nTo: {email.to}\n"
                     f"Subject: {email.subject}\n\n{email.text}\n--- hết email ---\n")
        stream.flush()
        return None


class FileBackend:
    name = "file"

    def __init__(self, directory: str | os.PathLike[str], sender: str = LOCAL_SENDER) -> None:
        self.sender = sender
        self.directory = Path(directory)

    def send(self, email: OutgoingEmail) -> str | None:
        self.directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        target = self.directory / f"{stamp}-{_ID.sub('', email.email_id)}.eml"
        temp = target.with_name(f".{target.name}.tmp")
        temp.write_bytes(bytes(mime_message(email, self.sender)))
        os.replace(temp, target)
        return target.name


class DisabledBackend:
    name = "disabled"
    sender = ""

    def send(self, email: OutgoingEmail) -> str | None:
        raise EmailError("email_disabled", retryable=False)


class SesBackend:
    name = "ses"

    def __init__(self, sender: str, *, configuration_set: str | None = None, client=None,
                 region: str | None = None) -> None:
        if not sender:
            raise ConfigurationError(f"Chưa đặt {FROM_ENV} cho {BACKEND_ENV}=ses")
        self.sender = sender
        self._configuration_set = configuration_set or None
        self._client = client
        self._region = region

    @property
    def client(self):
        if self._client is None:
            import boto3
            from botocore.config import Config

            self._client = boto3.client("sesv2", region_name=self._region, config=Config(
                retries={"mode": "standard", "max_attempts": 3}, connect_timeout=5, read_timeout=15))
        return self._client

    def send(self, email: OutgoingEmail) -> str | None:
        from botocore.exceptions import BotoCoreError, ClientError

        request = {
            "FromEmailAddress": self.sender,
            "Destination": {"ToAddresses": [email.to]},
            "Content": {"Simple": {
                "Subject": {"Data": email.subject, "Charset": "UTF-8"},
                "Body": {"Text": {"Data": email.text, "Charset": "UTF-8"},
                         "Html": {"Data": email.html, "Charset": "UTF-8"}},
            }},
            "EmailTags": [{"Name": "template", "Value": email.template}],
        }
        if self._configuration_set:
            request["ConfigurationSetName"] = self._configuration_set
        try:
            response = self.client.send_email(**request)
        except ClientError as error:
            code = error.response.get("Error", {}).get("Code") or "ClientError"
            raise EmailError(code, retryable=code not in PERMANENT_CODES) from None
        except BotoCoreError as error:
            raise EmailError(type(error).__name__, retryable=True) from None
        return response.get("MessageId")


def backend_from_env(environ: Mapping[str, str] | None = None) -> EmailBackend:
    source = os.environ if environ is None else environ
    kind = (source.get(BACKEND_ENV) or "console").strip().lower()
    sender = (source.get(FROM_ENV) or "").strip()
    if kind == "console":
        return ConsoleBackend(sender or LOCAL_SENDER)
    if kind == "file":
        directory = (source.get(FILE_DIR_ENV) or "").strip() or os.path.join(data_dir(), "mail")
        return FileBackend(directory, sender or LOCAL_SENDER)
    if kind == "ses":
        return SesBackend(sender, configuration_set=(source.get(SES_CONFIGURATION_SET_ENV) or "").strip(),
                          region=source.get("AWS_REGION") or source.get("AWS_DEFAULT_REGION") or None)
    if kind == "disabled":
        return DisabledBackend()
    raise ConfigurationError(f"{BACKEND_ENV} phải là một trong {', '.join(BACKENDS)}")
