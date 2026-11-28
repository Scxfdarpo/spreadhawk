# BUIDL draft — HSK Chain Horizon, Track 1 (AI Agent Trading)

> For the parent agent to paste into DoraHacks. All fields filled from
> the live run (deployments/133.json + evidence/reconciliation.json),
> 2026-11-28. Only the uploaded demo-video URL is added at submission.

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
  per-trade cap (100 USDT), daily cap (5,000 USDT — genuinely exhausted
  by the evidence batch and raised to 50,000 by the owner mid-run),
  cooldown and pause are enforced on-chain; the agent address can trade
  but can never withdraw funds or raise its limits; a guardian can pause
  it instantly.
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
- **Evidence.** 57 executed round trips / 124 executed trade legs on
  testnet (target was ≥30 round trips), realised P&L **+673.829783 USDT**
  reconciled exactly against on-chain vault balances (funded 400, owner
  withdrew 800 of accumulated balance mid-run as staging float, final
  balance 273.829783); journal hash chain verified, every leg transaction
  checked on-chain, vault trade counter = 124 = journal legs. A live
  dashboard reads the vault and both venues directly from the chain.

**Links:**
- GitHub repo: https://github.com/Scxfdarpo/spreadhawk
- Demo video (≤3 min): repo file `demo/spreadhawk-demo.mp4` (uploaded
  video link to be added at submission)
- Live dashboard: https://scxfdarpo.github.io/spreadhawk/
- Explorer (vault): https://testnet-explorer.hskchain.net/address/0x8e26e9cbf70e98e7fae067719e057a03884a3a09

**Contract addresses (HSK testnet, chain 133):**
- SpreadVault: 0x8e26e9cbf70e98e7fae067719e057a03884a3a09
- MiniPool WHSK/USDT: 0x33bb79402a0802be06d8b9f2b6171e80e54b3222
- MiniPool WBTC/USDT: 0x97dc03211c73d397f18e44153f33b59c5289d2e1
- Agent address (trade-only): 0x3858856583f84c38BaFEd419b177B76d46AaA4F0
- Owner/guardian address: 0xdb75249615a23133fD10b8e96B9220EF1B950B5d

**Key transactions:**
- SpreadVault deployment: 0xbfa022a5ed0c4f24e09f89a79fa13da8948bb80e2a3b248c402469c84bdd452b
- MiniPool deployments: WHSK/USDT 0x6040887abc524d6d3bcfd9f0cafa6bc9aac8bf889a2c657e54f04de7ebdbd208 · WBTC/USDT 0x70aceff2ce5663565a6b1e38ef0fbe084f9715083486aa0dc230de0df09e96c4
- Pool seeding: WHSK 0x08ec495892cd1e3a3c7f8c6237f94e81713fb846b6651f80da9a83cba977c908 · WBTC 0x473b426f91c514ea36f03de4d8cdcd8ecfb7408bb4c547d69272989e00020177
- Sample round trip (+19.457 USDT): leg 1 0x4de00f817c80800270e77e0e29c158a5aae16d9c50552c41c19838a91fa2c039 · leg 2 0x5a6cb7d3f32050bb238dde9e283a1da4a32af56c957000a7660538bc0aa0c02d
- Per-trade cap refusal (TradeCap revert, 150 USDT attempted vs 100 USDT cap): 0x1040ffbebb43910258212b967a33c6f8fb92600dcf6981f5d5aeedd3200b0ae9
- Stop-loss exit after injected leg failure + staged crash (−0.239619 USDT): 0xe73cb7709c1c7e3e158a4421d04d2a44f7b23c50e4b09ea104c1a8343ec9c22c
- Daily-loss breaker refusal: journal record seq 278 (hash-chained, reason `daily_loss_breaker`; off-chain refusal, no transaction by design)
- Guardian pause / unpause: 0x4c8c7f19bfe100cd2cebc89c1f7ceaf5221668f09954ba70b03b8e1ba1511171 / 0x16e6c42b8ace54e42cae93813b3c068584316a50d5ffb5789221f3f1b3579e17

**Honest notes for judges:** testnet liquidity is thin, so evidence-batch
gaps were manufactured with real swaps from a separate stager wallet (all
logged with their purpose in the repo); MiniPool is a venue we deployed
because HSKSwap is the only DEX live on this testnet; the stop-loss/breaker
demo uses a deliberately tightened, disclosed parameter set.
