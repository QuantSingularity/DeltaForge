"""DeltaForge - request models for the MetaTrader EA bridge (``/api/ea/*``)."""

from __future__ import annotations

from typing import Dict, List

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_BARS_PER_TIMEFRAME = 1500
MAX_TIMEFRAMES = 6


class _Base(BaseModel):
    # MetaTrader sends account numbers and tickets as JSON numbers or strings.
    model_config = ConfigDict(coerce_numbers_to_str=True, extra="ignore")


class Identity(_Base):
    """Fields every EA request carries; together they identify one EA instance."""

    platform: str = "MT5"
    account: str = Field(min_length=1, max_length=40)
    symbol: str = Field(min_length=1, max_length=40)
    magic: int = 0
    version: str = Field(default="", max_length=20)
    broker: str = Field(default="", max_length=60)
    currency: str = Field(default="", max_length=8)

    @field_validator("platform")
    @classmethod
    def _platform(cls, value: str) -> str:
        value = value.strip().upper()
        if value not in ("MT4", "MT5"):
            raise ValueError("platform must be MT4 or MT5")
        return value


class Position(_Base):
    ticket: str = "0"
    symbol: str
    side: str
    lots: float = 0.0
    open_price: float = 0.0
    sl: float = 0.0
    tp: float = 0.0
    profit: float = 0.0
    open_time: float = 0.0
    comment: str = Field(default="", max_length=64)

    @field_validator("side")
    @classmethod
    def _side(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in ("buy", "sell"):
            raise ValueError("side must be buy or sell")
        return value


class SymbolSpecIn(_Base):
    digits: int = 5
    point: float = 0.0
    tick_size: float = 0.0
    tick_value: float = 0.0
    volume_min: float = 0.0
    volume_max: float = 0.0
    volume_step: float = 0.0
    stops_level: float = 0.0


class RegisterIn(Identity):
    balance: float = 0.0
    equity: float = 0.0


class HeartbeatIn(Identity):
    balance: float = 0.0
    equity: float = 0.0
    bid: float = 0.0
    ask: float = 0.0
    volume: float = 0.0
    positions: List[Position] = Field(default_factory=list, max_length=200)


class SignalIn(Identity):
    timeframe: str
    bars: Dict[str, List[List[float]]]
    positions: List[Position] = Field(default_factory=list, max_length=200)
    balance: float = 0.0
    equity: float = 0.0
    bid: float = 0.0
    ask: float = 0.0
    spec: SymbolSpecIn = Field(default_factory=SymbolSpecIn)

    @field_validator("bars")
    @classmethod
    def _bars(cls, value: Dict[str, List[List[float]]]):
        if not value or len(value) > MAX_TIMEFRAMES:
            raise ValueError("bars must hold between 1 and 6 timeframes")
        for tf, rows in value.items():
            if len(rows) > MAX_BARS_PER_TIMEFRAME:
                raise ValueError(f"too many bars for {tf}")
        return value


class ClosedTradeIn(_Base):
    ticket: str
    position: str = ""
    symbol: str
    side: str
    lots: float = 0.0
    open_price: float = 0.0
    close_price: float = 0.0
    open_time: float = 0.0
    close_time: float = 0.0
    profit: float = 0.0
    comment: str = Field(default="", max_length=64)

    @field_validator("side")
    @classmethod
    def _side(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in ("buy", "sell"):
            raise ValueError("side must be buy or sell")
        return value


class TradesIn(Identity):
    closed: List[ClosedTradeIn] = Field(default_factory=list, max_length=200)


class ControlIn(_Base):
    enabled: bool
