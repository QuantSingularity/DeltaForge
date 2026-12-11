"""DeltaForge - bridge between the Python trading core and MetaTrader EAs."""

from .decision import DecisionEngine, htf_confirms, size_lots
from .router import EA_KEY_HEADER, build_ea_router
from .security import load_ea_key
from .service import BridgeError, EABridge

__all__ = [
    "DecisionEngine",
    "EA_KEY_HEADER",
    "EABridge",
    "BridgeError",
    "build_ea_router",
    "htf_confirms",
    "load_ea_key",
    "size_lots",
]
