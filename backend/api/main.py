"""API entrypoint. Route của /api/v1 đã nối persistence + policy sinh từ Template.

Chạy bằng app factory: `uvicorn --factory api.main:create_app`. `create_app()` từ chối khởi động
khi `CAI_ENV` thiếu/sai, hoặc khi bật nhận diện tạm (api/dev_identity.py, thay SSO còn chờ T05)
ngoài môi trường local/test. Không có `app` ở mức module: import module này (ví dụ để sinh
contract) không khởi động app và không đòi environment."""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from api import v1
from api.evidence import router as evidence_router
from api.dev_identity import assert_dev_identity_is_safe
from runtime_config import deployment_environment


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

    v1.install(app)
    app.include_router(evidence_router)
    return app


def create_app() -> FastAPI:
    """App để chạy/phục vụ request: kiểm `CAI_ENV` và nhận diện tạm trước khi dựng route."""
    deployment_environment()
    assert_dev_identity_is_safe()
    return build_app()
