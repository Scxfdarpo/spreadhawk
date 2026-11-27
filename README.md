# SpreadHawk — an autonomous arbitrage agent with on-chain risk limits

**HSK Chain Horizon · Track 1: AI Agent Trading**

SpreadHawk watches two real venues on HSK Chain testnet — **HSKSwap** (the
Uniswap V3 fork, the event's recommended DEX) and our own **MiniPool**
contracts — for the WHSK/USDT and WBTC/USDT pairs. When the cross-venue
spread clears a configurable threshold *net of both legs' fees*, it buys on
the cheap venue and sells on the rich one. Every trade executes through
**SpreadVault**, a contract that enforces the risk limits on-chain: the
agent key can trade, but it cannot withdraw funds, raise its own limits, or
trade while paused.

No keeper, no human in the loop: venue prices → spread signal → vault-gated
execution → hash-chained decision journal, with each on-chain trade carrying
the hash of the journal record that authorised it.

## Live evidence (testnet, chain 133)

<!-- EVIDENCE: fill after the batch run -->
- Round trips executed: **TBD** (target ≥ 30), legs: **TBD**, failed: **TBD**
- Journal P&L sum vs on-chain vault balances: reconciled in `evidence/reconciliation.json`
- Risk demonstrations, all with real transactions: per-trade cap refusal
  (vault reverts `TradeCap`), stop-loss exit after an injected leg failure +
  staged price crash, daily-loss breaker refusing further signals, guardian
  pause reverting a trade (`VaultPaused`)
- Contracts: SpreadVault `TBD`, MiniPool WHSK/USDT `TBD`, MiniPool WBTC/USDT `TBD`
- Live dashboard (reads the chain directly): **TBD**

## Why this design (mapped to the judging criteria)

**Completeness.** The full loop the track asks for, working end to end:
real-time monitoring of two venues × two markets, spread detection net of
fees, two-leg execution, strict risk controls with a stop-loss, and a
conversational interface (`src/chat.py`) that answers position/P&L queries
from live state and changes size / frequency / edge threshold / stop-loss /
risk profile — the agent re-reads the control file every cycle, so a change
visibly governs the next trades (shown in the demo video).

**Technical maturity.**
- `SpreadVault.sol` — role-separated execution vault (owner / agent /
  guardian). Per-trade and per-UTC-day caps measured in quote notional
  (sells counted by their guaranteed minimum out, so the cap cannot be
  dodged), cooldown, pause by owner/guardian/agent, unpause and withdrawals
  owner-only. Sells and buys both route through HSKSwap's SwapRouter02 or
  allow-listed MiniPools only.
- `MiniPool.sol` — a compact original constant-product pool (0.30% fee)
  deployed as the second venue, so the arbitrage is between two real,
  independent on-chain prices.
- Agent core in Python (no web3 dependency — a small urllib JSON-RPC client
  + eth-account signing): exact quotes from QuoterV2 / `getAmountOut`
  before every leg, balance-delta accounting after every leg.
- Hash-chained JSONL journal (SHA-256): every signal, refusal, leg,
  stop-loss exit and parameter change; the vault's `TradeExecuted` event
  carries the authorising record's hash, so the log and the chain match 1:1.
  `scripts/reconcile.py` re-verifies the chain, every leg transaction, the
  vault's trade counter, and the P&L sum against vault balances.
- Tests: 14 Foundry tests for the contracts (caps, roles, pause, cooldown,
  day rollover, MiniPool math + fuzz) and 8 Python tests for pricing, the
  risk engine and the journal chain — all passing.

**Innovation.** Two-leg cross-venue arbitrage (capturing the spread
outright) rather than single-leg mean reversion; a stop-loss that protects
the inter-leg window and any residual inventory; a daily realised-loss
breaker; and a decision journal that is cryptographically chained *and*
anchored on-chain per trade, so the agent's reasoning is auditable against
its executions.

## Honest limitations

- HSK testnet liquidity is thin and mostly idle, so organic cross-venue
  gaps are rare. The evidence batch manufactures gaps with real swaps from
  a separate "stager" wallet (every staging swap is logged in
  `evidence/staging.jsonl` with its purpose). The agent's detection,
  execution, risk gating and accounting are identical whether a gap is
  organic or staged.
- MiniPool is a venue we deploy — disclosed here and in the submission —
  because HSKSwap is the only DEX live on this testnet. On mainnet the
  same vault/agent pair would point at two independent venues.
- Testnet tokens have no real value; P&L is real arithmetic on real
  transactions, denominated in test USDT.
- The stop-loss/breaker demonstration uses a deliberately tightened test
  configuration (stop-loss 80 bps, loss limit 0.3 USDT) so a single capped
  loss visibly trips the breaker; the parameters are recorded in the batch
  log.

## Layout

- `contracts/` — Foundry project (`MiniPool.sol`, `SpreadVault.sol`, tests)
- `src/` — agent (`agent.py`), conversational CLI (`chat.py`), pricing /
  risk / journal / RPC modules, offline tests (`test_logic.py`)
- `scripts/` — `deploy.py`, `stage.py`, `batch.py`, `reconcile.py`
- `evidence/` — journal, staging log, batch log, reconciliation, state
- `dashboard/` — static page reading the vault and venues from the chain
- `deployments/133.json` — addresses and deployment log

## Run it

```bash
cd contracts && forge test            # contract tests
cd ../src && python test_logic.py     # offline agent tests
cd ../scripts && python deploy.py     # deploy + seed + fund (chain 133)
python batch.py                       # evidence batch (drives the agent)
python reconcile.py                   # journal vs chain
cd ../src && python agent.py --daemon # run the agent
python chat.py                        # talk to it
```
