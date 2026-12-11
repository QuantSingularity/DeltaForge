"""DeltaForge - shared secret that authenticates MetaTrader EAs to the API."""

from __future__ import annotations

import hmac
import os
import secrets

# Same data directory rule as api/auth.py (kept independent so importing the
# bridge never imports the api package, which would be circular).
_DATA_DIR = os.environ.get(
    "DELTAFORGE_DATA_DIR", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
_KEY_PATH = os.path.join(_DATA_DIR, ".ea_key")


def load_ea_key() -> str:
    """
    Return the EA API key.

    ``DELTAFORGE_EA_KEY`` wins when set. Otherwise a random key is generated
    once and persisted (mode 0600) in the data directory, so every EA keeps
    working across restarts. On a read-only filesystem a process-lifetime key
    is used instead.
    """
    env = os.environ.get("DELTAFORGE_EA_KEY")
    if env:
        return env.strip()
    try:
        with open(_KEY_PATH, "r", encoding="utf-8") as fh:
            stored = fh.read().strip()
        if stored:
            return stored
    except FileNotFoundError:
        pass
    key = secrets.token_urlsafe(24)
    try:
        with open(_KEY_PATH, "w", encoding="utf-8") as fh:
            fh.write(key)
        os.chmod(_KEY_PATH, 0o600)
    except OSError:
        pass
    return key


def keys_match(provided: str | None, expected: str) -> bool:
    """Constant-time comparison; an empty key never matches."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))
