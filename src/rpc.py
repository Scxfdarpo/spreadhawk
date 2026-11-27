"""Minimal JSON-RPC client for HSK Chain testnet.

Uses urllib (honours the shell's egress proxy env vars) and eth-account /
eth-abi from the project venv — no web3 dependency. Legacy (type-0)
transactions with the RPC's gas price, which the OP-stack testnet accepts.
"""
from __future__ import annotations

import json
import time
import urllib.request

from eth_abi import decode, encode
from eth_account import Account
from eth_utils import function_signature_to_4byte_selector, keccak

from config import CHAIN_ID, RPC_URL


class RpcError(Exception):
    pass


class Rpc:
    def __init__(self, url: str = RPC_URL):
        self.url = url
        self._id = 0

    def call(self, method: str, params: list):
        self._id += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}).encode()
        req = urllib.request.Request(self.url, data=body, headers={
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
        })
        last_err = None
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=45) as resp:
                    out = json.loads(resp.read())
                if "error" in out:
                    raise RpcError(str(out["error"]))
                return out["result"]
            except Exception as e:  # noqa: BLE001 - retry transient RPC/proxy failures
                last_err = e
                time.sleep(2 * (attempt + 1))
        raise RpcError(f"{method} failed after retries: {last_err}")

    # ---------- generic contract helpers ----------

    def eth_call(self, to: str, sig: str, arg_types: list, args: list, ret_types: list):
        data = function_signature_to_4byte_selector(sig) + encode(arg_types, args)
        raw = self.call("eth_call", [{"to": to, "data": "0x" + data.hex()}, "latest"])
        return decode(ret_types, bytes.fromhex(raw[2:]))

    def send(self, acct, to: str, sig: str, arg_types: list, args: list,
             value: int = 0, gas: int | None = None) -> str:
        data = function_signature_to_4byte_selector(sig) + encode(arg_types, args)
        return self.send_raw(acct, to, data, value=value, gas=gas)

    def send_raw(self, acct, to: str | None, data: bytes, value: int = 0, gas: int | None = None) -> str:
        """Send a signed legacy tx. `to=None` creates a contract; the new
        address is in the receipt's contractAddress."""
        nonce = int(self.call("eth_getTransactionCount", [acct.address, "pending"]), 16)
        gas_price = int(self.call("eth_gasPrice", []), 16)
        tx = {
            "chainId": CHAIN_ID,
            "nonce": nonce,
            "gasPrice": gas_price,
            "value": value,
            "data": data,
        }
        if to is not None:
            tx["to"] = to
        if gas is None:
            try:
                est = self.call("eth_estimateGas", [{**tx, "from": acct.address, "gasPrice": hex(gas_price)}])
                tx["gas"] = int(int(est, 16) * 1.3)
            except RpcError:
                tx["gas"] = 3_000_000
        else:
            tx["gas"] = gas
        signed = Account.sign_transaction(tx, acct.key)
        raw = signed.raw_transaction.hex()
        return self.call("eth_sendRawTransaction", ["0x" + raw])

    def wait_receipt(self, tx_hash: str, timeout: int = 180) -> dict:
        start = time.time()
        while time.time() - start < timeout:
            rec = self.call("eth_getTransactionReceipt", [tx_hash])
            if rec:
                if int(rec["status"], 16) != 1:
                    raise RpcError(f"tx {tx_hash} reverted")
                return rec
            time.sleep(2)
        raise RpcError(f"tx {tx_hash} not mined in {timeout}s")

    def block_number(self) -> int:
        return int(self.call("eth_blockNumber", []), 16)

    def native_balance(self, addr: str) -> int:
        return int(self.call("eth_getBalance", [addr, "latest"]), 16)


# ---------- typed views used by the agent ----------

def erc20_balance(rpc: Rpc, token: str, who: str) -> int:
    return rpc.eth_call(token, "balanceOf(address)", ["address"], [who], ["uint256"])[0]


def erc20_decimals(rpc: Rpc, token: str) -> int:
    return rpc.eth_call(token, "decimals()", [], [], ["uint8"])[0]


def v3_pool_state(rpc: Rpc, pool: str) -> dict:
    sqrt_p, tick = rpc.eth_call(pool, "slot0()", [], [],
                                ["uint160", "int24", "uint16", "uint16", "uint16", "uint8", "bool"])[:2]
    token0 = rpc.eth_call(pool, "token0()", [], [], ["address"])[0]
    token1 = rpc.eth_call(pool, "token1()", [], [], ["address"])[0]
    return {"sqrtPriceX96": sqrt_p, "tick": tick, "token0": token0, "token1": token1}


def v3_quote(rpc: Rpc, quoter: str, token_in: str, token_out: str, amount_in: int, fee: int) -> int:
    out = rpc.eth_call(
        quoter,
        "quoteExactInputSingle((address,address,uint256,uint24,uint160))",
        ["(address,address,uint256,uint24,uint160)"],
        [(token_in, token_out, amount_in, fee, 0)],
        ["uint256", "uint160", "uint32", "uint256"],
    )
    return out[0]


def mini_state(rpc: Rpc, pool: str) -> dict:
    r0 = rpc.eth_call(pool, "reserve0()", [], [], ["uint256"])[0]
    r1 = rpc.eth_call(pool, "reserve1()", [], [], ["uint256"])[0]
    t0 = rpc.eth_call(pool, "token0()", [], [], ["address"])[0]
    t1 = rpc.eth_call(pool, "token1()", [], [], ["address"])[0]
    return {"reserve0": r0, "reserve1": r1, "token0": t0, "token1": t1}


def mini_quote(rpc: Rpc, pool: str, token_in: str, amount_in: int) -> int:
    return rpc.eth_call(pool, "getAmountOut(address,uint256)", ["address", "uint256"],
                        [token_in, amount_in], ["uint256"])[0]


def topic_of(sig: str) -> str:
    return "0x" + keccak(text=sig).hex()
