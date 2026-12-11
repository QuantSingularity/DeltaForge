"""
DeltaForge - EA bridge service.

Plain-Python service behind the ``/api/ea/*`` routes. MetaTrader EAs are thin
clients: they send closed bars, positions and account data, and receive a
decision computed by the same strategy, scoring and risk code the terminal bot
uses. Closed trades flow back into the dashboard state and into the online
learner, so MetaTrader results improve the shared ML scorer.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import OrderedDict
from typing import TYPE_CHECKING, Callable, Dict, Optional

import numpy as np
from ai_models.anomaly.anomaly_detector import AnomalyDetector
from ai_models.learning.online_learner import OnlineLearner

from .decision import DecisionEngine, SymbolSpec, bars_to_df, normalize_timeframe
from .models import HeartbeatIn, Identity, RegisterIn, SignalIn, TradesIn
from .security import keys_match

if TYPE_CHECKING:
    from ..api.state import AppState

logger = logging.getLogger("DeltaForge.Bridge")

# Order comment written by the EAs: "DF|<decision id>|<timeframe>"
_COMMENT_RE = re.compile(r"DF\|([0-9a-f]{8})\|")
_MAX_SEEN_TICKETS = 5000


class BridgeError(Exception):
    """Raised for client errors; the router maps it to an HTTP status."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _clean(text: str) -> str:
    """Strings go back to MQL's minimal JSON reader, so keep them quote-free."""
    return str(text).replace('"', "'").replace("\\", "/")


class EABridge:
    def __init__(
        self,
        state: AppState,
        config_provider: Callable[[], dict],
        engine: DecisionEngine,
        learner: Optional[OnlineLearner],
        api_key: str,
    ):
        self.state = state
        self._config = config_provider
        self.engine = engine
        self.learner = learner
        self._api_key = api_key
        self._lock = threading.RLock()
        self._anomaly: Dict[str, AnomalyDetector] = {}
        self._seen: Dict[str, "OrderedDict[str, None]"] = {}

    # ── helpers ───────────────────────────────────────────────────────
    @staticmethod
    def session_key(ident: Identity) -> str:
        return f"{ident.platform}:{ident.account}:{ident.symbol}:{ident.magic}"

    def check_key(self, provided: Optional[str]) -> None:
        if not keys_match(provided, self._api_key):
            raise BridgeError(401, "Missing or invalid EA key.")

    def _identity_info(self, ident: Identity) -> dict:
        return {
            "platform": ident.platform,
            "account": ident.account,
            "symbol": ident.symbol,
            "magic": ident.magic,
            "version": ident.version,
            "broker": ident.broker,
            "currency": ident.currency,
        }

    def trading_enabled(self) -> bool:
        return self.state.ea_enabled and bool(self._config().get("bot_running", True))

    def config_payload(self) -> dict:
        """Server settings pushed to every EA (flat keys for MQL's JSON reader)."""
        cfg = self._config()
        trail = cfg.get("trail_stop", {})
        htf = cfg.get("htf_confirmation", {})
        return {
            "trading_enabled": self.trading_enabled(),
            "server_time": int(time.time()),
            "min_ml_score": float(cfg.get("min_ml_score", 60.0)),
            "htf_enabled": bool(htf.get("enabled", True)),
            "htf_require_both": bool(htf.get("require_both", False)),
            "trail_enabled": bool(trail.get("enabled", True)),
            "trail_type": self._trail_type_code(str(trail.get("type", "atr"))),
            "trail_atr_mult": float(trail.get("atr_multiplier", 2.0)),
            "trail_atr_period": int(trail.get("atr_period", 14)),
            "trail_percent": float(trail.get("percent", 1.5)),
            "trail_dollar": float(trail.get("dollar", 30.0)),
            "trail_time_mins": int(trail.get("time_minutes", 60)),
            "trail_volatility_mult": float(trail.get("volatility_atr_mult", 1.5)),
        }

    @staticmethod
    def _trail_type_code(name: str) -> int:
        order = ["atr", "percent", "dollar", "time", "volatility"]
        return order.index(name) if name in order else 0

    # ── endpoints ─────────────────────────────────────────────────────
    def register(self, req: RegisterIn) -> dict:
        key = self.session_key(req)
        info = self._identity_info(req)
        info.update(balance=req.balance, equity=req.equity)
        if self.state.touch_ea(key, info):
            self.state.add_event(
                {
                    "type": "INFO",
                    "symbol": req.symbol,
                    "message": f"{req.platform} EA connected on {req.symbol}",
                }
            )
        return {"ok": True, **self.config_payload()}

    def heartbeat(self, req: HeartbeatIn) -> dict:
        key = self.session_key(req)
        info = self._identity_info(req)
        info.update(balance=req.balance, equity=req.equity, bid=req.bid, ask=req.ask)
        if self.state.touch_ea(key, info):
            self.state.add_event(
                {
                    "type": "INFO",
                    "symbol": req.symbol,
                    "message": f"{req.platform} EA connected on {req.symbol}",
                }
            )

        trades = [self._open_trade_dict(req, p) for p in req.positions]
        for t in self.state.set_ea_positions(key, trades):
            self.state.add_event(
                {
                    "type": "ENTRY",
                    "symbol": t["symbol"],
                    "message": f"{t['side']} {t['symbol']} @ {t['entry']} ({req.platform})",
                }
            )

        anomaly, reason = self._check_anomaly(key, req)
        return {
            "ok": True,
            "anomaly": anomaly,
            "anomaly_reason": _clean(reason),
            **self.config_payload(),
        }

    def signal(self, req: SignalIn) -> dict:
        try:
            tf = normalize_timeframe(req.timeframe)
            dfs = {normalize_timeframe(k): bars_to_df(v) for k, v in req.bars.items()}
        except ValueError as exc:
            raise BridgeError(422, str(exc))
        if tf not in dfs:
            raise BridgeError(422, f"bars must include the requested timeframe {tf}")

        key = self.session_key(req)
        info = self._identity_info(req)
        info.update(balance=req.balance, equity=req.equity, bid=req.bid, ask=req.ask)
        self.state.touch_ea(key, info)

        enabled = self.trading_enabled()
        cfg = self._config()
        sess = self.state.ea_sessions.get(key, {})
        if enabled and sess.get("anomaly") and cfg.get("auto_stop_on_anomaly", True):
            decision = self._blank(req.symbol, tf, "anomaly")
        elif not enabled:
            decision = self._blank(req.symbol, tf, "paused")
        else:
            decision = self.engine.evaluate(
                symbol=req.symbol,
                timeframe=tf,
                dfs=dfs,
                positions=[{"symbol": p.symbol, "side": p.side} for p in req.positions],
                balance=req.balance,
                bid=req.bid,
                ask=req.ask,
                spec=SymbolSpec(**req.spec.model_dump()),
            )

        self.state.update_signal(
            req.symbol,
            tf,
            {
                "direction": (
                    "FLAT" if decision["action"] == "NONE" else decision["action"]
                ),
                "confluence": decision["confluence"],
                "ml_score": decision["ml_score"],
                "votes_buy": decision["votes_buy"],
                "votes_sell": decision["votes_sell"],
                "total": decision["total"],
                "probability": decision["probability"],
                "price": req.ask or req.bid,
                "source": req.platform,
            },
        )
        self.state.update_ea(key, last_signal_at=time.time())

        decision["reason"] = _clean(decision["reason"])
        decision["hits"] = _clean(decision["hits"])
        return {"ok": True, **decision, **self.config_payload()}

    def trades(self, req: TradesIn) -> dict:
        key = self.session_key(req)
        self.state.touch_ea(key, self._identity_info(req))
        accepted = duplicates = learned = 0
        for closed in req.closed:
            if self._already_seen(key, closed.ticket):
                duplicates += 1
                continue
            accepted += 1
            ctx = None
            match = _COMMENT_RE.search(closed.comment)
            if match:
                ctx = self.engine.pop_pending(match.group(1))
            if ctx is not None and self.learner is not None:
                with self.engine.lock:
                    self.learner.record(
                        np.asarray(ctx["features"]),
                        ctx["direction"],
                        ctx["confluence"],
                        closed.profit,
                    )
                learned += 1

            side = closed.side.upper()
            self.state.add_closed_trade(
                {
                    "id": f"{req.platform}-{closed.ticket}",
                    "ticket": closed.ticket,
                    "symbol": closed.symbol,
                    "side": side,
                    "entry": closed.open_price,
                    "exit": closed.close_price,
                    "lot": closed.lots,
                    "pnl": round(closed.profit, 2),
                    "reason": "closed",
                    "ml_score": ctx["ml_score"] if ctx else 0.0,
                    "confluence": ctx["confluence"] if ctx else 0.0,
                    "timeframe": ctx["timeframe"] if ctx else "",
                    "opened_at": closed.open_time,
                    "closed_at": closed.close_time,
                    "source": req.platform,
                },
                affect_balance=False,
            )
            self.state.record_ea_close(key, closed.profit)
            self.state.add_event(
                {
                    "type": "EXIT_WIN" if closed.profit >= 0 else "EXIT_LOSS",
                    "symbol": closed.symbol,
                    "message": (
                        f"Closed {closed.symbol} ({req.platform}) "
                        f"PnL {closed.profit:+.2f}"
                    ),
                }
            )
        return {
            "ok": True,
            "accepted": accepted,
            "duplicates": duplicates,
            "learned": learned,
        }

    def status(self) -> dict:
        return self.state.ea_snapshot()

    def set_enabled(self, enabled: bool) -> dict:
        self.state.set_ea_enabled(enabled)
        self.state.add_event(
            {
                "type": "INFO" if enabled else "WARN",
                "message": f"MetaTrader EAs {'resumed' if enabled else 'paused'} from the API",
            }
        )
        return {"ok": True, "enabled": enabled}

    @property
    def api_key(self) -> str:
        return self._api_key

    # ── internals ─────────────────────────────────────────────────────
    @staticmethod
    def _blank(symbol: str, tf: str, reason: str) -> dict:
        return {
            "symbol": symbol,
            "timeframe": tf,
            "decision_id": "",
            "action": "NONE",
            "direction": 0,
            "reason": reason,
            "confluence": 0.0,
            "ml_score": 0.0,
            "probability": 0.0,
            "votes_buy": 0,
            "votes_sell": 0,
            "total": 0,
            "hits": "",
            "entry": 0.0,
            "sl": 0.0,
            "tp": 0.0,
            "lots": 0.0,
            "risk_usd": 0.0,
        }

    @staticmethod
    def _open_trade_dict(req: Identity, pos) -> dict:
        match = _COMMENT_RE.search(pos.comment)
        return {
            "id": f"{req.platform}-{pos.ticket}",
            "ticket": pos.ticket,
            "symbol": pos.symbol,
            "side": pos.side.upper(),
            "entry": pos.open_price,
            "sl": pos.sl,
            "tp": pos.tp,
            "lot": pos.lots,
            "pnl": round(pos.profit, 2),
            "price": 0.0,
            "ml_score": 0.0,
            "confluence": 0.0,
            "trail": "",
            "opened_at": pos.open_time,
            "decision_id": match.group(1) if match else "",
            "source": req.platform,
        }

    def _check_anomaly(self, key: str, req: HeartbeatIn):
        cfg = self._config()
        with self._lock:
            det = self._anomaly.get(key)
            if det is None:
                det = self._anomaly[key] = AnomalyDetector(cfg)
            det.cfg = cfg.get("ml", {})
            price = req.bid or req.ask
            if price <= 0:
                return False, ""
            spread_pct = (
                (req.ask - req.bid) / max(price, 1e-9) * 100
                if req.ask and req.bid
                else 0.0
            )
            det.update(price, req.volume)
            is_anom, reason = det.is_anomaly(price, req.volume, spread_pct)
        self.state.update_ea(key, anomaly=bool(is_anom), anomaly_reason=_clean(reason))
        auto_stop = bool(cfg.get("auto_stop_on_anomaly", True))
        return bool(is_anom and auto_stop), reason

    def _already_seen(self, key: str, ticket: str) -> bool:
        with self._lock:
            seen = self._seen.setdefault(key, OrderedDict())
            if ticket in seen:
                return True
            seen[ticket] = None
            while len(seen) > _MAX_SEEN_TICKETS:
                seen.popitem(last=False)
            return False
