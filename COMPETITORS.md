# HSK Chain Horizon (Seoul) — Track 1 competitor audit

Audit date: 2026-11-27. Sources: DoraHacks event page (build list itself is
WAF-blocked, HTTP 405, for automated reads), public GitHub repos, project
sites, a Nov 24 Threads screenshot of the Builds tab (15 builds, 86 hackers),
web search. The field is small: ~15 builds across both tracks as of Nov 24.

Named Seoul builds seen on the Builds tab: BusanHackerHouse, AgentSubs,
AgentSettle HSK, Leash, Glassbox, VaultChain (+9 more not visible in the
screenshot). Of these, only AgentSettle has a findable public footprint so
far; the others have no public repo/site indexed yet (the "Leash"/"Glassbox"/
"VaultChain" names collide with unrelated NEAR/other-event projects in
search). Track split is not public per build; AgentSubs + AgentSettle read as
Track 2. The serious Track 1 bar comes from a project built for this same
hackathon series, dissected below.

---

## The bar: Flow (team Vikings / AceVikings) — "agentic trading environment"

Repo: https://github.com/AceVikings/horizon-hack-flow · Site: flowverse.cloud
README states "Built by team Vikings for the HSK Chain Horizon Hackathon
(AI Agent Trading)". Its DoraHacks/demo links in the README are still empty
placeholders and its live evidence is dated **2 Nov 2026** — matching the
Mumbai edition's deadline (Nov 1–3), i.e. possibly not (yet) a Seoul entry,
and in any case **outside the Seoul build window (Nov 20–Dec 3)**. Whether or
not it appears in Seoul, it defines what "good" looks like for Track 1.

### What it actually does
- An LLM trader (Claude via MCP, 16 tools) watches two HSKSwap (Uniswap V3
  fork) testnet pools — WHSK/USDT and WBTC/USDT, both 0.3% tier — plus the
  Supra pull oracle (pairs 517 / 0). Signal = `spread-revert`: pool price vs
  oracle price gap larger than fee + impact. **Single-leg** trades only: buy
  below oracle / sell above, one swap per trade, output held in the vault.
- Risk: a `PolicyVault` contract per market holds the funds. On-chain limits:
  $100/trade, $250/day, $150 exposure, 250 bps slippage, 250 bps oracle
  deviation, 60 s cooldown, one pool + one router pinned at deploy. Agent key
  can trade or pause, **cannot withdraw or change limits**; guardian can
  pause; only owner unpauses/withdraws. Off-chain guard adds stop-loss,
  take-profit, daily loss breaker.
- Record: hash-chained decision journal (every trade/skip/veto, with
  rationale); each trade's rationale hash goes on-chain in the vault event
  and into an EAS attestation. Journal hashes are offline-recomputable
  (`scripts/verify-journal.mjs`).
- Conversational: `ate chat` — positions/P&L queries; strategy changes
  (size, frequency, risk profile, stop-loss, target assets) via chat;
  tightening applies instantly, loosening needs Touch ID / one-time code.
- Craft: 148 contract tests + fuzzed invariants claimed; vault source
  verified on Sourcify (exact match) and Blockscout; Apache-2.0; polished
  landing page and judge guide (docs/JUDGE.md) with click-ordered proof.

### Evidence quality — where it is thin
- **Executed trade count is single-digit.** JUDGE.md lists 4 LLM trades
  (WBTC buy $25 at +68.9 bps net, its close at +70.11 bps, an HSK sell,
  a $5 rebalance buy) plus a smoke trade. Notionals are $5–$25; realised
  profit is on the order of tens of cents. The 70- and 60-record journals
  are mostly `no_trade`/veto decisions, not executions.
- **Gaps were staged** by their own swaps (honestly labelled) — same
  constraint we face on an empty testnet, but they only staged a handful.
- A 71-minute unattended run is their longest continuous-operation proof.
- Desktop app screenshots in the README are **fixtures mode** ("sample data,
  not real testnet data" — their own caption).
- Mainnet deployment is still placeholders ("Mainnet (chain 177): next") —
  relevant because Seoul requires mainnet deployment for Demo Day/prizes.

### Verdict on Flow
Method is squarely inside our stack (AMM pricing, spread signals, vault risk
caps, evidence ledgers). It wins on polish and on the on-chain policy-vault
idea; it is beatable on **execution volume, arbitrage structure (two-leg vs
single-leg), in-window freshness, and live-data presentation**. Not a
stop-and-report case.

## AgentSettle (Ultravioleta DAO) — Track 2, the event's other quality bar
x402 + EIP-3009 gasless USDC settlement between agents, one on-chain receipt
per paid task; receipt contract deployed + source-verified on HSK mainnet
(177); HSP integration built/tested; buyer caps 0.50 USDC/tx, 5.00/day.
Demo video predates the Seoul window (~Nov 2). Not our track; noted because
judges may benchmark "real on-chain proof" across the event — its proof style
(real tx links, verified contract, explicit caps) matches Flow's standard.

## Sentinel AI (vaultvult) — earlier-edition pattern reference
dev.to write-up (2026-10-26, an earlier HSK hackathon): Python/web3.py agent
on HSKSwap mainnet with a bytecode-safety gate before swaps and a −5%
stop-loss; AuditRegistry contract on mainnet. Single-feature depth, no
evidence batch. Shows the median Track 1 entry is far below Flow's bar.

---

## Build environment (verified from Flow's public deployment file + HSK docs)

- **HSK Chain testnet: chain 133**, RPC `https://testnet.hsk.xyz`, explorer
  https://testnet-explorer.hskchain.net (Blockscout). Mainnet: chain 177,
  explorer https://hsk.blockscout.com.
- **HSKSwap is a Uniswap V3 fork** ("HSK DEX") and IS live on testnet:
  factory `0x2dC2c21D1049F786C535bF9d45F999dB5474f3A0`, SwapRouter02
  `0xa6914E66690c6794244B5f66a09eAEbf66254237`, QuoterV2
  `0x73820d9eE5Bf1BfcD429580320FC7A374E8fa1cC`, position manager
  `0x73dEc6bfa6751509b08480bd97f54b874E3b20e8`, wrapped HSK (WETH9)
  `0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6`. Using it = the event's
  recommended-product bonus.
- **Test tokens with on-chain faucet amounts** (Flow's deployment file):
  tUSDT `0xD57a8171b83E154145f47DcE512786173a9A36ca` (6 dp, faucet 1000),
  tWBTC `0x2C7A171A58AE1690Cf1e01e296aB0CF9Dfc04aA2` (8 dp, faucet 0.01),
  tWHSK `0x198c3EC5530463290e2F16988Bf6B8006F4C6995` (18 dp, faucet 10,000).
- **Pools (0.3% tier)**: WBTC/USDT `0x9d6A06ae873aD5d34ef13Ac8afE3BA80d1A5eF07`,
  WHSK/USDT `0x840fa6e439F52cEa60dABec8BBB820DE80dDb542`.
- **Supra oracle** (pull): storage `0x6Cd59830AAD978446e6cc7f6cc173aF7656Fb917`,
  pull `0x443A0f4Da5d2fdC47de3eeD45Af41d399F0E5702`; pairs BTC/USD = 0,
  HSK/USD = 517.
- **Gas (tHSK)**: thirdweb universal faucet 0.01 tHSK/day (web flow, may
  need a human); also https://hsk.xyz/faucet referenced by other projects.
- **KYC**: nothing publicly visible in the event/registration materials —
  still unverified; parent confirms at registration (browser step).
- Note: a first live RPC probe from this VM timed out (20 s) — endpoint
  reachability from the VM needs a retry once network calls are approved.

## Gaps our entry must exploit (design targets)

1. **Execution volume**: dozens of completed arbitrage round-trips with a
   reconciled profit ledger (Flow: ~4 trades, ~$25 max size). Target ≥60
   executed legs / ≥30 round-trips across both markets, profit reconciled
   against on-chain vault balances to the unit.
2. **Two-leg arbitrage**: buy on the cheap venue, sell on the rich venue in
   immediate succession (HSKSwap V3 pool vs a second venue for the same
   pair), capturing the spread outright — Flow only does single-leg
   oracle-reversion and waits. Plus oracle-deviation trades as a second
   signal (pool vs Supra), so we match their signal and add one.
3. **In-window evidence**: every run inside Nov 27–Dec 3, timestamps on
   chain — Flow's proof is from Nov 2, before the Seoul window opened.
4. **Live dashboard**: a public page reading live chain state (pool prices,
   oracle deviation, vault balances, P&L, run ledger) — Flow has a
   marketing site and repo JSON files, no live status page.
5. **Risk parity-plus**: on-chain vault caps (per-trade, daily, pause,
   agent-cannot-withdraw) to match Flow, PLUS a demonstrated stop-loss
   firing and a daily-loss breaker firing in the evidence batch, with the
   refusal transactions linked (Flow shows cap refusals; a live stop-loss
   exit under a falling price is rarer evidence).
6. **Conversational control with visible effect**: chat commands that
   change size/frequency/risk on the running agent and a P&L/positions
   readout computed from live chain state — then show the next trades
   obeying the new parameters in the video.
7. **Presentation**: judge guide in click order (like theirs), real-data
   screenshots only (no fixtures), honest limitations (staged gaps on an
   empty testnet, labelled as such — the same honesty standard they set).

## Stop-and-report check (campaign skill rule)
No Track 1 incumbent is outside our stack or implausibly beatable in the
window. The strongest rival's method (single-leg oracle spread-reversion
behind a policy vault) is a subset of what we planned; its evidence volume
is low and pre-window. **Proceed to build.**
