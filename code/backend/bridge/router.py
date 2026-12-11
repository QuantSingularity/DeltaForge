"""DeltaForge - FastAPI routes for the MetaTrader EA bridge."""

from __future__ import annotations

from typing import Callable, Optional

from fastapi import APIRouter, Header, HTTPException

from .models import ControlIn, HeartbeatIn, RegisterIn, SignalIn, TradesIn
from .service import BridgeError, EABridge

EA_KEY_HEADER = "X-DeltaForge-EA-Key"


def build_ea_router(
    bridge: EABridge, require_user: Callable[[Optional[str]], dict]
) -> APIRouter:
    """
    Routes under ``/api/ea``.

    The EA-facing routes (register, heartbeat, signal, trades) authenticate with
    the ``X-DeltaForge-EA-Key`` header. ``GET /key`` and ``POST /control`` are for
    dashboard users and need a normal bearer token. ``GET /status`` is read-only
    and public, like the rest of the dashboard data routes.
    """
    router = APIRouter(prefix="/api/ea", tags=["metatrader"])

    def _run(fn, *args):
        try:
            return fn(*args)
        except BridgeError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail)

    def _auth(key: Optional[str]) -> None:
        _run(bridge.check_key, key)

    @router.post("/register")
    def register(
        req: RegisterIn,
        x_deltaforge_ea_key: Optional[str] = Header(default=None),
    ):
        _auth(x_deltaforge_ea_key)
        return _run(bridge.register, req)

    @router.post("/heartbeat")
    def heartbeat(
        req: HeartbeatIn,
        x_deltaforge_ea_key: Optional[str] = Header(default=None),
    ):
        _auth(x_deltaforge_ea_key)
        return _run(bridge.heartbeat, req)

    @router.post("/signal")
    def signal(
        req: SignalIn,
        x_deltaforge_ea_key: Optional[str] = Header(default=None),
    ):
        _auth(x_deltaforge_ea_key)
        return _run(bridge.signal, req)

    @router.post("/trades")
    def trades(
        req: TradesIn,
        x_deltaforge_ea_key: Optional[str] = Header(default=None),
    ):
        _auth(x_deltaforge_ea_key)
        return _run(bridge.trades, req)

    @router.get("/status")
    def status():
        return bridge.status()

    @router.get("/key")
    def key(authorization: Optional[str] = Header(default=None)):
        require_user(authorization)
        return {"key": bridge.api_key, "header": EA_KEY_HEADER}

    @router.post("/control")
    def control(req: ControlIn, authorization: Optional[str] = Header(default=None)):
        require_user(authorization)
        return bridge.set_enabled(req.enabled)

    return router
