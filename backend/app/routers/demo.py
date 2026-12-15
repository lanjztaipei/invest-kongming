"""Application metadata and demo mode session reset routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from app.config import Settings
from app.core.errors import ForbiddenError
from app.dependencies import (
    enforce_demo_session_creation_rate_limit,
    get_demo_session_manager,
    get_settings,
    set_demo_session_cookie,
)
from app.schemas.demo import AppMetaResponse, DemoResetResponse
from app.storage.demo_session import DEMO_SEED_SYMBOLS, DemoSessionManager

router = APIRouter(tags=["demo"])


@router.get("/meta", response_model=AppMetaResponse)
def get_app_meta(
    settings: Settings = Depends(get_settings),
) -> AppMetaResponse:
    return AppMetaResponse(
        app_mode=settings.app_mode,
        broker="mock",
        demo_reset_enabled=settings.app_mode == "demo",
    )


@router.post("/demo/reset", response_model=DemoResetResponse)
def reset_demo_session(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    manager: DemoSessionManager = Depends(get_demo_session_manager),
) -> DemoResetResponse:
    if settings.app_mode != "demo":
        raise ForbiddenError("此端點僅於 demo 模式下啟用", code="DEMO_MODE_ONLY")

    cookie_value = request.cookies.get(settings.demo_cookie_name)
    resolved = manager.reset_session(
        cookie_value,
        before_create=lambda: enforce_demo_session_creation_rate_limit(request),
    )
    request.state.session_id = resolved.session_id
    request.state.demo_session_cookie_value = resolved.session_id
    set_demo_session_cookie(response, settings, resolved.session_id)
    return DemoResetResponse(reset=True, symbols=list(DEMO_SEED_SYMBOLS))
