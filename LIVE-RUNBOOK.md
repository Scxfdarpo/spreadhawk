# Live-phase runbook — resume here once tHSK lands

Status 2026-11-27 ~20:40 CST: **blocked on exactly one human step** (below).
Everything else is ready: contracts 14/14 forge tests, agent 8/8 offline
tests, repo live at https://github.com/Scxfdarpo/spreadhawk (commit
032733c), dashboard DEPLOY injection point marked `/*__DEPLOY__*/`.

## The one human step (tHSK)

Wallet 0xdb75249615a23133fD10b8e96B9220EF1B950B5d holds **0 tHSK** on chain
133 and no L2 transaction is possible without gas. All programmatic routes
were tried and ruled out (2026-11-27):

- Official faucet API (faucet-api.hashkeychain.net, POST /api/faucet/drip)
  is gated by **Google reCAPTCHA v2** (site key in the faucet app env).
- The L1 gas token (HSK ERC20 on Sepolia, 0x31BdaC8E4B897E470B70eBe286F94245baa793C2)
  has no callable faucet/mint (probed: all revert); bridge route via
  L1StandardBridge 0xC8331F01f556b342C960CaaAABB94924FD4c9d5F is therefore
  also closed (we hold 0 L1 HSK; wallet has ~1.14 Sepolia ETH but that
  cannot buy the L1 gas token anywhere programmatic).
- thirdweb universal faucet is likewise a captcha web flow.

**Human step:** open https://faucet.hskchain.net/faucet (redirects from
https://hsk.xyz/faucet), enter `0xdb75249615a23133fD10b8e96B9220EF1B950B5d`,
solve the reCAPTCHA, click "Send Me 1 HSK". Limit: 1 tHSK / 24 h / address.
1 tHSK is enough (L2 gas ≈ 1 gwei; whole campaign ≈ 0.05 tHSK).

## Then, in order (all commands from the project venv python)

```bash
cd ~/workspace/dorahacks/hsk-horizon
PY=~/workspace/dorahacks/reactive-omni/.venv/bin/python
# 0. sanity: balance > 0
cd src && $PY -c "from rpc import Rpc; print(Rpc().native_balance('0xdb75249615a23133fD10b8e96B9220EF1B950B5d'))"
# 1. deploy (resumable; claims token faucets, deploys, seeds, funds)
cd ../scripts && $PY deploy.py
# 2. evidence batch (Phase A >=30 round trips, Phase B risk demos)
$PY batch.py
# 3. reconcile journal vs chain
$PY reconcile.py
```

## Known live-phase risks (check in the first minutes)

1. **Token faucet amounts vs deploy sizes.** COMPETITORS.md records
   per-claim faucet amounts: tUSDT 1000, tWHSK 10,000, tWBTC 0.01.
   deploy.py wants ~41,000 USDT of seeding/funding plus ~0.22 WBTC and
   ~20k USDT worth of WHSK. If claims are repeatable with no/short
   cooldown, loop `try_faucet` until balances suffice. If they are
   hard-capped per day, lower `SEED_QUOTE` in scripts/deploy.py
   (5,000 works: batch stages 600-USDT gaps and trades 40 USDT) and
   reduce the WBTC market seeding proportionally — record any change
   in deployments/133.json's log and in the README limitations.
2. **RPC bursts.** testnet.hsk.xyz occasionally returned HTTP 403 under
   burst load from urllib; rpc.py already retries 4× with backoff and
   sends a browser UA (fixed 2026-11-27). If 403s persist, slow the
   batch loop (sleep in batch.py run_until is already 2 s).
3. **deploy.py wallet key**: owner wallet file uses `privateKey`
   (camelCase) — load_owner() was patched 2026-11-27 to accept both.

## After the batch

- Fill README.md `<!-- EVIDENCE -->` block + BUIDL-DRAFT.md TBDs from
  deployments/133.json and evidence/reconciliation.json.
- Inject dashboard addresses: replace `/*__DEPLOY__*/ null` in
  dashboard/index.html with the deployments JSON, copy to docs/index.html,
  enable GitHub Pages (branch main, /docs).
- Commit + push (evidence/ ledger included; agent-key.json is gitignored).
- Record the demo per demo/DEMO-SCRIPT.md → demo/spreadhawk-demo.mp4,
  copy to ~/workspace/your_files/.
- Hand back to parent: registration/KYC check + BUIDL submission on
  DoraHacks (browser steps). Deadline 2026-12-03 12:00 CST.
