"""
DeltaForge - signal decision pipeline shared by the terminal bot and the EA bridge.

The pipeline is the one the terminal bot has always used:

    StrategyEngine vote -> confluence gate -> higher-timeframe confirmation
    -> feature extraction + ML score -> ATR stop/target -> risk gates -> size

``htf_confirms`` is used by both ``DeltaForgeBot`` and the bridge so the
higher-timeframe rule has exactly one implementation. ``DecisionEngine`` wraps
the whole pipeline for MetaTrader clients, which send closed bars and symbol
specifications and receive a ready-to-execute decision (direction, stop, target
and lot size).
"""

from __future__ import annotations

import logging
import math
import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd
from ai_models.features.feature_extractor import FeatureExtractor
from ai_models.scoring.signal_scorer import SignalScorer

from ..risk.risk_manager import RiskManager
from ..strategies.engine import StrategyEngine
from ..strategies.indicators import SIGNAL_BUY, SIGNAL_NONE, SIGNAL_SELL, _adx

logger = logging.getLogger("DeltaForge.Bridge")

TIMEFRAMES = ("15m", "1h", "4h", "1d")

# Higher timeframes consulted for each scan timeframe.
HTF_MAP: Dict[str, List[str]] = {
    "15m": ["1h", "4h"],
    "1h": ["4h", "1d"],
    "4h": ["1d"],
    "1d": [],
}

# Accepted spellings for a timeframe, mapped to the canonical name.
_TF_ALIASES = {
    "15m": "15m",
    "m15": "15m",
    "1h": "1h",
    "h1": "1h",
    "4h": "4h",
    "h4": "4h",
    "1d": "1d",
    "d1": "1d",
}

MIN_BARS = 200  # the bot refuses to scan a symbol with fewer bars
MIN_HTF_BARS = 50
MIN_CONFLUENCE = 40.0

_SIDE = {SIGNAL_BUY: "buy", SIGNAL_SELL: "sell"}
_ACTION = {SIGNAL_BUY: "BUY", SIGNAL_SELL: "SELL", SIGNAL_NONE: "NONE"}


def normalize_timeframe(tf: str) -> str:
    """Return the canonical timeframe name or raise ``ValueError``."""
    key = str(tf).strip().lower()
    if key not in _TF_ALIASES:
        raise ValueError(f"Unsupported timeframe {tf!r}; use one of {list(TIMEFRAMES)}")
    return _TF_ALIASES[key]


def htf_confirms(
    dfs: Mapping[str, Optional[pd.DataFrame]],
    tf: str,
    direction: int,
    require_both: bool = False,
) -> bool:
    """
    Higher-timeframe confirmation of a signal on ``tf``.

    A higher timeframe agrees with a BUY when its 20-EMA slopes up and the
    trend is either weak (ADX below 20) or led by +DI; SELL mirrors that. A
    missing or short higher-timeframe series never blocks a signal. With
    ``require_both`` every higher timeframe must agree, otherwise any one may.
    """
    htfs = HTF_MAP.get(tf, [])
    if not htfs:
        return True
    results = []
    for htf in htfs:
        df = dfs.get(htf)
        if df is None or len(df) < MIN_HTF_BARS:
            results.append(True)
            continue
        ema = df["close"].ewm(span=20, adjust=False).mean()
        slope = ema.iloc[-1] - ema.iloc[-2]
        adx, pos_di, neg_di = _adx(df)
        adx_val = adx.iloc[-1] if not pd.isna(adx.iloc[-1]) else 0
        htf_buy = slope > 0 and (adx_val < 20 or pos_di.iloc[-1] >= neg_di.iloc[-1])
        htf_sell = slope < 0 and (adx_val < 20 or neg_di.iloc[-1] >= pos_di.iloc[-1])
        results.append((direction == 1 and htf_buy) or (direction == -1 and htf_sell))
    return all(results) if require_both else any(results)


def bars_to_df(bars: List[List[float]]) -> pd.DataFrame:
    """
    Convert ``[[time, open, high, low, close, volume], ...]`` into the OHLCV
    frame the strategies expect (time-indexed, ascending, de-duplicated).
    """
    arr = np.asarray(bars, dtype=float)
    if arr.ndim != 2 or arr.shape[1] < 6:
        raise ValueError("bars must be rows of [time, open, high, low, close, volume]")
    df = pd.DataFrame(
        arr[:, :6], columns=["timestamp", "open", "high", "low", "close", "volume"]
    )
    df = df[np.isfinite(df).all(axis=1) & (df["close"] > 0)]
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="s")
    df = df.drop_duplicates("timestamp").set_index("timestamp").sort_index()
    return df


@dataclass
class SymbolSpec:
    """Broker symbol parameters needed to size and validate an order."""

    digits: int = 5
    point: float = 0.0
    tick_size: float = 0.0
    tick_value: float = 0.0
    volume_min: float = 0.0
    volume_max: float = 0.0
    volume_step: float = 0.0
    stops_level: float = 0.0  # minimum stop distance, in points

    def usable_for_sizing(self) -> bool:
        return (
            self.tick_size > 0
            and self.tick_value > 0
            and self.volume_min > 0
            and self.volume_max >= self.volume_min
            and self.volume_step > 0
        )


def size_lots(
    balance: float, entry: float, sl: float, spec: SymbolSpec, risk_cfg: dict
) -> Tuple[float, float]:
    """
    Lot size for a fixed-fractional risk, matching the EAs' local sizing.

    Risk is the smaller of ``risk_percent`` of the balance and
    ``max_loss_per_trade`` dollars. Returns ``(lots, dollar_risk_at_those_lots)``,
    or ``(0.0, 0.0)`` when the symbol specification cannot support sizing.
    """
    if not spec.usable_for_sizing() or sl <= 0 or entry <= 0:
        return 0.0, 0.0
    risk_pct = float(risk_cfg.get("risk_percent", 1.0))
    max_loss = float(risk_cfg.get("max_loss_per_trade", 50.0))
    max_lot = min(float(risk_cfg.get("max_lot_size", 1.0)), spec.volume_max)
    risk_amount = min(max(balance, 0.0) * risk_pct / 100.0, max_loss)

    sl_ticks = abs(entry - sl) / spec.tick_size
    if sl_ticks <= 0:
        return 0.0, 0.0
    per_lot_risk = sl_ticks * spec.tick_value
    lots = risk_amount / per_lot_risk if risk_amount > 0 else 0.0
    lots = max(spec.volume_min, min(max_lot, lots))
    lots = math.floor(lots / spec.volume_step + 1e-9) * spec.volume_step
    lots = max(spec.volume_min, lots)
    decimals = (
        max(0, int(round(-math.log10(spec.volume_step)))) if spec.volume_step < 1 else 0
    )
    lots = round(lots, decimals)
    return float(lots), float(lots * per_lot_risk)


class DecisionEngine:
    """Runs the full signal pipeline for one symbol and timeframe."""

    MAX_PENDING = 2000

    def __init__(
        self,
        cfg_provider: Callable[[], dict],
        scorer: Optional[SignalScorer] = None,
        extractor: Optional[FeatureExtractor] = None,
    ):
        self._cfg_provider = cfg_provider
        self.scorer = scorer if scorer is not None else SignalScorer()
        self.extractor = extractor if extractor is not None else FeatureExtractor()
        self.risk = RiskManager(cfg_provider())
        self.lock = threading.RLock()
        # decision_id -> context kept until the trade closes and is learned from
        self._pending: "OrderedDict[str, dict]" = OrderedDict()

    # ── learning hand-off ─────────────────────────────────────────────
    def pop_pending(self, decision_id: str) -> Optional[dict]:
        with self.lock:
            return self._pending.pop(decision_id, None)

    def peek_pending(self, decision_id: str) -> Optional[dict]:
        with self.lock:
            return self._pending.get(decision_id)

    def _remember(self, decision_id: str, ctx: dict) -> None:
        with self.lock:
            self._pending[decision_id] = ctx
            while len(self._pending) > self.MAX_PENDING:
                self._pending.popitem(last=False)

    # ── the pipeline ──────────────────────────────────────────────────
    def evaluate(
        self,
        *,
        symbol: str,
        timeframe: str,
        dfs: Mapping[str, Optional[pd.DataFrame]],
        positions: List[dict],
        balance: float,
        bid: float,
        ask: float,
        spec: SymbolSpec,
    ) -> dict:
        cfg = self._cfg_provider()
        self.risk.reload(cfg)
        risk_cfg = cfg.get("risk", {})

        out = {
            "symbol": symbol,
            "timeframe": timeframe,
            "decision_id": "",
            "action": "NONE",
            "direction": 0,
            "reason": "no_signal",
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

        df = dfs.get(timeframe)
        if df is None or len(df) < MIN_BARS:
            out["reason"] = "insufficient_bars"
            return out

        allowed, why = self.risk.can_place_order([], positions, symbol, "buy")
        if not allowed:
            out["reason"] = f"risk_blocked: {why}"
            return out

        sig = StrategyEngine(cfg).run_all(df)
        direction = int(sig["direction"])
        confluence = float(sig["confluence"])
        out.update(
            confluence=round(confluence, 1),
            votes_buy=int(sig["votes_buy"]),
            votes_sell=int(sig["votes_sell"]),
            total=int(sig["total"]),
            hits=" ".join(sig["hits"][:8]),
        )
        if direction == SIGNAL_NONE or confluence < MIN_CONFLUENCE:
            return out
        out["direction"] = direction
        out["action"] = _ACTION[direction]

        htf_on = bool(cfg.get("htf_confirmation", {}).get("enabled", True))
        require_both = bool(cfg.get("htf_confirmation", {}).get("require_both", False))
        if htf_on and not htf_confirms(dfs, timeframe, direction, require_both):
            out.update(action="NONE", reason="htf_rejected")
            return out

        with self.lock:
            features = self.extractor.extract(df)
            features[9] = confluence / 100.0
            ml_score = float(self.scorer.score(features, direction, confluence))
        out["ml_score"] = round(ml_score, 1)
        out["probability"] = round(ml_score, 1)

        min_ml = float(cfg.get("min_ml_score", 60.0))
        if ml_score < min_ml:
            out.update(action="NONE", reason="ml_rejected")
            return out

        side = _SIDE[direction]
        allowed, why = self.risk.can_place_order([], positions, symbol, side)
        if not allowed:
            out.update(action="NONE", reason=f"risk_blocked: {why}")
            return out

        last_close = float(df["close"].iloc[-1])
        if side == "buy":
            entry = ask if ask > 0 else last_close
        else:
            entry = bid if bid > 0 else last_close

        sl, tp = self.risk.calculate_sl_tp(df, side, entry)
        sl, tp = self._respect_min_stop(side, entry, sl, tp, spec, risk_cfg)
        if sl <= 0 or abs(entry - sl) <= 0:
            out.update(action="NONE", reason="no_atr")
            return out

        lots, dollar_risk = size_lots(balance, entry, sl, spec, risk_cfg)
        if lots <= 0:
            out.update(action="NONE", reason="bad_symbol_spec")
            return out
        max_loss = float(risk_cfg.get("max_loss_per_trade", 50.0))
        if dollar_risk > max_loss * 1.001:
            out.update(action="NONE", reason="risk_exceeds_cap")
            return out

        digits = max(int(spec.digits), 0)
        decision_id = uuid.uuid4().hex[:8]
        out.update(
            decision_id=decision_id,
            reason="ok",
            entry=round(entry, digits),
            sl=round(sl, digits),
            tp=round(tp, digits) if tp else 0.0,
            lots=lots,
            risk_usd=round(dollar_risk, 2),
        )
        self._remember(
            decision_id,
            {
                "features": np.asarray(features, dtype=float).tolist(),
                "direction": direction,
                "confluence": confluence,
                "ml_score": ml_score,
                "symbol": symbol,
                "timeframe": timeframe,
                "hits": out["hits"],
            },
        )
        return out

    def _respect_min_stop(
        self,
        side: str,
        entry: float,
        sl: float,
        tp: float,
        spec: SymbolSpec,
        risk_cfg: dict,
    ) -> Tuple[float, float]:
        """Widen a stop that is inside the broker's minimum stop distance."""
        min_dist = spec.stops_level * spec.point
        dist = abs(entry - sl)
        if min_dist <= 0 or dist >= min_dist:
            return sl, tp
        dist = min_dist * 1.2
        rr = float(risk_cfg.get("tp_rr_ratio", 2.0))
        if side == "buy":
            sl = entry - dist
            tp = entry + dist * rr if tp else 0.0
        else:
            sl = entry + dist
            tp = entry - dist * rr if tp else 0.0
        return sl, tp
