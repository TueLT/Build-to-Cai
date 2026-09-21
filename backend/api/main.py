"""API entrypoint. Route hero flow của /api/v1 đã nối persistence + policy.

Authentication hiện là nhận diện tạm cho local (api/dev_identity.py) vì SSO còn chờ T05;
create_app() từ chối khởi động nếu bật nhận diện tạm ngoài môi trường local/test."""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from api import v1
from api.headline import router as headline_router
from api.evidence import router as evidence_router
from api.dev_identity import assert_dev_identity_is_safe


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: Literal["cai-api"] = "cai-api"


def create_app() -> FastAPI:
    assert_dev_identity_is_safe()
    app = FastAPI(title="cAI API", version="0.1.0")

    @app.get("/api/health", response_model=HealthResponse, tags=["health"])
    def health() -> HealthResponse:
        """Liveness của API process, không xác nhận DB/model/integration sẵn sàng."""
        return HealthResponse()

    v1.install(app)
    app.include_router(headline_router)
    app.include_router(evidence_router)
    return app


app = create_app()
