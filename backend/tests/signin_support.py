"""Google giả cho test đăng nhập (Spec 057 §1): khóa RSA tổng hợp, JWKS + token endpoint qua `opener` tiêm vào
`GoogleSigninClient`. Không gọi Google; mọi email là `*.example.test`.
"""

import io
import json
import time
import urllib.error
import urllib.parse
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from integrations.google_signin import JWKS_URI, TOKEN_ENDPOINT, GoogleSigninClient, JwksCache

CLIENT_ID = "s057-test-client.apps.example.test"
CLIENT_SECRET = "s057-test-client-secret"
SESSION_SECRET = "s057-test-session-secret-0123456789abcdef"
SIGNIN_ENV = {"CAI_GOOGLE_SIGNIN_CLIENT_ID": CLIENT_ID, "CAI_GOOGLE_SIGNIN_CLIENT_SECRET": CLIENT_SECRET,
              "CAI_SESSION_SECRET": SESSION_SECRET}
ISSUER = "https://accounts.google.com"


class _Response(io.BytesIO):
    def __init__(self, body: bytes, headers: dict[str, str] | None = None) -> None:
        super().__init__(body)
        self.headers = headers or {}


class FakeGoogle:
    """Khóa ký ID token + JWKS + bảng code → ID token. `kid` đổi được để thử xoay khóa."""

    def __init__(self, kid: str = "s057-key-1") -> None:
        self.kid = kid
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.codes: dict[str, str] = {}
        self.jwks_fetches = 0
        self.token_requests: list[dict[str, list[str]]] = []

    def jwks(self) -> dict[str, Any]:
        public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        return {"keys": [public | {"kid": self.kid, "use": "sig", "alg": "RS256"}]}

    def id_token(self, *, sub: str, email: str, nonce: str, aud: str = CLIENT_ID, iss: str = ISSUER,
                 email_verified: bool = True, expires_in: int = 3600, key: Any = None, kid: str | None = None,
                 **extra: Any) -> str:
        now = int(time.time())
        claims = {"iss": iss, "aud": aud, "sub": sub, "email": email, "email_verified": email_verified,
                  "nonce": nonce, "iat": now, "exp": now + expires_in, **extra}
        return jwt.encode(claims, key or self.key, algorithm="RS256", headers={"kid": kid or self.kid})

    def opener(self, request, timeout):
        url = request.full_url
        if url == JWKS_URI:
            self.jwks_fetches += 1
            return _Response(json.dumps(self.jwks()).encode(), {"Cache-Control": "public, max-age=3600"})
        if url == TOKEN_ENDPOINT:
            form = urllib.parse.parse_qs(request.data.decode("ascii"))
            self.token_requests.append(form)
            token = self.codes.get(form.get("code", [""])[0])
            if token is None:
                raise urllib.error.HTTPError(url, 400, "invalid_grant", {}, None)
            return _Response(json.dumps({"id_token": token, "access_token": "unused"}).encode())
        raise AssertionError(f"không gọi mạng ngoài Google giả: {url}")

    def client(self) -> GoogleSigninClient:
        return GoogleSigninClient(opener=self.opener, jwks=JwksCache(opener=self.opener))

