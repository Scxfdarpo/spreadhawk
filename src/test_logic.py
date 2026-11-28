"""Offline unit tests for pricing, risk engine and journal.

Run: ~/workspace/dorahacks/reactive-omni/.venv/bin/python -m pytest test_logic.py
or plain: .../python test_logic.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pricing import (mini_amount_out, mini_price_in_quote, spread_bps,
                     two_leg_net_bps, v3_price_token1_per_token0)
from risk import RiskConfig, RiskEngine
from journal import Journal, verify_chain


def test_v3_price():
    # sqrtPriceX96 for price 1.0 with equal decimals is exactly 2**96.
    assert abs(v3_price_token1_per_token0(1 << 96, 18, 18) - 1.0) < 1e-12
    # price 4.0 -> sqrt is 2 * 2**96
    assert abs(v3_price_token1_per_token0(2 << 96, 18, 18) - 4.0) < 1e-9
    # decimals: token0 8 dp, token1 6 dp, raw price 1 -> human 10^(8-6)=100
    assert abs(v3_price_token1_per_token0(1 << 96, 8, 6) - 100.0) < 1e-9


def test_mini_amount_out_matches_contract_math():
    # reserves 10000 / 20000, in 100: fee floors inAfterFee to 99 (integer
    # math, exactly like the contract), out = 20000*99/10099 = 196.
    out = mini_amount_out(10_000, 20_000, 100)
    in_after_fee = 100 * 9970 // 10000
    assert out == 20000 * in_after_fee // (10000 + in_after_fee)
    assert out == 196
    assert mini_amount_out(0, 100, 10) == 0
    assert mini_amount_out(100, 100, 0) == 0


def test_mini_price():
    # 10,000 asset (18dp) vs 20,000 quote (18dp) -> 2.0
    assert abs(mini_price_in_quote(10_000 * 10**18, 20_000 * 10**18, 18, 18) - 2.0) < 1e-12
    # quote 6dp: 20,000 USDT raw 20_000e6, asset 10_000e18 -> 2.0
    assert abs(mini_price_in_quote(10_000 * 10**18, 20_000 * 10**6, 18, 6) - 2.0) < 1e-9


def test_spread_and_net_edge():
    assert abs(spread_bps(100.0, 102.0) - 200.0) < 1e-9
    # buy 100, sell 102, fees 30/30bps -> net ≈ 200 - ~60 = ~139.6 bps
    net = two_leg_net_bps(100.0, 102.0)
    assert 135 < net < 145
    # no spread, fees only -> negative
    assert two_leg_net_bps(100.0, 100.0) < 0


def _engine():
    return RiskEngine(RiskConfig(max_trade_quote=100, daily_cap_quote=250,
                                 stop_loss_bps=200, daily_loss_limit_quote=25,
                                 cooldown_sec=20, min_edge_bps=90))


def test_risk_caps_and_cooldown():
    e = _engine()
    t = 1_700_000_000.0
    assert e.check_trade("WHSK", 101, t)[0] is False       # trade cap
    assert e.check_trade("WHSK", 100, t)[0] is True
    e.record_spend("WHSK", 100, t)
    assert e.check_trade("WHSK", 100, t + 1)[0] is False    # cooldown
    assert e.check_trade("WHSK", 100, t + 21)[0] is True
    e.record_spend("WHSK", 100, t + 21)
    e.record_spend("WHSK", 50, t + 42)
    assert e.check_trade("WHSK", 1, t + 63)[0] is False     # daily cap (250 spent)


def test_stop_loss_and_breaker():
    e = _engine()
    e.open_inventory("WBTC", 1.0, 100.0)                    # entry 100
    assert e.stop_loss_triggered("WBTC", 99.0) is False     # -100 bps < 200
    assert e.stop_loss_triggered("WBTC", 97.9) is True      # -210 bps
    pnl = e.close_inventory("WBTC", 1.0, 97.9, now=1_700_000_000.0)
    assert abs(pnl - (-2.1)) < 1e-9
    # trip the breaker with a bigger loss on another market
    e.open_inventory("WHSK", 10.0, 300.0)
    e.close_inventory("WHSK", 10.0, 270.0, now=1_700_000_010.0)  # -30 -> total -32.1
    assert e.breaker_tripped is True
    assert e.check_trade("WHSK", 10, 1_700_000_100.0)[0] is False


def test_kill_switch():
    e = _engine()
    e.kill()
    assert e.check_trade("WHSK", 10, 1_700_000_000.0)[0] is False
    e.revive()
    assert e.check_trade("WHSK", 10, 1_700_000_000.0)[0] is True


def test_journal_chain():
    path = os.path.join(tempfile.mkdtemp(), "j.jsonl")
    j = Journal(path)
    r1 = j.append("signal", "WHSK", {"edge_bps": 150})
    r2 = j.append("trade", "WHSK", {"tx": "0xabc"})
    assert r2["prev"] == r1["hash"]
    ok, n, head = verify_chain(path)
    assert ok and n == 2 and head == r2["hash"]
    # reopening continues the chain
    j2 = Journal(path)
    r3 = j2.append("skip", "WBTC", {"reason": "no_edge"})
    assert r3["prev"] == r2["hash"]
    ok, n, _ = verify_chain(path)
    assert ok and n == 3


# ---------------------------------------------------------------------------
# Round-2 expansion: pricing edges, risk-engine properties, journal
# tamper-evidence, the Supra oracle gate, chat parameter effects, and the
# agent's trade_cycle driven end-to-end against a stub chain.
# ---------------------------------------------------------------------------
import json as _json

import config
from pricing import v3_price_in_quote
from oracle import SupraFeed, deviation_bps, evaluate as oracle_evaluate
from agent import Agent, DEFAULT_CONTROL, load_control
import chat as chat_mod


def test_v3_price_in_quote_inverted_pool():
    # Pool token0 = USDT (6dp), token1 = WBTC (8dp); WBTC price 77,000 USDT.
    # token1-per-token0 raw ratio = (1/77000) * 10^(8-6) = 100/77000.
    raw_ratio = 100.0 / 77_000.0
    sqrt_val = int(raw_ratio ** 0.5 * (1 << 96))
    p = v3_price_in_quote(sqrt_val, 8, 6, pool_token0_is_asset=False)
    assert abs(p - 77_000.0) / 77_000.0 < 1e-6
    # Same pool read the other way (asset = token0) must invert.
    p2 = v3_price_in_quote(sqrt_val, 6, 8, pool_token0_is_asset=True)
    assert abs(p2 - 1.0 / 77_000.0) * 77_000.0 < 1e-6


def test_mini_amount_out_monotonic_and_bounded():
    r_in, r_out = 10_000, 20_000
    prev = 0
    for amt in (2, 10, 100, 1_000, 100_000, 10_000_000):
        out = mini_amount_out(r_in, r_out, amt)
        assert 0 < out < r_out           # never pays out the whole reserve
        assert out > prev                # strictly increasing in size
        prev = out
    # price impact: doubling the input less than doubles the output
    assert mini_amount_out(r_in, r_out, 200) < 2 * mini_amount_out(r_in, r_out, 100)


def test_spread_bps_signs():
    assert abs(spread_bps(100.0, 98.0) - (-200.0)) < 1e-9
    assert spread_bps(0.0, 100.0) == 0.0
    assert spread_bps(100.0, 100.0) == 0.0


def test_two_leg_net_fee_structure():
    assert two_leg_net_bps(100.0, 100.0, fee_buy_bps=0, fee_sell_bps=0) == 0.0
    net = two_leg_net_bps(100.0, 100.0, fee_buy_bps=0, fee_sell_bps=30)
    assert abs(net - (-30.0)) < 1e-6
    assert two_leg_net_bps(0.0, 100.0) == 0.0
    assert two_leg_net_bps(100.0, 0.0) == 0.0


def test_partial_close_keeps_entry_price():
    e = _engine()
    e.open_inventory("WHSK", 2.0, 200.0)          # entry 100
    pnl = e.close_inventory("WHSK", 1.0, 110.0, now=1_700_000_000.0)
    assert abs(pnl - 10.0) < 1e-9
    pos = e.positions["WHSK"]
    assert pos.qty_asset == 1.0 and abs(pos.entry_price - 100.0) < 1e-9


def test_close_more_than_held_clamps_to_held():
    e = _engine()
    e.open_inventory("WHSK", 1.0, 100.0)
    pnl = e.close_inventory("WHSK", 5.0, 500.0, now=1_700_000_000.0)
    assert abs(pnl - 400.0) < 1e-9                # proceeds - cost of the 1 held unit
    assert e.positions["WHSK"].qty_asset == 0.0


def test_breaker_resets_next_day():
    e = _engine()
    t = 1_700_000_000.0
    e.open_inventory("WHSK", 10.0, 300.0)
    e.close_inventory("WHSK", 10.0, 270.0, now=t)  # -30 <= -25 limit
    assert e.breaker_tripped is True
    assert e.check_trade("WHSK", 10, t + 60)[0] is False
    ok, _ = e.check_trade("WHSK", 10, t + 86_400)
    assert ok is True and e.breaker_tripped is False


def test_cooldown_is_per_market():
    e = _engine()
    t = 1_700_000_000.0
    e.record_spend("WHSK", 10, t)
    assert e.check_trade("WHSK", 10, t + 1)[0] is False
    assert e.check_trade("WBTC", 10, t + 1)[0] is True


def test_stop_loss_exact_threshold():
    e = _engine()  # stop_loss_bps = 200
    e.open_inventory("WHSK", 1.0, 100.0)
    assert e.stop_loss_triggered("WHSK", 98.0) is True    # exactly -200 bps
    assert e.stop_loss_triggered("WHSK", 98.01) is False  # just inside


def test_weighted_entry_price():
    e = _engine()
    e.open_inventory("WHSK", 1.0, 100.0)
    e.open_inventory("WHSK", 1.0, 120.0)
    assert abs(e.positions["WHSK"].entry_price - 110.0) < 1e-9
    pnl = e.close_inventory("WHSK", 2.0, 220.0, now=1_700_000_000.0)
    assert abs(pnl) < 1e-9


def test_check_trade_reason_strings():
    e = _engine()
    t = 1_700_000_000.0
    assert e.check_trade("WHSK", 0, t) == (False, "zero_notional")
    assert e.check_trade("WHSK", 101, t) == (False, "trade_cap")
    e.kill()
    assert e.check_trade("WHSK", 10, t) == (False, "kill_switch")


def test_snapshot_excludes_flat_positions():
    e = _engine()
    e.open_inventory("WHSK", 1.0, 100.0)
    e.close_inventory("WHSK", 1.0, 101.0, now=1_700_000_000.0)
    assert e.snapshot()["positions"] == {}


def test_journal_tamper_detected():
    path = os.path.join(tempfile.mkdtemp(), "j.jsonl")
    j = Journal(path)
    j.append("signal", "WHSK", {"edge_bps": 150})
    j.append("trade", "WHSK", {"tx": "0xabc"})
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()
    rec = _json.loads(lines[0])
    rec["data"]["edge_bps"] = 99999                # tamper with history
    lines[0] = _json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n"
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(lines)
    ok, _, _ = verify_chain(path)
    assert ok is False


def test_journal_long_chain_and_resume():
    path = os.path.join(tempfile.mkdtemp(), "j.jsonl")
    j = Journal(path)
    last = None
    for i in range(50):
        last = j.append("tick", "WHSK", {"i": i})
    assert last["seq"] == 50
    ok, n, head = verify_chain(path)
    assert ok and n == 50 and head == last["hash"]
    j2 = Journal(path)                              # reopening resumes the chain
    r = j2.append("tick", "WHSK", {"i": 50})
    assert r["seq"] == 51 and r["prev"] == last["hash"]


def test_oracle_deviation_math():
    assert deviation_bps(110.0, 100.0) == 1000.0
    assert deviation_bps(90.0, 100.0) == 1000.0
    assert deviation_bps(100.0, 100.0) == 0.0
    assert deviation_bps(100.0, 0.0) is None


def test_oracle_feed_scaling_and_age():
    f = SupraFeed(pair=0, round=7, decimals=8, time_ms=1_700_000_000_000,
                  price_raw=77_000 * 10**8)
    assert f.price == 77_000.0
    assert abs(f.age_sec(1_700_000_100.0) - 100.0) < 1e-9
    g = SupraFeed(pair=517, round=7, decimals=18, time_ms=1_700_000_000_000,
                  price_raw=81_320_000_000_000_000)
    assert abs(g.price - 0.08132) < 1e-12


def test_oracle_evaluate_verdicts():
    now = 1_700_000_000.0
    feed = SupraFeed(pair=0, round=1, decimals=8, time_ms=1_700_000_000_000,
                     price_raw=100 * 10**8)
    out = oracle_evaluate(feed, 100.0, 3000.0, now_s=now)
    assert out["oracle_status"] == "pass" and out["oracle_deviation_bps"] == 0.0
    out = oracle_evaluate(feed, 200.0, 3000.0, now_s=now)   # oracle 50% under ref
    assert out["oracle_status"] == "veto" and out["oracle_deviation_bps"] == 5000.0
    out = oracle_evaluate(feed, 100.0 * 1.428571, 3000.0, now_s=now)  # ~30% boundary
    assert out["oracle_status"] in ("pass", "veto")
    edge = SupraFeed(pair=0, round=1, decimals=8, time_ms=1_700_000_000_000,
                     price_raw=130 * 10**8)
    out = oracle_evaluate(edge, 100.0, 3000.0, now_s=now)    # exactly +30% = bound
    assert out["oracle_deviation_bps"] == 3000.0 and out["oracle_status"] == "pass"
    assert oracle_evaluate(None, 100.0, 3000.0, now_s=now)["oracle_status"] == "unavailable"
    assert oracle_evaluate(feed, 0.0, 3000.0, now_s=now)["oracle_status"] == "unavailable"


def _patched_paths(tmp):
    old = (config.CONTROL_PATH, config.STATE_PATH, config.JOURNAL_PATH)
    config.CONTROL_PATH = os.path.join(tmp, "control.json")
    config.STATE_PATH = os.path.join(tmp, "state.json")
    config.JOURNAL_PATH = os.path.join(tmp, "journal.jsonl")
    return old


def _restore_paths(old):
    config.CONTROL_PATH, config.STATE_PATH, config.JOURNAL_PATH = old


def test_chat_set_parameters_change_control():
    tmp = tempfile.mkdtemp()
    old = _patched_paths(tmp)
    try:
        assert "ok" in chat_mod.handle("set size 55")
        assert load_control()["size_quote"] == 55.0
        assert "ok" in chat_mod.handle("set edge 120")
        assert load_control()["min_edge_bps"] == 120.0
        assert "ok" in chat_mod.handle("set oracle 2500")
        assert load_control()["oracle_max_dev_bps"] == 2500.0
        assert "ok" in chat_mod.handle("set risk bold")
        assert load_control()["risk_profile"] == "bold"
        assert "unknown profile" in chat_mod.handle("set risk wild")
        assert load_control()["risk_profile"] == "bold"     # unchanged
        chat_mod.handle("pause")
        assert load_control()["paused"] is True
        chat_mod.handle("resume")
        assert load_control()["paused"] is False
        chat_mod.handle("kill")
        assert load_control()["killed"] is True
        chat_mod.handle("revive")
        assert load_control()["killed"] is False
    finally:
        _restore_paths(old)


def test_chat_size_flows_into_agent_sizing():
    tmp = tempfile.mkdtemp()
    old = _patched_paths(tmp)
    try:
        chat_mod.handle("set size 55")
        chat_mod.handle("set risk bold")
        ag = object.__new__(Agent)
        from risk import RiskConfig as _RC, RiskEngine as _RE
        ag.engine = _RE(_RC())
        ctl = load_control()
        size, edge = ag._apply_control(ctl)
        assert abs(size - 55.0 * 1.5) < 1e-9                # bold multiplier
        assert abs(edge - (ctl["min_edge_bps"] - 20.0)) < 1e-9
    finally:
        _restore_paths(old)


class _StubRpc:
    """A canned chain for trade_cycle: two venue prices, balance ledger."""

    def __init__(self, p_v3, p_mini):
        self.p_v3, self.p_mini = p_v3, p_mini
        self.usdt = config.TOKENS["USDT"]["address"]
        self.asset = config.TOKENS["WHSK"]["address"]
        self.balances = {self.usdt: 1_000 * 10**6, self.asset: 0}
        self.txs = 0

    def _out(self, token_in, amount_in, price):
        if token_in == self.usdt:
            return int(amount_in / 10**6 / price * 10**18)
        return int(amount_in / 10**18 * price * 10**6)

    def eth_call(self, to, sig, arg_types, args, ret_types, from_addr=None):
        if sig.startswith("balanceOf"):
            return (self.balances.get(to, 0),)
        if sig.startswith("quoteExactInputSingle"):
            token_in, _token_out, amount_in = args[0][0], args[0][1], args[0][2]
            return (self._out(token_in, amount_in, self.p_v3),)
        if sig.startswith("getAmountOut"):
            return (self._out(args[0], args[1], self.p_mini),)
        raise AssertionError(f"unexpected eth_call {sig}")

    def send(self, acct, to, sig, arg_types, args, value=0, gas=None):
        self.txs += 1
        if sig.startswith("swapV3"):
            token_in, token_out, amount_in = args[0], args[1], args[3]
            price = self.p_v3
        else:  # swapMini
            token_in, amount_in = args[1], args[2]
            token_out = self.asset if token_in == self.usdt else self.usdt
            price = self.p_mini
        out = self._out(token_in, amount_in, price)
        self.balances[token_in] -= amount_in
        self.balances[token_out] = self.balances.get(token_out, 0) + out
        return f"0xstub{self.txs:04d}"

    def wait_receipt(self, tx):
        return {"status": "0x1"}


def _make_agent(tmp, p_v3=100.0, p_mini=103.0):
    old = _patched_paths(tmp)
    try:
        dep = {"vault": "0x0000000000000000000000000000000000000bad",
               "miniPools": {"WHSK": "0x0000000000000000000000000000000000000bee"}}
        ag = Agent(_StubRpc(p_v3, p_mini), None, dep)
    finally:
        _restore_paths(old)
    return ag


def _journal_records(tmp):
    with open(os.path.join(tmp, "journal.jsonl"), encoding="utf-8") as f:
        return [_json.loads(ln) for ln in f if ln.strip()]


def test_agent_oracle_pass_executes_round_trip():
    tmp = tempfile.mkdtemp()
    ag = _make_agent(tmp)
    ag.oracle_reader = lambda sym: SupraFeed(
        pair=517, round=1, decimals=8, time_ms=1_700_000_000_000,
        price_raw=100 * 10**8)                              # oracle agrees with V3
    ctl = dict(DEFAULT_CONTROL)
    ag.trade_cycle("WHSK", {"price_v3": 100.0, "price_mini": 103.0}, ctl, 40.0, 90.0)
    recs = _journal_records(tmp)
    kinds = [r["kind"] for r in recs]
    assert "round_trip" in kinds
    sig = next(r for r in recs if r["kind"] == "signal")
    assert sig["data"]["oracle_status"] == "pass"
    assert sig["data"]["oracle_price"] == 100.0
    rt = next(r for r in recs if r["kind"] == "round_trip")
    assert rt["data"]["pnl_quote"] > 0


def test_agent_oracle_veto_blocks_trade():
    tmp = tempfile.mkdtemp()
    ag = _make_agent(tmp)
    ag.oracle_reader = lambda sym: SupraFeed(
        pair=517, round=1, decimals=8, time_ms=1_700_000_000_000,
        price_raw=200 * 10**8)                              # oracle 2x the V3 price
    ctl = dict(DEFAULT_CONTROL)
    ag.trade_cycle("WHSK", {"price_v3": 100.0, "price_mini": 103.0}, ctl, 40.0, 90.0)
    recs = _journal_records(tmp)
    kinds = [r["kind"] for r in recs]
    assert "round_trip" not in kinds and "leg1_filled" not in kinds
    ref = next(r for r in recs if r["kind"] == "refused")
    assert ref["data"]["reason"] == "oracle_deviation"
    sig = next(r for r in recs if r["kind"] == "signal")
    assert sig["data"]["oracle_status"] == "veto"
    assert sig["data"]["oracle_deviation_bps"] == 10000.0


def test_agent_oracle_unavailable_fails_open():
    tmp = tempfile.mkdtemp()
    ag = _make_agent(tmp)

    def _boom(sym):
        raise RuntimeError("feed down")

    ag.oracle_reader = _boom
    ctl = dict(DEFAULT_CONTROL)
    ag.trade_cycle("WHSK", {"price_v3": 100.0, "price_mini": 103.0}, ctl, 40.0, 90.0)
    recs = _journal_records(tmp)
    sig = next(r for r in recs if r["kind"] == "signal")
    assert sig["data"]["oracle_status"] == "unavailable"
    assert any(r["kind"] == "round_trip" for r in recs)     # trade still executed


def test_agent_oracle_disabled_skips_reader():
    tmp = tempfile.mkdtemp()
    ag = _make_agent(tmp)
    called = []
    ag.oracle_reader = lambda sym: called.append(sym) or None
    ctl = dict(DEFAULT_CONTROL)
    ctl["oracle_check"] = False
    ag.trade_cycle("WHSK", {"price_v3": 100.0, "price_mini": 103.0}, ctl, 40.0, 90.0)
    recs = _journal_records(tmp)
    sig = next(r for r in recs if r["kind"] == "signal")
    assert sig["data"]["oracle_status"] == "disabled"
    assert called == []


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print(f"{len(fns)} tests passed")
