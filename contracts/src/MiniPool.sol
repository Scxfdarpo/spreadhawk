// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

interface IMiniERC20 {
    function transfer(address to, uint256 amount) external returns (bool);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
    function balanceOf(address account) external view returns (uint256);
}

/// @title MiniPool — a compact constant-product pool used as the second venue.
/// @notice Written for the HSK Chain Horizon build as an independent second
/// market for the same pairs that trade on HSKSwap, so a two-leg arbitrage
/// between two real on-chain prices can be executed and measured. 0.30% fee,
/// fee kept inside the reserves (LP yield). Not a fork of any existing pool
/// implementation; the invariant is the classic x*y=k with the fee taken on
/// the input side.
contract MiniPool {
    IMiniERC20 public immutable token0;
    IMiniERC20 public immutable token1;

    uint256 public reserve0;
    uint256 public reserve1;
    uint256 public totalShares;
    mapping(address => uint256) public shares;

    uint256 public constant FEE_BPS = 30; // 0.30%
    uint256 private constant BPS = 10_000;

    event LiquidityAdded(address indexed provider, uint256 amount0, uint256 amount1, uint256 sharesMinted);
    event LiquidityRemoved(address indexed provider, uint256 amount0, uint256 amount1, uint256 sharesBurned);
    event Swap(address indexed trader, address indexed tokenIn, uint256 amountIn, uint256 amountOut);

    error ZeroAmount();
    error InsufficientLiquidity();
    error InsufficientOutput(uint256 got, uint256 minOut);
    error NoShares();
    error TransferFailed();

    constructor(address token0_, address token1_) {
        token0 = IMiniERC20(token0_);
        token1 = IMiniERC20(token1_);
    }

    /// @notice Quote: output for `amountIn` of `tokenIn` at current reserves.
    function getAmountOut(address tokenIn, uint256 amountIn) public view returns (uint256) {
        (uint256 rIn, uint256 rOut) = tokenIn == address(token0) ? (reserve0, reserve1) : (reserve1, reserve0);
        if (rIn == 0 || rOut == 0 || amountIn == 0) return 0;
        uint256 inAfterFee = (amountIn * (BPS - FEE_BPS)) / BPS;
        return (rOut * inAfterFee) / (rIn + inAfterFee);
    }

    /// @notice Spot price of token0 in token1, scaled by 1e18.
    function price0In1X18() external view returns (uint256) {
        if (reserve0 == 0) return 0;
        return (reserve1 * 1e18) / reserve0;
    }

    function addLiquidity(uint256 amount0, uint256 amount1) external returns (uint256 minted) {
        if (amount0 == 0 || amount1 == 0) revert ZeroAmount();
        if (!token0.transferFrom(msg.sender, address(this), amount0)) revert TransferFailed();
        if (!token1.transferFrom(msg.sender, address(this), amount1)) revert TransferFailed();
        if (totalShares == 0) {
            minted = _sqrt(amount0 * amount1);
        } else {
            uint256 s0 = (amount0 * totalShares) / reserve0;
            uint256 s1 = (amount1 * totalShares) / reserve1;
            minted = s0 < s1 ? s0 : s1;
        }
        reserve0 += amount0;
        reserve1 += amount1;
        totalShares += minted;
        shares[msg.sender] += minted;
        emit LiquidityAdded(msg.sender, amount0, amount1, minted);
    }

    function removeLiquidity(uint256 burn) external returns (uint256 amount0, uint256 amount1) {
        if (burn == 0 || shares[msg.sender] < burn) revert NoShares();
        amount0 = (burn * reserve0) / totalShares;
        amount1 = (burn * reserve1) / totalShares;
        shares[msg.sender] -= burn;
        totalShares -= burn;
        reserve0 -= amount0;
        reserve1 -= amount1;
        if (!token0.transfer(msg.sender, amount0)) revert TransferFailed();
        if (!token1.transfer(msg.sender, amount1)) revert TransferFailed();
        emit LiquidityRemoved(msg.sender, amount0, amount1, burn);
    }

    function swap(address tokenIn, uint256 amountIn, uint256 minOut, address to)
        external
        returns (uint256 amountOut)
    {
        if (amountIn == 0) revert ZeroAmount();
        bool is0 = tokenIn == address(token0);
        if (!is0 && tokenIn != address(token1)) revert InsufficientLiquidity();
        amountOut = getAmountOut(tokenIn, amountIn);
        if (amountOut == 0) revert InsufficientLiquidity();
        if (amountOut < minOut) revert InsufficientOutput(amountOut, minOut);
        IMiniERC20 inToken = is0 ? token0 : token1;
        IMiniERC20 outToken = is0 ? token1 : token0;
        if (!inToken.transferFrom(msg.sender, address(this), amountIn)) revert TransferFailed();
        if (is0) {
            reserve0 += amountIn;
            reserve1 -= amountOut;
        } else {
            reserve1 += amountIn;
            reserve0 -= amountOut;
        }
        if (!outToken.transfer(to, amountOut)) revert TransferFailed();
        emit Swap(msg.sender, tokenIn, amountIn, amountOut);
    }

    function _sqrt(uint256 x) internal pure returns (uint256 y) {
        if (x == 0) return 0;
        y = x;
        uint256 z = (x + 1) / 2;
        while (z < y) {
            y = z;
            z = (x / z + z) / 2;
        }
    }
}
