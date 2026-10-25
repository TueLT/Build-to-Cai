"""Route đồng ý cho agent dùng tài khoản riêng (Spec 164 §7): `/api/v1/connectors/my/consents`.

Owner rule S2 như tài khoản cá nhân (Spec 032): `identity.read` / `identity.link` trên principal của chính caller, qua
`PlatformServices.authorize` (có audit). Router riêng để không đụng route quản trị của `api/connectors.py`; đường dẫn không
trùng route `/my/{connector_id}/…` có sẵn.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path, Query, Response, status

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody, OpaqueId
from api.schemas.connector_consents import (
    ConnectorConsentsView, ConnectorConsentView, ConsentsRevokedView, GrantConsentCommand,
)
from task_services.connector_consents import ConnectorConsentServices

router = APIRouter(prefix="/api/v1/connectors/my", tags=["connectors"],
                   generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1)]
ConnectorId = Annotated[str, Path(min_length=1, max_length=63, pattern=r"^[a-z][a-z0-9-]{0,62}$")]
ConsentId = Annotated[str, Path(pattern=r"^ccon_[0-9a-f]{32}$")]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422)}


@router.get("/consents", response_model=ConnectorConsentsView, responses=ERRORS)
def list_my_consents(caller: Caller, services: Services,
                     conversation_id: Annotated[OpaqueId | None, Query()] = None) -> ConnectorConsentsView:
    """Agent được dùng tài khoản riêng của tôi (`always`); với `conversation_id` thêm đồng ý "một lần" trong hội thoại đó."""
    return ConnectorConsentsView.model_validate(ConnectorConsentServices(services).listing(caller, conversation_id))


@router.post("/{connector_id}/consents", response_model=ConnectorConsentView, status_code=status.HTTP_201_CREATED,
             responses=ERRORS)
def grant_my_consent(connector_id: ConnectorId, body: GrantConsentCommand, idempotency_key: IdempotencyKey,
                     caller: Caller, services: Services) -> ConnectorConsentView:
    """Cho agent (hoặc mọi agent) dùng tài khoản riêng của tôi ở connector `user_oauth` này (thẻ "Cho phép" hoặc Cài đặt)."""
    return ConnectorConsentView.model_validate(ConnectorConsentServices(services).grant(
        caller, connector_id, body.model_dump(), idempotency_key))


@router.delete("/consents/{consent_id}", status_code=status.HTTP_204_NO_CONTENT, responses=ERRORS)
def revoke_my_consent(consent_id: ConsentId, caller: Caller, services: Services) -> Response:
    """Thu hồi một đồng ý của tôi; agent đó hỏi lại lần sau."""
    ConnectorConsentServices(services).revoke(caller, consent_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/consents", response_model=ConsentsRevokedView, responses=ERRORS)
def revoke_all_my_consents(caller: Caller, services: Services) -> ConsentsRevokedView:
    """Thu hồi mọi đồng ý của tôi trong tổ chức này: mọi agent hỏi lại."""
    return ConsentsRevokedView(revoked=ConnectorConsentServices(services).revoke(caller))
