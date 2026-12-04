import json
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer

import http_ece
import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from notify import push
from runtime_config import (
    DEFAULT_PUSH_ALLOWED_HOSTS,
    ConfigurationError,
    WebPushSettings,
    app_base_url,
    notify_email_delay_seconds,
    notify_interval_seconds,
    notify_push_delay_seconds,
    push_allowed_hosts,
    web_push_settings,
)

# RFC 8291 Appendix A.
RFC_PLAINTEXT = "V2hlbiBJIGdyb3cgdXAsIEkgd2FudCB0byBiZSBhIHdhdGVybWVsb24"
RFC_AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
RFC_AS_PUBLIC = "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"
RFC_UA_PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
RFC_UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
RFC_SALT = "DGv6ra1nlYgDCS1FRnbzlw"
RFC_AUTH = "BTBZMqHH6r4Tts7J_aSIgg"  # gitleaks:allow (vector công khai của RFC 8291)
RFC_BODY = ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl"
            "7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def _private(value: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(push.b64url_decode(value), "big"), ec.SECP256R1())


def _settings(**overrides) -> WebPushSettings:
    public, private = push.generate_vapid_keys()
    values = {"public_key": public, "private_key": private, "subject": "mailto:ops@example.com",
              "allowed_hosts": ("push.example.com",)}
    return WebPushSettings(**{**values, **overrides})


def _device() -> tuple[ec.EllipticCurvePrivateKey, str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    point = key.public_key().public_bytes(push.Encoding.X962, push.PublicFormat.UncompressedPoint)
    return key, push.b64url_encode(point), push.b64url_encode(b"0123456789abcdef")


def test_encryption_reproduces_rfc8291_vector():
    body = http_ece.encrypt(push.b64url_decode(RFC_PLAINTEXT), salt=push.b64url_decode(RFC_SALT),
                            private_key=_private(RFC_AS_PRIVATE), dh=push.b64url_decode(RFC_UA_PUBLIC),
                            auth_secret=push.b64url_decode(RFC_AUTH), version="aes128gcm", rs=4096)
    assert push.b64url_encode(body) == RFC_BODY
    # Cùng thư viện mà `encrypt` dùng; khóa công khai của server nằm trong header của body.
    assert push.b64url_encode(body[21:86]) == RFC_AS_PUBLIC


def test_encrypt_round_trips_with_fresh_salt_and_server_key():
    device_key, p256dh, auth = _device()
    first = push.encrypt(b'{"title":"x"}', p256dh, auth)
    second = push.encrypt(b'{"title":"x"}', p256dh, auth)
    assert first[:16] != second[:16] and first[21:86] != second[21:86]
    plain = http_ece.decrypt(first, private_key=device_key, auth_secret=push.b64url_decode(auth), version="aes128gcm")
    assert plain == b'{"title":"x"}'
    assert len(first) <= 4096


def test_vapid_header_is_a_valid_es256_jwt_for_the_endpoint_origin():
    settings = _settings()
    header = push.vapid_authorization("https://push.example.com:8443/send/abc?x=1", settings, now=1_000_000)
    token, key = header.removeprefix("vapid t=").split(", k=")
    assert key == settings.public_key
    head, claims, signature = token.split(".")
    assert json.loads(push.b64url_decode(head)) == {"typ": "JWT", "alg": "ES256"}
    assert json.loads(push.b64url_decode(claims)) == {"aud": "https://push.example.com:8443",
                                                      "exp": 1_000_000 + push.JWT_SECONDS,
                                                      "sub": "mailto:ops@example.com"}
    raw = push.b64url_decode(signature)
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.b64url_decode(settings.public_key))
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    public.verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    with pytest.raises(InvalidSignature):
        public.verify(der, f"{head}.{claims}x".encode(), ec.ECDSA(hashes.SHA256()))


def test_vapid_keys_must_match_and_be_p256():
    public, private = push.generate_vapid_keys()
    push.check_vapid_keys(public, private)
    other_public, _ = push.generate_vapid_keys()
    with pytest.raises(ConfigurationError, match="không khớp"):
        push.check_vapid_keys(other_public, private)
    with pytest.raises(ConfigurationError, match="sai dạng"):
        push.check_vapid_keys(public, "short")
    assert private not in str(pytest.raises(ConfigurationError, push.check_vapid_keys, other_public, private).value)


@pytest.mark.parametrize("endpoint", [
    "https://fcm.googleapis.com/fcm/send/abc",
    "https://web.push.apple.com/QGh",
    "https://wns2-par02p.notify.windows.com/w/?token=x",
])
def test_endpoint_on_allowed_hosts_is_accepted(endpoint):
    assert push.check_endpoint(f"  {endpoint} ", DEFAULT_PUSH_ALLOWED_HOSTS, environment="production") == endpoint


@pytest.mark.parametrize("endpoint, environment", [
    ("http://fcm.googleapis.com/fcm/send/abc", "production"),
    ("https://evil.example.com/fcm/send/abc", "production"),
    ("https://push.apple.com/abc", "production"),  # `*.push.apple.com` cần host con
    ("https://fcm.googleapis.com.evil.example/x", "production"),
    ("https://user:pass@fcm.googleapis.com/x", "production"),
    ("https://fcm.googleapis.com:bad/x", "production"),
    ("http://127.0.0.1:9/push", "production"),
    ("file:///etc/passwd", "test"),
    ("https://" + "a" * 2050, "production"),
])
def test_endpoint_outside_policy_is_refused_without_echo(endpoint, environment):
    with pytest.raises(push.InvalidEndpoint) as error:
        push.check_endpoint(endpoint, DEFAULT_PUSH_ALLOWED_HOSTS, environment=environment)
    assert endpoint not in str(error.value)


def test_loopback_http_only_in_local_and_test():
    hosts = ("127.0.0.1",)
    assert push.check_endpoint("http://127.0.0.1:9100/push/1", hosts, environment="test")
    with pytest.raises(push.InvalidEndpoint):
        push.check_endpoint("http://127.0.0.1:9100/push/1", hosts, environment="staging")


def test_device_keys_must_be_a_p256_point_and_16_byte_secret():
    _, p256dh, auth = _device()
    push.check_device_keys(p256dh, auth)
    for bad in [(p256dh, push.b64url_encode(b"short")), (push.b64url_encode(b"\x04" + b"\x00" * 64), auth),
                (p256dh[:-4], auth), ("!!", auth)]:
        with pytest.raises(push.InvalidEndpoint):
            push.check_device_keys(*bad)


def test_payload_is_json_and_clips_long_bodies():
    data = json.loads(push.payload_bytes(title="Yêu cầu phê duyệt", body="a  b\n" + "x" * 500, url="/notifications/n1",
                                         tag="n1"))
    assert data["title"] == "Yêu cầu phê duyệt" and data["url"] == "/notifications/n1" and data["tag"] == "n1"
    assert data["body"].startswith("a b x") and data["body"].endswith("…") and len(data["body"]) == 180
    short = json.loads(push.payload_bytes(title="t", body="ngắn", url="/", tag="t"))
    assert short["body"] == "ngắn"
    assert len(push.payload_bytes(title="t" * 500, body="é" * 5000, url="/x", tag="y" * 900)) <= push.MAX_PAYLOAD_BYTES


class _Response:
    def __init__(self, status: int):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _opener(outcome, seen: list):
    def opener(request, timeout):
        seen.append((request, timeout))
        if isinstance(outcome, BaseException):
            raise outcome
        return _Response(outcome)
    return opener


def test_send_posts_encrypted_body_with_vapid_and_rfc8030_headers():
    settings = _settings()
    device_key, p256dh, auth = _device()
    seen: list = []
    result = push.send(settings, endpoint="https://push.example.com/s/1", p256dh=p256dh, auth=auth,
                       payload=b'{"title":"t"}', urgency="high", opener=_opener(201, seen), now=lambda: 50)
    assert result == push.PushResult("sent")
    request, timeout = seen[0]
    assert timeout == push.HTTP_TIMEOUT_SECONDS and request.get_method() == "POST"
    headers = {key.lower(): value for key, value in request.header_items()}
    assert headers["content-encoding"] == "aes128gcm" and headers["ttl"] == str(push.TTL_SECONDS)
    assert headers["urgency"] == "high" and headers["authorization"].startswith("vapid t=")
    assert http_ece.decrypt(request.data, private_key=device_key, auth_secret=push.b64url_decode(auth),
                            version="aes128gcm") == b'{"title":"t"}'


@pytest.mark.parametrize("outcome, expected", [
    (urllib.error.HTTPError("u", 410, "Gone", {}, None), push.PushResult("gone", "http_410")),
    (urllib.error.HTTPError("u", 404, "Not Found", {}, None), push.PushResult("gone", "http_404")),
    (urllib.error.HTTPError("u", 429, "Too Many", {}, None), push.PushResult("failed", "http_429")),
    (urllib.error.HTTPError("u", 302, "Found", {}, None), push.PushResult("failed", "http_302")),
    (urllib.error.URLError("refused"), push.PushResult("failed", "unreachable")),
    (TimeoutError(), push.PushResult("failed", "unreachable")),
    (299, push.PushResult("sent")),
])
def test_send_maps_push_service_answers(outcome, expected):
    _, p256dh, auth = _device()
    assert push.send(_settings(), endpoint="https://push.example.com/s/1", p256dh=p256dh, auth=auth, payload=b"{}",
                     urgency="normal", opener=_opener(outcome, [])) == expected


def test_default_opener_does_not_follow_redirects():
    hits: list[str] = []
    serving = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            hits.append(self.path)
            self.send_response(307)
            self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_):
            pass

    class ReadyHTTPServer(HTTPServer):
        def service_actions(self):
            serving.set()

    server = ReadyHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert serving.wait(15), "HTTP server thử nghiệm chưa sẵn sàng"
        _, p256dh, auth = _device()
        result = push.send(_settings(), endpoint=f"http://127.0.0.1:{server.server_port}/push/1", p256dh=p256dh,
                           auth=auth, payload=b"{}", urgency="normal")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert result == push.PushResult("failed", "http_307")
    assert hits == ["/push/1"]


# --- cấu hình ---

def test_push_is_off_without_vapid_keys(monkeypatch):
    monkeypatch.delenv("CAI_VAPID_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("CAI_VAPID_PRIVATE_KEY", raising=False)
    assert web_push_settings() is None


def test_vapid_configuration_is_checked_at_start(monkeypatch):
    public, private = push.generate_vapid_keys()
    monkeypatch.setenv("CAI_VAPID_PUBLIC_KEY", public)
    monkeypatch.delenv("CAI_VAPID_PRIVATE_KEY", raising=False)
    with pytest.raises(ConfigurationError, match="cả"):
        web_push_settings()
    monkeypatch.setenv("CAI_VAPID_PRIVATE_KEY", private)
    monkeypatch.setenv("CAI_VAPID_SUBJECT", "ops@example.com")
    with pytest.raises(ConfigurationError, match="CAI_VAPID_SUBJECT"):
        web_push_settings()
    monkeypatch.setenv("CAI_VAPID_SUBJECT", "mailto:ops@example.com")
    monkeypatch.setenv("CAI_PUSH_ALLOWED_HOSTS", "push.example.com, *.push.example.net")
    settings = web_push_settings()
    assert settings.public_key == public and settings.allowed_hosts == ("push.example.com", "*.push.example.net")
    assert private not in repr(settings)
    monkeypatch.setenv("CAI_VAPID_PUBLIC_KEY", push.generate_vapid_keys()[0])
    with pytest.raises(ConfigurationError, match="không khớp"):
        web_push_settings()


@pytest.mark.parametrize("raw", ["https://push.example.com", "push example.com", "*", "*.", " , "])
def test_allowed_hosts_must_be_plain_host_names(monkeypatch, raw):
    monkeypatch.setenv("CAI_PUSH_ALLOWED_HOSTS", raw)
    with pytest.raises(ConfigurationError, match="CAI_PUSH_ALLOWED_HOSTS"):
        push_allowed_hosts()


def test_notify_delays_have_defaults_and_ceilings(monkeypatch):
    monkeypatch.delenv("CAI_NOTIFY_PUSH_DELAY_SECONDS", raising=False)
    monkeypatch.delenv("CAI_NOTIFY_EMAIL_DELAY_SECONDS", raising=False)
    assert (notify_push_delay_seconds(), notify_email_delay_seconds()) == (180, 900)
    monkeypatch.setenv("CAI_NOTIFY_PUSH_DELAY_SECONDS", "1")
    monkeypatch.setenv("CAI_NOTIFY_EMAIL_DELAY_SECONDS", "60")
    assert (notify_push_delay_seconds(), notify_email_delay_seconds()) == (1, 60)
    monkeypatch.setenv("CAI_NOTIFY_PUSH_DELAY_SECONDS", "3601")
    with pytest.raises(ConfigurationError, match="CAI_NOTIFY_PUSH_DELAY_SECONDS"):
        notify_push_delay_seconds()


def test_notify_interval_has_a_default_and_a_ceiling(monkeypatch):
    monkeypatch.delenv("CAI_NOTIFY_INTERVAL_SECONDS", raising=False)
    assert notify_interval_seconds() == 15
    monkeypatch.setenv("CAI_NOTIFY_INTERVAL_SECONDS", "2")
    assert notify_interval_seconds() == 2
    for raw in ("0", "301"):
        monkeypatch.setenv("CAI_NOTIFY_INTERVAL_SECONDS", raw)
        with pytest.raises(ConfigurationError, match="CAI_NOTIFY_INTERVAL_SECONDS"):
            notify_interval_seconds()


def test_app_base_url_falls_back_to_signin_origin_and_needs_https_outside_local(monkeypatch):
    monkeypatch.setenv("CAI_ENV", "production")
    monkeypatch.delenv("CAI_APP_BASE_URL", raising=False)
    monkeypatch.setenv("CAI_GOOGLE_SIGNIN_REDIRECT_URI", "https://cai.example.com/api/v1/auth/google/callback")
    assert app_base_url() == "https://cai.example.com"
    monkeypatch.setenv("CAI_APP_BASE_URL", "https://app.example.com/")
    assert app_base_url() == "https://app.example.com"
    for bad in ("http://app.example.com", "https://app.example.com/path", "app.example.com"):
        monkeypatch.setenv("CAI_APP_BASE_URL", bad)
        with pytest.raises(ConfigurationError, match="CAI_APP_BASE_URL"):
            app_base_url()
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_APP_BASE_URL", "http://localhost:5173")
    assert app_base_url() == "http://localhost:5173"
