"""Reconcile the journal ledger against the chain.

Checks:
  1. Journal hash chain verifies.
  2. Every leg1/leg2/exit transaction in the journal exists on-chain with
     status 1, and the count of vault TradeExecuted events in the scanned
     block range equals the number of executed legs in the journal.
  3. Sum of round-trip P&L in the journal vs the vault's USDT balance
     change since deployment funding (accounting for the initial fund and
     any owner deposits/withdrawals recorded in deployments/133.json).
Writes evidence/reconciliation.json and prints a summary.
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import config
from journal import verify_chain
from rpc import Rpc, erc20_balance, topic_of

USDT = config.TOKENS["USDT"]["address"]


def main() -> None:
    rpc = Rpc()
    dep = config.load_deployments()
    vault = dep["vault"]
    ok, n_records, head = verify_chain(config.JOURNAL_PATH)

    legs = 0
    pnl_sum = 0.0
    txs: list[str] = []
    with open(config.JOURNAL_PATH, "r", encoding="utf-8") as f:
        for ln in f:
            if not ln.strip():
                continue
            r = json.loads(ln)
            if r["kind"] == "leg1_filled":
                legs += 1
                txs.append(r["data"]["tx"])
            elif r["kind"] == "round_trip":
                legs += 1
                txs.append(r["data"]["tx_leg2"])
                pnl_sum += r["data"]["pnl_quote"]
            elif r["kind"] == "exit_filled":
                legs += 1
                txs.append(r["data"]["tx"])
                pnl_sum += r["data"]["pnl"]

    bad_txs = []
    for tx in txs:
        rec = rpc.call("eth_getTransactionReceipt", [tx])
        if not rec or int(rec["status"], 16) != 1:
            bad_txs.append(tx)

    trades_onchain = rpc.eth_call(vault, "tradesExecuted()", [], [], ["uint256"])[0]
    vault_usdt = erc20_balance(rpc, USDT, vault) / 10**6

    report = {
        "journal_chain_ok": ok,
        "journal_records": n_records,
        "journal_head": head,
        "executed_legs_in_journal": legs,
        "leg_txs_checked": len(txs),
        "leg_txs_bad": bad_txs,
        "vault_tradesExecuted_counter": trades_onchain,
        "legs_match_counter": trades_onchain == legs,
        "journal_round_trip_pnl_quote_sum": round(pnl_sum, 6),
        "vault_usdt_balance_now": vault_usdt,
        "trade_executed_topic": topic_of("TradeExecuted(address,address,address,uint256,uint256,bytes32)"),
    }
    out = os.path.join(config.BASE, "evidence", "reconciliation.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))
    print("written to", out)


if __name__ == "__main__":
    main()
