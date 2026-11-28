"""Conversational interface for SpreadHawk.

Talk to the running agent in plain commands. Queries (status / pnl /
positions / history) are answered from the agent's live state file and the
hash-chained journal. Parameter changes (size, frequency, min edge,
stop-loss, risk profile, pause/resume/kill) are written to control.json,
which the agent re-reads every cycle — so a change here visibly governs
the agent's next trades.

Usage:
  python chat.py            # interactive REPL
  python chat.py pnl        # one-shot
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config
from agent import PROFILE_ADJ, load_control, save_control
from journal import verify_chain

HELP = """commands:
  status                 agent state, prices, vault balances
  pnl                    realised P&L today + engine snapshot
  positions              open inventory
  history [n]            last n journal records (default 8)
  verify                 verify the journal hash chain
  set size <usdt>        trade size per round trip
  set freq <sec>         cycle seconds
  set edge <bps>         minimum net edge to trade
  set stoploss <bps>     stop-loss threshold
  set losslimit <usdt>   daily realised-loss breaker
  set oracle <bps>       Supra sanity-check deviation bound
  set risk <cautious|balanced|bold>
  pause | resume         stop / restart trading (state kept)
  kill | revive          kill switch on / off
  help | quit
"""


def _state() -> dict:
    try:
        with open(config.STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _journal_tail(n: int) -> list:
    try:
        with open(config.JOURNAL_PATH, "r", encoding="utf-8") as f:
            lines = [ln for ln in f if ln.strip()]
    except FileNotFoundError:
        return []
    return [json.loads(ln) for ln in lines[-n:]]


def handle(cmd: str) -> str:
    parts = cmd.strip().split()
    if not parts:
        return ""
    c = parts[0].lower()
    ctl = load_control()
    st = _state()

    if c == "help":
        return HELP
    if c == "status":
        if not st:
            return "no state yet — is the agent running?"
        lines = [f"agent state @ {st.get('ts')}  journal seq {st.get('journal_seq')}"]
        for sym, m in st.get("markets", {}).items():
            lines.append(f"  {sym}: HSKSwap {m['price_v3']:.6f}  MiniPool {m['price_mini']:.6f} USDT")
        v = st.get("vault", {})
        lines.append("  vault: " + ", ".join(f"{k} {val:.4f}" for k, val in v.items()))
        lines.append(f"  size {ctl['size_quote']} USDT, edge >= {ctl['min_edge_bps']} bps, "
                     f"profile {ctl['risk_profile']}, paused {ctl['paused']}, killed {ctl['killed']}")
        return "\n".join(lines)
    if c == "pnl":
        e = st.get("engine", {})
        return (f"realised P&L today: {e.get('realised_pnl_quote', 0):+.4f} USDT\n"
                f"spent today: {e.get('spent_today_quote', 0):.2f} USDT (notional, both legs)\n"
                f"breaker tripped: {e.get('breaker_tripped')}  killed: {e.get('killed')}")
    if c == "positions":
        pos = st.get("engine", {}).get("positions", {})
        if not pos:
            return "flat — no open inventory"
        return "\n".join(f"  {m}: {p['qty_asset']:.6f} units @ entry {p['entry_price']:.6f}"
                         for m, p in pos.items())
    if c == "history":
        n = int(parts[1]) if len(parts) > 1 else 8
        recs = _journal_tail(n)
        if not recs:
            return "journal is empty"
        return "\n".join(f"  #{r['seq']} {r['kind']} {r['market']} {json.dumps(r['data'])[:140]}"
                         for r in recs)
    if c == "verify":
        ok, n, head = verify_chain(config.JOURNAL_PATH)
        return f"journal chain {'OK' if ok else 'BROKEN'} — {n} records, head {head[:16]}…"
    if c == "set" and len(parts) == 3:
        key, val = parts[1].lower(), parts[2]
        if key == "size":
            ctl["size_quote"] = float(val)
        elif key == "freq":
            ctl["cycle_sec"] = float(val)
        elif key == "edge":
            ctl["min_edge_bps"] = float(val)
        elif key == "stoploss":
            ctl["stop_loss_bps"] = float(val)
        elif key == "losslimit":
            ctl["daily_loss_limit_quote"] = float(val)
        elif key == "oracle":
            ctl["oracle_max_dev_bps"] = float(val)
        elif key == "risk":
            if val not in PROFILE_ADJ:
                return f"unknown profile {val} (cautious|balanced|bold)"
            ctl["risk_profile"] = val
        else:
            return f"unknown setting {key}"
        save_control(ctl)
        return f"ok — {key} set to {val}; the agent applies it from its next cycle"
    if c == "pause":
        ctl["paused"] = True
        save_control(ctl)
        return "ok — agent paused (it keeps watching and writing state)"
    if c == "resume":
        ctl["paused"] = False
        save_control(ctl)
        return "ok — agent resumed"
    if c == "kill":
        ctl["killed"] = True
        save_control(ctl)
        return "ok — kill switch ON; the agent will refuse every trade"
    if c == "revive":
        ctl["killed"] = False
        save_control(ctl)
        return "ok — kill switch off"
    return f"unknown command '{c}' — try 'help'"


def main() -> None:
    if len(sys.argv) > 1:
        print(handle(" ".join(sys.argv[1:])))
        return
    print("SpreadHawk chat — 'help' for commands")
    while True:
        try:
            line = input("you> ")
        except (EOFError, KeyboardInterrupt):
            break
        if line.strip().lower() in ("quit", "exit"):
            break
        out = handle(line)
        if out:
            print(out)


if __name__ == "__main__":
    main()
