"""
Static contract tests for the MetaTrader side of the EA bridge.

MetaEditor is not available in CI, so these tests cannot compile the MQL4 and
MQL5 sources. They instead pin the things that would silently break the
integration if the EAs and the server drifted apart: the two copies of the shared
include, delimiter balance, the JSON keys each side sends and reads, trail-type
codes, the higher-timeframe map and the order-comment format.
"""

import copy
import re
from pathlib import Path

import pytest
from backend.api.state import AppState
from backend.bridge import DecisionEngine, EABridge
from backend.bridge import models as m
from backend.bridge.decision import HTF_MAP, TIMEFRAMES
from backend.bridge.service import _COMMENT_RE

ROOT = Path(__file__).resolve().parents[3] / "infrastructure"
INCLUDE5 = ROOT / "mql5" / "Include" / "DeltaForgeBridge.mqh"
INCLUDE4 = ROOT / "mql4" / "Include" / "DeltaForgeBridge.mqh"
EA5 = ROOT / "mql5" / "DeltaForge_EA.mq5"
EA4 = ROOT / "mql4" / "DeltaForge_EA.mq4"
STRATEGIES5 = ROOT / "mql5" / "Include" / "Strategies.mqh"


def _read(path):
    return path.read_text(encoding="utf-8")


def _code_only(src):
    """Source with comments, string literals and char literals blanked out."""
    out, i, n = [], 0, len(src)
    while i < n:
        two = src[i : i + 2]
        if two == "//":
            while i < n and src[i] != "\n":
                i += 1
        elif two == "/*":
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif src[i] in "\"'":
            quote = src[i]
            i += 1
            while i < n and src[i] != quote:
                i += 2 if src[i] == "\\" else 1
            i += 1
            out.append(quote + quote)
        else:
            out.append(src[i])
            i += 1
    return "".join(out)


class TestSharedInclude:
    def test_mql4_and_mql5_copies_are_identical(self):
        assert _read(INCLUDE4) == _read(INCLUDE5)

    @pytest.mark.parametrize("ea", [EA4, EA5], ids=["mql4", "mql5"])
    def test_ea_includes_the_bridge(self, ea):
        assert '#include "Include\\DeltaForgeBridge.mqh"' in _read(ea)

    @pytest.mark.parametrize(
        "path", [INCLUDE5, EA4, EA5], ids=["include", "mql4", "mql5"]
    )
    def test_delimiters_balance(self, path):
        code = _code_only(_read(path))
        for open_, close in ("{}", "()", "[]"):
            assert code.count(open_) == code.count(
                close
            ), f"{path.name}: {open_}{close}"

    def test_new_include_is_plain_ascii(self):
        # The pre-existing EAs use a few panel glyphs; the new code stays ASCII.
        assert all(ord(c) < 128 for c in _read(INCLUDE5))

    def test_every_bridge_helper_that_is_called_is_defined(self):
        inc = _read(INCLUDE5)
        defined = set(
            re.findall(
                r"^\s*(?:int|double|string|bool|long|void)\s+(DF_\w+)\(", inc, re.M
            )
        )
        for path in (INCLUDE5, EA4, EA5):
            called = set(re.findall(r"\b(DF_[A-Za-z]+)\(", _code_only(_read(path))))
            assert called <= defined, f"{path.name}: undefined {called - defined}"

    @pytest.mark.parametrize("ea", [EA4, EA5], ids=["mql4", "mql5"])
    def test_ea_exposes_the_api_inputs(self, ea):
        src = _read(ea)
        for name in (
            "InpUseApi",
            "InpApiUrl",
            "InpApiKey",
            "InpApiTimeoutMs",
            "InpApiHeartbeatSecs",
            "InpApiBars",
            "InpApiHtfBars",
            "InpApiFallbackLocal",
            "InpApiSyncTrail",
        ):
            assert re.search(rf"\b{name}\b\s*=", src), f"{ea.name} is missing {name}"

    @pytest.mark.parametrize("ea", [EA4, EA5], ids=["mql4", "mql5"])
    def test_trailing_code_reads_the_runtime_settings_not_the_inputs(self, ea):
        src = _read(ea)
        name = "ManageTrails" if ea == EA4 else "ManageTrailStops"
        start = src.index(f"void {name}()")
        body = src[start : src.index("\n}\n", start)]
        assert "Inp" not in body, "trail settings must come from the g_Trail* variables"


class TestWireContract:
    def _sent_keys(self):
        return set(re.findall(r'\\"([a-z_]+)\\":', _read(INCLUDE5)))

    def _model_fields(self):
        names = set()
        for model in (
            m.Identity,
            m.RegisterIn,
            m.HeartbeatIn,
            m.SignalIn,
            m.Position,
            m.SymbolSpecIn,
            m.ClosedTradeIn,
            m.TradesIn,
        ):
            names |= set(model.model_fields)
        return names

    def test_every_key_the_ea_sends_is_a_server_field(self):
        unknown = self._sent_keys() - self._model_fields()
        assert not unknown, f"EA sends keys the server ignores: {unknown}"

    @pytest.mark.parametrize(
        "model",
        [
            m.Identity,
            m.RegisterIn,
            m.HeartbeatIn,
            m.SignalIn,
            m.Position,
            m.ClosedTradeIn,
        ],
    )
    def test_every_required_server_field_is_sent_by_the_ea(self, model):
        required = {n for n, f in model.model_fields.items() if f.is_required()}
        assert required <= self._sent_keys(), required - self._sent_keys()

    def _server_reply_keys(self, base_config):
        cfg = copy.deepcopy(base_config)
        state = AppState()
        bridge = EABridge(state, lambda: cfg, DecisionEngine(lambda: cfg), None, "k")
        ident = {"platform": "MT5", "account": "1", "symbol": "EURUSD"}
        keys = set(bridge.register(m.RegisterIn(**ident)))
        keys |= set(bridge.heartbeat(m.HeartbeatIn(**ident)))
        keys |= set(bridge._blank("EURUSD", "1h", "x")) | set(bridge.config_payload())
        keys |= {"ok"}
        return keys

    def test_every_key_the_ea_reads_exists_in_the_servers_replies(self, base_config):
        read = set(
            re.findall(r'DF_Get(?:Num|Str|Bool)\(\w+,\s*"([a-z_]+)"', _read(INCLUDE5))
        )
        read |= set(re.findall(r'DF_FindValue\(\w+,\s*"([a-z_]+)"', _read(INCLUDE5)))
        assert read, "found no reads: the pattern needs updating"
        missing = read - self._server_reply_keys(base_config)
        assert not missing, f"EA reads keys the server never sends: {missing}"

    def test_decision_keys_the_server_sends_are_all_read_by_the_ea(self, base_config):
        read = set(
            re.findall(r'DF_Get(?:Num|Str|Bool)\(\w+,\s*"([a-z_]+)"', _read(INCLUDE5))
        )
        cfg = copy.deepcopy(base_config)
        bridge = EABridge(
            AppState(), lambda: cfg, DecisionEngine(lambda: cfg), None, "k"
        )
        # The EA must consume every field it needs to execute a trade.
        for key in ("direction", "reason", "decision_id", "lots", "sl", "tp"):
            assert key in read and key in bridge._blank("EURUSD", "1h", "x")


class TestProtocolConstants:
    def test_trail_type_codes_match_the_mql_enum(self):
        enum = re.search(
            r"enum ENUM_TRAIL_TYPE\s*\{(.*?)\}", _read(STRATEGIES5), re.S
        ).group(1)
        codes = {
            name.replace("TRAIL_", "").lower(): int(code)
            for name, code in re.findall(r"(TRAIL_\w+)\s*=\s*(\d+)", enum)
        }
        for name, code in codes.items():
            assert EABridge._trail_type_code(name) == code, name

    def test_timeframe_names_match_the_server(self):
        inc = _read(INCLUDE5)
        body = inc[inc.index("string DF_TfName") : inc.index("void DF_HtfList")]
        names = re.findall(r'return\("([0-9a-z]+)"\);', body)
        assert [n for n in names if n] == list(TIMEFRAMES)

    def test_higher_timeframe_map_matches_the_server(self):
        inc = _read(INCLUDE5)
        body = inc[inc.index("void DF_HtfList") : inc.index("Platform adapters")]
        tf_name = {"M15": "15m", "H1": "1h", "H4": "4h", "D1": "1d"}
        found = {}
        for tf, block in re.findall(r"tf == PERIOD_(\w+)\)\s*\{(.*?)\}", body, re.S):
            found[tf_name[tf]] = [
                tf_name[x] for x in re.findall(r"= PERIOD_(\w+);", block)
            ]
        expected = {tf: htf for tf, htf in HTF_MAP.items() if htf}
        assert found == expected

    def test_order_comment_format_round_trips_to_the_server_parser(self):
        for ea in (EA4, EA5):
            src = _read(ea)
            assert '"DF|" + decisionId + "|" + DF_TfName(' in src
        assert _COMMENT_RE.search("DF|a1b2c3d4|15m").group(1) == "a1b2c3d4"
        # MT4 appends [sl] or [tp] to the comment of a stopped-out order.
        assert _COMMENT_RE.search("DF|a1b2c3d4|1h[sl]").group(1) == "a1b2c3d4"
        assert len("DF|a1b2c3d4|15m") <= 31  # MetaTrader comment limit

    def test_ea_requests_are_authenticated_with_the_servers_header(self):
        from backend.bridge import EA_KEY_HEADER

        assert f"{EA_KEY_HEADER}: " in _read(INCLUDE5)


# ── Port of the EA's JSON reader (DF_FindValue, DF_GetNum, DF_GetBool, DF_GetStr) ──
# Mirrors DeltaForgeBridge.mqh line for line so the parsing algorithm can be tested
# against real server replies. It validates the logic, not the MQL syntax.
def _find_value(js, key):
    needle = '"' + key + '"'
    n, start = len(js), 0
    while start < n:
        p = js.find(needle, start)
        if p < 0:
            return -1
        q = p + len(needle)
        while q < n and js[q] == " ":
            q += 1
        if q < n and js[q] == ":":
            q += 1
            while q < n and js[q] == " ":
                q += 1
            return q if q < n else -1
        start = p + 1
    return -1


def _get_num(js, key, default=0.0):
    p = _find_value(js, key)
    if p < 0:
        return default
    n, e, exp_at = len(js), p, -1
    while e < n:
        c = js[e]
        if c in "eE":
            if exp_at < 0:
                exp_at = e
            e += 1
        elif c.isdigit() or c in "-+.":
            e += 1
        else:
            break
    if e == p:
        return default
    if exp_at < 0:
        return float(js[p:e])
    return float(js[p:exp_at]) * 10.0 ** int(js[exp_at + 1 : e])


def _get_bool(js, key, default=False):
    p = _find_value(js, key)
    if p < 0:
        return default
    if js[p : p + 4] == "true":
        return True
    if js[p : p + 5] == "false":
        return False
    return default


def _get_str(js, key, default=""):
    p = _find_value(js, key)
    if p < 0 or js[p] != '"':
        return default
    e = js.find('"', p + 1)
    return default if e < 0 else js[p + 1 : e]


class TestMqlJsonReaderLogic:
    def test_reads_a_real_decision_reply(self, base_config):
        import json

        cfg = copy.deepcopy(base_config)
        bridge = EABridge(
            AppState(), lambda: cfg, DecisionEngine(lambda: cfg), None, "k"
        )
        reply = {
            "ok": True,
            **bridge._blank("EURUSD", "1h", "ok"),
            **bridge.config_payload(),
        }
        reply.update(
            decision_id="a1b2c3d4",
            direction=-1,
            lots=0.12,
            sl=1.10234,
            tp=1.08111,
            hits="ma_cross(B) ema_trend(B)",
            confluence=57.7,
        )
        js = json.dumps(reply, separators=(",", ":"))  # Starlette's compact encoding
        assert _get_num(js, "direction") == -1
        assert _get_num(js, "lots") == pytest.approx(0.12)
        assert _get_num(js, "sl") == pytest.approx(1.10234)
        assert _get_str(js, "decision_id") == "a1b2c3d4"
        assert _get_str(js, "hits") == "ma_cross(B) ema_trend(B)"
        assert _get_str(js, "reason") == "ok"
        assert _get_bool(js, "trading_enabled") is True
        assert _get_num(js, "trail_type") == 0

    def test_a_value_equal_to_a_key_name_is_not_mistaken_for_the_key(self):
        js = '{"reason":"ok","ok":true,"action":"BUY"}'
        assert _get_bool(js, "ok") is True
        assert _get_str(js, "reason") == "ok"

    def test_scientific_notation_and_negative_numbers(self):
        js = '{"point":1e-05,"profit":-12.5,"big":2.5E+3}'
        assert _get_num(js, "point") == pytest.approx(0.00001)
        assert _get_num(js, "profit") == pytest.approx(-12.5)
        assert _get_num(js, "big") == pytest.approx(2500.0)

    def test_tolerates_spaces_and_returns_defaults_for_missing_keys(self):
        js = '{"lots" : 0.5, "flag" : false}'
        assert _get_num(js, "lots") == 0.5
        assert _get_bool(js, "flag", True) is False
        assert _get_num(js, "missing", 7.0) == 7.0
        assert _get_str(js, "missing", "x") == "x"
