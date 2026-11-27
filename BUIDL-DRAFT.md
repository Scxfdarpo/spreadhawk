# BUIDL draft — HSK Chain Horizon, Track 1 (AI Agent Trading)

> For the parent agent to paste into DoraHacks. Fields marked TBD are
> filled from the live run (deployments/133.json + evidence/reconciliation.json)
> before submission.

**Title:** SpreadHawk — Autonomous Arbitrage Agent with On-Chain Risk Limits

**Track:** AI Agent Trading

**One-liner:** An autonomous agent that arbitrages WHSK/USDT and WBTC/USDT
between HSKSwap and a second on-chain venue on HSK Chain testnet — with its
risk limits enforced by a vault contract the agent key cannot override, a
hash-chained decision journal anchored on-chain per trade, and a
conversational interface for positions, P&L and live parameter control.

**Description:**

SpreadHawk is a complete autonomous trading system built natively for HSK
Chain (testnet chain 133):

- **Monitoring & signals.** The agent watches HSKSwap (the event's
  recommended DEX, a Uniswap V3 fork) and our MiniPool contracts across two
  markets, computing the cross-venue spread net of both legs' fees from
  exact QuoterV2 / pool quotes — not just spot prices.
- **Execution.** On a signal it buys on the cheap venue and sells on the
  rich venue through SpreadVault, a role-separated execution contract:
  per-trade cap (100 USDT), daily cap (5,000 USDT), cooldown and pause are
  enforced on-chain; the agent address can trade but can never withdraw
  funds or raise its limits; a guardian can pause it instantly.
- **Risk controls, demonstrated live.** Per-trade cap refusal (the vault
  reverts the trade), a stop-loss that exits residual inventory after a leg
  failure, a daily realised-loss breaker that halts trading, and a guardian
  pause — each shown with real transactions in the evidence journal.
- **Auditability.** Every decision is written to a SHA-256 hash-chained
  journal, and every vault trade carries its authorising journal record's
  hash on-chain, so reasoning and execution match 1:1. A reconciliation
  script re-verifies the journal, every leg transaction, the vault's trade
  counter and the P&L sum against on-chain balances.
- **Conversational control.** A chat CLI answers status / positions / P&L
  from live state and changes trade size, frequency, edge threshold,
  stop-loss and risk profile — applied by the running agent from its next
  cycle (shown in the demo).
- **Evidence.** TBD round trips / TBD executed legs on testnet, journal P&L
  reconciled with on-chain vault balances; a live dashboard reads the vault
  and both venues directly from the chain.

**Links:**
- GitHub repo: TBD (github.com/Scxfdarpo/spreadhawk)
- Demo video (≤3 min): TBD
- Live dashboard: TBD
- Explorer (vault): TBD

**Contract addresses (HSK testnet, chain 133):**
- SpreadVault: TBD
- MiniPool WHSK/USDT: TBD
- MiniPool WBTC/USDT: TBD
- Agent address (trade-only): TBD
- Owner/guardian address: 0xdb75249615a23133fD10b8e96B9220EF1B950B5d

**Key transactions:** TBD (deployment, seeding, sample round trips, cap
refusal, stop-loss exit, pause/unpause — from evidence + deployments log)

**Honest notes for judges:** testnet liquidity is thin, so evidence-batch
gaps were manufactured with real swaps from a separate stager wallet (all
logged with their purpose in the repo); MiniPool is a venue we deployed
because HSKSwap is the only DEX live on this testnet; the stop-loss/breaker
demo uses a deliberately tightened, disclosed parameter set.
