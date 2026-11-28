// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import "forge-std/Test.sol";
import "../src/SpreadVault.sol";
import "../src/MiniPool.sol";
import "./Mocks.sol";

/// @notice Property/fuzz suite for SpreadVault: cap boundaries, daily
/// accounting (sells counted by min-out), cooldown, pause roles, the
/// agent's inability to withdraw or self-raise limits, and the journal
/// hash anchoring on TradeExecuted.
contract SpreadVaultFuzzTest is Test {
    MockERC20 usdt;
    MockERC20 asset;
    MockRouter02 router;
    MiniPool pool;
    SpreadVault vault;

    address owner = address(0xA11CE);
    address agent = address(0xA6E77);
    address guardian = address(0x60A2D);
    address stranger = address(0xBAD);

    uint256 constant TRADE_CAP = 100e6;
    uint256 constant DAILY_CAP = 250e6;
    bytes32 rh = bytes32(uint256(0x1234));

    event TradeExecuted(
        bytes32 indexed rationaleHash,
        uint8 venue,
        address tokenIn,
        address tokenOut,
        uint256 amountIn,
        uint256 amountOut,
        uint256 notionalQuote
    );

    function setUp() public {
        usdt = new MockERC20("tUSDT", "tUSDT", 6);
        asset = new MockERC20("tWHSK", "tWHSK", 18);
        router = new MockRouter02();
        vault = new SpreadVault(owner, agent, guardian, address(usdt), address(router), TRADE_CAP, DAILY_CAP, 0);
        pool = new MiniPool(address(asset), address(usdt));

        usdt.mint(address(vault), 10_000e6);
        asset.mint(address(vault), 10_000 ether);
        asset.mint(address(router), 10_000 ether);
        usdt.mint(address(router), 10_000e6);

        asset.mint(owner, 1_000 ether);
        usdt.mint(owner, 1_000e6);
        vm.startPrank(owner);
        asset.approve(address(pool), type(uint256).max);
        usdt.approve(address(pool), type(uint256).max);
        pool.addLiquidity(1_000 ether, 1_000e6); // price: 1 asset = 1 USDT
        vault.setMiniPoolAllowed(address(pool), true);
        vault.approveRouter(address(usdt), type(uint256).max);
        vault.approveRouter(address(asset), type(uint256).max);
        vm.stopPrank();
    }

    // ---------- unit: zero-notional and role edges ----------

    function test_zeroBuyReverts() public {
        vm.prank(agent);
        vm.expectRevert(SpreadVault.ZeroAmount.selector);
        vault.swapV3(address(usdt), address(asset), 3000, 0, 0, rh);
    }

    function test_zeroMinOutSellReverts() public {
        // A sell's notional is its min-out; min-out 0 means notional 0.
        vm.prank(agent);
        vm.expectRevert(SpreadVault.ZeroAmount.selector);
        vault.swapV3(address(asset), address(usdt), 3000, 10 ether, 0, rh);
    }

    function test_agentCannotRaiseLimits() public {
        vm.prank(agent);
        vm.expectRevert(SpreadVault.NotOwner.selector);
        vault.setLimits(type(uint256).max, type(uint256).max, 0);
    }

    function test_guardianCannotUnpauseOrWithdraw() public {
        vm.prank(guardian);
        vault.pause();
        vm.prank(guardian);
        vm.expectRevert(SpreadVault.NotOwner.selector);
        vault.unpause();
        vm.prank(guardian);
        vm.expectRevert(SpreadVault.NotOwner.selector);
        vault.withdraw(address(usdt), guardian, 1e6);
    }

    function test_strangerCannotPause() public {
        vm.prank(stranger);
        vm.expectRevert(SpreadVault.NotGuardianOrOwner.selector);
        vault.pause();
    }

    function test_ownerRotatesAgentAndGuardian() public {
        address newAgent = address(0xBEEF);
        vm.prank(owner);
        vault.setAgent(newAgent);
        vm.prank(agent); // old agent lost access
        vm.expectRevert(SpreadVault.NotAgent.selector);
        vault.swapV3(address(usdt), address(asset), 3000, 10e6, 1, rh);
        vm.prank(newAgent);
        vault.swapV3(address(usdt), address(asset), 3000, 10e6, 1, rh);
        assertEq(vault.tradesExecuted(), 1);
    }

    function test_delistedMiniPoolBlocksSwap() public {
        vm.prank(owner);
        vault.setMiniPoolAllowed(address(pool), false);
        vm.prank(agent);
        vm.expectRevert(abi.encodeWithSelector(SpreadVault.PoolNotAllowed.selector, address(pool)));
        vault.swapMini(address(pool), address(usdt), 10e6, 1, rh);
    }

    // ---------- fuzz: caps and accounting ----------

    function testFuzz_buyWithinCapSucceedsAndAccounts(uint256 amountIn) public {
        amountIn = bound(amountIn, 1, TRADE_CAP);
        vm.prank(agent);
        vault.swapV3(address(usdt), address(asset), 3000, amountIn, 1, rh);
        assertEq(vault.spentTodayQuote(), amountIn);
        assertEq(vault.tradesExecuted(), 1);
        assertEq(vault.lastTradeAt(), block.timestamp);
    }

    function testFuzz_buyAboveCapReverts(uint256 amountIn) public {
        amountIn = bound(amountIn, TRADE_CAP + 1, 10_000e6);
        vm.prank(agent);
        vm.expectRevert(abi.encodeWithSelector(SpreadVault.TradeCap.selector, amountIn, TRADE_CAP));
        vault.swapV3(address(usdt), address(asset), 3000, amountIn, 1, rh);
        assertEq(vault.spentTodayQuote(), 0);
        assertEq(vault.tradesExecuted(), 0);
    }

    function testFuzz_sellNotionalIsMinOut(uint256 minOut) public {
        minOut = bound(minOut, 1, TRADE_CAP);
        router.setRate(1, 1e10); // selling 10 ether pays 1e9 raw USDT, >= any minOut here
        vm.prank(agent);
        vault.swapV3(address(asset), address(usdt), 3000, 10 ether, minOut, rh);
        assertEq(vault.spentTodayQuote(), minOut);
    }

    function testFuzz_sellAboveCapByMinOutReverts(uint256 minOut) public {
        minOut = bound(minOut, TRADE_CAP + 1, TRADE_CAP * 10);
        router.setRate(1, 1e10);
        vm.prank(agent);
        vm.expectRevert(abi.encodeWithSelector(SpreadVault.TradeCap.selector, minOut, TRADE_CAP));
        vault.swapV3(address(asset), address(usdt), 3000, 10 ether, minOut, rh);
    }

    function testFuzz_dailyCapAccumulates(uint256 a, uint256 b) public {
        a = bound(a, 76e6, TRADE_CAP);
        b = bound(b, 76e6, TRADE_CAP);
        uint256 c = DAILY_CAP - (a + b) + 1; // smallest buy that must trip the daily cap
        vm.startPrank(agent);
        vault.swapV3(address(usdt), address(asset), 3000, a, 1, rh);
        vault.swapV3(address(usdt), address(asset), 3000, b, 1, rh);
        assertEq(vault.spentTodayQuote(), a + b);
        vm.expectRevert(abi.encodeWithSelector(SpreadVault.DailyCap.selector, DAILY_CAP + 1, DAILY_CAP));
        vault.swapV3(address(usdt), address(asset), 3000, c, 1, rh);
        vm.stopPrank();
        assertEq(vault.tradesExecuted(), 2);
    }

    function testFuzz_spentNeverExceedsDailyCap(uint256 seed) public {
        uint256 spent = 0;
        uint256 successes = 0;
        for (uint256 i = 0; i < 6; i++) {
            uint256 amt = bound(uint256(keccak256(abi.encode(seed, i))), 1, TRADE_CAP);
            if (spent + amt <= DAILY_CAP) {
                vm.prank(agent);
                vault.swapV3(address(usdt), address(asset), 3000, amt, 1, rh);
                spent += amt;
                successes++;
            } else {
                // amt <= per-trade cap, so the gate reaches the daily check.
                vm.prank(agent);
                vm.expectRevert(
                    abi.encodeWithSelector(SpreadVault.DailyCap.selector, spent + amt, DAILY_CAP)
                );
                vault.swapV3(address(usdt), address(asset), 3000, amt, 1, rh);
            }
            assertLe(vault.spentTodayQuote(), DAILY_CAP);
            assertEq(vault.spentTodayQuote(), spent);
            assertEq(vault.tradesExecuted(), successes);
        }
    }

    // ---------- fuzz: cooldown and day rollover ----------

    function testFuzz_cooldownEnforced(uint256 cd, uint256 wait) public {
        cd = bound(cd, 1, 3600);
        wait = bound(wait, 0, cd);
        vm.prank(owner);
        vault.setLimits(TRADE_CAP, DAILY_CAP, cd);
        vm.warp(1_000_000);
        vm.prank(agent);
        vault.swapV3(address(usdt), address(asset), 3000, 10e6, 1, rh);
        uint256 last = vault.lastTradeAt();
        vm.warp(1_000_000 + wait);
        if (wait < cd) {
            vm.prank(agent);
            vm.expectRevert(abi.encodeWithSelector(SpreadVault.CooldownActive.selector, last + cd));
            vault.swapV3(address(usdt), address(asset), 3000, 10e6, 1, rh);
        } else {
            vm.prank(agent);
            vault.swapV3(address(usdt), address(asset), 3000, 10e6, 1, rh);
            assertEq(vault.tradesExecuted(), 2);
        }
    }

    function testFuzz_dayRolloverResets(uint256 daysForward, uint256 secondAmt) public {
        daysForward = bound(daysForward, 1, 30);
        secondAmt = bound(secondAmt, 1, TRADE_CAP);
        vm.warp(1_000_000);
        vm.prank(agent);
        vault.swapV3(address(usdt), address(asset), 3000, TRADE_CAP, 1, rh);
        assertEq(vault.spentTodayQuote(), TRADE_CAP);
        vm.warp(1_000_000 + daysForward * 1 days);
        vm.prank(agent);
        vault.swapV3(address(usdt), address(asset), 3000, secondAmt, 1, rh);
        assertEq(vault.spentTodayQuote(), secondAmt);
        assertEq(vault.spentDayIndex(), block.timestamp / 1 days);
    }

    // ---------- fuzz: roles ----------

    function testFuzz_nonAgentCannotSwap(address caller) public {
        vm.assume(caller != agent);
        vm.prank(caller);
        vm.expectRevert(SpreadVault.NotAgent.selector);
        vault.swapV3(address(usdt), address(asset), 3000, 10e6, 1, rh);
        vm.prank(caller);
        vm.expectRevert(SpreadVault.NotAgent.selector);
        vault.swapMini(address(pool), address(usdt), 10e6, 1, rh);
    }

    function testFuzz_nonOwnerCannotAdmin(address caller) public {
        vm.assume(caller != owner);
        vm.startPrank(caller);
        vm.expectRevert(SpreadVault.NotOwner.selector);
        vault.setLimits(1, 1, 0);
        vm.expectRevert(SpreadVault.NotOwner.selector);
        vault.setAgent(caller);
        vm.expectRevert(SpreadVault.NotOwner.selector);
        vault.setGuardian(caller);
        vm.expectRevert(SpreadVault.NotOwner.selector);
        vault.setMiniPoolAllowed(address(pool), false);
        vm.expectRevert(SpreadVault.NotOwner.selector);
        vault.approveRouter(address(usdt), 1);
        vm.expectRevert(SpreadVault.NotOwner.selector);
        vault.withdraw(address(usdt), caller, 1);
        vm.expectRevert(SpreadVault.NotOwner.selector);
        vault.unpause();
        vm.stopPrank();
    }

    function testFuzz_pauseByAnyRoleBlocks(uint256 roleIdx) public {
        address pauser = [owner, guardian, agent][bound(roleIdx, 0, 2)];
        vm.prank(pauser);
        vault.pause();
        assertTrue(vault.paused());
        vm.prank(agent);
        vm.expectRevert(SpreadVault.VaultPaused.selector);
        vault.swapV3(address(usdt), address(asset), 3000, 10e6, 1, rh);
        vm.prank(agent);
        vm.expectRevert(SpreadVault.VaultPaused.selector);
        vault.swapMini(address(pool), address(usdt), 10e6, 1, rh);
        vm.prank(owner);
        vault.unpause();
        vm.prank(agent);
        vault.swapV3(address(usdt), address(asset), 3000, 10e6, 1, rh);
    }

    // ---------- fuzz: journal-hash anchoring on events ----------

    function testFuzz_tradeEventCarriesRationaleHash(bytes32 hash) public {
        vm.expectEmit(true, false, false, true, address(vault));
        emit TradeExecuted(hash, 0, address(usdt), address(asset), 50e6, 50e6, 50e6);
        vm.prank(agent);
        vault.swapV3(address(usdt), address(asset), 3000, 50e6, 1, hash);
    }

    function testFuzz_miniTradeEventCarriesHashAndVenue(bytes32 hash) public {
        uint256 expectedOut = pool.getAmountOut(address(usdt), 40e6);
        vm.expectEmit(true, false, false, true, address(vault));
        emit TradeExecuted(hash, 1, address(usdt), address(asset), 40e6, expectedOut, 40e6);
        vm.prank(agent);
        vault.swapMini(address(pool), address(usdt), 40e6, 1, hash);
    }

    // ---------- fuzz: MiniPool venue accounting through the vault ----------

    function testFuzz_miniBuyAccountsNotional(uint256 amountIn) public {
        amountIn = bound(amountIn, 1e4, TRADE_CAP); // dust below ~1e4 rounds to zero output after the fee
        uint256 expectedOut = pool.getAmountOut(address(usdt), amountIn);
        vm.prank(agent);
        uint256 out = vault.swapMini(address(pool), address(usdt), amountIn, 1, rh);
        assertEq(vault.spentTodayQuote(), amountIn);
        assertEq(out, expectedOut);
        assertGt(out, 0);
    }

    function testFuzz_miniSellNotionalIsMinOut(uint256 amountIn) public {
        amountIn = bound(amountIn, 1 ether, 50 ether);
        uint256 quoted = pool.getAmountOut(address(asset), amountIn);
        vm.prank(agent);
        vault.swapMini(address(pool), address(asset), amountIn, quoted, rh);
        assertEq(vault.spentTodayQuote(), quoted);
    }
}

/// @notice Stateful invariant: random agent activity through a handler can
/// never push spentToday past the daily cap, the trade counter always
/// equals the number of successful swaps, and the vault's USDT balance is
/// exactly the handler's expected balance.
contract VaultHandler {
    SpreadVault public vault;
    MockERC20 public usdt;
    MockERC20 public asset;
    MiniPool public pool;

    uint256 public successes;
    uint256 public spent;
    uint256 public expectedUsdt;
    bytes32 internal constant RH = bytes32(uint256(0xABCD));

    constructor(SpreadVault vault_, MockERC20 usdt_, MockERC20 asset_, MiniPool pool_, uint256 startUsdt) {
        vault = vault_;
        usdt = usdt_;
        asset = asset_;
        pool = pool_;
        expectedUsdt = startUsdt;
    }

    function buyV3(uint256 amt) external {
        amt = _bound(amt, 1, 120e6);
        (bool ok,) = address(vault).call(
            abi.encodeWithSelector(
                SpreadVault.swapV3.selector, address(usdt), address(asset), 3000, amt, uint256(0), RH
            )
        );
        if (ok) {
            successes++;
            spent += amt;
            expectedUsdt -= amt;
        }
    }

    function sellV3(uint256 amtAsset) external {
        amtAsset = _bound(amtAsset, 1e12, 20 ether);
        uint256 out = amtAsset / 1e12; // mock router rate is 1 / 1e12 in this suite
        if (out == 0 || out > 100e6) return;
        (bool ok,) = address(vault).call(
            abi.encodeWithSelector(
                SpreadVault.swapV3.selector, address(asset), address(usdt), 3000, amtAsset, out, RH
            )
        );
        if (ok) {
            successes++;
            spent += out;
            expectedUsdt += out;
        }
    }

    function buyMini(uint256 amt) external {
        amt = _bound(amt, 1e4, 120e6);
        (bool ok,) = address(vault).call(
            abi.encodeWithSelector(SpreadVault.swapMini.selector, address(pool), address(usdt), amt, uint256(1), RH)
        );
        if (ok) {
            successes++;
            spent += amt;
            expectedUsdt -= amt;
        }
    }

    function _bound(uint256 x, uint256 lo, uint256 hi) internal pure returns (uint256) {
        if (x < lo) return lo + (x % (hi - lo + 1));
        if (x > hi) return lo + (x % (hi - lo + 1));
        return x;
    }
}

contract SpreadVaultInvariantTest is Test {
    MockERC20 usdt;
    MockERC20 asset;
    MockRouter02 router;
    MiniPool pool;
    SpreadVault vault;
    VaultHandler handler;

    address owner = address(0xA11CE);
    address guardian = address(0x60A2D);

    function setUp() public {
        usdt = new MockERC20("tUSDT", "tUSDT", 6);
        asset = new MockERC20("tWHSK", "tWHSK", 18);
        router = new MockRouter02();
        router.setRate(1, 1e12);
        pool = new MiniPool(address(asset), address(usdt));
        vault = new SpreadVault(owner, address(0x1), guardian, address(usdt), address(router), 100e6, 250e6, 0);
        handler = new VaultHandler(vault, usdt, asset, pool, 10_000e6);
        vm.prank(owner);
        vault.setAgent(address(handler));

        usdt.mint(address(vault), 10_000e6);
        asset.mint(address(vault), 10_000 ether);
        asset.mint(address(router), 10_000 ether);
        usdt.mint(address(router), 10_000e6);

        asset.mint(owner, 1_000 ether);
        usdt.mint(owner, 1_000e6);
        vm.startPrank(owner);
        asset.approve(address(pool), type(uint256).max);
        usdt.approve(address(pool), type(uint256).max);
        pool.addLiquidity(1_000 ether, 1_000e6);
        vault.setMiniPoolAllowed(address(pool), true);
        vault.approveRouter(address(usdt), type(uint256).max);
        vault.approveRouter(address(asset), type(uint256).max);
        vm.stopPrank();

        targetContract(address(handler));
    }

    function invariant_spentTodayWithinDailyCap() public {
        assertLe(vault.spentTodayQuote(), vault.maxDailyQuote());
        assertEq(vault.spentTodayQuote(), handler.spent());
    }

    function invariant_tradesExecutedMatchesSuccesses() public {
        assertEq(vault.tradesExecuted(), handler.successes());
    }

    function invariant_vaultUsdtBalanceExact() public {
        assertEq(usdt.balanceOf(address(vault)), handler.expectedUsdt());
    }
}
