"""Đẩy mock data demo (D02 + KB D04–D05) lên Google Drive/Sheets (ADR 008, runbook §5).

Chạy: `npm run google:upload`

Vì sao cần consent riêng: refresh token trong .env chỉ có scope **read-only**
(`drive.readonly` + `spreadsheets.readonly`) cho tài khoản ingestion — đúng cho runtime
nhưng không ghi được gì. Thư mục demo còn được share cho tài khoản ingestion ở vai trò
Viewer nên chính tài khoản đó cũng không tạo được file. Script vì thế chạy luồng OAuth
loopback (runbook §8.2, có PKCE) bằng **tài khoản sở hữu thư mục** và xin scope write
(`drive` + `spreadsheets`) để thực hiện một lần: ghi 162 dòng của
`configs/fixtures/metrics.json` vào Sheet và tạo 3 Google Docs từ
`configs/fixtures/knowledge.json`. Refresh token của luồng này KHÔNG lưu vào .env —
chỉ dùng access token trong phiên.

Toàn bộ nội dung là dữ liệu tổng hợp (`synthetic`), không phải dữ liệu công ty thật.
Script chỉ dùng stdlib.
"""

import base64
import hashlib
import html
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "configs" / "fixtures"

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)

_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name"
_LIST_URL = "https://www.googleapis.com/drive/v3/files"
_SHEET_CLEAR_URL = "https://sheets.googleapis.com/v4/spreadsheets/{id}/values/{range}:clear"
_SHEET_UPDATE_URL = "https://sheets.googleapis.com/v4/spreadsheets/{id}/values/{range}"

# Scope write chỉ dùng MỘT LẦN trong phiên này; runtime vẫn đọc bằng scope read-only.
_WRITE_SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/spreadsheets",
]


def _required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"Chưa đặt {name} trong .env (xem .env.example)")
    return value


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _post_form(url: str, data: dict[str, str]) -> dict:
    request = urllib.request.Request(
        url, data=urllib.parse.urlencode(data).encode("utf-8"), method="POST"
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def _authorized_json(url: str, token: str, *, data: bytes | None = None, method: str = "GET",
                     content_type: str | None = None) -> dict:
    headers = {"Authorization": "Bearer " + token}
    if content_type:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = response.read().decode("utf-8")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:500]
        raise SystemExit(f"Google API trả HTTP {error.code} cho {url.split('?')[0]}:\n{detail}") from None


def obtain_write_token(client_id: str, client_secret: str) -> str:
    """Luồng OAuth loopback có PKCE; mở trình duyệt, người dùng bấm consent."""
    verifier = _b64url(secrets.token_bytes(48))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    captured: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 — stdlib API
            query = urllib.parse.urlparse(self.path).query
            params = urllib.parse.parse_qs(query)
            if "code" in params:
                captured["code"] = params["code"][0]
                message = "Đã nhận mã xác thực. Có thể đóng tab này và quay lại terminal."
            else:
                message = "Không nhận được mã (missing code). Quay lại terminal xem lỗi."
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(f"<html><body><h3>{message}</h3></body></html>".encode("utf-8"))

        def log_message(self, *args):  # im lặng, không log query chứa code
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}"
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(_WRITE_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    url = _AUTH_URL + "?" + urllib.parse.urlencode(params)
    print("Đang mở trình duyệt để consent (scope write, tài khoản SỞ HỮU thư mục)...")
    print("Nếu trình duyệt không mở, mở tay URL sau:\n" + url)
    webbrowser.open(url)
    server.timeout = 5
    deadline = time.time() + 300
    while "code" not in captured:
        if time.time() > deadline:
            raise SystemExit("Hết 300s không nhận được redirect từ Google; chạy lại script.")
        server.handle_request()
    server.server_close()
    print("Đã nhận mã; đổi lấy access token...")
    token_response = _post_form(
        _TOKEN_URL,
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": captured["code"],
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
    )
    return str(token_response["access_token"])


def write_sheet(token: str, sheet_id: str, tab: str) -> int:
    metrics = json.loads((FIXTURES / "metrics.json").read_text(encoding="utf-8"))
    header = ["row_id", "date", "region_id", "metric_id", "value"]
    rows = [header]
    for row in metrics["rows"]:
        # date/value ghi dạng text/number thô (RAW) để Sheets không đổi cột date thành kiểu date.
        rows.append([row["row_id"], row["date"], row["region_id"], row["metric_id"], row["value"]])
    _authorized_json(
        _SHEET_CLEAR_URL.format(id=sheet_id, range=urllib.parse.quote(tab, safe="")),
        token, method="POST", content_type="application/json", data=b"{}",
    )
    _authorized_json(
        _SHEET_UPDATE_URL.format(id=sheet_id, range=urllib.parse.quote(f"{tab}!A1", safe=""))
        + "?valueInputOption=RAW",
        token, method="PUT", content_type="application/json",
        data=json.dumps({"values": rows, "majorDimension": "ROWS"}).encode("utf-8"),
    )
    return len(rows) - 1


def _doc_html(document: dict) -> bytes:
    paragraphs = "".join(
        f"<p>{html.escape(part.strip())}</p>"
        for part in document["text"].split("\n\n")
        if part.strip()
    ) or f"<p>{html.escape(document['text'])}</p>"
    body = (
        f"<h1>{html.escape(document['title'])}</h1>"
        f"<h2>{html.escape(document.get('locator', ''))}</h2>{paragraphs}"
    )
    return f"<html><body>{body}</body></html>".encode("utf-8")


def create_docs(token: str, folder_id: str) -> list[str]:
    knowledge = json.loads((FIXTURES / "knowledge.json").read_text(encoding="utf-8"))
    existing = {
        item["name"]
        for item in _authorized_json(
            _LIST_URL
            + "?q=" + urllib.parse.quote(f"'{folder_id}' in parents and trashed = false")
            + "&fields=files(id,name,mimeType)&pageSize=200",
            token,
        ).get("files", [])
    }
    created: list[str] = []
    for document in knowledge["documents"]:
        if document["title"] in existing:
            print(f"  = đã có, bỏ qua: {document['title']}")
            continue
        metadata = {
            "name": document["title"],
            "parents": [folder_id],
            "mimeType": "application/vnd.google-apps.document",
        }
        boundary = "cai-demo-boundary-7f3a"
        payload = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{json.dumps(metadata)}\r\n"
            f"--{boundary}\r\nContent-Type: text/html; charset=UTF-8\r\n\r\n"
        ).encode("utf-8") + _doc_html(document) + f"\r\n--{boundary}--\r\n".encode("utf-8")
        result = _authorized_json(
            _UPLOAD_URL, token, method="POST", data=payload,
            content_type=f"multipart/related; boundary={boundary}",
        )
        created.append(str(result.get("id")))
        print(f"  + đã tạo Doc: {document['title']} ({result.get('id')})")
    return created


def main() -> None:
    client_id = _required("CAI_GOOGLE_CLIENT_ID")
    client_secret = _required("CAI_GOOGLE_CLIENT_SECRET")
    folder_id = _required("CAI_GOOGLE_DRIVE_FOLDER_ID")
    sheet_id = _required("CAI_GOOGLE_SHEET_ID")
    tab = os.environ.get("CAI_GOOGLE_SHEET_RANGE", "Sheet1").split("!")[0]

    token = obtain_write_token(client_id, client_secret)
    print("Đã có access token write (chỉ dùng trong phiên này, không lưu).\n")

    print(f"Ghi Sheet {sheet_id} (tab {tab}) từ configs/fixtures/metrics.json...")
    rows = write_sheet(token, sheet_id, tab)
    print(f"  + đã ghi {rows} dòng dữ liệu.")

    print(f"Tạo Google Docs trong thư mục {folder_id} từ configs/fixtures/knowledge.json...")
    create_docs(token, folder_id)

    print(
        "\nXong bước đẩy dữ liệu. Bước tiếp theo trên máy vận hành:\n"
        "  1. Đảm bảo .env có CAI_SOURCE_PROVIDER=google\n"
        "  2. npm run db:migrate          # migration 0010 (bảng knowledge_chunks)\n"
        "  3. npm run google:ingest       # ingest corpus Drive vào pgvector\n"
        "  4. restart API + worker, mở app trên browser"
    )


if __name__ == "__main__":
    main()
