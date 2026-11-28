# Demo Day pitch pack — SpreadHawk (HSK Chain Horizon, Track 1)

**When:** 2026-12-05 (Demo Day, Seoul). We present **remotely if invited** —
in-person teams get slot priority, so this script is built to be delivered
over a screen share with the dashboard and explorer open, no local setup.

**Format target:** 3 minutes of pitch + Q&A. Every claim below maps to a
judging criterion (completeness / technical maturity / innovation) and to a
piece of evidence that is already on-chain or in the repo — nothing in the
pitch needs to be taken on trust.

---

## The 3-minute script

### 0:00–0:25 — What it is (completeness)
> "SpreadHawk is an autonomous trading agent on HSK Chain testnet. It
> watches **two real venues** — HSKSwap, the Uniswap V3 fork, and a second
> on-chain pool we deployed — across the WHSK/USDT and WBTC/USDT markets.
> When the cross-venue spread clears a threshold *net of both legs'
> fees*, it buys on the cheap venue and sells on the rich one. No keeper,
> no human click: prices → signal → execution → accounting, all
> autonomous."

*Show: the live dashboard (balances, both venue prices, trade counter).*

### 0:25–1:05 — The risk vault (technical maturity)
> "Every trade executes through **SpreadVault**, a contract that enforces
> the risk limits *on-chain*: a 100 USDT per-trade cap, a daily cap,
> a cooldown, and a guardian pause. The agent's key can trade — it
> **cannot withdraw funds, cannot raise its own limits, and cannot trade
> while paused**. Those aren't policy promises; they're reverts, and we
> captured them live: an oversize trade reverting `TradeCap`, a guardian
> pause reverting `VaultPaused`, and — unplanned — the vault's own daily
> cap firing mid-batch when the batch exhausted its 5,000 USDT day
> budget."

*Show: the refusal transactions on the explorer (links in README).*

### 1:05–1:45 — Proof, not claims (technical maturity)
> "The evidence batches ran **79 complete round trips — 168 executed
> legs** — the journal and the reconciliation are in the repo — and every
> decision is written to a **SHA-256 hash-chained journal**. Each vault
> trade carries the hash of the journal record that authorised it, so
> reasoning and execution match 1:1. Our reconciliation script re-verifies
> the whole chain: every leg transaction on-chain, the vault's trade
> counter equal to the journal's leg count, and the P&L sum matching the
> vault's balance **to six decimals**. The realised P&L is positive and
> every cent of it is accounted for."

*Show: `evidence/reconciliation.json` + one leg tx whose event carries
the journal hash.*

### 1:45–2:20 — Risk in action + the oracle layer (innovation)
> "Two things you won't see in a single-leg reversion bot. First, the
> **failure path is exercised, not just coded**: we injected a leg
> failure, crashed the price, and the agent exited the residual position
> under its stop-loss; the capped loss tripped the **daily-loss breaker**,
> which then refused fresh signals — all with real transactions. Second,
> before every round trip the agent reads the **Supra oracle** and
> journals the feed price, its age, and the measured deviation against
> the HSKSwap spot; a deviation past the bound vetoes the trade. We are
> explicit that the testnet feed updates rarely, so the band is wide —
> the journal shows the real numbers either way."

*Show: journal records — a `stop_loss_exit`, the seq-278 breaker refusal,
and a signal record with its `oracle_*` fields.*

### 2:20–3:00 — Control + close (completeness / innovation)
> "Finally, the agent is steerable in plain language: ask it for
> positions or P&L and it answers from live state; tell it `set size 25`
> and the very next trades run at 25 — that's in the demo video, in the
> journal, at sequence 286 and after. SpreadHawk: two-leg arbitrage
> instead of single-leg reversion, risk limits the agent cannot override,
> and an evidence trail you can re-verify against the chain in minutes.
> The same vault/agent pair deploys on HSK mainnet unchanged — the
> venues are configuration, not code."

*Show: chat session + the repo's evidence folder.*

---

## Q&A prep (honest answers, rehearsed)

**"Your second venue is your own pool. Isn't that trading against yourself?"**
Yes, and we disclose it in the README and the submission. HSKSwap is the
only DEX live on this testnet, so a second independent venue does not
exist to point at. MiniPool is a real constant-product pool with its own
reserves and price; the agent's detection, execution, risk gating and
accounting are identical whatever venue sits on the other side. On
mainnet the vault's allowlist points at a second real venue — that's a
configuration change, not a rewrite.

**"The gaps are manufactured. Does the strategy work on real markets?"**
On this testnet, organic gaps are rare because the pools are thin and
idle — every team here stages gaps, including the ones whose journals we
studied. What the batch proves is the machine: detection from exact
quotes, two-leg execution, risk gating, and accounting that reconciles
to the unit. We make no claim that testnet spreads resemble mainnet
spreads, and the README says so.

**"Your P&L is testnet tokens. Why should we care about +910 USDT?"**
The number's value is not the money — it's that it *reconciles*. The
journal's P&L sum, the vault's trade counter, and the vault's balance
identity agree exactly, across 168 legs. That is the property that
matters for an autonomous agent you would ever trust with real funds:
nothing it did is unaccounted for.

**"Tell me about the router ABI bug."**
Our first vault encoded the SwapRouter02 parameters with a V1-style
`deadline` field; the live HSKSwap router is SwapRouter02 (7 fields), so
every `swapV3` reverted. We fixed the interface, redeployed, and drained
the old vault — it's all in the deployment log. The uncomfortable part:
our test mock had the same wrong ABI, so 14/14 unit tests passed against
a wrong model of the router. The lesson is now in the test suite design:
the round-2 tests pin behaviour to the vault's own accounting
invariants, and the live batch is the integration test that mocks can't
fake.

**"What happens if one leg executes and the other fails?"**
That is exactly the injected-fault demonstration. The position is held
as inventory; on the next cycle the agent exits it on the better venue,
immediately if the mark is past the stop-loss. The exit, its price, and
its P&L are journal records with transactions, and a loss beyond the
daily limit trips the breaker so the agent stops instead of digging.

**"Why is your oracle band 30%? That sounds useless."**
Because the Supra testnet feed is stale — its last update was days
before our batch, and it sat ~7% (HSK) and ~23% (BTC) from the HSKSwap
spot. A tight band would veto everything for the wrong reason. The
check exists to catch catastrophic errors — wrong pair, wrong decimals,
a broken feed — and to put the oracle's price and age *in the journal*
for every signal. We'd rather show the real deviation than pretend the
feed is fresh.

**"Are you ready for the mainnet claim requirement?"**
Yes. The contracts deploy unchanged (they're chain-agnostic; the
deployment script takes the chain's addresses from config), the agent's
RPC and venue addresses are configuration, and the vault's limits are
set at deploy time. What changes on mainnet is the second venue: a real
independent pool instead of MiniPool, via the owner allowlist.

**"How is this different from an LLM trader with a vault?"**
The decision core is deterministic pricing math, not a model call: the
signal is an exact-quote spread net of fees, so every decision is
reproducible from the journal alone. The conversational layer is for
*humans steering the machine* — queries and parameter changes — not for
the machine asking a model what to do. And the arbitrage is two-leg:
the spread is captured outright instead of waiting for a reversion.

**"What would you build next with more time?"**
A Supra pull updater so the oracle check can run with a tight band
against a fresh feed; a third venue; and position sizing that scales
with measured pool depth instead of a fixed notional.

---

## Delivery checklist (remote)

- Dashboard open in one tab (it reads the chain live — if the RPC is
  slow, the README's recorded numbers are the fallback).
- Explorer tabs pre-opened: cap-refusal tx, stop-loss exit tx, guardian
  pause tx, one round-trip leg pair.
- Terminal with `chat.py` ready against the live state file; the demo
  video as backup if screen share fails.
- Numbers to have in front of you (fill from the final reconciliation
  before the session): round trips, executed legs, journal records,
  realised P&L, test count. **Use only the reconciled figures.**
