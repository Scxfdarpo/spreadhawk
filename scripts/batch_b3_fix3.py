"""B3-proper, third attempt: isolate the daily-loss breaker on one market.

Why two earlier attempts missed: a full agent cycle trades BOTH markets,
and profitable WBTC round trips kept refilling the engine's realised P&L
faster than the rigged WHSK loss could drain it (+50.63 and +5.28 net in
the two attempts). This run drives the WHSK market only, calling the
agent's own handle_inventory / trade_cycle methods directly — the same
code paths cycle() runs, minus the WBTC leg. Test parameters (disclosed,
same family as before): stop-loss 30 bps, daily loss limit 0.15 USDT,
one injected leg-2 failure, one staged MiniPool crash. Expected chain:
leg_failed (injected) -> stop_loss_exit at about -0.24 USDT ->
RiskEngine.close_inventory trips the breaker (-0.24 <= -0.15) -> the
next WHSK signal is refused with reason "daily_loss_breaker".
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
SYM = "WHSK"


def blog(rec: dict) -> None:
    rec = {"ts": int(time.time()), **rec}
    with open(BATCH_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    print(json.dumps(rec), flush=True)


def journal_rows() -> list:
    with open(config.JOURNAL_PATH, "r", encoding="utf-8") as f:
        return [json.loads(ln) for ln in f if ln.strip()]


def new_since(seq0: int) -> list:
    return [r for r in journal_rows() if r["seq"] > seq0]


def main() -> None:
    rpc = Rpc()
    owner = load_owner()
    dep = config.load_deployments()
    agent = Agent(rpc, load_agent_key(), dep)

    ctl = load_control()
    ctl.update({"paused": False, "killed": False, "size_quote": 40.0,
                "min_edge_bps": 90.0, "stop_loss_bps": 30.0,
                "daily_loss_limit_quote": 0.15, "cooldown_sec": 1.0,
                "risk_profile": "balanced", "inject_leg_fail_once": True})
    save_control(ctl)
    size, edge_need = agent._apply_control(ctl)
    blog({"phase": "B3-fix3", "note": "breaker isolation, WHSK-only driving; "
          "test params: stop_loss_bps=30, daily_loss_limit_quote=0.15 (disclosed)"})

    def step() -> None:
        obs = agent.observe(SYM)
        if agent.handle_inventory(SYM, obs, ctl):
            return
        agent.trade_cycle(SYM, obs, ctl, size, edge_need)

    # re-rich the MiniPool until a WHSK signal is possible
    for _ in range(4):
        obs = agent.observe(SYM)
        if obs["price_mini"] > obs["price_v3"] * 1.05:
            break
        stager.stage(rpc, owner, dep, SYM, "rich_mini", 160.0,
                     "batch B3-fix3 re-rich Mini before fault injection")

    seq0 = agent.journal.seq
    for _ in range(10):
        step()
        if any(r["kind"] == "leg_failed" and
               r["data"].get("reason") == "injected_fault_test"
               for r in new_since(seq0)):
            break
        seq0 = agent.journal.seq
    else:
        raise SystemExit("fault injection did not fire")
    blog({"phase": "B3-fix3", "leg_failed_injected": True,
          "open_position": agent.engine.snapshot()["positions"]})

    stager.stage(rpc, owner, dep, SYM, "crash_mini", 300.0,
                 "batch B3-fix3 crash Mini price")

    seq0 = agent.journal.seq
    exit_seen = False
    for _ in range(6):
        obs = agent.observe(SYM)
        agent.handle_inventory(SYM, obs, ctl)
        if any(r["kind"] == "stop_loss_exit" for r in new_since(seq0)):
            exit_seen = True
            break
        seq0 = agent.journal.seq
        time.sleep(2)
    blog({"phase": "B3-fix3", "stop_loss_exit_recorded": exit_seen,
          "realised_pnl": agent.engine.realised_pnl_quote,
          "breaker_tripped": agent.engine.breaker_tripped})
    if not agent.engine.breaker_tripped:
        raise SystemExit("breaker did not trip after the stop-loss exit")

    # fresh gap -> breaker refusal
    for _ in range(4):
        obs = agent.observe(SYM)
        if obs["price_mini"] > obs["price_v3"] * 1.05:
            break
        stager.stage(rpc, owner, dep, SYM, "rich_mini", 160.0,
                     "batch B3-fix3 breaker check")
    seq0 = agent.journal.seq
    refusal_seen = False
    for _ in range(6):
        step()
        if any(r["kind"] == "refused" and
               r["data"].get("reason") == "daily_loss_breaker"
               for r in new_since(seq0)):
            refusal_seen = True
            break
        seq0 = agent.journal.seq
        time.sleep(2)
    blog({"phase": "B3-fix3", "breaker_refusal_recorded": refusal_seen})

    ctl = load_control()
    ctl.update({"stop_loss_bps": 200.0, "daily_loss_limit_quote": 25.0,
                "inject_leg_fail_once": False})
    save_control(ctl)
    blog({"phase": "B3-fix3-done"})


if __name__ == "__main__":
    main()
