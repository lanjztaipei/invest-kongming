"""Schemas for application metadata and demo session management."""

from __future__ import annotations

from pydantic import BaseModel

from app.config import AppMode


class AppMetaResponse(BaseModel):
    app_mode: AppMode
    demo_reset_enabled: bool


class DemoResetResponse(BaseModel):
    reset: bool
    symbols: list[str]
