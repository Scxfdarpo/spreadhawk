"""Deploy SpreadHawk to HSK Chain testnet (chain 133).

Steps (transactions from the owner wallet unless noted):
  1. Load owner key (project EVM wallet) and agent key (generated once,
     stored mode-600 in the project dir). The agent is a SEPARATE address:
     the vault lets it trade but never withdraw or change limits.
  2. Claim test tokens from the token faucets (best effort, logged).
  3. Deploy MiniPool x2 (WHSK/USDT, WBTC/USDT) and SpreadVault.
  4. Seed each MiniPool near the live HSKSwap price.
  5. Configure the vault: router approvals, MiniPool allowlist.
  6. Fund the vault with USDT and the agent address with tHSK for gas.
  7. Write deployments/133.json.
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from eth_abi import encode
from eth_account import Account

import config
from pricing import v3_price_in_quote
from rpc import Rpc, RpcError, erc20_balance, v3_pool_state

OWNER_WALLET = os.path.expanduser("~/workspace/dorahacks/reactive-omni/evm-wallet.json")
AGENT_KEY_PATH = os.path.join(config.BASE, "agent-key.json")
ARTIFACTS = os.path.join(config.BASE, "contracts", "out")

VAULT_MAX_TRADE = 100 * 10**6
VAULT_MAX_DAILY = 5000 * 10**6
VAULT_COOLDOWN = 5
SEED_QUOTE = 400.0           # USDT per MiniPool (scaled down: the token
                             # faucets cap claims per address — see below)
VAULT_FUND_QUOTE = 400.0     # USDT
AGENT_GAS_FUND = 3 * 10**16  # 0.03 tHSK (owner holds only 0.1 tHSK total)

USDT = config.TOKENS["USDT"]["address"]


def load_owner() -> Account:
    with open(OWNER_WALLET, "r", encoding="utf-8") as f:
        d = json.load(f)
    return Account.from_key(d.get("private_key") or d["privateKey"])


def load_or_create_agent() -> Account:
    if os.path.exists(AGENT_KEY_PATH):
        with open(AGENT_KEY_PATH, "r", encoding="utf-8") as f:
            return Account.from_key(json.load(f)["private_key"])
    acct = Account.create()
    with open(AGENT_KEY_PATH, "w", encoding="utf-8") as f:
        json.dump({"address": acct.address, "private_key": acct.key.hex()}, f, indent=2)
    os.chmod(AGENT_KEY_PATH, 0o600)
    return acct


def deploy_contract(rpc: Rpc, acct, file: str, name: str, arg_types: list, args: list) -> tuple[str, str]:
    with open(os.path.join(ARTIFACTS, file, f"{name}.json"), "r", encoding="utf-8") as f:
        art = json.load(f)
    bc = art["bytecode"]["object"]
    data = bytes.fromhex(bc[2:] if bc.startswith("0x") else bc)
    if arg_types:
        data += encode(arg_types, args)
    tx = rpc.send_raw(acct, None, data, gas=6_000_000)
    receipt = rpc.wait_receipt(tx)
    return receipt["contractAddress"], tx


def erc20_transfer(rpc: Rpc, acct, token: str, to: str, amount: int) -> str:
    tx = rpc.send(acct, token, "transfer(address,uint256)", ["address", "uint256"], [to, amount])
    rpc.wait_receipt(tx)
    return tx


def erc20_approve(rpc: Rpc, acct, token: str, spender: str, amount: int) -> str:
    tx = rpc.send(acct, token, "approve(address,uint256)", ["address", "uint256"], [spender, amount])
    rpc.wait_receipt(tx)
    return tx


def claim_once(rpc: Rpc, acct, token: str, label: str, log: list) -> bool:
    """One faucet() claim, gated by an eth_call simulation from the same
    address. The token faucets enforce a per-address cooldown (a second
    claim reverts on-chain), and a broadcast revert still burns gas — so
    never send what simulation rejects."""
    try:
        rpc.eth_call(token, "faucet()", [], [], [], from_addr=acct.address)
    except Exception:  # noqa: BLE001
        log.append(f"faucet {label} for {acct.address}: simulation reverts "
                   "(cooldown or already claimed); skipped")
        return False
    try:
        tx = rpc.send(acct, token, "faucet()", [], [])
        rpc.wait_receipt(tx)
        bal = erc20_balance(rpc, token, acct.address)
        log.append(f"faucet {label} for {acct.address}: tx {tx}, balance {bal}")
        return True
    except Exception as e:  # noqa: BLE001
        log.append(f"faucet {label} for {acct.address} failed: {str(e)[:120]}")
        return False


def main() -> None:
    rpc = Rpc()
    owner = load_owner()
    agent = load_or_create_agent()
    log: list[str] = []
    print("owner:", owner.address)
    print("agent:", agent.address)
    print("owner tHSK:", rpc.native_balance(owner.address))
    print("block:", rpc.block_number())

    dep = config.load_deployments()
    dep.setdefault("log", [])

    def persist() -> None:
        dep["log"] = dep["log"] + log
        log.clear()
        config.save_deployments(dep)

    # --- token faucets (best effort) ---
    # The faucets cap claims per address, so BOTH the owner and the agent
    # address claim; the agent then forwards its tokens to the owner,
    # which does the seeding and the staging.
    if not dep.get("faucets_done"):
        for sym, t in config.TOKENS.items():
            claim_once(rpc, owner, t["address"], sym, log)
        if rpc.native_balance(agent.address) < AGENT_GAS_FUND // 2:
            tx = rpc.send_raw(owner, agent.address, b"", value=AGENT_GAS_FUND)
            rpc.wait_receipt(tx)
            log.append(f"agent funded with tHSK early (for faucet claims), tx {tx}")
        for sym, t in config.TOKENS.items():
            claim_once(rpc, agent, t["address"], sym, log)
        for sym, t in config.TOKENS.items():
            bal = erc20_balance(rpc, t["address"], agent.address)
            if bal > 0:
                tx = erc20_transfer(rpc, agent, t["address"], owner.address, bal)
                log.append(f"agent forwarded {bal} {sym} to owner, tx {tx}")
        dep["faucets_done"] = True
        persist()

    # --- deploy MiniPools ---
    mini = dep.get("miniPools", {})
    for sym in config.MARKETS:
        if sym in mini:
            continue
        addr, tx = deploy_contract(rpc, owner, "MiniPool.sol", "MiniPool",
                                   ["address", "address"], [config.TOKENS[sym]["address"], USDT])
        mini[sym] = addr
        log.append(f"MiniPool {sym}/USDT deployed {addr} tx {tx}")
        print(log[-1])
        dep["miniPools"] = mini
        persist()
    dep["miniPools"] = mini

    # --- deploy vault ---
    if "vault" not in dep:
        addr, tx = deploy_contract(
            rpc, owner, "SpreadVault.sol", "SpreadVault",
            ["address", "address", "address", "address", "address", "uint256", "uint256", "uint64"],
            [owner.address, agent.address, owner.address, USDT, config.V3_ROUTER,
             VAULT_MAX_TRADE, VAULT_MAX_DAILY, VAULT_COOLDOWN])
        dep["vault"] = addr
        log.append(f"SpreadVault deployed {addr} tx {tx}")
        print(log[-1])
        persist()

    vault = dep["vault"]

    # --- seed MiniPools near the HSKSwap price ---
    seeded = dep.get("seeded", {})
    for sym in config.MARKETS:
        if sym in seeded:
            continue
        t = config.TOKENS[sym]
        st = v3_pool_state(rpc, config.V3_POOLS[sym])
        price = v3_price_in_quote(st["sqrtPriceX96"], t["decimals"], 6,
                                  st["token0"].lower() == t["address"].lower())
        if price <= 0:
            raise RuntimeError(f"no V3 price for {sym}")
        quote_raw = int(SEED_QUOTE * 10**6)
        asset_raw = int(SEED_QUOTE / price * (10 ** t["decimals"]))
        erc20_approve(rpc, owner, t["address"], mini[sym], asset_raw)
        erc20_approve(rpc, owner, USDT, mini[sym], quote_raw)
        tx = rpc.send(owner, mini[sym], "addLiquidity(uint256,uint256)",
                      ["uint256", "uint256"], [asset_raw, quote_raw])
        rpc.wait_receipt(tx)
        seeded[sym] = {"price": price, "tx": tx}
        log.append(f"seeded MiniPool {sym} at {price:.6f}: asset {asset_raw} quote {quote_raw} tx {tx}")
        print(log[-1])
        dep["seeded"] = seeded
        persist()
    dep["seeded"] = seeded

    # --- vault configuration ---
    if not dep.get("vault_configured"):
        for sym in config.MARKETS:
            t = config.TOKENS[sym]
            for token in (USDT, t["address"]):
                tx = rpc.send(owner, vault, "approveRouter(address,uint256)",
                              ["address", "uint256"], [token, 2**256 - 1])
                rpc.wait_receipt(tx)
            tx = rpc.send(owner, vault, "setMiniPoolAllowed(address,bool)",
                          ["address", "bool"], [mini[sym], True])
            rpc.wait_receipt(tx)
        dep["vault_configured"] = True
        log.append("vault configured: router approvals + MiniPool allowlist")
        persist()

    # --- fund vault + agent ---
    if not dep.get("vault_funded"):
        erc20_transfer(rpc, owner, USDT, vault, int(VAULT_FUND_QUOTE * 10**6))
        dep["vault_funded"] = True
        log.append(f"vault funded with {VAULT_FUND_QUOTE} USDT")
    if rpc.native_balance(agent.address) < AGENT_GAS_FUND // 2:
        tx = rpc.send_raw(owner, agent.address, b"", value=AGENT_GAS_FUND)
        rpc.wait_receipt(tx)
        log.append(f"agent funded with tHSK, tx {tx}")

    dep["owner"] = owner.address
    dep["agent"] = agent.address
    persist()
    print(json.dumps({k: dep[k] for k in ("vault", "miniPools", "owner", "agent")}, indent=2))
    print("deployments written to", config.DEPLOYMENTS_PATH)


if __name__ == "__main__":
    main()
