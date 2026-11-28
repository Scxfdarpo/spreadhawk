"""Market stager — creates labelled, real price gaps on our MiniPools.

The HSK testnet pools are thin and mostly idle: organic cross-venue gaps
are rare, so the evidence batch manufactures them with real swaps from the
owner EOA, exactly like every team on this testnet must (Flow's own
journals show its gaps were staged the same way). Every staging swap is a
real transaction, recorded in evidence/staging.jsonl with its purpose.

Directions:
  rich_mini  — buy asset on MiniPool with USDT  -> Mini price rises above V3
               (agent will buy on V3, sell on Mini)
  cheap_mini — sell asset on MiniPool for USDT  -> Mini price falls below V3
               (agent will buy on Mini, sell on V3)
  crash_mini — large asset sell on MiniPool (stop-loss / breaker scenario)
  crash_v3   — large asset sell on HSKSwap via the router (same scenario)
"""
from __future__ import annotations

import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import config
from rpc import Rpc, mini_state
from deploy import load_owner  # noqa: E402  (scripts/deploy.py)

USDT = config.TOKENS["USDT"]["address"]
STAGING_LOG = os.path.join(config.BASE, "evidence", "staging.jsonl")


def _log(rec: dict) -> None:
    os.makedirs(os.path.dirname(STAGING_LOG), exist_ok=True)
    with open(STAGING_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


def _mini_swap(rpc, owner, pool: str, token_in: str, amount_in: int) -> str:
    # MiniPool.swap is (address tokenIn, uint256 amountIn, uint256 minOut,
    # address to) — an earlier 3-arg call here reverted on the selector.
    tx = rpc.send(owner, pool, "swap(address,uint256,uint256,address)",
                  ["address", "uint256", "uint256", "address"],
                  [token_in, amount_in, 0, owner.address])
    rpc.wait_receipt(tx)
    return tx


def _ensure_allowance(rpc, owner, token: str, spender: str, amount: int) -> None:
    cur = rpc.eth_call(token, "allowance(address,address)", ["address", "address"],
                       [owner.address, spender], ["uint256"])[0]
    if cur < amount:
        tx = rpc.send(owner, token, "approve(address,uint256)", ["address", "uint256"],
                      [spender, amount])
        rpc.wait_receipt(tx)


def stage(rpc, owner, dep: dict, symbol: str, direction: str, size_quote: float,
          purpose: str) -> dict:
    t = config.TOKENS[symbol]
    pool = dep["miniPools"][symbol]
    ms = mini_state(rpc, pool)
    asset_is_token0 = ms["token0"].lower() == t["address"].lower()
    r_asset = ms["reserve0"] if asset_is_token0 else ms["reserve1"]
    price = (ms["reserve1"] if asset_is_token0 else ms["reserve0"]) / 10**6 / (r_asset / 10**t["decimals"])

    if direction == "rich_mini":
        amount_in = int(size_quote * 10**6)
        _ensure_allowance(rpc, owner, USDT, pool, amount_in)
        tx = _mini_swap(rpc, owner, pool, USDT, amount_in)
        token_in = "USDT"
    elif direction in ("cheap_mini", "crash_mini"):
        qty = size_quote / price
        amount_in = int(qty * 10**t["decimals"])
        _ensure_allowance(rpc, owner, t["address"], pool, amount_in)
        tx = _mini_swap(rpc, owner, pool, t["address"], amount_in)
        token_in = symbol
    elif direction == "crash_v3":
        qty = size_quote / price
        amount_in = int(qty * 10**t["decimals"])
        _ensure_allowance(rpc, owner, t["address"], config.V3_ROUTER, amount_in)
        tx = rpc.send(owner, config.V3_ROUTER,
                      "exactInputSingle((address,address,uint24,address,uint256,uint256,uint160))",
                      ["(address,address,uint24,address,uint256,uint256,uint160)"],
                      [(t["address"], USDT, config.V3_FEE, owner.address,
                        amount_in, 0, 0)])
        rpc.wait_receipt(tx)
        token_in = symbol
    else:
        raise ValueError(direction)
    rec = {"ts": int(time.time()), "market": symbol, "direction": direction,
           "size_quote": size_quote, "token_in": token_in, "tx": tx, "purpose": purpose}
    _log(rec)
    return rec


if __name__ == "__main__":
    rpc = Rpc()
    owner = load_owner()
    dep = config.load_deployments()
    sym, direction, size = sys.argv[1], sys.argv[2], float(sys.argv[3])
    purpose = sys.argv[4] if len(sys.argv) > 4 else "manual"
    print(stage(rpc, owner, dep, sym, direction, size, purpose))
