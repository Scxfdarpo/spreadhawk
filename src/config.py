"""HSK Chain testnet configuration (chain 133).

Addresses for HSKSwap and the test tokens are the live testnet deployments
(also published in other teams' public deployment files and verifiable on
the explorer). Our own contract addresses are written to
deployments/133.json at deploy time and merged over these defaults.
"""
import json
import os

RPC_URL = os.environ.get("HSK_RPC", "https://testnet.hsk.xyz")
CHAIN_ID = 133
EXPLORER = "https://testnet-explorer.hskchain.net"

# HSKSwap (Uniswap V3 fork) on testnet
V3_FACTORY = "0x2dC2c21D1049F786C535bF9d45F999dB5474f3A0"
V3_ROUTER = "0xa6914E66690c6794244B5f66a09eAEbf66254237"
V3_QUOTER = "0x73820d9eE5Bf1BfcD429580320FC7A374E8fa1cC"
V3_FEE = 3000

# Test tokens (faucet-enabled)
TOKENS = {
    "USDT": {"address": "0xD57a8171b83E154145f47DcE512786173a9A36ca", "decimals": 6},
    "WBTC": {"address": "0x2C7A171A58AE1690Cf1e01e296aB0CF9Dfc04aA2", "decimals": 8},
    "WHSK": {"address": "0x198c3EC5530463290e2F16988Bf6B8006F4C6995", "decimals": 18},
}

# HSKSwap pools (0.3% tier), asset -> pool
V3_POOLS = {
    "WBTC": "0x9d6A06ae873aD5d34ef13Ac8afE3BA80d1A5eF07",
    "WHSK": "0x840fa6e439F52cEa60dABec8BBB820DE80dDb542",
}

MARKETS = ["WHSK", "WBTC"]  # asset symbols; quote is always USDT

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEPLOYMENTS_PATH = os.path.join(BASE, "deployments", "133.json")
JOURNAL_PATH = os.path.join(BASE, "evidence", "journal.jsonl")
STATE_PATH = os.path.join(BASE, "evidence", "state.json")
CONTROL_PATH = os.path.join(BASE, "evidence", "control.json")


def load_deployments() -> dict:
    try:
        with open(DEPLOYMENTS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_deployments(data: dict) -> None:
    os.makedirs(os.path.dirname(DEPLOYMENTS_PATH), exist_ok=True)
    with open(DEPLOYMENTS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
