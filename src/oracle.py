"""Supra oracle (DORA S-Value feed) sanity check.

The Supra S-Value storage contract on HSK testnet (chain 133) is the same
deployment Flow's public testnet deploy script uses:
`getSvalue(pairIndex)` returns a `priceFeed` struct
`(round, decimals, time_ms, price)` with no access control. Pairs:
BTC/USD = 0, HSK/USD = 517.

The agent uses this as a *sanity layer only*: executable prices always
come from the venues' own quotes (QuoterV2 / MiniPool). Before a round
trip executes, the oracle price is compared with the HSKSwap spot price;
if they disagree by more than the configured bound, the trade is vetoed
and the veto is journalled. Every check — pass, veto, or unavailable —
is recorded with the measured deviation, so the journal shows the real
numbers rather than a claim.

Feed reality on this testnet (measured 2026-11-28): the feed is live but
updates rarely — its last update was 2026-11-24 03:37 UTC, and it sat
~6.6% (HSK) / ~22.7% (BTC) away from the HSKSwap spot price. The default
bound is therefore a wide 30%: the check catches catastrophic errors
(wrong pair, wrong decimals, a broken feed), it does not pretend to be a
tight peg. Updating the feed requires a signed Supra pull proof, which
is not available to us; the feed is read-only from here.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

SUPRA_STORAGE = "0x6Cd59830AAD978446e6cc7f6cc173aF7656Fb917"
SUPRA_PAIRS = {"WBTC": 0, "WHSK": 517}  # BTC/USD, HSK/USD
DEFAULT_MAX_DEV_BPS = 3000.0  # 30% — see module docstring for why it is wide


@dataclass
class SupraFeed:
    pair: int
    round: int
    decimals: int
    time_ms: int
    price_raw: int

    @property
    def price(self) -> float:
        return self.price_raw / (10 ** self.decimals)

    def age_sec(self, now_s: float | None = None) -> float:
        now_s = time.time() if now_s is None else now_s
        return now_s - self.time_ms / 1000.0


def read_feed(rpc, symbol: str) -> SupraFeed | None:
    """Read one pair from the Supra storage contract.

    Returns None when the pair is unpopulated (decimals or price zero).
    RPC errors propagate to the caller, which decides how to journal them.
    """
    pair = SUPRA_PAIRS[symbol]
    rnd, dec, t_ms, price = rpc.eth_call(
        SUPRA_STORAGE, "getSvalue(uint256)", ["uint256"], [pair],
        ["uint256", "uint256", "uint256", "uint256"])
    if dec == 0 or price == 0:
        return None
    return SupraFeed(pair=pair, round=int(rnd), decimals=int(dec),
                     time_ms=int(t_ms), price_raw=int(price))


def deviation_bps(oracle_price: float, ref_price: float) -> float | None:
    """Absolute deviation of the oracle from a reference price, in bps of
    the reference. None when the reference is unusable."""
    if ref_price <= 0:
        return None
    return abs(oracle_price - ref_price) / ref_price * 10_000


def evaluate(feed: SupraFeed | None, ref_price: float,
             max_dev_bps: float = DEFAULT_MAX_DEV_BPS,
             now_s: float | None = None) -> dict:
    """Decide pass / veto / unavailable for one signal.

    The returned dict is journal-ready: it is merged into the signal
    record (pass/veto) or stands alone in an `oracle_check` record.
    """
    now_s = time.time() if now_s is None else now_s
    if feed is None:
        return {"oracle_status": "unavailable", "oracle_deviation_bps": None}
    dev = deviation_bps(feed.price, ref_price)
    out = {
        "oracle_pair": feed.pair,
        "oracle_price": round(feed.price, 8),
        "oracle_time_ms": feed.time_ms,
        "oracle_age_sec": round(feed.age_sec(now_s), 1),
        "oracle_ref_price": round(ref_price, 8),
        "oracle_deviation_bps": None if dev is None else round(dev, 1),
        "oracle_max_dev_bps": max_dev_bps,
    }
    if dev is None:
        out["oracle_status"] = "unavailable"
    elif dev > max_dev_bps:
        out["oracle_status"] = "veto"
    else:
        out["oracle_status"] = "pass"
    return out
