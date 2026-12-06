"""FastAPI application factory."""

from __future__ import annotations

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .routers import admin, cms


def create_app() -> FastAPI:
    app = FastAPI(
        title="会员空间平台 · 官网后台权限与审计",
        version="1.0.0",
        description=(
            "三个官网后台角色（site_editor / site_reviewer / site_admin）、统一权限依赖项、"
            "审核回避与只追加审计表。"
        ),
    )
    app.include_router(cms.router)
    app.include_router(admin.router)

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/healthz/db", tags=["ops"])
    def healthz_db(db: Session = Depends(get_db)) -> dict[str, str]:
        db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "reachable"}

    return app


app = create_app()
