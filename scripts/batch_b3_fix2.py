"""B3-proper, second attempt: demonstrate the daily-loss breaker refusing
a trade.

The first supplementary run (batch_b_fix.py) recorded the stop-loss exit
but its engine then booked +50.63 USDT of profitable WBTC round trips, so
the breaker (limit 0.25) never tripped. This run isolates the mechanism
with a fresh engine and a disclosed test loss limit of 0.15 USDT: the
same fault-injection + crash produces one stop-loss exit at about
-0.24 USDT, which alone crosses the 0.15 limit; the breaker trips inside
RiskEngine.close_inventory, and the next staged signal is refused with
reason "daily_loss_breaker". The production default limit is 25 USDT
(restored to control.json at the end); the small test limit exists only
so a single stopped-out trade can trip it on camera, and it is recorded
in the batch log.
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


def blog(rec: dict) -> None:
    rec = {"ts": int(time.time()), **rec}
    with open(BATCH_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    print(json.dumps(rec), flush=True)


def journal_rows() -> list:
    with open(config.JOURNAL_PATH, "r", encoding="utf-8") as f:
        return [json.loads(ln) for ln in f if ln.strip()]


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
    blog({"phase": "B3-fix2", "note": "breaker isolation run; test params: "
          "stop_loss_bps=30, daily_loss_limit_quote=0.15 (disclosed)"})

    # one losing trade: inject leg-2 failure, crash, stop-loss exit
    for _ in range(4):
        obs = agent.observe("WHSK")
        if obs["price_mini"] > obs["price_v3"] * 1.05:
            break
        stager.stage(rpc, owner, dep, "WHSK", "rich_mini", 160.0,
                     "batch B3-fix2 re-rich Mini before fault injection")
    seq0 = agent.journal.seq
    for _ in range(10):
        agent.cycle()
        new = [r for r in journal_rows() if r["seq"] > seq0]
        if any(r["kind"] == "leg_failed" and
               r["data"].get("reason") == "injected_fault_test" for r in new):
            break
        seq0 = agent.journal.seq
    else:
        raise SystemExit("fault injection did not fire")
    stager.stage(rpc, owner, dep, "WHSK", "crash_mini", 300.0,
                 "batch B3-fix2 crash Mini price")
    seq0 = agent.journal.seq
    for _ in range(6):
        agent.cycle()
        new = [r for r in journal_rows() if r["seq"] > seq0]
        if any(r["kind"] == "stop_loss_exit" for r in new):
            break
        seq0 = agent.journal.seq
        time.sleep(2)
    blog({"phase": "B3-fix2", "realised_pnl": agent.engine.realised_pnl_quote,
          "breaker_tripped": agent.engine.breaker_tripped})
    if not agent.engine.breaker_tripped:
        raise SystemExit("breaker did not trip after the stop-loss exit")

    # fresh gap -> the breaker must refuse it
    for _ in range(4):
        obs = agent.observe("WBTC")
        if obs["price_mini"] > obs["price_v3"] * 1.03:
            break
        stager.stage(rpc, owner, dep, "WBTC", "rich_mini", 160.0,
                     "batch B3-fix2 breaker check")
    seq0 = agent.journal.seq
    refusal_seen = False
    for _ in range(8):
        agent.cycle()
        new = [r for r in journal_rows() if r["seq"] > seq0]
        if any(r["kind"] == "refused" and
               r["data"].get("reason") == "daily_loss_breaker" for r in new):
            refusal_seen = True
            break
        seq0 = agent.journal.seq
        time.sleep(2)
    blog({"phase": "B3-fix2", "breaker_refusal_recorded": refusal_seen})

    ctl = load_control()
    ctl.update({"stop_loss_bps": 200.0, "daily_loss_limit_quote": 25.0,
                "inject_leg_fail_once": False})
    save_control(ctl)
    blog({"phase": "B3-fix2-done"})


if __name__ == "__main__":
    main()
