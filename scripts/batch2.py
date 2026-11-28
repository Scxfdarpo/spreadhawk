"""Round-2 evidence batch (2026-11-28 evening).

Phase-A style arbitrage loops only, run with the Supra oracle sanity
check enabled: every signal record in the journal now carries the Supra
feed price, its age, and the measured deviation vs the HSKSwap spot
price, and a deviation past the bound would veto the trade.

The batch appends to the existing journal (hash chain continues from
seq 293) and to evidence/batch-log.jsonl with phase "A2". Staging uses
the same disclosed mechanism as round 1: gaps manufactured with real
swaps from the owner EOA (evidence/staging.jsonl), and if the stager's
USDT float runs low the owner withdraws part of the vault's accumulated
balance (owner prerogative, logged here and in deployments/133.json).

Gas guards: stops cleanly if the agent's tHSK < 0.0025 or the owner's
tHSK < 0.008. No faucet interaction is attempted, ever.
"""
from __future__ import annotations

import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config
from agent import Agent, load_agent_key, load_control, save_control
from rpc import Rpc, erc20_balance
from deploy import load_owner
import stage as stager
from batch import blog, count_kind, run_until

USDT = config.TOKENS["USDT"]["address"]
TARGET_NEW_ROUND_TRIPS = 22
STAGE_SIZE = 100.0
TRADE_SIZE = 40.0


def thsk(rpc: Rpc, addr: str) -> float:
    return rpc.native_balance(addr) / 1e18


def ensure_float(rpc, owner, dep, need_quote: float) -> None:
    """Keep the stager funded: top up from the vault's accumulated
    balance when the owner EOA runs low (logged, like round 1)."""
    bal = erc20_balance(rpc, USDT, owner.address) / 1e6
    if bal >= need_quote:
        return
    vault_bal = erc20_balance(rpc, USDT, dep["vault"]) / 1e6
    amount = min(200.0, vault_bal - 150.0)
    if amount <= 0:
        blog({"phase": "A2", "event": "float_topup_skipped",
              "owner_usdt": bal, "vault_usdt": vault_bal})
        return
    raw = int(amount * 1e6)
    tx = rpc.send(owner, dep["vault"], "withdraw(address,address,uint256)",
                  ["address", "address", "uint256"], [USDT, owner.address, raw])
    rpc.wait_receipt(tx)
    dep2 = config.load_deployments()
    dep2.setdefault("log", []).append(
        f"Round-2 staging float top-up: withdrew {amount} USDT from the vault "
        f"to the owner (tx {tx}) during the oracle batch.")
    config.save_deployments(dep2)
    blog({"phase": "A2", "event": "float_topup", "amount_quote": amount, "tx": tx})


def main() -> None:
    rpc = Rpc()
    owner = load_owner()
    dep = config.load_deployments()
    agent = Agent(rpc, load_agent_key(), dep)

    ctl = load_control()
    ctl.update({"paused": False, "killed": False, "size_quote": TRADE_SIZE,
                "min_edge_bps": 90.0, "stop_loss_bps": 200.0,
                "daily_loss_limit_quote": 25.0, "cooldown_sec": 1.0,
                "risk_profile": "balanced", "inject_leg_fail_once": False,
                "oracle_check": True, "oracle_max_dev_bps": 3000.0})
    save_control(ctl)

    start_trips = count_kind("round_trip")
    blog({"phase": "A2", "event": "start", "round_trips_at_start": start_trips,
          "agent_thsk": thsk(rpc, agent.acct.address),
          "owner_thsk": thsk(rpc, owner.address)})

    markets = ["WHSK", "WBTC"]
    directions = ["rich_mini", "cheap_mini"]
    i = 0
    while count_kind("round_trip") - start_trips < TARGET_NEW_ROUND_TRIPS and i < TARGET_NEW_ROUND_TRIPS * 3:
        if thsk(rpc, agent.acct.address) < 0.0025 or thsk(rpc, owner.address) < 0.008:
            blog({"phase": "A2", "event": "gas_guard_stop",
                  "agent_thsk": thsk(rpc, agent.acct.address),
                  "owner_thsk": thsk(rpc, owner.address)})
            break
        sym = markets[i % 2]
        direction = directions[(i // 2) % 2]
        if direction == "rich_mini":
            ensure_float(rpc, owner, dep, STAGE_SIZE + 10.0)
        before = count_kind("round_trip")
        stager.stage(rpc, owner, dep, sym, direction, STAGE_SIZE,
                     f"batch A2 round {i} (oracle-enabled)")
        ok = run_until(agent, lambda r: r["kind"] == "round_trip" and r["market"] == sym,
                       timeout=300, label=f"A2-{i}")
        blog({"phase": "A2", "round": i, "market": sym, "direction": direction,
              "filled": ok, "new_round_trips": count_kind("round_trip") - start_trips})
        i += 1

    from batch import journal_kinds
    blog({"phase": "A2-done",
          "new_round_trips": count_kind("round_trip") - start_trips,
          "round_trips_total": count_kind("round_trip"),
          "leg1_filled_total": count_kind("leg1_filled"),
          "oracle_vetoes": sum(1 for r in journal_kinds()
                               if r["kind"] == "refused" and r["data"].get("reason") == "oracle_deviation"),
          "agent_thsk": thsk(rpc, agent.acct.address),
          "owner_thsk": thsk(rpc, owner.address)})


if __name__ == "__main__":
    main()
