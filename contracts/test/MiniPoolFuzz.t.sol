// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import "forge-std/Test.sol";
import "../src/MiniPool.sol";
import "./Mocks.sol";

/// @notice Property/fuzz suite for MiniPool: the constant-product
/// invariant (k never decreases across a swap, the fee stays in the
/// pool), exact fee math against an independent formula, min-out
/// enforcement, LP share proportionality, and round-trip loss bounds.
contract MiniPoolFuzzTest is Test {
    MockERC20 a;
    MockERC20 b;
    MiniPool pool;
    address lp = address(0x119);
    address trader = address(0x7EADE2);

    function setUp() public {
        a = new MockERC20("A", "A", 18);
        b = new MockERC20("B", "B", 18);
        pool = new MiniPool(address(a), address(b));
        for (uint256 i = 0; i < 2; i++) {
            address who = i == 0 ? lp : trader;
            a.mint(who, 1_000_000 ether);
            b.mint(who, 1_000_000 ether);
            vm.startPrank(who);
            a.approve(address(pool), type(uint256).max);
            b.approve(address(pool), type(uint256).max);
            vm.stopPrank();
        }
        vm.prank(lp);
        pool.addLiquidity(10_000 ether, 20_000 ether); // price: 1 A = 2 B
    }

    /// @dev Independent floor-sqrt (binary search) used as the test oracle
    /// for the pool's Newton-iteration _sqrt.
    function _sqrtOracle(uint256 x) internal pure returns (uint256) {
        if (x == 0) return 0;
        uint256 lo = 1;
        uint256 hi = x;
        while (lo < hi) {
            uint256 mid = (lo + hi + 1) / 2;
            if (mid <= x / mid) lo = mid;
            else hi = mid - 1;
        }
        return lo;
    }

    function _formula(uint256 rIn, uint256 rOut, uint256 amountIn) internal pure returns (uint256) {
        uint256 inAfterFee = (amountIn * 9970) / 10_000;
        return (rOut * inAfterFee) / (rIn + inAfterFee);
    }

    function _freshPool(uint256 a0, uint256 a1) internal returns (MiniPool p) {
        p = new MiniPool(address(a), address(b));
        vm.startPrank(lp);
        a.approve(address(p), type(uint256).max);
        b.approve(address(p), type(uint256).max);
        p.addLiquidity(a0, a1);
        vm.stopPrank();
    }

    // ---------- unit: empty pool and misuse ----------

    function test_emptyPoolQuotesZero() public {
        MiniPool empty = new MiniPool(address(a), address(b));
        assertEq(empty.getAmountOut(address(a), 100 ether), 0);
        assertEq(empty.getAmountOut(address(b), 100 ether), 0);
        assertEq(empty.price0In1X18(), 0);
    }

    function test_swapOnEmptyPoolReverts() public {
        MiniPool empty = new MiniPool(address(a), address(b));
        vm.prank(trader);
        vm.expectRevert(MiniPool.InsufficientLiquidity.selector);
        empty.swap(address(a), 10 ether, 0, trader);
    }

    function test_addLiquidityZeroReverts() public {
        MiniPool p = new MiniPool(address(a), address(b));
        vm.startPrank(lp);
        a.approve(address(p), type(uint256).max);
        b.approve(address(p), type(uint256).max);
        vm.expectRevert(MiniPool.ZeroAmount.selector);
        p.addLiquidity(0, 100 ether);
        vm.expectRevert(MiniPool.ZeroAmount.selector);
        p.addLiquidity(100 ether, 0);
        vm.stopPrank();
    }

    function test_removeMoreThanSharesReverts() public {
        uint256 sharesBal = pool.shares(lp);
        vm.prank(lp);
        vm.expectRevert(MiniPool.NoShares.selector);
        pool.removeLiquidity(sharesBal + 1);
    }

    function test_swapUnknownTokenReverts() public {
        MockERC20 c = new MockERC20("C", "C", 18);
        vm.prank(trader);
        vm.expectRevert(MiniPool.InsufficientLiquidity.selector);
        pool.swap(address(c), 10 ether, 0, trader);
    }

    // ---------- fuzz: fee math and the invariant ----------

    function testFuzz_quoteMatchesFormula(uint256 rA, uint256 rB, uint256 amt, bool side) public {
        rA = bound(rA, 1 ether, 500_000 ether);
        rB = bound(rB, 1 ether, 500_000 ether);
        amt = bound(amt, 1, 100_000 ether);
        MiniPool p = _freshPool(rA, rB);
        address tokenIn = side ? address(a) : address(b);
        (uint256 rIn, uint256 rOut) = side ? (rA, rB) : (rB, rA);
        assertEq(p.getAmountOut(tokenIn, amt), _formula(rIn, rOut, amt));
    }

    function testFuzz_kNeverDecreasesAcrossSwap(uint256 amt, bool side) public {
        amt = bound(amt, 1e6, 50_000 ether); // below ~1e6 the fee floors the output to 0
        uint256 kBefore = pool.reserve0() * pool.reserve1();
        address tokenIn = side ? address(a) : address(b);
        vm.prank(trader);
        pool.swap(tokenIn, amt, 0, trader);
        uint256 kAfter = pool.reserve0() * pool.reserve1();
        assertGe(kAfter, kBefore); // the 0.30% fee stays in the reserves
    }

    function testFuzz_swapMovesExactAmounts(uint256 amt) public {
        amt = bound(amt, 1e6, 10_000 ether);
        uint256 quoted = pool.getAmountOut(address(a), amt);
        uint256 balBefore = b.balanceOf(trader);
        vm.prank(trader);
        uint256 out = pool.swap(address(a), amt, quoted, trader);
        assertEq(out, quoted);
        assertEq(b.balanceOf(trader), balBefore + quoted);
        assertEq(a.balanceOf(address(pool)), pool.reserve0());
        assertEq(b.balanceOf(address(pool)), pool.reserve1());
    }

    function testFuzz_roundTripLosesToFeesAndImpact(uint256 amt) public {
        amt = bound(amt, 1 ether, 5_000 ether);
        vm.startPrank(trader);
        uint256 gotB = pool.swap(address(a), amt, 0, trader);
        uint256 backA = pool.swap(address(b), gotB, 0, trader);
        vm.stopPrank();
        assertLt(backA, amt); // two fees + price impact: never profitable
        assertGt(backA, amt * 90 / 100); // but bounded loss at these sizes
    }

    function testFuzz_minOutEnforced(uint256 amt, uint256 extra) public {
        amt = bound(amt, 1e6, 10_000 ether); // quoted output must be > 0 to reach the min-out check
        extra = bound(extra, 1, 1_000 ether);
        uint256 quoted = pool.getAmountOut(address(a), amt);
        vm.prank(trader);
        vm.expectRevert(abi.encodeWithSelector(MiniPool.InsufficientOutput.selector, quoted, quoted + extra));
        pool.swap(address(a), amt, quoted + extra, trader);
    }

    // ---------- fuzz: LP shares ----------

    function testFuzz_firstSharesAreGeometricMean(uint256 a0, uint256 a1) public {
        a0 = bound(a0, 1 ether, 500_000 ether);
        a1 = bound(a1, 1 ether, 500_000 ether);
        MiniPool p = new MiniPool(address(a), address(b));
        vm.startPrank(lp);
        a.approve(address(p), type(uint256).max);
        b.approve(address(p), type(uint256).max);
        uint256 minted = p.addLiquidity(a0, a1);
        vm.stopPrank();
        assertEq(minted, _sqrtOracle(a0 * a1));
        assertEq(p.totalShares(), minted);
    }

    function testFuzz_secondDepositSharesProportional(uint256 a0, uint256 a1) public {
        a0 = bound(a0, 1 ether, 100_000 ether);
        a1 = bound(a1, 1 ether, 100_000 ether);
        uint256 ts = pool.totalShares();
        uint256 s0 = (a0 * ts) / pool.reserve0();
        uint256 s1 = (a1 * ts) / pool.reserve1();
        uint256 expected = s0 < s1 ? s0 : s1;
        vm.prank(trader);
        uint256 minted = pool.addLiquidity(a0, a1);
        assertEq(minted, expected);
        assertEq(pool.shares(trader), expected);
    }

    function testFuzz_removeLiquidityProportional(uint256 fracBps) public {
        fracBps = bound(fracBps, 1, 10_000);
        uint256 sharesBal = pool.shares(lp);
        uint256 burn = (sharesBal * fracBps) / 10_000;
        if (burn == 0) return;
        uint256 exp0 = (burn * pool.reserve0()) / pool.totalShares();
        uint256 exp1 = (burn * pool.reserve1()) / pool.totalShares();
        vm.prank(lp);
        (uint256 a0, uint256 a1) = pool.removeLiquidity(burn);
        assertEq(a0, exp0);
        assertEq(a1, exp1);
        assertEq(pool.shares(lp), sharesBal - burn);
    }

    function testFuzz_biggerSellPushesPriceLower(uint256 small, uint256 big) public {
        small = bound(small, 1 ether, 1_000 ether);
        big = bound(big, small + 1 ether, 5_000 ether);
        MiniPool p1 = _freshPool(10_000 ether, 20_000 ether);
        MiniPool p2 = _freshPool(10_000 ether, 20_000 ether);
        vm.startPrank(trader);
        a.approve(address(p1), type(uint256).max);
        a.approve(address(p2), type(uint256).max);
        vm.stopPrank();
        vm.prank(trader);
        p1.swap(address(a), small, 0, trader);
        vm.prank(trader);
        p2.swap(address(a), big, 0, trader);
        assertLe(p2.price0In1X18(), p1.price0In1X18());
        assertLt(p1.price0In1X18(), 2e18);
    }
}

/// @notice Handler for the MiniPool invariant campaign: one extra LP /
/// trader performing random swaps and liquidity operations.
contract MiniPoolHandler {
    MiniPool public pool;
    MockERC20 public a;
    MockERC20 public b;

    constructor(MiniPool pool_, MockERC20 a_, MockERC20 b_) {
        pool = pool_;
        a = a_;
        b = b_;
        a.approve(address(pool), type(uint256).max);
        b.approve(address(pool), type(uint256).max);
    }

    function swapA(uint256 amt) external {
        amt = _bound(amt, 1, 2_000 ether);
        if (pool.getAmountOut(address(a), amt) == 0) return;
        pool.swap(address(a), amt, 0, address(this));
    }

    function swapB(uint256 amt) external {
        amt = _bound(amt, 1, 2_000 ether);
        if (pool.getAmountOut(address(b), amt) == 0) return;
        pool.swap(address(b), amt, 0, address(this));
    }

    function addLiq(uint256 a0, uint256 a1) external {
        a0 = _bound(a0, 1 ether, 5_000 ether);
        a1 = _bound(a1, 1 ether, 5_000 ether);
        pool.addLiquidity(a0, a1);
    }

    function removeLiq(uint256 fracBps) external {
        uint256 s = pool.shares(address(this));
        if (s == 0) return;
        uint256 burn = (s * _bound(fracBps, 1, 10_000)) / 10_000;
        if (burn == 0) return;
        pool.removeLiquidity(burn);
    }

    function _bound(uint256 x, uint256 lo, uint256 hi) internal pure returns (uint256) {
        if (x < lo) return lo + (x % (hi - lo + 1));
        if (x > hi) return lo + (x % (hi - lo + 1));
        return x;
    }
}

contract MiniPoolInvariantTest is Test {
    MockERC20 a;
    MockERC20 b;
    MiniPool pool;
    MiniPoolHandler handler;
    address lp = address(0x119);

    function setUp() public {
        a = new MockERC20("A", "A", 18);
        b = new MockERC20("B", "B", 18);
        pool = new MiniPool(address(a), address(b));
        handler = new MiniPoolHandler(pool, a, b);
        a.mint(lp, 1_000_000 ether);
        b.mint(lp, 1_000_000 ether);
        a.mint(address(handler), 1_000_000 ether);
        b.mint(address(handler), 1_000_000 ether);
        vm.startPrank(lp);
        a.approve(address(pool), type(uint256).max);
        b.approve(address(pool), type(uint256).max);
        pool.addLiquidity(10_000 ether, 20_000 ether);
        vm.stopPrank();
        targetContract(address(handler));
    }

    function invariant_poolBalancesEqualReserves() public {
        assertEq(a.balanceOf(address(pool)), pool.reserve0());
        assertEq(b.balanceOf(address(pool)), pool.reserve1());
    }

    function invariant_totalSharesEqualsSumOfLps() public {
        assertEq(pool.totalShares(), pool.shares(lp) + pool.shares(address(handler)));
    }

    function invariant_reservesStayPositive() public {
        // Liquidity ops legitimately change k; the balance/reserve identity
        // above is the strict invariant. Here we assert reserves stay
        // strictly positive once seeded (no swap can drain the pool).
        assertGt(pool.reserve0(), 0);
        assertGt(pool.reserve1(), 0);
    }
}
