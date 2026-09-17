"""API entrypoint local; chưa có endpoint nghiệp vụ hoặc authentication."""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: Literal["cai-api"] = "cai-api"


def create_app() -> FastAPI:
    app = FastAPI(title="cAI API", version="0.1.0")

    @app.get("/api/health", response_model=HealthResponse, tags=["health"])
    def health() -> HealthResponse:
        """Liveness của API process, không xác nhận DB/model/integration sẵn sàng."""
        return HealthResponse()

    return app


app = create_app()
