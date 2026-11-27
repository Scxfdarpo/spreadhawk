"""Off-chain risk engine. Pure logic, unit-tested offline.

The on-chain SpreadVault enforces the hard caps (per-trade, daily, pause).
This engine sits in front of it and adds the strategy-level controls the
track asks for: a stop-loss on open inventory, a daily realised-loss
breaker, a per-market cooldown, and a kill switch. Every decision the
engine makes is written to the journal by the caller.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class RiskConfig:
    max_trade_quote: float = 100.0        # mirrors the vault cap
    daily_cap_quote: float = 250.0        # mirrors the vault cap
    stop_loss_bps: float = 200.0          # exit inventory down this much
    daily_loss_limit_quote: float = 25.0  # breaker: halt for the day
    cooldown_sec: float = 20.0            # between round trips, per market
    min_edge_bps: float = 90.0            # signal threshold (net of fees)


@dataclass
class Position:
    market: str
    qty_asset: float = 0.0                # asset units held (human)
    cost_quote: float = 0.0               # quote spent to acquire (human)

    @property
    def entry_price(self) -> float:
        return self.cost_quote / self.qty_asset if self.qty_asset > 0 else 0.0


@dataclass
class RiskEngine:
    cfg: RiskConfig
    positions: dict = field(default_factory=dict)   # market -> Position
    realised_pnl_quote: float = 0.0                 # today, human quote units
    spent_today_quote: float = 0.0
    day_index: int = -1
    last_trade_at: dict = field(default_factory=dict)  # market -> ts
    killed: bool = False
    breaker_tripped: bool = False

    # ---------- day rollover ----------
    def _roll_day(self, now: float) -> None:
        day = int(now // 86400)
        if day != self.day_index:
            self.day_index = day
            self.realised_pnl_quote = 0.0
            self.spent_today_quote = 0.0
            self.breaker_tripped = False

    # ---------- trade admission ----------
    def check_trade(self, market: str, notional_quote: float, now: float | None = None) -> tuple[bool, str]:
        now = time.time() if now is None else now
        self._roll_day(now)
        if self.killed:
            return False, "kill_switch"
        if self.breaker_tripped:
            return False, "daily_loss_breaker"
        if notional_quote <= 0:
            return False, "zero_notional"
        if notional_quote > self.cfg.max_trade_quote:
            return False, "trade_cap"
        if self.spent_today_quote + notional_quote > self.cfg.daily_cap_quote:
            return False, "daily_cap"
        last = self.last_trade_at.get(market, 0.0)
        if now - last < self.cfg.cooldown_sec:
            return False, "cooldown"
        return True, "ok"

    def record_spend(self, market: str, notional_quote: float, now: float | None = None) -> None:
        now = time.time() if now is None else now
        self._roll_day(now)
        self.spent_today_quote += notional_quote
        self.last_trade_at[market] = now

    # ---------- inventory / stop-loss ----------
    def open_inventory(self, market: str, qty_asset: float, cost_quote: float) -> None:
        pos = self.positions.setdefault(market, Position(market))
        pos.qty_asset += qty_asset
        pos.cost_quote += cost_quote

    def close_inventory(self, market: str, qty_asset: float, proceeds_quote: float,
                        now: float | None = None) -> float:
        """Close (part of) a position; returns realised P&L of the closed part."""
        self._roll_day(time.time() if now is None else now)
        pos = self.positions.get(market)
        if pos is None or pos.qty_asset <= 0:
            return 0.0
        qty = min(qty_asset, pos.qty_asset)
        cost_part = pos.entry_price * qty
        pnl = proceeds_quote - cost_part
        pos.qty_asset -= qty
        pos.cost_quote -= cost_part
        if pos.qty_asset <= 1e-12:
            pos.qty_asset = 0.0
            pos.cost_quote = 0.0
        self.realised_pnl_quote += pnl
        if self.realised_pnl_quote <= -abs(self.cfg.daily_loss_limit_quote):
            self.breaker_tripped = True
        return pnl

    def stop_loss_triggered(self, market: str, current_price: float) -> bool:
        pos = self.positions.get(market)
        if pos is None or pos.qty_asset <= 0 or pos.entry_price <= 0:
            return False
        drop_bps = (pos.entry_price - current_price) / pos.entry_price * 10_000
        return drop_bps >= self.cfg.stop_loss_bps

    # ---------- control ----------
    def kill(self) -> None:
        self.killed = True

    def revive(self) -> None:
        self.killed = False

    def snapshot(self) -> dict:
        return {
            "realised_pnl_quote": self.realised_pnl_quote,
            "spent_today_quote": self.spent_today_quote,
            "breaker_tripped": self.breaker_tripped,
            "killed": self.killed,
            "positions": {
                m: {"qty_asset": p.qty_asset, "entry_price": p.entry_price}
                for m, p in self.positions.items() if p.qty_asset > 0
            },
        }
