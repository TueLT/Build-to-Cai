"""Tải media an toàn với SSRF của connector kit (`tools/connector_kit/fetch.py`, Spec 133 §5): chỉ https công khai,
mọi địa chỉ phân giải phải công cộng, kết nối thẳng địa chỉ đã kiểm, không theo redirect, trần byte, nhận diện loại file
theo byte đầu. Kết nối mạng được thay bằng kết nối giả (không gọi mạng)."""

import os

import pytest

import tests.connector_support  # noqa: F401 — thêm tools/ vào sys.path

from connector_kit import errors  # noqa: E402
from connector_kit.errors import ConnectorError  # noqa: E402
from connector_kit.fetch import IMAGE_TYPES, VIDEO_TYPES, SafeFetcher, public_address, sniff  # noqa: E402

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 100
MOV = b"\x00\x00\x00\x14ftypqt  " + b"\x00" * 100


class FakeResponse:
    def __init__(self, status: int, body: bytes, headers: dict[str, str] | None = None) -> None:
        self.status = status
        self._body = body
        self._headers = headers or {}

    def getheader(self, name: str) -> str | None:
        return self._headers.get(name)

    def read(self, size: int) -> bytes:
        chunk, self._body = self._body[:size], self._body[size:]
        return chunk


class FakeConnection:
    opened: list[tuple[str, str]] = []

    def __init__(self, host: str, address: str, response: FakeResponse) -> None:
        self.host = host
        self.address = address
        self.response = response
        self.sent: list[tuple[str, str, dict]] = []
        self.closed = False

    def request(self, method: str, target: str, headers: dict) -> None:
        self.sent.append((method, target, headers))

    def getresponse(self) -> FakeResponse:
        return self.response

    def close(self) -> None:
        self.closed = True


def fetcher(response: FakeResponse, addresses=("93.184.216.34",), **kwargs):
    made: list[FakeConnection] = []

    def connection(host, address, timeout):
        made.append(FakeConnection(host, address, response))
        return made[-1]

    return SafeFetcher(resolver=lambda host, port: list(addresses), connection=connection, **kwargs), made


def test_downloads_public_https_to_temp_file_and_pins_address(tmp_path):
    safe, made = fetcher(FakeResponse(200, MP4, {"Content-Length": str(len(MP4))}), temp_dir=str(tmp_path))
    with safe.fetch("https://cdn.example.com/videos/clip.mp4?sig=abc") as fetched:
        assert fetched.content_type == "video/mp4" and fetched.size == len(MP4)
        assert fetched.read_range(4, 7) == b"ftyp"
        assert os.path.exists(fetched.path)
        path = fetched.path
    assert not os.path.exists(path)
    [connection] = made
    # Kết nối tới đúng địa chỉ đã kiểm, Host/SNI là tên miền gốc, đường dẫn giữ query.
    assert connection.address == "93.184.216.34" and connection.host == "cdn.example.com"
    assert connection.sent[0][:2] == ("GET", "/videos/clip.mp4?sig=abc") and connection.closed


@pytest.mark.parametrize("url", ["http://cdn.example.com/a.mp4", "ftp://cdn.example.com/a.mp4",
                                 "https://user:pw@cdn.example.com/a.mp4", "https://cdn.example.com:8443/a.mp4",
                                 "https://cdn.example.com/a b.mp4", "https:///a.mp4", ""])
def test_rejects_non_public_https_urls(url):
    safe, made = fetcher(FakeResponse(200, MP4))
    with pytest.raises(ConnectorError) as raised:
        safe.fetch(url)
    assert raised.value.code == errors.INVALID_ARGUMENT and not made


@pytest.mark.parametrize("addresses", [("127.0.0.1",), ("10.0.0.5",), ("169.254.169.254",), ("100.64.0.1",),
                                       ("192.168.1.1",), ("::1",), ("fd00::1",), ("::ffff:10.0.0.1",),
                                       ("93.184.216.34", "10.0.0.5"), ()])
def test_rejects_hosts_resolving_to_internal_addresses(addresses):
    # Một địa chỉ nội bộ trong các bản ghi DNS là đủ để từ chối (chống DNS rebinding / metadata ECS-EC2).
    safe, made = fetcher(FakeResponse(200, MP4), addresses=addresses)
    with pytest.raises(ConnectorError) as raised:
        safe.fetch("https://media.example.com/a.mp4")
    assert raised.value.code == errors.INVALID_ARGUMENT and not made


def test_rejects_ip_literal_to_metadata_service():
    safe, made = fetcher(FakeResponse(200, MP4))
    with pytest.raises(ConnectorError):
        safe.fetch("https://169.254.169.254/latest/meta-data/")
    assert not made


def test_redirect_status_and_size_cap(tmp_path):
    for response, message in ((FakeResponse(302, b"", {"Location": "https://10.0.0.1/"}), "chuyển hướng"),
                              (FakeResponse(404, b""), "HTTP 404"),
                              (FakeResponse(200, MP4, {"Content-Length": "999999999"}), "trần"),
                              (FakeResponse(200, MP4 * 20), "trần")):
        safe, _ = fetcher(response, max_bytes=1000, temp_dir=str(tmp_path))
        with pytest.raises(ConnectorError) as raised:
            safe.fetch("https://cdn.example.com/a.mp4")
        assert raised.value.code == errors.INVALID_ARGUMENT and message in raised.value.message
    assert list(tmp_path.iterdir()) == []  # không để lại file tạm


def test_content_type_is_sniffed_not_trusted(tmp_path):
    safe, _ = fetcher(FakeResponse(200, b"<html>not a video</html>", {"Content-Type": "video/mp4"}),
                      temp_dir=str(tmp_path))
    with pytest.raises(ConnectorError) as raised:
        safe.fetch("https://cdn.example.com/a.mp4")
    assert raised.value.code == errors.INVALID_ARGUMENT
    safe, _ = fetcher(FakeResponse(200, b"\xff\xd8\xff\xe0" + b"\x00" * 20), temp_dir=str(tmp_path))
    with pytest.raises(ConnectorError):
        safe.fetch("https://cdn.example.com/a.jpg", allowed=VIDEO_TYPES)
    safe, _ = fetcher(FakeResponse(200, MOV), temp_dir=str(tmp_path))
    with safe.fetch("https://cdn.example.com/a.mov") as fetched:
        assert fetched.content_type == "video/quicktime"
    assert list(tmp_path.iterdir()) == []


def test_connection_failure_is_provider_unavailable(tmp_path):
    class Broken(FakeConnection):
        def getresponse(self):
            raise ConnectionResetError()

    safe = SafeFetcher(resolver=lambda host, port: ["93.184.216.34"], temp_dir=str(tmp_path),
                       connection=lambda host, address, timeout: Broken(host, address, FakeResponse(200, b"")))
    with pytest.raises(ConnectorError) as raised:
        safe.fetch("https://cdn.example.com/a.mp4")
    assert raised.value.code == errors.PROVIDER_UNAVAILABLE and list(tmp_path.iterdir()) == []


def test_sniff_and_public_address():
    assert sniff(MP4) == "video/mp4" and sniff(b"\x1a\x45\xdf\xa3....") == "video/webm"
    assert sniff(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp" and sniff(b"\x89PNG\r\n\x1a\n") == "image/png"
    assert sniff(b"GIF89a") is None
    assert {"image/jpeg", "image/webp", "image/png"} == IMAGE_TYPES
    assert public_address("8.8.8.8") and public_address("2606:4700:4700::1111")
    assert not public_address("0.0.0.0") and not public_address("224.0.0.1") and not public_address("not-an-ip")
