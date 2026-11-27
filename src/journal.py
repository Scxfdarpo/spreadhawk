"""Hash-chained decision journal (JSONL).

Every agent decision — signal, skip, trade leg, refusal, stop-loss exit,
parameter change — is one record. Each record carries the SHA-256 of the
previous record, so the log is tamper-evident and any record can be matched
to the on-chain trade that carries its hash (the vault's TradeExecuted
event takes the record hash as `rationaleHash`).
"""
from __future__ import annotations

import hashlib
import json
import time


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class Journal:
    def __init__(self, path: str):
        self.path = path
        self.seq = 0
        self.prev = "0" * 64
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    rec = json.loads(line)
                    self.seq = rec["seq"]
                    self.prev = rec["hash"]
        except FileNotFoundError:
            pass

    def append(self, kind: str, market: str, data: dict) -> dict:
        self.seq += 1
        rec = {
            "seq": self.seq,
            "ts": int(time.time()),
            "kind": kind,
            "market": market,
            "data": data,
            "prev": self.prev,
        }
        rec["hash"] = hashlib.sha256(_canon(rec).encode("utf-8")).hexdigest()
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(_canon(rec) + "\n")
        self.prev = rec["hash"]
        return rec


def verify_chain(path: str) -> tuple[bool, int, str]:
    """Recompute the whole chain. Returns (ok, record_count, head_hash)."""
    prev = "0" * 64
    count = 0
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                if rec["prev"] != prev:
                    return False, count, prev
                body = {k: rec[k] for k in ("seq", "ts", "kind", "market", "data", "prev")}
                if hashlib.sha256(_canon(body).encode("utf-8")).hexdigest() != rec["hash"]:
                    return False, count, prev
                prev = rec["hash"]
                count += 1
    except FileNotFoundError:
        return True, 0, prev
    return True, count, prev
