"""Schemas for application metadata and demo session management."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from app.config import AppMode

BrokerKind = Literal["mock"]


class AppMetaResponse(BaseModel):
    app_mode: AppMode
    broker: BrokerKind
    demo_reset_enabled: bool


class DemoResetResponse(BaseModel):
    reset: bool
    symbols: list[str]
