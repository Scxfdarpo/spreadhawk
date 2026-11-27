"""Evidence batch driver.

Phase A — arbitrage loops: stage a gap on a MiniPool, let the agent close
  it with a two-leg round trip, repeat across markets and directions.
Phase B — risk demonstrations, all with real transactions:
  B1 cap refusal: control raises the off-chain cap above the vault's
     on-chain per-trade cap; the vault reverts the trade (TradeCap).
  B2 stop-loss: a leg-2 fault is injected once; the stager then crashes
     the HSKSwap price; the agent exits the residual inventory under its
     stop-loss rule and books the capped loss.
  B3 daily-loss breaker: the loss limit is set tight before B2, so the
     B2 loss trips the breaker; further signals are refused.
  B4 guardian pause: owner pauses the vault; the agent's next trade
     reverts on-chain (VaultPaused); owner unpauses.
Phase C — reconcile (scripts/reconcile.py) compares the journal ledger
  against on-chain vault balances and the vault's trade counter.

Run after deploy.py, with the agent NOT running (the batch drives cycles
in-process). Progress is appended to evidence/batch-log.jsonl so a crash
never loses the record.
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
from rpc import Rpc
from deploy import load_owner
import stage as stager

BATCH_LOG = os.path.join(config.BASE, "evidence", "batch-log.jsonl")
TARGET_ROUND_TRIPS = 30


def blog(rec: dict) -> None:
    os.makedirs(os.path.dirname(BATCH_LOG), exist_ok=True)
    rec = {"ts": int(time.time()), **rec}
    with open(BATCH_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    print(json.dumps(rec))


def journal_kinds() -> list:
    try:
        with open(config.JOURNAL_PATH, "r", encoding="utf-8") as f:
            return [json.loads(ln) for ln in f if ln.strip()]
    except FileNotFoundError:
        return []


def count_kind(kind: str) -> int:
    return sum(1 for r in journal_kinds() if r["kind"] == kind)


def run_until(agent: Agent, predicate, timeout: int = 240, label: str = "") -> bool:
    start = time.time()
    while time.time() - start < timeout:
        before = agent.journal.seq
        agent.cycle()
        new = [r for r in journal_kinds() if r["seq"] > before]
        if any(predicate(r) for r in new):
            return True
        time.sleep(2)
    blog({"phase": "timeout", "label": label})
    return False


def main() -> None:
    rpc = Rpc()
    owner = load_owner()
    dep = config.load_deployments()
    agent = Agent(rpc, load_agent_key(), dep)

    ctl = load_control()
    ctl.update({"paused": False, "killed": False, "size_quote": 40.0,
                "min_edge_bps": 90.0, "stop_loss_bps": 200.0,
                "daily_loss_limit_quote": 25.0, "cooldown_sec": 1.0,
                "risk_profile": "balanced", "inject_leg_fail_once": False})
    save_control(ctl)

    # ---------------- Phase A: arbitrage loops ----------------
    markets = ["WHSK", "WBTC"]
    directions = ["rich_mini", "cheap_mini"]
    i = 0
    while count_kind("round_trip") < TARGET_ROUND_TRIPS and i < TARGET_ROUND_TRIPS * 3:
        sym = markets[i % 2]
        direction = directions[(i // 2) % 2]
        before = count_kind("round_trip")
        stager.stage(rpc, owner, dep, sym, direction, 600.0, f"batch A round {i}")
        ok = run_until(agent, lambda r: r["kind"] == "round_trip" and r["market"] == sym,
                       timeout=240, label=f"A{i}")
        blog({"phase": "A", "round": i, "market": sym, "direction": direction,
              "filled": ok, "round_trips_total": count_kind("round_trip")})
        i += 1

    # ---------------- Phase B1: on-chain cap refusal ----------------
    ctl = load_control()
    ctl["size_quote"] = 150.0          # above the vault's 100 USDT on-chain cap
    agent.engine.cfg.max_trade_quote = 10_000.0  # off-chain cap lifted so the CHAIN is the guard
    save_control(ctl)
    stager.stage(rpc, owner, dep, "WHSK", "rich_mini", 800.0, "batch B1 cap refusal")
    run_until(agent, lambda r: r["kind"] == "refused_onchain", timeout=240, label="B1")
    blog({"phase": "B1", "refused_onchain_total": count_kind("refused_onchain")})
    ctl = load_control()
    ctl["size_quote"] = 40.0
    save_control(ctl)
    agent.engine.cfg.max_trade_quote = 100.0

    # ---------------- Phase B2+B3: stop-loss + breaker ----------------
    # Test configuration, set deliberately and disclosed in the README:
    # stop-loss tightened to 80 bps and the daily loss limit to 0.3 USDT,
    # so one capped exit loss demonstrably trips the breaker.
    ctl = load_control()
    ctl["daily_loss_limit_quote"] = 0.3
    ctl["stop_loss_bps"] = 80.0
    ctl["inject_leg_fail_once"] = True
    save_control(ctl)
    stager.stage(rpc, owner, dep, "WHSK", "rich_mini", 800.0, "batch B2 leg1 then fault")
    run_until(agent, lambda r: r["kind"] == "leg_failed", timeout=240, label="B2-leg")
    # leg 1 bought on HSKSwap while Mini was rich; now crash Mini below the
    # entry so the only exits are at a loss beyond the stop-loss.
    stager.stage(rpc, owner, dep, "WHSK", "crash_mini", 6000.0, "batch B2 crash Mini price")
    run_until(agent, lambda r: r["kind"] == "stop_loss_exit", timeout=240, label="B2-exit")
    blog({"phase": "B2", "stop_loss_exits": count_kind("stop_loss_exit"),
          "breaker_tripped": agent.engine.breaker_tripped})
    # breaker check: stage a fresh gap; the agent must refuse
    stager.stage(rpc, owner, dep, "WBTC", "rich_mini", 800.0, "batch B3 breaker check")
    run_until(agent, lambda r: r["kind"] == "refused" and r["data"].get("reason") == "daily_loss_breaker",
              timeout=240, label="B3")
    blog({"phase": "B3", "refusals": count_kind("refused")})
    ctl = load_control()
    ctl["daily_loss_limit_quote"] = 25.0
    ctl["stop_loss_bps"] = 200.0
    save_control(ctl)
    agent.engine.breaker_tripped = False
    agent.engine.realised_pnl_quote = 0.0

    # ---------------- Phase B4: guardian pause ----------------
    tx = rpc.send(owner, dep["vault"], "pause()", [], [])
    rpc.wait_receipt(tx)
    blog({"phase": "B4", "vault_paused_tx": tx})
    stager.stage(rpc, owner, dep, "WHSK", "rich_mini", 800.0, "batch B4 paused vault")
    run_until(agent, lambda r: r["kind"] == "refused_onchain", timeout=240, label="B4")
    tx = rpc.send(owner, dep["vault"], "unpause()", [], [])
    rpc.wait_receipt(tx)
    blog({"phase": "B4", "vault_unpaused_tx": tx})

    blog({"phase": "done",
          "round_trips": count_kind("round_trip"),
          "leg1_filled": count_kind("leg1_filled"),
          "refused_onchain": count_kind("refused_onchain"),
          "stop_loss_exit": count_kind("stop_loss_exit"),
          "journal_records": len(journal_kinds())})


if __name__ == "__main__":
    main()
