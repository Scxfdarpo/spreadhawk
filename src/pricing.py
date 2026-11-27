"""Pricing math for the two venues. Pure functions, unit-tested offline.

Venue A is HSKSwap (Uniswap V3 fork): price comes from the pool's
sqrtPriceX96; trade quotes come from QuoterV2 on-chain, with the spot-based
estimate here as a sanity check. Venue B is our MiniPool: constant product
with a 0.30% input fee, quoted exactly by `mini_amount_out`.
"""

BPS = 10_000
MINI_FEE_BPS = 30
V3_FEE_BPS = 30  # the pools we trade are the 0.3% tier (fee = 3000)


def v3_price_token1_per_token0(sqrt_price_x96: int, dec0: int, dec1: int) -> float:
    """Human-unit price: how much token1 buys one token0."""
    raw = (sqrt_price_x96 / (1 << 96)) ** 2  # token1 raw per token0 raw
    return raw * (10 ** (dec0 - dec1))


def v3_price_in_quote(sqrt_price_x96: int, dec_token: int, dec_quote: int,
                      pool_token0_is_asset: bool) -> float:
    """Price of one asset (human units) in quote (human units)."""
    if pool_token0_is_asset:
        return v3_price_token1_per_token0(sqrt_price_x96, dec_token, dec_quote)
    # asset is token1: invert
    p = v3_price_token1_per_token0(sqrt_price_x96, dec_quote, dec_token)
    return 0.0 if p == 0 else 1.0 / p


def mini_amount_out(reserve_in: int, reserve_out: int, amount_in: int,
                    fee_bps: int = MINI_FEE_BPS) -> int:
    """Constant-product output, fee taken on the input. Mirrors MiniPool.sol."""
    if reserve_in <= 0 or reserve_out <= 0 or amount_in <= 0:
        return 0
    in_after_fee = amount_in * (BPS - fee_bps) // BPS
    return reserve_out * in_after_fee // (reserve_in + in_after_fee)


def mini_price_in_quote(reserve_asset: int, reserve_quote: int,
                        dec_asset: int, dec_quote: int) -> float:
    """Human-unit quote price of the asset from MiniPool reserves."""
    if reserve_asset <= 0:
        return 0.0
    return (reserve_quote / (10 ** dec_quote)) / (reserve_asset / (10 ** dec_asset))


def spread_bps(price_cheap: float, price_rich: float) -> float:
    """Gross spread of rich over cheap, in bps of the cheap price."""
    if price_cheap <= 0:
        return 0.0
    return (price_rich - price_cheap) / price_cheap * BPS


def two_leg_net_bps(price_buy: float, price_sell: float,
                    fee_buy_bps: int = V3_FEE_BPS,
                    fee_sell_bps: int = MINI_FEE_BPS) -> float:
    """Net edge of buy-low/sell-high round trip after both legs' fees.

    Buying at price_buy with fee f1 means the effective cost per unit is
    price_buy / (1 - f1); selling at price_sell nets price_sell * (1 - f2).
    """
    if price_buy <= 0 or price_sell <= 0:
        return 0.0
    eff_cost = price_buy / (1 - fee_buy_bps / BPS)
    eff_proceeds = price_sell * (1 - fee_sell_bps / BPS)
    return (eff_proceeds - eff_cost) / eff_cost * BPS
