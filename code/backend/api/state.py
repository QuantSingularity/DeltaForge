"""
DeltaForge - shared API application state.

A single thread-safe ``AppState`` instance is the source of truth for the
dashboard. The live feed (or a real bot loop) publishes into it; the REST and
WebSocket layers read snapshots out of it.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Deque, Dict, List


class AppState:
    """Thread-safe in-memory store of everything the dashboard renders."""

    MAX_EVENTS = 200
    MAX_EQUITY = 500
    EA_ONLINE_SECS = 150  # an EA is "online" if it checked in this recently

    def __init__(self, initial_capital: float = 10_000.0):
        self._lock = threading.RLock()
        self.started_at = time.time()
        self.bot_running = False
        self.mode = "sandbox"  # sandbox | live | backtest
        self.exchange = "binance"

        self.initial_capital = initial_capital
        self.balance = initial_capital

        # symbol -> timeframe -> signal dict
        self.signals: Dict[str, Dict[str, dict]] = {}
        self.open_trades: List[dict] = []
        self.closed_trades: List[dict] = []
        self.events: Deque[dict] = deque(maxlen=self.MAX_EVENTS)
        self.equity_curve: Deque[float] = deque(
            [initial_capital], maxlen=self.MAX_EQUITY
        )
        self.risk: dict = {}
        self.last_update = time.time()

        # MetaTrader EAs connected through the bridge (/api/ea/*)
        self.ea_enabled = True
        self.ea_sessions: Dict[str, dict] = {}
        self.ea_open: Dict[str, List[dict]] = {}

    # ── writers ───────────────────────────────────────────────────────
    def set_status(
        self, *, running: bool = None, mode: str = None, exchange: str = None
    ):
        with self._lock:
            if running is not None:
                self.bot_running = running
            if mode is not None:
                self.mode = mode
            if exchange is not None:
                self.exchange = exchange
            self.last_update = time.time()

    def update_signal(self, symbol: str, timeframe: str, signal: dict):
        with self._lock:
            self.signals.setdefault(symbol, {})[timeframe] = signal
            self.last_update = time.time()

    def set_open_trades(self, trades: List[dict]):
        with self._lock:
            self.open_trades = list(trades)
            self.last_update = time.time()

    def add_closed_trade(self, trade: dict, affect_balance: bool = True):
        """Record a closed trade. EA trades pass ``affect_balance=False`` because
        they belong to a real broker account, not the sandbox balance."""
        with self._lock:
            self.closed_trades.append(trade)
            if affect_balance:
                self.balance += float(trade.get("pnl", 0.0))
                self.equity_curve.append(round(self.balance, 2))
            self.last_update = time.time()

    def add_event(self, event: dict):
        with self._lock:
            event.setdefault("ts", time.time())
            self.events.appendleft(event)
            self.last_update = time.time()

    def set_risk(self, risk: dict):
        with self._lock:
            self.risk = dict(risk)
            self.last_update = time.time()

    # ── MetaTrader EA writers ─────────────────────────────────────────
    def touch_ea(self, key: str, info: dict) -> bool:
        """Create or refresh an EA session. Returns True when the EA is new or
        had gone offline since its last check-in."""
        with self._lock:
            now = time.time()
            sess = self.ea_sessions.get(key)
            was_offline = (
                sess is None or (now - sess["last_seen"]) > self.EA_ONLINE_SECS
            )
            if sess is None:
                sess = {
                    "closed_trades": 0,
                    "wins": 0,
                    "net_profit": 0.0,
                    "anomaly": False,
                    "anomaly_reason": "",
                    "last_signal_at": 0.0,
                }
                self.ea_sessions[key] = sess
            sess.update(info)
            sess["last_seen"] = now
            self.last_update = now
            return was_offline

    def set_ea_positions(self, key: str, trades: List[dict]) -> List[dict]:
        """Replace one EA's open trades. Returns the trades that appeared since
        the previous check-in (empty on the very first one, so reconnecting
        does not replay every existing position as a new entry)."""
        with self._lock:
            first_sync = key not in self.ea_open
            known = {t["ticket"] for t in self.ea_open.get(key, [])}
            self.ea_open[key] = list(trades)
            self.last_update = time.time()
            if first_sync:
                return []
            return [t for t in trades if t["ticket"] not in known]

    def update_ea(self, key: str, **fields):
        """Set fields on an existing EA session (no-op for an unknown key)."""
        with self._lock:
            sess = self.ea_sessions.get(key)
            if sess is not None:
                sess.update(fields)
                self.last_update = time.time()

    def record_ea_close(self, key: str, profit: float):
        with self._lock:
            sess = self.ea_sessions.get(key)
            if sess is not None:
                sess["closed_trades"] += 1
                sess["wins"] += 1 if profit > 0 else 0
                sess["net_profit"] = round(sess["net_profit"] + profit, 2)
            self.last_update = time.time()

    def set_ea_enabled(self, enabled: bool):
        with self._lock:
            self.ea_enabled = bool(enabled)
            self.last_update = time.time()

    # ── readers ───────────────────────────────────────────────────────
    def ea_snapshot(self) -> dict:
        """EA sessions for the dashboard. Account numbers are masked because the
        snapshot is also broadcast over the unauthenticated WebSocket."""
        with self._lock:
            now = time.time()
            sessions = []
            for key, sess in self.ea_sessions.items():
                acct = str(sess.get("account", ""))
                masked = ("***" + acct[-3:]) if len(acct) > 3 else "***"
                public = {
                    k: v for k, v in sess.items() if k not in ("account", "magic")
                }
                public.update(
                    # The internal key embeds the real account number, so the
                    # public id is rebuilt from the masked one.
                    key=key.replace(acct, masked, 1) if acct else key,
                    account=masked,
                    magic=sess.get("magic", 0),
                    online=(now - sess["last_seen"]) <= self.EA_ONLINE_SECS,
                    open_positions=len(self.ea_open.get(key, [])),
                )
                sessions.append(public)
            return {"enabled": self.ea_enabled, "sessions": sessions}

    def snapshot(self) -> dict:
        """Full immutable snapshot for REST / WebSocket broadcast."""
        with self._lock:
            session_pnl = round(self.balance - self.initial_capital, 2)
            return {
                "status": {
                    "bot_running": self.bot_running,
                    "mode": self.mode,
                    "exchange": self.exchange,
                    "uptime_sec": round(time.time() - self.started_at, 1),
                    "last_update": self.last_update,
                },
                "account": {
                    "initial_capital": self.initial_capital,
                    "balance": round(self.balance, 2),
                    "session_pnl": session_pnl,
                    "session_pnl_pct": round(
                        session_pnl / max(self.initial_capital, 1e-9) * 100, 2
                    ),
                },
                "signals": {s: dict(tfs) for s, tfs in self.signals.items()},
                "open_trades": list(self.open_trades)
                + [t for trades in self.ea_open.values() for t in trades],
                "closed_trades": list(self.closed_trades)[-50:],
                "events": list(self.events)[:50],
                "equity_curve": list(self.equity_curve),
                "risk": dict(self.risk),
                "ea": self.ea_snapshot(),
            }
