"""Google giả cho E2E đăng nhập bằng Google (plan production 21/10/2026, hành trình J1; luồng Spec 057 §1).

Chỉ chạy trên loopback trong E2E (`tools/e2e/start-backend.mjs` bật cùng API đặt `CAI_GOOGLE_SIGNIN_FAKE_URL`, chỉ nhận
khi `CAI_ENV=test`). Ba endpoint cùng đường dẫn với Google, để API chạy đúng code của luồng thật:

- `GET /o/oauth2/v2/auth`: trang "chọn tài khoản" giả (ô email + tên, nút Tiếp tục hoặc Hủy) thay trang của Google.
  Tiếp tục → về `redirect_uri` kèm `code` và `state`; Hủy → `error=access_denied`.
- `POST /token`: đổi `code` (một lần) lấy ID token RS256 ký bằng khóa sinh lúc khởi động; kiểm client id/secret,
  `redirect_uri` và PKCE S256 như Google.
- `GET /oauth2/v3/certs`: JWKS của khóa đó.

`sub` suy ra ổn định từ email (cùng email → cùng tài khoản Google giả). Không gọi mạng ngoài, không lưu gì ra đĩa.
Client id/secret đọc từ `CAI_GOOGLE_SIGNIN_CLIENT_ID`/`CAI_GOOGLE_SIGNIN_CLIENT_SECRET` (cùng env với API).

Chạy tay: `uv run --directory backend python ../tools/e2e/fake_google_signin.py --port 8768`.
"""

import argparse
import base64
import hashlib
import html
import json
import os
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

ISSUER = "https://accounts.google.com"
KID = "e2e-fake-google-1"
CODE_TTL_SECONDS = 300
LOOPBACK = {"127.0.0.1", "localhost"}


def s256(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


def fake_sub(email: str) -> str:
    return "e2e-" + hashlib.sha256(email.encode("utf-8")).hexdigest()[:24]


class FakeGoogle:
    def __init__(self, client_id: str, client_secret: str) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.codes: dict[str, dict] = {}
        self.lock = threading.Lock()

    def jwks(self) -> dict:
        public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        return {"keys": [public | {"kid": KID, "use": "sig", "alg": "RS256"}]}

    def issue_code(self, grant: dict) -> str:
        code = secrets.token_urlsafe(24)
        with self.lock:
            self.codes[code] = grant | {"expires": time.time() + CODE_TTL_SECONDS}
        return code

    def redeem(self, form: dict[str, str]) -> str | None:
        with self.lock:
            grant = self.codes.pop(form.get("code", ""), None)
        if grant is None or grant["expires"] < time.time():
            return None
        if form.get("client_id") != self.client_id or form.get("client_secret") != self.client_secret:
            return None
        if form.get("grant_type") != "authorization_code" or form.get("redirect_uri") != grant["redirect_uri"]:
            return None
        if s256(form.get("code_verifier", "")) != grant["code_challenge"]:
            return None
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": self.client_id, "sub": fake_sub(grant["email"]), "email": grant["email"],
                  "email_verified": True, "name": grant["name"] or None, "nonce": grant["nonce"], "iat": now,
                  "exp": now + 3600}
        return jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": KID})


def account_page(params: dict[str, str]) -> bytes:
    hidden = "".join(f'<input type="hidden" name="{html.escape(name)}" value="{html.escape(value)}">'
                     for name, value in params.items())
    email = html.escape(params.get("login_hint", ""))
    return f"""<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><title>Google giả (E2E)</title></head>
<body>
<main>
<h1>Chọn tài khoản Google (giả lập E2E)</h1>
<form method="post" action="/o/oauth2/v2/auth/approve">
{hidden}
<label>Email <input name="email" type="email" required value="{email}"></label>
<label>Tên <input name="name" type="text"></label>
<button type="submit" name="decision" value="allow">Tiếp tục</button>
<button type="submit" name="decision" value="deny" formnovalidate>Hủy</button>
</form>
</main>
</body></html>""".encode("utf-8")


def redirect_target(redirect_uri: str, params: dict[str, str]) -> str:
    return f"{redirect_uri}{'&' if '?' in redirect_uri else '?'}{urllib.parse.urlencode(params)}"


def valid_redirect(google: FakeGoogle, params: dict[str, str]) -> bool:
    parts = urllib.parse.urlsplit(params.get("redirect_uri", ""))
    return (params.get("client_id") == google.client_id and params.get("response_type") == "code"
            and parts.scheme == "http" and parts.hostname in LOOPBACK and bool(params.get("state"))
            and bool(params.get("nonce")) and params.get("code_challenge_method") == "S256"
            and bool(params.get("code_challenge")))


def make_handler(google: FakeGoogle):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002 — chữ ký của BaseHTTPRequestHandler
            print(f"[fake-google] {self.command} {self.path.split('?')[0]} {args[1] if len(args) > 1 else ''}")

        def _send(self, status: int, body: bytes, content_type: str, headers: dict[str, str] | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _redirect(self, location: str) -> None:
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _form(self) -> dict[str, str]:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(min(length, 64_000)).decode("utf-8")
            return {name: values[0] for name, values in urllib.parse.parse_qs(raw, keep_blank_values=True).items()}

        def do_GET(self):  # noqa: N802 — tên method của http.server
            path, _, query = self.path.partition("?")
            if path == "/oauth2/v3/certs":
                self._send(200, json.dumps(google.jwks()).encode(), "application/json",
                           {"Cache-Control": "public, max-age=3600"})
            elif path == "/o/oauth2/v2/auth":
                params = {name: values[0] for name, values in urllib.parse.parse_qs(query).items()}
                if not valid_redirect(google, params):
                    self._send(400, b"invalid_request", "text/plain; charset=utf-8")
                    return
                self._send(200, account_page(params), "text/html; charset=utf-8")
            elif path == "/health":
                self._send(200, b'{"status":"ok"}', "application/json")
            else:
                self._send(404, b"not found", "text/plain; charset=utf-8")

        def do_POST(self):  # noqa: N802 — tên method của http.server
            path = self.path.partition("?")[0]
            form = self._form()
            if path == "/o/oauth2/v2/auth/approve":
                if not valid_redirect(google, form):
                    self._send(400, b"invalid_request", "text/plain; charset=utf-8")
                    return
                if form.get("decision") != "allow":
                    self._redirect(redirect_target(form["redirect_uri"], {"error": "access_denied",
                                                                          "state": form["state"]}))
                    return
                email = form.get("email", "").strip().lower()
                if "@" not in email:
                    self._send(400, b"invalid_email", "text/plain; charset=utf-8")
                    return
                code = google.issue_code({"email": email, "name": form.get("name", "").strip(), "nonce": form["nonce"],
                                          "redirect_uri": form["redirect_uri"],
                                          "code_challenge": form["code_challenge"]})
                self._redirect(redirect_target(form["redirect_uri"], {"code": code, "state": form["state"]}))
            elif path == "/token":
                token = google.redeem(form)
                if token is None:
                    self._send(400, b'{"error":"invalid_grant"}', "application/json")
                    return
                body = {"id_token": token, "access_token": "e2e-unused", "token_type": "Bearer", "expires_in": 3600}
                self._send(200, json.dumps(body).encode(), "application/json", {"Cache-Control": "no-store"})
            else:
                self._send(404, b"not found", "text/plain; charset=utf-8")

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8768)
    args = parser.parse_args()
    client_id = os.environ.get("CAI_GOOGLE_SIGNIN_CLIENT_ID", "").strip()
    client_secret = os.environ.get("CAI_GOOGLE_SIGNIN_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        raise SystemExit("cần CAI_GOOGLE_SIGNIN_CLIENT_ID và CAI_GOOGLE_SIGNIN_CLIENT_SECRET (cùng env với API E2E)")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(FakeGoogle(client_id, client_secret)))
    print(f"[fake-google] lắng nghe http://127.0.0.1:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
