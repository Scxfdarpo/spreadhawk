# Demo video script — SpreadHawk (≤3 min, 1280×720, subtitled)

Record AFTER the live batch (scripts/batch.py) completes and reconcile.py
passes. Every shot uses real terminal output / explorer pages from the live
run — no fixtures. Narration lines become burned-in subtitles (same style
as our previous demo videos: ffmpeg drawtext or an .srt/.ass overlay).

| # | Time | Visual | Subtitle (narration) |
|---|------|--------|----------------------|
| 1 | 0:00–0:15 | Dashboard page live: vault balances, both venue prices, spread, trade counter ticking | "SpreadHawk is an autonomous arbitrage agent on HSK Chain testnet. It watches HSKSwap and a second on-chain venue for the same pairs." |
| 2 | 0:15–0:40 | Terminal: agent cycle log — a staged gap appears, spread quoted net of fees | "When the cross-venue spread clears the threshold net of both legs' fees, the agent acts — no keeper, no human click." |
| 3 | 0:40–1:05 | The two leg transactions on the explorer; journal lines appearing with matching hashes | "It buys on the cheap venue and sells on the rich one, through a vault contract. Every trade carries the hash of the journal record that authorised it." |
| 4 | 1:05–1:30 | Batch Phase A montage: round-trip counter climbing; reconciliation summary | "Thirty round trips in the evidence batch. The journal's profit sum reconciles with the vault's on-chain balances." |
| 5 | 1:30–1:55 | Phase B1: oversize trade reverts (TradeCap); B4: paused vault reverts (VaultPaused) | "The agent key cannot break its own limits: an oversize trade is refused by the vault itself, and a guardian pause stops it instantly." |
| 6 | 1:55–2:20 | Phase B2/B3: leg fault + price crash → stop-loss exit → breaker refusal | "When a leg fails and the price crashes, the stop-loss exits the residual position, the capped loss trips the daily breaker, and further signals are refused." |
| 7 | 2:20–2:45 | chat.py session: `pnl`, `positions`, then `set size 25` — next trade visibly uses the new size | "A conversational interface answers position and P&L queries from live state — and parameter changes govern the very next trades." |
| 8 | 2:45–3:00 | Dashboard + repo evidence folder; closing card with addresses | "SpreadHawk: two-leg arbitrage, on-chain risk limits, and a decision journal you can verify against the chain. All evidence is in the repo." |

Production notes:
- Capture terminal at 1280×720 (Puppeteer/xterm screenshot sequence or
  screen recording), explorer pages via the Blockscout testnet explorer.
- Assemble with ffmpeg 8.1.2 (available at /usr/bin/ffmpeg); target
  120–170 s runtime, H.264, < 10 MB.
- Output: demo/spreadhawk-demo.mp4 + copy to ~/workspace/your_files/.
