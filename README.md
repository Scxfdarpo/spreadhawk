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

<!-- EVIDENCE: live runs completed 2026-11-28 (run 1 + oracle-enabled batch 2) -->
- Round trips executed: **79** (57 in run 1 — the Phase A evidence batch,
  the Phase B risk demonstrations and the demo-video chat session — plus
  22 more in the oracle-enabled batch 2), **168 executed trade legs**,
  84 leg-1 fills. Median leg-1 → leg-2 completion: 13 s (journal
  timestamps, RPC-paced testnet client).
- Realised P&L: **+910.413943 USDT** (run 1 +673.829783, batch 2
  +236.58416). Reconciliation over the FULL history is exact: the vault
  was funded 400 USDT, the owner withdrew 1,000 USDT of accumulated
  balance in total as staging float (800 in run 1, 200 in batch 2), and
  the final vault balance is 310.413943 USDT — the journal sum matches
  the chain to 6 decimals. Journal hash chain verified (382 records);
  all 168 leg transactions checked on-chain; the vault's
  `tradesExecuted()` counter reads exactly 168
  (`evidence/reconciliation.json`).
- Risk demonstrations, all with real transactions: per-trade cap refusal
  (vault reverts `TradeCap`, e.g. tx
  `0x1040ffbebb43910258212b967a33c6f8fb92600dcf6981f5d5aeedd3200b0ae9`),
  stop-loss exits after injected leg failures + staged price crashes
  (e.g. exit tx
  `0xe73cb7709c1c7e3e158a4421d04d2a44f7b23c50e4b09ea104c1a8343ec9c22c`,
  −0.239619 USDT), the daily-loss breaker refusing a fresh signal
  (journal record seq 278, reason `daily_loss_breaker`), guardian pause /
  unpause (txs `0x4c8c7f19bfe100cd2cebc89c1f7ceaf5221668f09954ba70b03b8e1ba1511171`
  / `0x16e6c42b8ace54e42cae93813b3c068584316a50d5ffb5789221f3f1b3579e17`),
  and — unplanned — the vault's own daily cap firing when the batch
  exhausted its 5,000 USDT day budget (`spentTodayQuote` 4,961.5 USDT;
  further trades reverted `DailyCap` until the owner raised the cap).
- Contracts: SpreadVault `0x8e26e9cbf70e98e7fae067719e057a03884a3a09`,
  MiniPool WHSK/USDT `0x33bb79402a0802be06d8b9f2b6171e80e54b3222`,
  MiniPool WBTC/USDT `0x97dc03211c73d397f18e44153f33b59c5289d2e1`
- Live dashboard (reads the chain directly): https://scxfdarpo.github.io/spreadhawk/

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
- Tests: **83, all passing** — 52 Foundry tests for the contracts
  (unit + fuzz + invariant campaigns covering caps incl. sells counted by
  min-out, roles, pause, cooldown, day rollover, journal-hash anchoring,
  MiniPool constant-product invariant and exact fee math) and 31 Python
  tests for pricing edges, the risk engine, journal tamper detection,
  the oracle check and chat parameter effects.
- **Supra oracle sanity check** (`src/oracle.py`): before every round
  trip the agent reads the pair's Supra S-Value feed on chain 133
  (storage `0x6Cd59830AAD978446e6cc7f6cc173aF7656Fb917`; BTC/USD pair 0,
  HSK/USD pair 517) and journals `oracle_price`,
  `oracle_deviation_bps` vs the HSKSwap spot price, `oracle_age_sec`
  and `oracle_status` on the signal record. A deviation beyond the
  configured bound (default 3,000 bps, settable via chat: `set oracle
  <bps>`) vetoes the trade with a journalled refusal. Honest caveat:
  the testnet feed's last update is dated 2026-11-24, so the band is
  deliberately wide — it catches catastrophic pair/decimal errors, not
  fine mispricing; all 22 batch-2 signals carry oracle fields (observed
  deviations ~660–2,270 bps, 0 vetoes). If the feed is unreadable the
  agent fails open and journals `oracle_status: "unavailable"`.
- Contract source verification on the Blockscout explorer
  (testnet-explorer.hskchain.net) was attempted via its v2 API
  (flattened-code submission for all three contracts); the submission
  could not be completed from this environment, so the contracts are
  **not yet explorer-verified** — the full source is public in this
  repo and the deployed bytecode is reproducible from it with the
  committed Foundry profile (solc 0.8.24, optimizer 200, cancun).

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
- Sizing was scaled to the faucet reality: the test-token faucets cap
  claims per address, so both the owner and the agent address claimed
  (2,000 USDT / 20,000 WHSK / 0.02 WBTC in total). The MiniPools are
  seeded with 400 USDT each and the vault was funded with 400 USDT, not
  the 20,000 / 1,000 originally planned; staging sizes were scaled to
  match. Every figure is recorded in `deployments/133.json`.
- The stop-loss/breaker demonstration uses deliberately tightened test
  configurations so a single capped loss visibly trips the breaker. The
  main batch's attempt (stop-loss 80 bps, loss limit 0.3 USDT) raced
  itself — the inventory handler exited the fault-injected position at a
  +41.16 USDT profit before the crash swap landed — so supplementary
  runs with manual cycle control completed the demonstrations at
  30 bps / 0.25 USDT (stop-loss exit, −0.239619 USDT) and 30 bps /
  0.15 USDT (breaker trip + refusal). All parameter sets and outcomes
  are recorded in `evidence/batch-log.jsonl`.
- Engineering incidents during the live run, all disclosed in
  `deployments/133.json`: the first SpreadVault's router interface
  carried a V1-style `deadline` field while the live HSKSwap router is
  SwapRouter02 (7 fields) — every `swapV3` reverted until the interface
  was fixed and the vault redeployed (the first vault,
  `0x648b37c544bc104eefb90caab994a8d31d31c727`, was drained and is
  superseded; the test mock had encoded the same wrong ABI, which is
  why the unit tests could not catch it — the mock is fixed too). A
  float-rounding overshoot in leg-2 sizing stranded one position
  (458.68 WHSK) after `ERC20InsufficientBalance` reverts; sell amounts
  are now capped at the vault's actual balance, and the stranded
  position was recovered at +33.05 USDT. The owner twice withdrew
  400 USDT of accumulated vault profits as staging float after the
  stager EOA ran dry, and raised the vault's daily cap (5,000 →
  50,000 USDT, `setLimits` tx
  `0x313b375de1375f1ac0d3f6d153e90348f5795209c64880b326bf68ab16ec63eb`)
  after the batch exhausted it — owner prerogatives the agent key
  cannot exercise.

## Layout

- `contracts/` — Foundry project (`MiniPool.sol`, `SpreadVault.sol`, tests)
- `src/` — agent (`agent.py`), conversational CLI (`chat.py`), pricing /
  risk / journal / RPC / Supra-oracle modules, offline tests
  (`test_logic.py`)
- `scripts/` — `deploy.py`, `stage.py`, `batch.py`, `batch2.py`
  (oracle-enabled batch), `reconcile.py`, plus
  the supplementary Phase B drivers (`batch_b_fix.py`, `batch_b3_fix2.py`,
  `batch_b3_fix3.py`) whose runs are logged in the batch log
- `evidence/` — journal, staging log, batch log, reconciliation, state
- `dashboard/` — static page reading the vault and venues from the chain
  (published copy in `docs/`)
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
