# BUIDL 52267 update — SpreadHawk upgrade round (2026-11-28)

Apply these edits to https://dorahacks.io/build/52267 (the submitted text
mirrors BUIDL-DRAFT.md). Everything below is verified against the repo and
the chain; do not strengthen any wording beyond what is written here.

## 1. Replace the evidence totals (wherever the old figures appear)

OLD: 57 round trips / 124 executed legs / 293 journal records / +673.83 USDT
NEW: **79 round trips / 168 executed legs / 382 journal records / +910.41 USDT**

Replacement paragraph for the evidence section:

> Live evidence (HSK testnet, chain 133): 79 completed round trips, 168
> executed trade legs, 382 hash-chained journal records, realised P&L
> +910.413943 USDT. Reconciliation over the full history is exact: every
> leg transaction verified on-chain (168/168), the vault's
> tradesExecuted() counter equals the journal's leg count, and the
> balance identity holds to 6 decimals (400 funded + 910.413943 P&L −
> 1,000 owner withdrawals as staging float = 310.413943 USDT, the
> vault's actual balance). All Phase B risk demonstrations stand from
> run 1 (per-trade cap refusal, stop-loss exits, daily-loss breaker
> refusal, guardian pause, plus the vault's own daily cap firing
> mid-batch). A second, oracle-enabled batch added 22 round trips on
> 2026-11-28.

## 2. Replace the test-count line

OLD: 22 tests (14 Foundry + 8 Python)
NEW paragraph:

> Tests: 83, all passing. 52 Foundry tests — unit, fuzz and invariant
> campaigns covering the per-trade cap, daily-cap accounting (sells
> counted by their guaranteed minimum out), cooldown, guardian pause,
> journal-hash anchoring on trade events, role separation (the agent
> cannot withdraw or raise limits), MiniPool's constant-product
> invariant and exact fee math. 31 Python tests — pricing edge cases,
> risk-breaker properties, journal tamper detection, the Supra oracle
> check, and chat parameter effects on live trading behaviour.

## 3. Insert a new paragraph: Supra oracle check

> Oracle layer: before every round trip the agent reads the pair's
> Supra S-Value feed on chain 133 (storage contract
> 0x6Cd59830AAD978446e6cc7f6cc173aF7656Fb917; BTC/USD pair 0, HSK/USD
> pair 517) and journals the oracle price, the feed's age, and its
> deviation from the HSKSwap spot price on the signal record. A
> deviation beyond the configured bound (default 3,000 bps, adjustable
> via the chat interface) vetoes the trade with a journalled refusal;
> an unreadable feed fails open and is journalled as unavailable. All
> 22 signals of the second batch carry these oracle fields (observed
> deviations ~660–2,270 bps, no vetoes). Stated honestly: the testnet
> feed's last update is dated 2026-11-24, so the band is deliberately
> wide — the check guards against catastrophic pair/decimal errors
> and makes the oracle's state part of the auditable record, rather
> than pretending the feed is fresh.

## 4. Verification status — replace/add honestly

> Contract verification: source for all three contracts is public in
> the GitHub repo and the deployed bytecode is reproducible from it
> (solc 0.8.24, optimizer 200, cancun). Explorer verification on the
> HSK testnet Blockscout was attempted via its API; the submission
> could not be completed, so the contracts are not yet marked verified
> on the explorer. (Do NOT describe the contracts as explorer-verified.)

## 5. One-liner (unchanged unless the parent wants the numbers in it)

Current shortened one-liner stays valid. If a numbers-bearing variant
is preferred, use:

> Autonomous two-leg arbitrage agent on HSK Chain: 79 round trips /
> 168 legs executed through an on-chain risk vault, hash-chained
> journal reconciled exactly against the chain, Supra oracle checked
> before every trade.
