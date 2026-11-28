"""SpreadHawk agent — autonomous two-leg arbitrage on HSK Chain testnet.

Venues: HSKSwap (Uniswap V3 fork) and our MiniPool contracts, for the
WHSK/USDT and WBTC/USDT pairs. The agent watches both venues, and when the
cross-venue spread clears the configured threshold net of both legs' fees,
it buys on the cheap venue and sells on the rich venue through the
SpreadVault, which enforces per-trade / daily caps on-chain. Every decision
is written to the hash-chained journal; each vault trade carries the
journal record's hash, so decisions and executions match 1:1.

Risk behaviour:
- the off-chain RiskEngine mirrors the vault caps and adds a cooldown;
- inventory is never held on purpose: if leg 2 fails, the position is
  exited on the next cycle, immediately if it is down past the stop-loss;
- if leg 2's quote implies a loss beyond the stop-loss, the agent exits
  back on the entry venue at once instead of completing the trade;
- a daily realised-loss breaker halts trading for the day;
- a Supra oracle sanity check (oracle.py) runs before every round trip:
  the feed price is compared with the HSKSwap spot price, the measured
  deviation is written into the signal record, and a deviation past the
  configured bound vetoes the trade.

Control: evidence/control.json is re-read every cycle (the chat writes
it): trade size, cycle seconds, min edge, stop-loss, risk profile,
pause/kill, and a one-shot leg-failure injection used to prove the
stop-loss path in the evidence batch.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from eth_account import Account

import config
from journal import Journal
from oracle import DEFAULT_MAX_DEV_BPS, evaluate as oracle_evaluate, read_feed as supra_read_feed
from pricing import mini_price_in_quote, two_leg_net_bps, v3_price_in_quote
from risk import RiskConfig, RiskEngine
from rpc import Rpc, erc20_balance, mini_quote, mini_state, v3_pool_state, v3_quote

USDT = config.TOKENS["USDT"]["address"]
USDT_DEC = config.TOKENS["USDT"]["decimals"]

DEFAULT_CONTROL = {
    "size_quote": 40.0,
    "cycle_sec": 15,
    "min_edge_bps": 90.0,
    "stop_loss_bps": 200.0,
    "daily_loss_limit_quote": 25.0,
    "cooldown_sec": 10.0,
    "risk_profile": "balanced",
    "paused": False,
    "killed": False,
    "inject_leg_fail_once": False,
    "oracle_check": True,
    "oracle_max_dev_bps": DEFAULT_MAX_DEV_BPS,
}

PROFILE_ADJ = {
    "cautious": {"size_mult": 0.5, "edge_add": 40.0},
    "balanced": {"size_mult": 1.0, "edge_add": 0.0},
    "bold": {"size_mult": 1.5, "edge_add": -20.0},
}


def load_control() -> dict:
    ctl = dict(DEFAULT_CONTROL)
    try:
        with open(config.CONTROL_PATH, "r", encoding="utf-8") as f:
            ctl.update(json.load(f))
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return ctl


def save_control(ctl: dict) -> None:
    os.makedirs(os.path.dirname(config.CONTROL_PATH), exist_ok=True)
    with open(config.CONTROL_PATH, "w", encoding="utf-8") as f:
        json.dump(ctl, f, indent=2)


class MarketView:
    def __init__(self, symbol: str):
        self.symbol = symbol
        self.asset = config.TOKENS[symbol]["address"]
        self.dec = config.TOKENS[symbol]["decimals"]
        self.v3_pool = config.V3_POOLS[symbol]


class Agent:
    def __init__(self, rpc: Rpc, agent_acct, deployments: dict):
        self.rpc = rpc
        self.acct = agent_acct
        self.dep = deployments
        self.vault = deployments["vault"]
        self.mini_pools = deployments["miniPools"]  # symbol -> address
        self.journal = Journal(config.JOURNAL_PATH)
        # Engine caps mirror the vault's on-chain caps (100 / 5,000 USDT);
        # the strategy-level daily control is the realised-loss breaker.
        self.engine = RiskEngine(RiskConfig(max_trade_quote=100.0, daily_cap_quote=5000.0))
        self.views = {s: MarketView(s) for s in config.MARKETS}
        self.last_state = {}
        # Supra sanity-check reader (symbol -> SupraFeed | None). A plain
        # attribute so offline tests can inject a stub feed.
        self.oracle_reader = lambda sym: supra_read_feed(self.rpc, sym)

    # ---------- chain reads ----------

    def vault_balance(self, token: str) -> int:
        return erc20_balance(self.rpc, token, self.vault)

    def observe(self, symbol: str) -> dict:
        v = self.views[symbol]
        st = v3_pool_state(self.rpc, v.v3_pool)
        price_v3 = v3_price_in_quote(st["sqrtPriceX96"], v.dec, USDT_DEC,
                                     st["token0"].lower() == v.asset.lower())
        ms = mini_state(self.rpc, self.mini_pools[symbol])
        if ms["token0"].lower() == v.asset.lower():
            r_asset, r_quote = ms["reserve0"], ms["reserve1"]
        else:
            r_asset, r_quote = ms["reserve1"], ms["reserve0"]
        price_mini = mini_price_in_quote(r_asset, r_quote, v.dec, USDT_DEC)
        return {"price_v3": price_v3, "price_mini": price_mini,
                "mini_reserve_asset": r_asset, "mini_reserve_quote": r_quote}

    def quote_buy(self, symbol: str, venue: str, size_quote_human: float) -> float:
        """Asset (human units) received for size_quote of USDT on a venue."""
        v = self.views[symbol]
        amount_in = int(size_quote_human * (10 ** USDT_DEC))
        if venue == "v3":
            out = v3_quote(self.rpc, config.V3_QUOTER, USDT, v.asset, amount_in, config.V3_FEE)
        else:
            out = mini_quote(self.rpc, self.mini_pools[symbol], USDT, amount_in)
        return out / (10 ** v.dec)

    def quote_sell(self, symbol: str, venue: str, qty_asset_human: float) -> float:
        """USDT (human units) received for qty of asset on a venue."""
        v = self.views[symbol]
        amount_in = int(qty_asset_human * (10 ** v.dec))
        if amount_in <= 0:
            return 0.0
        if venue == "v3":
            out = v3_quote(self.rpc, config.V3_QUOTER, v.asset, USDT, amount_in, config.V3_FEE)
        else:
            out = mini_quote(self.rpc, self.mini_pools[symbol], v.asset, amount_in)
        return out / (10 ** USDT_DEC)

    # ---------- chain writes (through the vault) ----------

    def _vault_swap(self, symbol: str, venue: str, token_in: str, amount_in_raw: int,
                    min_out_raw: int, rationale_hash_hex: str) -> tuple[str, int]:
        """Execute one leg through the vault; returns (tx_hash, balance_delta_of_out_token)."""
        v = self.views[symbol]
        token_out = v.asset if token_in == USDT else USDT
        before = self.vault_balance(token_out)
        rh = bytes.fromhex(rationale_hash_hex)
        if venue == "v3":
            tx = self.rpc.send(self.acct, self.vault,
                               "swapV3(address,address,uint24,uint256,uint256,bytes32)",
                               ["address", "address", "uint24", "uint256", "uint256", "bytes32"],
                               [token_in, token_out, config.V3_FEE, amount_in_raw, min_out_raw, rh])
        else:
            tx = self.rpc.send(self.acct, self.vault,
                               "swapMini(address,address,uint256,uint256,bytes32)",
                               ["address", "address", "uint256", "uint256", "bytes32"],
                               [self.mini_pools[symbol], token_in, amount_in_raw, min_out_raw, rh])
        self.rpc.wait_receipt(tx)
        after = self.vault_balance(token_out)
        return tx, after - before

    # ---------- trading logic ----------

    def _apply_control(self, ctl: dict) -> tuple[float, float]:
        adj = PROFILE_ADJ.get(ctl["risk_profile"], PROFILE_ADJ["balanced"])
        size = ctl["size_quote"] * adj["size_mult"]
        edge = ctl["min_edge_bps"] + adj["edge_add"]
        self.engine.cfg.min_edge_bps = edge
        self.engine.cfg.stop_loss_bps = ctl["stop_loss_bps"]
        self.engine.cfg.daily_loss_limit_quote = ctl["daily_loss_limit_quote"]
        self.engine.cfg.cooldown_sec = ctl["cooldown_sec"]
        if ctl["killed"]:
            self.engine.kill()
        else:
            self.engine.revive()
        return size, edge

    def handle_inventory(self, symbol: str, obs: dict, ctl: dict) -> bool:
        """Exit any residual inventory. Returns True if a position existed."""
        pos = self.engine.positions.get(symbol)
        if pos is None or pos.qty_asset <= 0:
            return False
        qty = pos.qty_asset
        q_v3 = self.quote_sell(symbol, "v3", qty)
        q_mini = self.quote_sell(symbol, "mini", qty)
        venue, proceeds_quote = ("v3", q_v3) if q_v3 >= q_mini else ("mini", q_mini)
        mark = proceeds_quote / qty if qty else 0.0
        stop = self.engine.stop_loss_triggered(symbol, mark)
        kind = "stop_loss_exit" if stop else "residual_exit"
        v = self.views[symbol]
        rec = self.journal.append(kind, symbol, {
            "qty_asset": qty, "entry_price": pos.entry_price, "mark_price": mark,
            "venue": venue, "stop_loss": stop})
        try:
            # Cap at the vault's real balance: qty is a float64 and
            # int(qty * 10**dec) can round a few thousand wei ABOVE the
            # actual balance, which reverts the pool's transferFrom with
            # ERC20InsufficientBalance (seen live 2026-11-28).
            amount_in = min(int(qty * (10 ** v.dec)), self.vault_balance(v.asset))
            min_out = int(proceeds_quote * 0.99 * (10 ** USDT_DEC))
            tx, got_raw = self._vault_swap(symbol, venue, v.asset, amount_in, min_out, rec["hash"])
            got = got_raw / (10 ** USDT_DEC)
            pnl = self.engine.close_inventory(symbol, qty, got)
            self.journal.append("exit_filled", symbol, {"tx": tx, "proceeds": got, "pnl": pnl})
        except Exception as e:  # noqa: BLE001
            self.journal.append("exit_failed", symbol, {"error": str(e)[:200]})
        return True

    def trade_cycle(self, symbol: str, obs: dict, ctl: dict, size: float, edge_need: float) -> None:
        v = self.views[symbol]
        p_v3, p_mini = obs["price_v3"], obs["price_mini"]
        if p_v3 <= 0 or p_mini <= 0:
            self.journal.append("no_signal", symbol, {"reason": "no_price"})
            return
        cheap, rich = ("v3", "mini") if p_v3 < p_mini else ("mini", "v3")
        p_buy = p_v3 if cheap == "v3" else p_mini
        p_sell = p_mini if rich == "mini" else p_v3
        net = two_leg_net_bps(p_buy, p_sell)
        if net < edge_need:
            self.journal.append("no_signal", symbol, {
                "price_v3": p_v3, "price_mini": p_mini, "net_edge_bps": round(net, 1),
                "needed_bps": edge_need})
            return
        # --- Supra oracle sanity check (see oracle.py) ---
        # The oracle price is compared with the HSKSwap spot price and the
        # result is merged into the signal record itself; a deviation past
        # the configured bound vetoes the trade before any leg executes.
        oracle_info = {"oracle_status": "disabled"}
        if ctl.get("oracle_check", True):
            try:
                feed = self.oracle_reader(symbol)
                oracle_info = oracle_evaluate(
                    feed, p_v3, float(ctl.get("oracle_max_dev_bps", DEFAULT_MAX_DEV_BPS)))
            except Exception:  # noqa: BLE001 - a failed read is journalled, never fatal
                oracle_info = {"oracle_status": "unavailable", "oracle_deviation_bps": None}
        rec = self.journal.append("signal", symbol, {
            "price_v3": p_v3, "price_mini": p_mini, "net_edge_bps": round(net, 1),
            "buy_venue": cheap, "sell_venue": rich, "size_quote": size,
            **oracle_info})
        if oracle_info.get("oracle_status") == "veto":
            self.journal.append("refused", symbol, {
                "reason": "oracle_deviation", "signal_hash": rec["hash"],
                "oracle_deviation_bps": oracle_info.get("oracle_deviation_bps"),
                "oracle_max_dev_bps": oracle_info.get("oracle_max_dev_bps")})
            return
        ok, reason = self.engine.check_trade(symbol, size)
        if not ok:
            self.journal.append("refused", symbol, {"reason": reason, "signal_hash": rec["hash"]})
            return
        # --- leg 1: buy the asset on the cheap venue ---
        exp_qty = self.quote_buy(symbol, cheap, size)
        amount_in = int(size * (10 ** USDT_DEC))
        min_out = int(exp_qty * 0.99 * (10 ** v.dec))
        try:
            tx1, got_raw = self._vault_swap(symbol, cheap, USDT, amount_in, min_out, rec["hash"])
        except Exception as e:  # noqa: BLE001 - an on-chain refusal is evidence too
            self.journal.append("refused_onchain", symbol, {"error": str(e)[:300], "signal_hash": rec["hash"]})
            return
        qty = got_raw / (10 ** v.dec)
        self.engine.record_spend(symbol, size)
        self.engine.open_inventory(symbol, qty, size)
        self.journal.append("leg1_filled", symbol, {"tx": tx1, "qty_asset": qty, "venue": cheap})
        # --- optional fault injection (evidence batch): skip leg 2 once ---
        if ctl.get("inject_leg_fail_once"):
            ctl["inject_leg_fail_once"] = False
            save_control(ctl)
            self.journal.append("leg_failed", symbol, {"reason": "injected_fault_test", "qty_asset": qty})
            return
        # --- leg 2: sell on the rich venue, with the stop-loss guard ---
        exp_out = self.quote_sell(symbol, rich, qty)
        implied_bps = (exp_out - size) / size * 10_000 if size else 0.0
        exit_venue = rich
        kind = "leg2_filled"
        if implied_bps < -abs(ctl["stop_loss_bps"]):
            exit_venue = cheap  # stop-loss: exit back where we entered, now
            kind = "stop_loss_exit"
            exp_out = self.quote_sell(symbol, cheap, qty)
            self.journal.append("stop_loss_triggered", symbol, {
                "implied_bps": round(implied_bps, 1), "exit_venue": exit_venue})
        amount_in2 = min(int(qty * (10 ** v.dec)), self.vault_balance(v.asset))
        min_out2 = int(exp_out * 0.99 * (10 ** USDT_DEC))
        try:
            tx2, got2_raw = self._vault_swap(symbol, exit_venue, v.asset, amount_in2, min_out2, rec["hash"])
        except Exception as e:  # noqa: BLE001
            self.journal.append("leg_failed", symbol, {"error": str(e)[:300], "qty_asset": qty})
            return
        got2 = got2_raw / (10 ** USDT_DEC)
        pnl = self.engine.close_inventory(symbol, qty, got2)
        self.engine.record_spend(symbol, got2)
        self.journal.append("round_trip", symbol, {
            "tx_leg1": tx1, "tx_leg2": tx2, "qty_asset": qty,
            "spent": size, "received": got2, "pnl_quote": pnl, "kind": kind})

    def cycle(self) -> dict:
        ctl = load_control()
        size, edge_need = self._apply_control(ctl)
        state = {"ts": int(time.time()), "control": ctl, "markets": {}}
        for symbol in config.MARKETS:
            obs = self.observe(symbol)
            state["markets"][symbol] = obs
            if ctl["paused"] or ctl["killed"]:
                continue
            if self.handle_inventory(symbol, obs, ctl):
                continue
            self.trade_cycle(symbol, obs, ctl, size, edge_need)
        state["engine"] = self.engine.snapshot()
        state["vault"] = {
            "USDT": self.vault_balance(USDT) / (10 ** USDT_DEC),
            **{s: self.vault_balance(self.views[s].asset) / (10 ** self.views[s].dec) for s in config.MARKETS},
        }
        state["journal_head"] = self.journal.prev
        state["journal_seq"] = self.journal.seq
        with open(config.STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        self.last_state = state
        return state


def load_agent_key() -> Account:
    path = os.path.join(config.BASE, "agent-key.json")
    with open(path, "r", encoding="utf-8") as f:
        return Account.from_key(json.load(f)["private_key"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cycles", type=int, default=1)
    ap.add_argument("--daemon", action="store_true")
    args = ap.parse_args()
    rpc = Rpc()
    dep = config.load_deployments()
    if not dep:
        raise SystemExit("no deployments/133.json — run deploy.py first")
    agent = Agent(rpc, load_agent_key(), dep)
    n = 0
    while True:
        st = agent.cycle()
        n += 1
        print(json.dumps({"cycle": n, "seq": st["journal_seq"],
                          "pnl": st["engine"]["realised_pnl_quote"],
                          "vault": st["vault"]}))
        if not args.daemon and n >= args.cycles:
            break
        time.sleep(load_control()["cycle_sec"])


if __name__ == "__main__":
    main()
