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


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print(f"{len(fns)} tests passed")
