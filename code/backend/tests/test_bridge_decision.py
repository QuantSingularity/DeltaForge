"""Unit tests for the shared decision pipeline (backend/bridge/decision.py)."""

import copy

import numpy as np
import pandas as pd
import pytest
from ai_models.scoring.signal_scorer import SignalScorer
from backend.bridge import decision as dec
from backend.bridge.decision import (
    DecisionEngine,
    SymbolSpec,
    bars_to_df,
    htf_confirms,
    normalize_timeframe,
    size_lots,
)
from backend.strategies.engine import StrategyEngine
from testkit import make_ohlcv

SPEC = SymbolSpec(
    digits=5,
    point=0.00001,
    tick_size=0.00001,
    tick_value=1.0,
    volume_min=0.01,
    volume_max=100.0,
    volume_step=0.01,
    stops_level=10,
)
RISK = {"risk_percent": 1.0, "max_loss_per_trade": 50.0, "max_lot_size": 1.0}


def _trend(n=120, slope=0.002, seed=3):
    """A steadily trending series, up for slope > 0 and down for slope < 0."""
    rng = np.random.default_rng(seed)
    close = 100 * np.cumprod(1 + slope + rng.normal(0, 0.0005, n))
    return pd.DataFrame(
        {
            "open": close * 0.999,
            "high": close * 1.002,
            "low": close * 0.998,
            "close": close,
            "volume": np.full(n, 1000.0),
        },
        index=pd.date_range("2024-01-01", periods=n, freq="1h"),
    )


class TestTimeframes:
    @pytest.mark.parametrize(
        "raw,expected",
        [("15m", "15m"), ("M15", "15m"), ("H1", "1h"), (" 4H ", "4h"), ("d1", "1d")],
    )
    def test_aliases(self, raw, expected):
        assert normalize_timeframe(raw) == expected

    def test_rejects_unknown(self):
        with pytest.raises(ValueError):
            normalize_timeframe("2h")


class TestBarsToDf:
    def test_sorts_dedupes_and_indexes_by_time(self):
        rows = [
            [3600, 1, 2, 0.5, 1.5, 10],
            [0, 1, 2, 0.5, 1.0, 10],
            [3600, 9, 9, 9, 9, 9],  # duplicate timestamp
        ]
        df = bars_to_df(rows)
        assert list(df.columns) == ["open", "high", "low", "close", "volume"]
        assert len(df) == 2 and df.index.is_monotonic_increasing
        assert df["close"].iloc[0] == 1.0

    def test_drops_non_finite_and_non_positive_rows(self):
        rows = [
            [0, 1, 2, 0.5, 1.0, 10],
            [60, 1, 2, 0.5, float("nan"), 10],
            [120, 1, 2, 0.5, 0, 10],
        ]
        assert len(bars_to_df(rows)) == 1

    def test_rejects_short_rows(self):
        with pytest.raises(ValueError):
            bars_to_df([[1, 2, 3]])


class TestHtfConfirms:
    def test_uptrend_confirms_buy_and_rejects_sell(self):
        up = _trend(slope=0.002)
        dfs = {"1h": up, "4h": up}
        assert htf_confirms(dfs, "15m", 1) is True
        assert htf_confirms(dfs, "15m", -1) is False

    def test_downtrend_confirms_sell_and_rejects_buy(self):
        down = _trend(slope=-0.002)
        dfs = {"1h": down, "4h": down}
        assert htf_confirms(dfs, "15m", -1) is True
        assert htf_confirms(dfs, "15m", 1) is False

    def test_require_both_needs_every_timeframe_to_agree(self):
        dfs = {"1h": _trend(slope=0.002), "4h": _trend(slope=-0.002)}
        assert htf_confirms(dfs, "15m", 1, require_both=False) is True
        assert htf_confirms(dfs, "15m", 1, require_both=True) is False

    def test_missing_or_short_higher_timeframe_never_blocks(self):
        assert htf_confirms({}, "15m", 1) is True
        assert htf_confirms({"1h": _trend(n=30), "4h": None}, "15m", 1) is True

    def test_daily_has_no_higher_timeframe(self):
        assert htf_confirms({}, "1d", -1) is True


class TestSizeLots:
    def test_risk_is_capped_by_max_loss_per_trade(self):
        # 1% of 10,000 is $100 but the cap is $50. A 500-tick stop at $1 per tick
        # per lot risks $500 per lot, so $50 buys 0.10 lots.
        lots, risk = size_lots(10_000, 1.1000, 1.0950, SPEC, RISK)
        assert lots == 0.10 and risk == pytest.approx(50.0)

    def test_risk_percent_applies_when_below_the_cap(self):
        lots, risk = size_lots(2_000, 1.1000, 1.0950, SPEC, RISK)  # 1% = $20
        assert lots == 0.04 and risk == pytest.approx(20.0)

    def test_sell_side_sizes_the_same(self):
        buy_lots, buy_risk = size_lots(10_000, 1.1000, 1.0950, SPEC, RISK)
        sell_lots, sell_risk = size_lots(10_000, 1.1000, 1.1050, SPEC, RISK)
        assert buy_lots == sell_lots
        assert buy_risk == pytest.approx(sell_risk)

    def test_clamped_to_max_lot_size(self):
        lots, _ = size_lots(1_000_000, 1.1000, 1.0999, SPEC, RISK)
        assert lots == 1.0

    def test_raised_to_the_broker_minimum(self):
        lots, risk = size_lots(10_000, 1.1000, 1.0000, SPEC, RISK)  # huge stop
        assert lots == 0.01 and risk > 50  # caller must reject via the dollar cap

    def test_rounds_down_to_the_lot_step(self):
        spec = SymbolSpec(**{**SPEC.__dict__, "volume_step": 0.05, "volume_min": 0.05})
        lots, _ = size_lots(10_000, 1.1000, 1.0950, spec, RISK)
        assert lots == pytest.approx(0.10)

    def test_unusable_spec_returns_zero(self):
        assert size_lots(10_000, 1.1, 1.09, SymbolSpec(), RISK) == (0.0, 0.0)
        assert size_lots(10_000, 1.1, 0.0, SPEC, RISK) == (0.0, 0.0)
        assert size_lots(10_000, 1.1, 1.1, SPEC, RISK) == (0.0, 0.0)


@pytest.fixture
def cfg(base_config):
    c = copy.deepcopy(base_config)
    c["min_ml_score"] = 0.0
    return c


@pytest.fixture
def engine(cfg):
    return DecisionEngine(lambda: cfg, scorer=SignalScorer())


@pytest.fixture
def df():
    d = make_ohlcv(300, seed=11)
    scale = 1.10 / float(d["close"].iloc[0])
    for col in ("open", "high", "low", "close"):
        d[col] = d[col] * scale
    return d


def _vote(direction, confluence=60.0):
    def run_all(self, frame):
        return {
            "signals": {},
            "direction": direction,
            "votes_buy": 16 if direction == 1 else 2,
            "votes_sell": 16 if direction == -1 else 2,
            "total": 26,
            "confluence": confluence,
            "hits": ["ma_cross(B)"] * 3,
        }

    return run_all


def _eval(engine, df, **kw):
    args = dict(
        symbol="EURUSD",
        timeframe="1h",
        dfs={"1h": df, "4h": df, "1d": df},
        positions=[],
        balance=10_000.0,
        bid=float(df["close"].iloc[-1]),
        ask=float(df["close"].iloc[-1]) + 0.00008,
        spec=SPEC,
    )
    args.update(kw)
    return engine.evaluate(**args)


class TestEvaluate:
    def test_too_few_bars(self, engine, df):
        out = _eval(engine, df, dfs={"1h": df.iloc[-50:]})
        assert out["reason"] == "insufficient_bars" and out["action"] == "NONE"

    def test_risk_gate_blocks_before_any_analysis(self, engine, df):
        crowded = [{"symbol": "EURUSD", "side": "buy"}] * 2
        out = _eval(engine, df, positions=crowded)
        assert out["reason"].startswith("risk_blocked") and out["total"] == 0

    def test_no_signal_still_reports_votes(self, engine, df, monkeypatch):
        monkeypatch.setattr(StrategyEngine, "run_all", _vote(0, confluence=0.0))
        out = _eval(engine, df)
        assert out["reason"] == "no_signal" and out["total"] == 26

    def test_confluence_below_forty_is_no_signal(self, engine, df, monkeypatch):
        monkeypatch.setattr(StrategyEngine, "run_all", _vote(1, confluence=39.0))
        assert _eval(engine, df)["action"] == "NONE"

    def test_htf_rejection(self, engine, df, monkeypatch):
        monkeypatch.setattr(StrategyEngine, "run_all", _vote(1))
        monkeypatch.setattr(dec, "htf_confirms", lambda *a, **k: False)
        out = _eval(engine, df)
        assert out["reason"] == "htf_rejected" and out["action"] == "NONE"
        assert out["confluence"] == 60.0

    def test_htf_check_can_be_switched_off_in_config(
        self, engine, cfg, df, monkeypatch
    ):
        monkeypatch.setattr(StrategyEngine, "run_all", _vote(1))
        monkeypatch.setattr(dec, "htf_confirms", lambda *a, **k: False)
        cfg["htf_confirmation"]["enabled"] = False
        assert _eval(engine, df)["reason"] == "ok"

    def test_ml_rejection_uses_the_configured_threshold(
        self, engine, cfg, df, monkeypatch
    ):
        monkeypatch.setattr(StrategyEngine, "run_all", _vote(1))
        cfg["htf_confirmation"]["enabled"] = False
        cfg["min_ml_score"] = 100.0
        out = _eval(engine, df)
        assert out["reason"] == "ml_rejected" and out["ml_score"] > 0

    def test_approved_buy(self, engine, cfg, df, monkeypatch):
        monkeypatch.setattr(StrategyEngine, "run_all", _vote(1))
        cfg["htf_confirmation"]["enabled"] = False
        out = _eval(engine, df)
        assert out["reason"] == "ok" and out["action"] == "BUY"
        assert out["sl"] < out["entry"] < out["tp"]
        assert out["entry"] == pytest.approx(
            float(df["close"].iloc[-1]) + 0.00008, abs=1e-5
        )
        assert out["lots"] > 0 and out["risk_usd"] <= 50.0
        ctx = engine.peek_pending(out["decision_id"])
        assert ctx["direction"] == 1 and len(ctx["features"]) == 10

    def test_approved_sell_enters_at_the_bid(self, engine, cfg, df, monkeypatch):
        monkeypatch.setattr(StrategyEngine, "run_all", _vote(-1))
        cfg["htf_confirmation"]["enabled"] = False
        out = _eval(engine, df)
        assert out["action"] == "SELL"
        assert out["entry"] == pytest.approx(float(df["close"].iloc[-1]), abs=1e-5)
        assert out["tp"] < out["entry"] < out["sl"]

    def test_stop_is_widened_to_the_brokers_minimum_distance(
        self, engine, cfg, df, monkeypatch
    ):
        monkeypatch.setattr(StrategyEngine, "run_all", _vote(1))
        cfg["htf_confirmation"]["enabled"] = False
        cfg["risk"]["max_loss_per_trade"] = 1_000_000.0  # keep the dollar cap out of it
        natural = _eval(engine, df)
        assert natural["reason"] == "ok"
        natural_dist = natural["entry"] - natural["sl"]

        # Require a stop three times the natural one.
        min_points = natural_dist * 3 / SPEC.point
        strict = SymbolSpec(**{**SPEC.__dict__, "stops_level": min_points})
        out = _eval(engine, df, spec=strict)
        assert out["reason"] == "ok"
        assert out["entry"] - out["sl"] == pytest.approx(
            min_points * SPEC.point * 1.2, rel=1e-3
        )
        assert out["tp"] > out["entry"]

    def test_dollar_cap_rejects_a_minimum_lot_that_risks_too_much(
        self, engine, cfg, df, monkeypatch
    ):
        monkeypatch.setattr(StrategyEngine, "run_all", _vote(1))
        cfg["htf_confirmation"]["enabled"] = False
        cfg["risk"]["max_loss_per_trade"] = 0.01
        assert _eval(engine, df)["reason"] == "risk_exceeds_cap"

    def test_bad_spec_is_refused(self, engine, cfg, df, monkeypatch):
        monkeypatch.setattr(StrategyEngine, "run_all", _vote(1))
        cfg["htf_confirmation"]["enabled"] = False
        assert _eval(engine, df, spec=SymbolSpec())["reason"] == "bad_symbol_spec"

    def test_pending_contexts_are_bounded(self, engine):
        for i in range(engine.MAX_PENDING + 25):
            engine._remember(f"{i:08x}", {"i": i})
        assert len(engine._pending) == engine.MAX_PENDING
        assert engine.peek_pending(f"{0:08x}") is None

    def test_pop_pending_consumes_the_context(self, engine):
        engine._remember("deadbeef", {"x": 1})
        assert engine.pop_pending("deadbeef") == {"x": 1}
        assert engine.pop_pending("deadbeef") is None
