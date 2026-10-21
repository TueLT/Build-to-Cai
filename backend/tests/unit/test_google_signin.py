"""Đăng nhập bằng Google (Spec 057 §1): URL đăng nhập (PKCE S256, state/nonce, chỉ openid email profile), xác minh ID
token với JWKS giả (chữ ký, `iss`, `aud`, `exp`, `nonce`, `email_verified`), cấu hình env, nhận diện request.

Khóa RSA tổng hợp sinh trong test; không gọi Google.
"""

import urllib.parse

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from integrations.google_signin import (
    GOOGLE_ENDPOINTS, SigninError, authorization_url, code_challenge, oidc_endpoints, pkce_verifier, sha256_hex,
)
from runtime_config import ConfigurationError, google_signin_fake_url, google_signin_settings
from task_services.auth import calendar_return, login_redirect, mask_email, safe_next, session_token_hash
from tests.signin_support import CLIENT_ID, SIGNIN_ENV, FakeGoogle

NONCE = "nonce-s057-unit"


@pytest.fixture
def settings(monkeypatch):
    for name, value in SIGNIN_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("CAI_GOOGLE_SIGNIN_REDIRECT_URI", raising=False)
    return google_signin_settings()


@pytest.fixture
def google():
    return FakeGoogle()


def verify(google, token, nonce=NONCE):
    return google.client().verify_id_token(token, client_id=CLIENT_ID, nonce_hash=sha256_hex(nonce))


def test_disabled_when_any_variable_is_missing(monkeypatch):
    for name, value in SIGNIN_ENV.items():
        monkeypatch.setenv(name, value)
    for name in SIGNIN_ENV:
        monkeypatch.delenv(name)
        assert google_signin_settings() is None
        monkeypatch.setenv(name, SIGNIN_ENV[name])
    assert google_signin_settings() is not None


def test_invalid_values_refuse_startup(settings, monkeypatch):
    assert settings.redirect_uri == "http://localhost:5173/api/v1/auth/google/callback"
    monkeypatch.setenv("CAI_SESSION_SECRET", "ngan")
    with pytest.raises(ConfigurationError, match="CAI_SESSION_SECRET"):
        google_signin_settings()
    monkeypatch.setenv("CAI_SESSION_SECRET", SIGNIN_ENV["CAI_SESSION_SECRET"])
    monkeypatch.setenv("CAI_GOOGLE_SIGNIN_REDIRECT_URI", "javascript:alert(1)")
    with pytest.raises(ConfigurationError, match="REDIRECT_URI"):
        google_signin_settings()
    # Ngoài local/test bắt buộc https.
    monkeypatch.setenv("CAI_GOOGLE_SIGNIN_REDIRECT_URI", "http://cai.example.test/api/v1/auth/google/callback")
    monkeypatch.setenv("CAI_ENV", "demo")
    with pytest.raises(ConfigurationError, match="https"):
        google_signin_settings()
    monkeypatch.setenv("CAI_GOOGLE_SIGNIN_REDIRECT_URI", "https://cai.example.test/api/v1/auth/google/callback")
    assert google_signin_settings().redirect_uri.startswith("https://")


def test_fake_google_only_for_e2e_on_loopback(settings, monkeypatch):
    """E2E (J1): `CAI_GOOGLE_SIGNIN_FAKE_URL` trỏ ba endpoint OIDC sang Google giả; ngoài `CAI_ENV=test` hay ngoài
    loopback → từ chối khởi động, không deployment thật nào tin khóa ký ngoài Google."""
    monkeypatch.delenv("CAI_GOOGLE_SIGNIN_FAKE_URL", raising=False)
    assert google_signin_fake_url() is None and oidc_endpoints() == GOOGLE_ENDPOINTS
    monkeypatch.setenv("CAI_GOOGLE_SIGNIN_FAKE_URL", "http://127.0.0.1:8767/")
    endpoints = oidc_endpoints()
    assert (endpoints.authorization, endpoints.token, endpoints.jwks) == (
        "http://127.0.0.1:8767/o/oauth2/v2/auth", "http://127.0.0.1:8767/token", "http://127.0.0.1:8767/oauth2/v3/certs")
    assert authorization_url(settings, state="s", nonce="n").startswith("http://127.0.0.1:8767/o/oauth2/v2/auth?")
    for value in ("https://accounts.example.test", "http://10.0.0.5:8767", "http://127.0.0.1:8767/x?y=1"):
        monkeypatch.setenv("CAI_GOOGLE_SIGNIN_FAKE_URL", value)
        with pytest.raises(ConfigurationError, match="CAI_GOOGLE_SIGNIN_FAKE_URL"):
            google_signin_fake_url()
    monkeypatch.setenv("CAI_GOOGLE_SIGNIN_FAKE_URL", "http://127.0.0.1:8767")
    for env in ("local", "demo", "production"):
        monkeypatch.setenv("CAI_ENV", env)
        with pytest.raises(ConfigurationError, match="CAI_ENV=test"):
            google_signin_fake_url()


def test_authorization_url_uses_pkce_s256_and_only_basic_scopes(settings):
    url = authorization_url(settings, state="state-1", nonce="nonce-1")
    parts = urllib.parse.urlsplit(url)
    query = dict(urllib.parse.parse_qsl(parts.query))
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == "https://accounts.google.com/o/oauth2/v2/auth"
    assert query == {
        "client_id": CLIENT_ID, "redirect_uri": settings.redirect_uri, "response_type": "code",
        "scope": "openid email profile", "state": "state-1", "nonce": "nonce-1", "prompt": "select_account",
        "code_challenge": code_challenge(pkce_verifier(settings.session_secret, "state-1")),
        "code_challenge_method": "S256"}
    # Verifier suy từ state + secret: không lưu, state khác → verifier khác; client secret không nằm trong URL.
    assert pkce_verifier(settings.session_secret, "state-1") != pkce_verifier(settings.session_secret, "state-2")
    assert len(pkce_verifier(settings.session_secret, "state-1")) == 43
    assert settings.client_secret not in url and settings.session_secret not in url


def test_valid_id_token_returns_verified_profile(google):
    profile = verify(google, google.id_token(sub="sub-1", email="An.Nguyen@Example.test", nonce=NONCE, name="An"))
    assert (profile.sub, profile.email, profile.name) == ("sub-1", "an.nguyen@example.test", "An")
    # JWKS tải một lần rồi dùng cache.
    client = google.client()
    for _ in range(3):
        client.verify_id_token(google.id_token(sub="sub-1", email="a@example.test", nonce=NONCE), client_id=CLIENT_ID,
                               nonce_hash=sha256_hex(NONCE))
    assert google.jwks_fetches == 2


@pytest.mark.parametrize(("change", "code"), [
    ({"aud": "client-khac.apps.example.test"}, "id_token_invalid"),
    ({"iss": "https://evil.example.test"}, "id_token_invalid"),
    ({"expires_in": -3600}, "id_token_invalid"),
    ({"nonce": "nonce-khac"}, "id_token_invalid"),
    ({"email_verified": False}, "email_unverified"),
])
def test_wrong_claims_are_rejected(google, change, code):
    claims = {"sub": "sub-1", "email": "a@example.test", "nonce": NONCE} | change
    with pytest.raises(SigninError) as raised:
        verify(google, google.id_token(**claims))
    assert raised.value.code == code


def test_wrong_signature_or_unknown_key_is_rejected(google):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(SigninError) as raised:
        verify(google, google.id_token(sub="sub-1", email="a@example.test", nonce=NONCE, key=other))
    assert raised.value.code == "id_token_invalid"
    with pytest.raises(SigninError):
        verify(google, google.id_token(sub="sub-1", email="a@example.test", nonce=NONCE, kid="kid-la"))
    with pytest.raises(SigninError):
        verify(google, "khong-phai-jwt")


def test_rotated_key_triggers_one_jwks_refresh(google):
    client = google.client()
    client.verify_id_token(google.id_token(sub="s", email="a@example.test", nonce=NONCE), client_id=CLIENT_ID,
                           nonce_hash=sha256_hex(NONCE))
    google.kid, google.key = "s057-key-2", rsa.generate_private_key(public_exponent=65537, key_size=2048)
    profile = client.verify_id_token(google.id_token(sub="s", email="a@example.test", nonce=NONCE),
                                     client_id=CLIENT_ID, nonce_hash=sha256_hex(NONCE))
    assert profile.sub == "s" and google.jwks_fetches == 2


def test_next_only_accepts_relative_web_paths():
    assert safe_next("/conversations?id=1") == "/conversations?id=1"
    for bad in (None, "", "https://evil.example.test", "//evil.example.test", "/\\evil", "/api/v1/tasks", "x",
                "/" + "a" * 600, "/a\nb"):
        assert safe_next(bad) == "/"
    assert login_redirect("google_not_linked") == "/login?error=google_not_linked"


def test_calendar_return_maps_link_result_onto_next():
    """Sửa 06/10/2026: kết quả bước kết nối Calendar nối tiếp đăng nhập → `next` kèm `calendar=…`."""
    personal = {"connector": "google-personal"}
    assert calendar_return("/conversations", oauth="connected", reason=None, **personal) == \
        "/conversations?calendar=connected&connector=google-personal"
    assert calendar_return("/c?id=1#m", oauth="denied", reason=None, **personal) == \
        "/c?id=1&calendar=skipped&connector=google-personal#m"
    assert calendar_return("/", oauth="error", reason="account_mismatch", **personal) == \
        "/?calendar=error&connector=google-personal&reason=account_mismatch"
    # Không tin tham số lạ: next tuyệt đối → `/`, reason/connector sai dạng bị bỏ, oauth lạ → error.
    assert calendar_return("https://evil.example.test", oauth="khac", reason="<x>", connector="../x") == \
        "/?calendar=error"
    assert calendar_return(None, oauth=None, reason=None, connector=None) == "/?calendar=error"


def test_audit_keeps_only_masked_email_and_session_hash_needs_secret():
    assert mask_email("an.nguyen@example.test") == "an***@example.test"
    assert session_token_hash("k1" * 20, "token") != session_token_hash("k2" * 20, "token")
