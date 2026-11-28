"""Supplementary Phase B demonstrations (B2-proper, B3-proper).

Why this exists: in the main batch run the B2 sequence raced itself — the
agent's inventory handler exited the injected-fault position at a profit
(+41.16 USDT, journal seq 133-134) before the stager's crash swap landed,
so no stop-loss exit was recorded, and the daily-loss breaker never
tripped (the engine was net positive). This script re-runs the two
demonstrations with manual cycle control (no agent cycles between the
fault injection and the crash) and a disclosed, tighter test parameter
set: stop-loss 30 bps, daily loss limit 0.25 USDT (the main batch used
80 bps / 0.3 USDT for its attempt; both sets are test configurations,
recorded here and in the batch log).

B2-proper: inject a leg-2 failure -> position left open -> crash the
  MiniPool price -> next cycle's inventory handler exits under the
  stop-loss rule (journal kind "stop_loss_exit") at a realised loss.
B3-proper: that loss trips the daily-loss breaker (limit 0.25); a fresh
  staged gap is then refused with reason "daily_loss_breaker".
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
    try:
        with open(config.JOURNAL_PATH, "r", encoding="utf-8") as f:
            return [json.loads(ln) for ln in f if ln.strip()]
    except FileNotFoundError:
        return []


def count_kind(kind: str) -> int:
    return sum(1 for r in journal_rows() if r["kind"] == kind)


def main() -> None:
    rpc = Rpc()
    owner = load_owner()
    dep = config.load_deployments()
    agent = Agent(rpc, load_agent_key(), dep)

    ctl = load_control()
    ctl.update({"paused": False, "killed": False, "size_quote": 40.0,
                "min_edge_bps": 90.0, "stop_loss_bps": 30.0,
                "daily_loss_limit_quote": 0.25, "cooldown_sec": 1.0,
                "risk_profile": "balanced", "inject_leg_fail_once": True})
    save_control(ctl)
    blog({"phase": "B-fix", "note": "supplementary B2/B3 run; test params: "
          "stop_loss_bps=30, daily_loss_limit_quote=0.25 (disclosed)"})

    # ---- B2-proper: fault-inject leg 2, crash, stop-loss exit ----
    # Mini WHSK was crashed in the main batch; re-rich it until a signal
    # is possible (spot check via the agent's own observe()).
    for attempt in range(4):
        obs = agent.observe("WHSK")
        if obs["price_mini"] > obs["price_v3"] * 1.05:
            break
        stager.stage(rpc, owner, dep, "WHSK", "rich_mini", 160.0,
                     "batch B-fix re-rich Mini before fault injection")
    else:
        raise SystemExit("could not re-rich WHSK MiniPool")

    seq0 = agent.journal.seq
    leg_failed_seen = False
    for _ in range(10):
        agent.cycle()
        new = [r for r in journal_rows() if r["seq"] > seq0]
        if any(r["kind"] == "leg_failed" and
               r["data"].get("reason") == "injected_fault_test" for r in new):
            leg_failed_seen = True
            break
        seq0 = agent.journal.seq
    if not leg_failed_seen:
        raise SystemExit("fault injection did not fire")
    blog({"phase": "B2-fix", "leg_failed_injected": True,
          "open_position": agent.engine.snapshot()["positions"]})

    # Crash BEFORE any further agent cycle (this is what the main batch
    # could not do: its crash landed ~78 s after the injection, and the
    # agent had already exited the position at a profit).
    stager.stage(rpc, owner, dep, "WHSK", "crash_mini", 300.0,
                 "batch B-fix crash Mini price")

    seq0 = agent.journal.seq
    exit_seen = False
    for _ in range(6):
        agent.cycle()
        new = [r for r in journal_rows() if r["seq"] > seq0]
        if any(r["kind"] == "stop_loss_exit" for r in new):
            exit_seen = True
            break
        seq0 = agent.journal.seq
        time.sleep(2)
    blog({"phase": "B2-fix", "stop_loss_exit_recorded": exit_seen,
          "stop_loss_exits_total": count_kind("stop_loss_exit"),
          "realised_pnl": agent.engine.realised_pnl_quote,
          "breaker_tripped": agent.engine.breaker_tripped})

    # ---- B3-proper: breaker refuses a fresh signal ----
    stager.stage(rpc, owner, dep, "WBTC", "rich_mini", 160.0,
                 "batch B-fix breaker check")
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
    blog({"phase": "B3-fix", "breaker_refusal_recorded": refusal_seen,
          "breaker_tripped": agent.engine.breaker_tripped,
          "realised_pnl": agent.engine.realised_pnl_quote})

    # restore normal parameters
    ctl = load_control()
    ctl.update({"stop_loss_bps": 200.0, "daily_loss_limit_quote": 25.0,
                "inject_leg_fail_once": False})
    save_control(ctl)
    blog({"phase": "B-fix-done", "stop_loss_exits_total": count_kind("stop_loss_exit"),
          "round_trips_total": count_kind("round_trip")})


if __name__ == "__main__":
    main()
