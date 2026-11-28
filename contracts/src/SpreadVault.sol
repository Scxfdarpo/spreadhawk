// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

interface IVaultERC20 {
    function transfer(address to, uint256 amount) external returns (bool);
    function approve(address spender, uint256 amount) external returns (bool);
    function balanceOf(address account) external view returns (uint256);
}

interface ISwapRouter02 {
    // The deployed HSKSwap router is Uniswap SwapRouter02: its
    // ExactInputSingleParams has NO deadline field (that was the V1
    // SwapRouter). Encoding the 8-field V1 struct makes every call
    // revert — verified live on testnet 2026-11-28.
    struct ExactInputSingleParams {
        address tokenIn;
        address tokenOut;
        uint24 fee;
        address recipient;
        uint256 amountIn;
        uint256 amountOutMinimum;
        uint160 sqrtPriceLimitX96;
    }

    function exactInputSingle(ExactInputSingleParams calldata params) external payable returns (uint256 amountOut);
}

interface IMiniPool {
    function token0() external view returns (address);
    function token1() external view returns (address);
    function swap(address tokenIn, uint256 amountIn, uint256 minOut, address to) external returns (uint256 amountOut);
}

/// @title SpreadVault — risk-enforcing execution vault for an autonomous
/// trading agent on HSK Chain.
/// @notice The agent key can only ask this vault to swap, inside limits the
/// owner set and the agent cannot change:
///  - per-trade cap and per-UTC-day cap, both measured in quote-token
///    (tUSDT) notional; for a sell leg the notional is the guaranteed
///    minimum quote out, so the accounting is conservative without
///    depending on an oracle inside the vault;
///  - a cooldown between trades;
///  - venue allowlists: one HSKSwap router, and owner-allowlisted MiniPool
///    venues only;
///  - pause by owner, guardian or the agent itself; unpause and withdraw
///    are owner-only. The agent can never withdraw or raise a limit.
/// Every executed trade emits the hash of the agent's journal record, so the
/// off-chain decision log and the on-chain trades can be matched 1:1.
contract SpreadVault {
    address public owner;
    address public agent;
    address public guardian;
    address public immutable quoteToken;
    address public immutable v3Router;

    uint256 public maxTradeQuote;
    uint256 public maxDailyQuote;
    uint256 public cooldownSec;

    bool public paused;
    uint256 public lastTradeAt;
    uint256 public spentDayIndex;
    uint256 public spentTodayQuote;
    uint256 public tradesExecuted;

    mapping(address => bool) public allowedMiniPool;

    event TradeExecuted(
        bytes32 indexed rationaleHash,
        uint8 venue, // 0 = HSKSwap V3, 1 = MiniPool
        address tokenIn,
        address tokenOut,
        uint256 amountIn,
        uint256 amountOut,
        uint256 notionalQuote
    );
    event LimitsUpdated(uint256 maxTradeQuote, uint256 maxDailyQuote, uint256 cooldownSec);
    event MiniPoolAllowed(address pool, bool allowed);
    event Paused(address by);
    event Unpaused(address by);
    event Withdrawn(address token, address to, uint256 amount);
    event AgentUpdated(address agent);
    event GuardianUpdated(address guardian);

    error NotOwner();
    error NotAgent();
    error NotGuardianOrOwner();
    error VaultPaused();
    error TradeCap(uint256 notional, uint256 cap);
    error DailyCap(uint256 spentAfter, uint256 cap);
    error CooldownActive(uint256 nextAllowedAt);
    error PoolNotAllowed(address pool);
    error ZeroAmount();
    error TransferFailed();

    modifier onlyOwner() {
        if (msg.sender != owner) revert NotOwner();
        _;
    }

    modifier onlyAgent() {
        if (msg.sender != agent) revert NotAgent();
        _;
    }

    constructor(
        address owner_,
        address agent_,
        address guardian_,
        address quoteToken_,
        address v3Router_,
        uint256 maxTradeQuote_,
        uint256 maxDailyQuote_,
        uint256 cooldownSec_
    ) {
        owner = owner_;
        agent = agent_;
        guardian = guardian_;
        quoteToken = quoteToken_;
        v3Router = v3Router_;
        maxTradeQuote = maxTradeQuote_;
        maxDailyQuote = maxDailyQuote_;
        cooldownSec = cooldownSec_;
        emit LimitsUpdated(maxTradeQuote_, maxDailyQuote_, cooldownSec_);
    }

    // ---------- owner / guardian administration ----------

    function setLimits(uint256 maxTradeQuote_, uint256 maxDailyQuote_, uint256 cooldownSec_) external onlyOwner {
        maxTradeQuote = maxTradeQuote_;
        maxDailyQuote = maxDailyQuote_;
        cooldownSec = cooldownSec_;
        emit LimitsUpdated(maxTradeQuote_, maxDailyQuote_, cooldownSec_);
    }

    function setAgent(address agent_) external onlyOwner {
        agent = agent_;
        emit AgentUpdated(agent_);
    }

    function setGuardian(address guardian_) external onlyOwner {
        guardian = guardian_;
        emit GuardianUpdated(guardian_);
    }

    function setMiniPoolAllowed(address pool, bool allowed) external onlyOwner {
        allowedMiniPool[pool] = allowed;
        emit MiniPoolAllowed(pool, allowed);
    }

    /// @notice One-time approval so the HSKSwap router can pull swap inputs.
    function approveRouter(address token, uint256 amount) external onlyOwner {
        if (!IVaultERC20(token).approve(v3Router, amount)) revert TransferFailed();
    }

    function pause() external {
        if (msg.sender != owner && msg.sender != guardian && msg.sender != agent) revert NotGuardianOrOwner();
        paused = true;
        emit Paused(msg.sender);
    }

    function unpause() external onlyOwner {
        paused = false;
        emit Unpaused(msg.sender);
    }

    function withdraw(address token, address to, uint256 amount) external onlyOwner {
        if (!IVaultERC20(token).transfer(to, amount)) revert TransferFailed();
        emit Withdrawn(token, to, amount);
    }

    // ---------- risk gate ----------

    function _riskGate(uint256 notionalQuote) internal {
        if (paused) revert VaultPaused();
        if (notionalQuote == 0) revert ZeroAmount();
        if (notionalQuote > maxTradeQuote) revert TradeCap(notionalQuote, maxTradeQuote);
        uint256 today = block.timestamp / 1 days;
        uint256 spent = today == spentDayIndex ? spentTodayQuote : 0;
        if (spent + notionalQuote > maxDailyQuote) revert DailyCap(spent + notionalQuote, maxDailyQuote);
        if (lastTradeAt != 0 && block.timestamp < lastTradeAt + cooldownSec) {
            revert CooldownActive(lastTradeAt + cooldownSec);
        }
        spentDayIndex = today;
        spentTodayQuote = spent + notionalQuote;
        lastTradeAt = block.timestamp;
        tradesExecuted += 1;
    }

    function _notional(address tokenIn, uint256 amountIn, uint256 minOut) internal view returns (uint256) {
        // Buys are measured by quote spent; sells by guaranteed quote out.
        return tokenIn == quoteToken ? amountIn : minOut;
    }

    // ---------- agent execution ----------

    /// @notice One swap leg on HSKSwap (Uniswap V3 SwapRouter02).
    function swapV3(address tokenIn, address tokenOut, uint24 fee, uint256 amountIn, uint256 minOut, bytes32 rationaleHash)
        external
        onlyAgent
        returns (uint256 amountOut)
    {
        uint256 notional = _notional(tokenIn, amountIn, minOut);
        _riskGate(notional);
        uint256 before = IVaultERC20(tokenOut).balanceOf(address(this));
        amountOut = ISwapRouter02(v3Router).exactInputSingle(
            ISwapRouter02.ExactInputSingleParams({
                tokenIn: tokenIn,
                tokenOut: tokenOut,
                fee: fee,
                recipient: address(this),
                amountIn: amountIn,
                amountOutMinimum: minOut,
                sqrtPriceLimitX96: 0
            })
        );
        uint256 received = IVaultERC20(tokenOut).balanceOf(address(this)) - before;
        emit TradeExecuted(rationaleHash, 0, tokenIn, tokenOut, amountIn, received, notional);
        return received;
    }

    /// @notice One swap leg on an allowlisted MiniPool venue.
    function swapMini(address pool, address tokenIn, uint256 amountIn, uint256 minOut, bytes32 rationaleHash)
        external
        onlyAgent
        returns (uint256 amountOut)
    {
        if (!allowedMiniPool[pool]) revert PoolNotAllowed(pool);
        address tokenOut = tokenIn == IMiniPool(pool).token0() ? IMiniPool(pool).token1() : IMiniPool(pool).token0();
        uint256 notional = _notional(tokenIn, amountIn, minOut);
        _riskGate(notional);
        if (!IVaultERC20(tokenIn).approve(pool, amountIn)) revert TransferFailed();
        uint256 out = IMiniPool(pool).swap(tokenIn, amountIn, minOut, address(this));
        emit TradeExecuted(rationaleHash, 1, tokenIn, tokenOut, amountIn, out, notional);
        return out;
    }
}
