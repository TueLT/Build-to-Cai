"""API entrypoint. Route của /api/v1 đã nối persistence + policy sinh từ Template.

Chạy bằng app factory: `uvicorn --factory api.main:create_app`. `create_app()` từ chối khởi động
khi `CAI_ENV` thiếu/sai, hoặc khi bật nhận diện tạm (api/dev_identity.py, thay SSO còn chờ T05)
ngoài môi trường local/test. Không có `app` ở mức module: import module này (ví dụ để sinh
contract) không khởi động app và không đòi environment."""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from api import v1
from api.admin import router as admin_router
from api.approval_rules import router as approval_rules_router
from api.auth import router as auth_router
from api.bundles import config_router as bundle_config_router
from api.bundles import spaces_router as bundle_spaces_router
from api.computer import router as computer_router
from api.computer_devices import router as computer_devices_router
from api.library import router as library_router
from api.connector_consents import router as connector_consents_router
from api.connectors import router as connectors_router
from api.evidence import router as evidence_router
from api.health import router as health_router
from api.hooks import router as hooks_router
from api.invites import admin_router as invites_admin_router
from api.invites import public_router as invites_public_router
from api.me_sessions import router as me_sessions_router
from api.dev_identity import assert_dev_identity_is_safe
from api.org_context import OrgContextMiddleware
from api.request_guard import RequestGuardMiddleware
from api.roles import policy_router as role_connector_policy_router
from api.roles import router as roles_router
from api.template_changes import router as template_changes_router
from api.tickets import router as tickets_router
from api.template_config import config_router as template_config_router
from api.template_config import members_router as member_admin_router
from api.spaces import router as spaces_router
from api.data_rights import router as data_rights_router
from api.workspace import artifacts_router
from api.workspace import router as workspace_router
from env_registry import warn_removed
from observability.logs import configure_logging, json_logging_enabled
from observability.otel import instrument_app, setup_tracing
from runtime_config import (
    allowed_origins, answer_streaming_enabled, apply_tracing_policy, data_dir, deployment_environment,
    google_signin_fake_url, google_signin_settings, org_export_retention_days, org_requests_per_hour,
    provider_retry_settings,
    session_idle_seconds, signin_start_limit, signup_daily_limit, signup_per_ip_limit, support_links, trusted_proxy_hops,
    writes_per_minute,
)


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: Literal["cai-api"] = "cai-api"


def build_app() -> FastAPI:
    """Dựng route + handler, không kiểm environment; chỉ dùng để sinh contract và cho `create_app`."""
    app = FastAPI(title="cAI API", version="0.1.0")

    @app.get("/api/health", response_model=HealthResponse, tags=["health"])
    def health() -> HealthResponse:
        """Liveness của API process, không xác nhận DB/model/integration sẵn sàng."""
        return HealthResponse()

    # Spec 103 §4: readiness (DB + migration ở head) cho ALB và deploy.
    app.include_router(health_router)
    v1.install(app)
    app.include_router(auth_router)
    app.include_router(invites_public_router)
    # Spec 112 §3: phiên đăng nhập của chính người gọi.
    app.include_router(me_sessions_router)
    app.include_router(evidence_router)
    app.include_router(admin_router)
    app.include_router(roles_router)
    app.include_router(role_connector_policy_router)
    app.include_router(template_changes_router)
    app.include_router(tickets_router)
    app.include_router(bundle_config_router)
    app.include_router(template_config_router)
    app.include_router(member_admin_router)
    app.include_router(invites_admin_router)
    app.include_router(spaces_router)
    app.include_router(bundle_spaces_router)
    app.include_router(data_rights_router)
    app.include_router(approval_rules_router)
    app.include_router(library_router)
    app.include_router(connector_consents_router)  # Spec 164: trước router connector, đường dẫn /my/consents cố định
    app.include_router(connectors_router)
    app.include_router(computer_router)
    app.include_router(computer_devices_router)
    # Spec 165 §3: webhook công khai của routine (xác thực bằng khóa riêng của routine, không phiên đăng nhập).
    app.include_router(hooks_router)
    # Telegram gateway (Spec 027) là legacy từ 16/10/2026: `api.telegram` không gắn vào app.
    # Kho tri thức (Spec 176): `api.corpora` không gắn vào app.
    app.include_router(workspace_router)
    app.include_router(artifacts_router)
    # Spec 087 §7: org mà request chọn (header `X-CAI-Org`) cho người thuộc nhiều org.
    app.add_middleware(OrgContextMiddleware)
    # Spec 112 §5–§6: thêm sau cùng = lớp ngoài cùng, chặn CSRF trước mọi xử lý khác và gắn header bảo mật.
    app.add_middleware(RequestGuardMiddleware)
    return app


def create_app() -> FastAPI:
    """App để chạy/phục vụ request: kiểm `CAI_ENV`, nhận diện tạm và tracing trước khi dựng route."""
    deployment_environment()
    assert_dev_identity_is_safe()
    # Spec 013 §4, Spec 038: validate tracing (tắt mặc định); tracing tự động của LangSmith luôn bị ép tắt.
    apply_tracing_policy()
    # Spec 021: giá trị CAI_ANSWER_STREAMING sai thì từ chối khởi động (ADR 007).
    answer_streaming_enabled()
    # Spec 051: env retry/lịch chờ/trần TPM của provider model sai thì API cũng không chạy (ADR 007).
    provider_retry_settings()
    # Spec 057: cấu hình đăng nhập Google (đặt đủ mà sai → từ chối khởi động).
    google_signin_settings()
    google_signin_fake_url()
    # Spec 098: giới hạn tự đăng ký org mỗi ngày.
    signup_daily_limit()
    # Spec 140 §7: link trang trạng thái và trung tâm trợ giúp.
    support_links()
    # Spec 112: hạn phiên khi không dùng, proxy tin cậy, origin tin cậy, giới hạn tần suất.
    session_idle_seconds()
    trusted_proxy_hops()
    allowed_origins()
    signin_start_limit()
    signup_per_ip_limit()
    org_requests_per_hour()
    org_export_retention_days()
    writes_per_minute()
    # Spec 064: gốc kho file (`CAI_DATA_DIR`) sai thì từ chối khởi động.
    data_dir()
    # Spec 103: log JSON (trace_id, che secret) khi CAI_LOG_FORMAT=json; span OpenTelemetry khi CAI_OTEL_ENABLED=true.
    if json_logging_enabled():
        configure_logging("api")
    setup_tracing("cai-api")
    # Spec 177: biến đã bỏ (giờ họp, hạn duyệt → Cài đặt › Tổ chức; CAI_ORG_ID…) còn đặt thì chỉ cảnh báo.
    warn_removed()
    # Spec 110: ở production vai trò DB của API không được đi qua row-level security.
    if deployment_environment() == "production":
        _require_rls_role()
    app = build_app()
    instrument_app(app)
    return app


def _require_rls_role() -> None:
    from sqlalchemy.exc import OperationalError

    from persistence.db import DatabaseNotConfigured, create_engine_from_env, require_rls_role

    try:
        engine = create_engine_from_env()
    except DatabaseNotConfigured:
        return  # route nghiệp vụ trả 503 như trước
    try:
        require_rls_role(engine, "production")
    except OperationalError:
        import logging

        logging.getLogger(__name__).warning("chưa kết nối được DB lúc khởi động; bỏ qua kiểm vai trò RLS lần này")
    finally:
        engine.dispose()
