"""
End-to-end tests for the MetaTrader EA bridge over real HTTP.

A uvicorn server runs in a background thread and the tests talk to it with
``requests``, sending the same JSON shapes the MQL4 and MQL5 EAs build in
``DeltaForgeBridge.mqh``.
"""

import socket
import threading
import time

import numpy as np
import pytest
import requests
import uvicorn
from ai_models.scoring.signal_scorer import SignalScorer
from backend.api.server import create_app
from backend.strategies.engine import StrategyEngine
from testkit import make_ohlcv

KEY = "test-ea-key"
HEADERS = {"X-DeltaForge-EA-Key": KEY}
IDENT = {
    "platform": "MT5",
    "account": "5012345",
    "symbol": "EURUSD",
    "magic": 20250001,
    "version": "1.10",
    "broker": "Demo Broker",
    "currency": "USD",
}
SPEC = {
    "digits": 5,
    "point": 0.00001,
    "tick_size": 0.00001,
    "tick_value": 1.0,
    "volume_min": 0.01,
    "volume_max": 100.0,
    "volume_step": 0.01,
    "stops_level": 10,
}


def _bars(df):
    """Rows in the wire format: [unix_time, open, high, low, close, volume]."""
    ts = df.index.astype("int64") // 10**9
    return [
        [int(t), float(o), float(h), float(low), float(c), float(v)]
        for t, o, h, low, c, v in zip(
            ts, df["open"], df["high"], df["low"], df["close"], df["volume"]
        )
    ]


def _fx_df(n=300, seed=7):
    """Synthetic EURUSD-scale series (make_ohlcv is BTC-scale)."""
    df = make_ohlcv(n, seed=seed)
    scale = 1.10 / float(df["close"].iloc[0])
    for col in ("open", "high", "low", "close"):
        df[col] = df[col] * scale
    return df


def _signal_body(timeframe="1h", **overrides):
    df = _fx_df()
    body = {
        **IDENT,
        "timeframe": timeframe,
        "bars": {
            "1h": _bars(df),
            "4h": _bars(df.iloc[::4]),
            "1d": _bars(df.iloc[::24]),
        },
        "positions": [],
        "balance": 10_000.0,
        "equity": 10_000.0,
        "bid": float(df["close"].iloc[-1]),
        "ask": float(df["close"].iloc[-1]) + 0.00008,
        "spec": SPEC,
    }
    body.update(overrides)
    return body


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("ea")
    app = create_app(ea_key=KEY, users_path=str(tmp / "users.json"), start_feed=False)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not srv.started and time.time() < deadline:
        time.sleep(0.05)
    assert srv.started, "uvicorn did not start"
    yield f"http://127.0.0.1:{port}", app
    srv.should_exit = True
    thread.join(timeout=5)


@pytest.fixture
def base(server):
    url, app = server
    # Every test starts with EAs enabled and no leftover sessions.
    br = app.state.ea_bridge
    br.state.set_ea_enabled(True)
    br.state.ea_sessions.clear()
    br.state.ea_open.clear()
    br.state.events.clear()
    br._anomaly.clear()
    br._seen.clear()
    return url


@pytest.fixture
def bridge(server):
    return server[1].state.ea_bridge


@pytest.fixture
def force_signal(monkeypatch):
    """Make the strategies vote BUY and the scorer approve, deterministically."""

    def run_all(self, df):
        return {
            "signals": {},
            "direction": 1,
            "votes_buy": 15,
            "votes_sell": 3,
            "total": 26,
            "confluence": 57.7,
            "hits": ["ma_cross(B)", "ema_trend(B)"],
        }

    monkeypatch.setattr(StrategyEngine, "run_all", run_all)
    monkeypatch.setattr(SignalScorer, "score", lambda self, f, d, c: 81.5)


def post(base, path, body, headers=HEADERS):
    return requests.post(base + path, json=body, headers=headers, timeout=10)


class TestAuthentication:
    def test_ea_routes_reject_missing_key(self, base):
        for path, body in [
            ("/api/ea/register", IDENT),
            ("/api/ea/heartbeat", IDENT),
            ("/api/ea/trades", IDENT),
            ("/api/ea/signal", _signal_body()),
        ]:
            assert post(base, path, body, headers={}).status_code == 401

    def test_ea_routes_reject_wrong_key(self, base):
        r = post(base, "/api/ea/register", IDENT, headers={"X-DeltaForge-EA-Key": "no"})
        assert r.status_code == 401

    def test_status_is_public_and_read_only(self, base):
        r = requests.get(base + "/api/ea/status", timeout=10)
        assert r.status_code == 200
        assert set(r.json()) == {"enabled", "sessions"}

    def test_key_and_control_need_a_user_token(self, base):
        assert requests.get(base + "/api/ea/key", timeout=10).status_code == 401
        r = requests.post(base + "/api/ea/control", json={"enabled": False}, timeout=10)
        assert r.status_code == 401

    def test_key_and_control_work_with_a_user_token(self, base):
        reg = requests.post(
            base + "/api/auth/register",
            json={"name": "T", "email": "t@desk.com", "password": "hunter2pass"},
            timeout=10,
        )
        token = reg.json()["token"]
        auth = {"Authorization": f"Bearer {token}"}
        got = requests.get(base + "/api/ea/key", headers=auth, timeout=10).json()
        assert got == {"key": KEY, "header": "X-DeltaForge-EA-Key"}
        r = requests.post(
            base + "/api/ea/control", json={"enabled": False}, headers=auth, timeout=10
        )
        assert r.json() == {"ok": True, "enabled": False}
        hb = post(
            base, "/api/ea/heartbeat", {**IDENT, "balance": 1, "equity": 1}
        ).json()
        assert hb["trading_enabled"] is False
        requests.post(
            base + "/api/ea/control", json={"enabled": True}, headers=auth, timeout=10
        )


class TestRegisterAndHeartbeat:
    def test_register_returns_server_config_for_the_ea(self, base):
        r = post(base, "/api/ea/register", {**IDENT, "balance": 10000, "equity": 10000})
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True and body["trading_enabled"] is True
        # Flat keys the EA's JSON reader relies on.
        for key in (
            "min_ml_score",
            "trail_enabled",
            "trail_type",
            "trail_atr_mult",
            "trail_atr_period",
            "trail_percent",
            "trail_dollar",
            "trail_time_mins",
            "trail_volatility_mult",
        ):
            assert key in body

    def test_register_makes_the_ea_visible_with_a_masked_account(self, base):
        post(base, "/api/ea/register", {**IDENT, "balance": 5000, "equity": 5001})
        sessions = requests.get(base + "/api/ea/status", timeout=10).json()["sessions"]
        assert len(sessions) == 1
        s = sessions[0]
        assert s["online"] is True and s["platform"] == "MT5"
        assert s["account"] == "***345" and "5012345" not in str(s)
        assert s["balance"] == 5000

    def test_heartbeat_publishes_positions_to_the_dashboard(self, base):
        pos = {
            "ticket": 9001,
            "symbol": "EURUSD",
            "side": "buy",
            "lots": 0.1,
            "open_price": 1.1,
            "sl": 1.095,
            "tp": 1.11,
            "profit": 12.5,
            "open_time": 1_700_000_000,
            "comment": "DF|abcd1234|1h",
        }
        r = post(
            base,
            "/api/ea/heartbeat",
            {**IDENT, "balance": 1, "equity": 1, "positions": [pos]},
        )
        assert r.status_code == 200
        state = requests.get(base + "/api/state", timeout=10).json()
        trade = next(t for t in state["open_trades"] if t["ticket"] == "9001")
        assert trade["side"] == "BUY" and trade["source"] == "MT5"
        assert trade["decision_id"] == "abcd1234" and trade["pnl"] == 12.5
        assert state["ea"]["sessions"][0]["open_positions"] == 1

    def test_new_position_after_first_sync_raises_an_entry_event(self, base):
        post(
            base,
            "/api/ea/heartbeat",
            {**IDENT, "balance": 1, "equity": 1, "positions": []},
        )
        pos = {
            "ticket": 7,
            "symbol": "EURUSD",
            "side": "sell",
            "lots": 0.1,
            "open_price": 1.1,
        }
        post(
            base,
            "/api/ea/heartbeat",
            {**IDENT, "balance": 1, "equity": 1, "positions": [pos]},
        )
        events = requests.get(base + "/api/state", timeout=10).json()["events"]
        assert any(e["type"] == "ENTRY" and "SELL" in e["message"] for e in events)

    def test_first_sync_does_not_replay_existing_positions_as_entries(self, base):
        pos = {
            "ticket": 56,
            "symbol": "GBPUSD",
            "side": "buy",
            "lots": 0.1,
            "open_price": 1.2345,
        }
        body = {**IDENT, "balance": 1, "equity": 1, "positions": [pos]}
        post(base, "/api/ea/heartbeat", body)
        state = requests.get(base + "/api/state", timeout=10).json()
        assert any(t["ticket"] == "56" for t in state["open_trades"])
        assert not any(e["type"] == "ENTRY" for e in state["events"])

    def test_bad_platform_is_rejected(self, base):
        r = post(base, "/api/ea/register", {**IDENT, "platform": "MT6"})
        assert r.status_code == 422

    def test_numeric_account_is_accepted(self, base):
        r = post(base, "/api/ea/register", {**IDENT, "account": 5012345})
        assert r.status_code == 200


class TestSignal:
    def test_real_pipeline_returns_a_well_formed_decision(self, base):
        r = post(base, "/api/ea/signal", _signal_body())
        assert r.status_code == 200
        d = r.json()
        for key in (
            "decision_id",
            "action",
            "direction",
            "reason",
            "confluence",
            "ml_score",
            "probability",
            "votes_buy",
            "votes_sell",
            "total",
            "hits",
            "entry",
            "sl",
            "tp",
            "lots",
            "risk_usd",
            "trading_enabled",
        ):
            assert key in d, key
        assert d["action"] in ("BUY", "SELL", "NONE")
        assert d["total"] == 26

    def test_approved_buy_has_consistent_stops_and_size(self, base, force_signal):
        body = _signal_body()
        r = post(base, "/api/ea/signal", body)
        d = r.json()
        assert d["action"] == "BUY" and d["direction"] == 1 and d["reason"] == "ok"
        assert d["entry"] == pytest.approx(body["ask"], abs=1e-5)
        assert d["sl"] < d["entry"] < d["tp"]
        assert 0.01 <= d["lots"] <= 1.0
        assert d["risk_usd"] <= 50.0 + 1e-6
        assert len(d["decision_id"]) == 8
        assert d["ml_score"] == 81.5

    def test_signal_is_published_to_the_dashboard(self, base, force_signal):
        post(base, "/api/ea/signal", _signal_body())
        sig = requests.get(base + "/api/signals", timeout=10).json()["signals"]
        row = sig["EURUSD"]["1h"]
        assert row["direction"] == "BUY" and row["source"] == "MT5"

    def test_risk_gate_uses_the_positions_the_ea_reports(self, base, force_signal):
        crowded = [
            {"ticket": i, "symbol": "EURUSD", "side": "buy", "lots": 0.1}
            for i in range(2)
        ]
        d = post(base, "/api/ea/signal", _signal_body(positions=crowded)).json()
        assert d["action"] == "NONE" and d["reason"].startswith("risk_blocked")

    def test_paused_ea_gets_no_trades(self, base, bridge, force_signal):
        bridge.state.set_ea_enabled(False)
        d = post(base, "/api/ea/signal", _signal_body()).json()
        assert d["action"] == "NONE" and d["reason"] == "paused"
        assert d["trading_enabled"] is False

    def test_too_few_bars_is_reported_not_an_error(self, base):
        body = _signal_body()
        body["bars"]["1h"] = body["bars"]["1h"][-50:]
        d = post(base, "/api/ea/signal", body).json()
        assert d["reason"] == "insufficient_bars" and d["action"] == "NONE"

    def test_missing_requested_timeframe_is_a_client_error(self, base):
        body = _signal_body(timeframe="15m")
        assert post(base, "/api/ea/signal", body).status_code == 422

    def test_unknown_timeframe_is_a_client_error(self, base):
        assert (
            post(base, "/api/ea/signal", _signal_body(timeframe="2h")).status_code
            == 422
        )

    def test_malformed_bars_are_a_client_error(self, base):
        body = _signal_body()
        body["bars"]["1h"] = [[1, 2, 3]]
        assert post(base, "/api/ea/signal", body).status_code == 422

    def test_unusable_symbol_spec_is_refused_safely(self, base, force_signal):
        d = post(
            base, "/api/ea/signal", _signal_body(spec={**SPEC, "tick_value": 0})
        ).json()
        assert d["action"] == "NONE" and d["reason"] == "bad_symbol_spec"


class TestTradesAndLearning:
    def _closed(self, ticket="111", profit=42.5, comment="DF|%s|1h"):
        return {
            "ticket": ticket,
            "position": "9001",
            "symbol": "EURUSD",
            "side": "buy",
            "lots": 0.1,
            "open_price": 1.1,
            "close_price": 1.1042,
            "open_time": 1_700_000_000,
            "close_time": 1_700_003_600,
            "profit": profit,
            "comment": comment,
        }

    def test_closed_trade_reaches_dashboard_without_touching_sandbox_balance(
        self, base
    ):
        before = requests.get(base + "/api/state", timeout=10).json()["account"][
            "balance"
        ]
        r = post(
            base,
            "/api/ea/trades",
            {**IDENT, "closed": [self._closed(comment="manual")]},
        )
        assert r.json() == {"ok": True, "accepted": 1, "duplicates": 0, "learned": 0}
        state = requests.get(base + "/api/state", timeout=10).json()
        assert state["account"]["balance"] == before
        trade = next(t for t in state["closed_trades"] if t["ticket"] == "111")
        assert trade["pnl"] == 42.5 and trade["source"] == "MT5"
        sess = state["ea"]["sessions"][0]
        assert (
            sess["closed_trades"] == 1
            and sess["wins"] == 1
            and sess["net_profit"] == 42.5
        )

    def test_resending_a_closed_trade_is_idempotent(self, base):
        body = {**IDENT, "closed": [self._closed(ticket="222", comment="manual")]}
        post(base, "/api/ea/trades", body)
        again = post(base, "/api/ea/trades", body).json()
        assert again["accepted"] == 0 and again["duplicates"] == 1
        state = requests.get(base + "/api/state", timeout=10).json()
        assert sum(1 for t in state["closed_trades"] if t["ticket"] == "222") == 1

    def test_closed_trade_teaches_the_online_learner(self, base, bridge, force_signal):
        recorded = []

        class _Spy:
            def record(self, features, direction, confluence, pnl):
                recorded.append((len(features), direction, confluence, pnl))

        bridge.learner = _Spy()
        decision = post(base, "/api/ea/signal", _signal_body()).json()
        assert decision["action"] == "BUY"
        comment = f"DF|{decision['decision_id']}|1h"
        r = post(
            base,
            "/api/ea/trades",
            {**IDENT, "closed": [self._closed(ticket="333", comment=comment)]},
        )
        assert r.json()["learned"] == 1
        assert recorded == [(10, 1, 57.7, 42.5)]
        # The decision context is consumed, so a duplicate ticket cannot teach twice.
        again = post(
            base,
            "/api/ea/trades",
            {**IDENT, "closed": [self._closed(ticket="334", comment=comment)]},
        )
        assert again.json()["learned"] == 0

    def test_loss_is_reported_as_an_exit_loss_event(self, base):
        post(
            base,
            "/api/ea/trades",
            {
                **IDENT,
                "closed": [self._closed(ticket="444", profit=-20.0, comment="manual")],
            },
        )
        events = requests.get(base + "/api/state", timeout=10).json()["events"]
        assert any(e["type"] == "EXIT_LOSS" for e in events)


class TestAnomaly:
    def test_price_shock_flags_the_ea_and_blocks_signals(self, base, force_signal):
        # Build a calm history, then a sudden jump: the Z-score check must fire.
        rng = np.random.default_rng(1)
        for px in 1.10 + rng.normal(0, 0.0002, 40):
            post(
                base,
                "/api/ea/heartbeat",
                {
                    **IDENT,
                    "balance": 1,
                    "equity": 1,
                    "bid": float(px),
                    "ask": float(px) + 0.00005,
                    "volume": 100,
                },
            )
        shock = post(
            base,
            "/api/ea/heartbeat",
            {
                **IDENT,
                "balance": 1,
                "equity": 1,
                "bid": 1.30,
                "ask": 1.30005,
                "volume": 100,
            },
        ).json()
        assert shock["anomaly"] is True and "Z-score" in shock["anomaly_reason"]
        d = post(base, "/api/ea/signal", _signal_body()).json()
        assert d["action"] == "NONE" and d["reason"] == "anomaly"
