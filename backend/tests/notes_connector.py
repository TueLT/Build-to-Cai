"""Connector đồ chơi "Sổ ghi chú" dựng bằng `tools/connector_kit` (Spec 130): simulator + server thật trong thread, cho
test kit và test phía nền tảng (client quản trị nhiều tài khoản, API trang Kết nối). Không gọi mạng ngoài.
"""

from typing import Annotated

from mcp.server.mcpserver import Context
from pydantic import Field

import tests.connector_support  # noqa: F401 — thêm tools/ vào sys.path
from connector_kit import errors
from connector_kit.accounts import AccountManager, ProductConfig, StateSealer
from connector_kit.app import PUBLISH, READ_ONLY, AccountArg, ConnectorApp, ThreadedServer
from connector_kit.errors import ConnectorError
from connector_kit.http import HttpRequest, ProviderClient
from connector_kit.oauth2 import OAuth2Config, StandardOAuth2Provider
from connector_kit.simulator import SimConsent, SimIdentity, SimResponse, SimulatedApi, route
from connector_kit.vault import MemoryVault

API = "https://api.notes.test"
ORG = "org-kit-a"
OTHER_ORG = "org-kit-b"


class NotesApi(SimulatedApi):
    def __init__(self) -> None:
        super().__init__([SimIdentity("u1", "chu-shop@example.test", "1001"),
                          SimIdentity("u2", "marketing@example.test", "1002")])
        self.notes: dict[str, list[dict]] = {"u1": [{"id": "n1", "text": "Khuyến mãi tháng 10"}], "u2": []}
        self.notebooks: dict[str, list[dict]] = {
            "u1": [{"id": "nb-1", "name": "Cửa hàng chính", "kind": "notebook", "currency": "VND"}], "u2": []}

    def _who(self, query, body) -> str | None:
        token = (body or {}).get("access_token") if isinstance(body, dict) else None
        info = self.token_info(query.get("access_token") or token)
        return info.identity_id if info else None

    @route("POST", r"/oauth/token")
    def token(self, match, query, body):
        if body.get("grant_type") == "authorization_code":
            taken = self.take_code(body.get("code", ""))
            if taken is None:
                return SimResponse(400, {"error": "invalid_grant"})
            product, identity, scopes = taken
            access, refresh = self.mint(product, identity, scopes)
            return SimResponse(200, {"access_token": access, "refresh_token": refresh, "expires_in": 3600,
                                     "scope": " ".join(scopes)})
        info = self.refresh_for(body.get("refresh_token", ""))
        if info is None:
            return SimResponse(400, {"error": "invalid_grant"})
        access, _ = self.mint(info.product, self.identities[info.identity_id], info.scopes, refresh=False)
        return SimResponse(200, {"access_token": access, "expires_in": 3600})

    @route("POST", r"/oauth/revoke")
    def revoke(self, match, query, body):
        self.revoke_token(body.get("token", ""))
        return SimResponse(200, {})

    @route("GET", r"/v1/me")
    def me(self, match, query, body):
        who = self._who(query, body)
        if who is None:
            return SimResponse(401, {"error": "invalid_token"})
        identity = self.identities[who]
        return SimResponse(200, {"id": identity.provider_user_id, "email": identity.label})

    @route("GET", r"/v1/notes")
    def list_notes(self, match, query, body):
        who = self._who(query, body)
        if who is None:
            return SimResponse(401, {"error": "invalid_token"})
        return SimResponse(200, {"data": self.notes[who]})

    @route("GET", r"/v1/notebooks")
    def list_notebooks(self, match, query, body):
        who = self._who(query, body)
        if who is None:
            return SimResponse(401, {"error": "invalid_token"})
        return SimResponse(200, {"data": self.notebooks[who]})

    @route("POST", r"/v1/notes")
    def create_note(self, match, query, body):
        who = self._who(query, body)
        if who is None:
            return SimResponse(401, {"error": "invalid_token"})
        note = {"id": f"n{len(self.notes[who]) + 10}", "text": body["text"]}
        self.notes[who].append(note)
        return SimResponse(200, note)


PRODUCT = ProductConfig("notes", "Sổ ghi chú", ("notes", "notes-personal"), required_scopes=("notes.read",),
                        write_scopes=("notes.write",), max_accounts=3)


def build(api: NotesApi, *, vault=None, sleep=lambda seconds: None, port: int = 0,
          return_url: str = "http://127.0.0.1:5999/connections"):
    client = ProviderClient(api, sleep=sleep, jitter=lambda: 0.0)
    holder: dict[str, str] = {}

    def identify(access: str, payload: dict) -> tuple[str, str]:
        me = client.send(HttpRequest("GET", f"{API}/v1/me?access_token={access}")).json()
        return me["id"], me["email"]

    config = OAuth2Config(authorize_url="http://placeholder/oauth/fake-consent", token_url=f"{API}/oauth/token",
                          revoke_url=f"{API}/oauth/revoke", client_id="notes-client", client_secret="s3cret",
                          redirect_uri="http://placeholder/oauth/notes/callback")
    provider = StandardOAuth2Provider(config, client, identify)
    manager = AccountManager(PRODUCT, provider, vault or MemoryVault(), StateSealer())

    def notebooks(session, kind):
        found = client.send(HttpRequest("GET", f"{API}/v1/notebooks?access_token={session.token}")).json()["data"]
        return [item for item in found if kind is None or item["kind"] == kind]

    connector = ConnectorApp(name="cai-notes", version="1.0.0", products={"notes": manager}, token="kit-token",
                             return_url=return_url, fake=SimConsent(api),
                             assets={"notes": notebooks})

    @connector.server.tool(name="notes_list", description="Liệt kê ghi chú", annotations=READ_ONLY)
    def notes_list(ctx: Context, account: AccountArg = ""):
        return connector.read(ctx, "notes", account, lambda session: {"notes": client.send(HttpRequest(
            "GET", f"{API}/v1/notes?access_token={session.token}")).json()["data"]})

    @connector.server.tool(name="notes_create", description="Tạo ghi chú", annotations=PUBLISH)
    def notes_create(ctx: Context, text: Annotated[str, Field(min_length=1, max_length=200)],
                     account: AccountArg = ""):
        def action(session):
            response = client.send(HttpRequest.json_body("POST", f"{API}/v1/notes",
                                                         {"text": text, "access_token": session.token}, write=True))
            if response.status >= 400:
                raise ConnectorError(errors.PROVIDER_ERROR, f"HTTP {response.status}")
            return {"note": response.json()}
        return connector.write(ctx, "notes", account, "notes_create", {"text": text}, action)

    connector.register_list_accounts("notes_list_accounts", "notes")
    connector.register_preview("notes_preview_write", {
        "notes_create": ("notes", lambda session, args: {"after": {"text": args.get("text")}, "visibility": "public"})})

    def started(origin: str) -> None:
        holder["origin"] = origin
        provider.config = OAuth2Config(**{**config.__dict__, "authorize_url": f"{origin}/oauth/fake-consent",
                                          "redirect_uri": f"{origin}/oauth/notes/callback"})

    running = ThreadedServer(connector, port=port, on_started=started).start()
    return running, manager, client
