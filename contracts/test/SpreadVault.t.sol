// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import "forge-std/Test.sol";
import "../src/SpreadVault.sol";
import "../src/MiniPool.sol";
import "./Mocks.sol";

contract SpreadVaultTest is Test {
    MockERC20 usdt;
    MockERC20 asset;
    MockRouter02 router;
    MiniPool pool;
    SpreadVault vault;

    address owner = address(0xA11CE);
    address agent = address(0xA6E77);
    address guardian = address(0x60A2D);
    address stranger = address(0xBAD);

    bytes32 rh = bytes32(uint256(0x1234));

    function setUp() public {
        usdt = new MockERC20("tUSDT", "tUSDT", 6);
        asset = new MockERC20("tWHSK", "tWHSK", 18);
        router = new MockRouter02();
        vault = new SpreadVault(owner, agent, guardian, address(usdt), address(router), 100e6, 250e6, 0);
        pool = new MiniPool(address(asset), address(usdt));

        // Fund vault and router.
        usdt.mint(address(vault), 10_000e6);
        asset.mint(address(vault), 10_000 ether);
        asset.mint(address(router), 10_000 ether);
        usdt.mint(address(router), 10_000e6);

        // Seed the mini pool from the owner EOA.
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

    function test_agentCanSwapV3WithinCaps() public {
        vm.prank(agent);
        uint256 out = vault.swapV3(address(usdt), address(asset), 3000, 50e6, 1, rh);
        assertEq(out, 50e6); // mock router pays 1:1 in raw units
        assertEq(vault.tradesExecuted(), 1);
        assertEq(vault.spentTodayQuote(), 50e6);
    }

    function test_tradeCapReverts() public {
        vm.prank(agent);
        vm.expectRevert(abi.encodeWithSelector(SpreadVault.TradeCap.selector, 101e6, 100e6));
        vault.swapV3(address(usdt), address(asset), 3000, 101e6, 1, rh);
    }

    function test_dailyCapReverts() public {
        vm.startPrank(agent);
        vault.swapV3(address(usdt), address(asset), 3000, 100e6, 1, rh);
        vault.swapV3(address(usdt), address(asset), 3000, 100e6, 1, rh);
        vm.expectRevert(abi.encodeWithSelector(SpreadVault.DailyCap.selector, 300e6, 250e6));
        vault.swapV3(address(usdt), address(asset), 3000, 100e6, 1, rh);
        vm.stopPrank();
    }

    function test_dailyCapResetsNextDay() public {
        vm.startPrank(agent);
        vault.swapV3(address(usdt), address(asset), 3000, 100e6, 1, rh);
        vault.swapV3(address(usdt), address(asset), 3000, 100e6, 1, rh);
        vm.stopPrank();
        vm.warp(block.timestamp + 1 days + 1);
        vm.prank(agent);
        vault.swapV3(address(usdt), address(asset), 3000, 100e6, 1, rh);
        assertEq(vault.spentTodayQuote(), 100e6);
    }

    function test_cooldownReverts() public {
        vm.prank(owner);
        vault.setLimits(100e6, 250e6, 60);
        vm.startPrank(agent);
        vault.swapV3(address(usdt), address(asset), 3000, 10e6, 1, rh);
        vm.expectRevert(abi.encodeWithSelector(SpreadVault.CooldownActive.selector, vault.lastTradeAt() + 60));
        vault.swapV3(address(usdt), address(asset), 3000, 10e6, 1, rh);
        vm.warp(block.timestamp + 61);
        vault.swapV3(address(usdt), address(asset), 3000, 10e6, 1, rh);
        vm.stopPrank();
    }

    function test_pauseBlocksAndAgentCannotWithdraw() public {
        vm.prank(guardian);
        vault.pause();
        vm.prank(agent);
        vm.expectRevert(SpreadVault.VaultPaused.selector);
        vault.swapV3(address(usdt), address(asset), 3000, 10e6, 1, rh);
        vm.prank(agent);
        vm.expectRevert(SpreadVault.NotOwner.selector);
        vault.withdraw(address(usdt), agent, 1e6);
        vm.prank(agent);
        vm.expectRevert(SpreadVault.NotOwner.selector);
        vault.setLimits(1, 1, 0);
        vm.prank(owner);
        vault.unpause();
        vm.prank(agent);
        vault.swapV3(address(usdt), address(asset), 3000, 10e6, 1, rh);
    }

    function test_strangerCannotTrade() public {
        vm.prank(stranger);
        vm.expectRevert(SpreadVault.NotAgent.selector);
        vault.swapV3(address(usdt), address(asset), 3000, 10e6, 1, rh);
    }

    function test_sellNotionalUsesMinOut() public {
        // Sell 500 asset with minOut 90 USDT: notional is 90e6, under the cap,
        // even though the gross output is larger.
        router.setRate(1, 1e12); // 500 asset -> 500e6 USDT units out
        vm.prank(agent);
        vault.swapV3(address(asset), address(usdt), 3000, 500 ether, 90e6, rh);
        assertEq(vault.spentTodayQuote(), 90e6);
    }

    function test_miniSwapAndAllowlist() public {
        // Buy asset on the mini pool with 100 USDT (pool price 1.0, 0.3% fee).
        vm.prank(agent);
        uint256 out = vault.swapMini(address(pool), address(usdt), 100e6, 1, rh);
        assertGt(out, 90 ether);
        assertLt(out, 100 ether);
        // A non-allowlisted pool must revert.
        MiniPool other = new MiniPool(address(asset), address(usdt));
        vm.prank(agent);
        vm.expectRevert(abi.encodeWithSelector(SpreadVault.PoolNotAllowed.selector, address(other)));
        vault.swapMini(address(other), address(usdt), 10e6, 1, rh);
    }

    function test_ownerWithdrawWorks() public {
        uint256 before = usdt.balanceOf(owner);
        vm.prank(owner);
        vault.withdraw(address(usdt), owner, 500e6);
        assertEq(usdt.balanceOf(owner), before + 500e6);
    }
}

contract MiniPoolTest is Test {
    MockERC20 a;
    MockERC20 b;
    MiniPool pool;
    address lp = address(0x119);

    function setUp() public {
        a = new MockERC20("A", "A", 18);
        b = new MockERC20("B", "B", 18);
        pool = new MiniPool(address(a), address(b));
        a.mint(lp, 1_000_000 ether);
        b.mint(lp, 1_000_000 ether);
        vm.startPrank(lp);
        a.approve(address(pool), type(uint256).max);
        b.approve(address(pool), type(uint256).max);
        pool.addLiquidity(10_000 ether, 20_000 ether); // price: 1 A = 2 B
        vm.stopPrank();
    }

    function test_priceAndQuote() public view {
        assertEq(pool.price0In1X18(), 2e18);
        uint256 out = pool.getAmountOut(address(a), 100 ether);
        // 100 A in after 0.3% fee = 99.7; out = 20000*99.7/(10000+99.7) ≈ 197.42 B
        assertGt(out, 197 ether);
        assertLt(out, 198 ether);
    }

    function test_swapMovesPrice() public {
        vm.prank(lp);
        uint256 out = pool.swap(address(a), 1_000 ether, 1, lp);
        assertGt(out, 0);
        assertLt(pool.price0In1X18(), 2e18); // selling A pushes its price down
    }

    function test_removeLiquidity() public {
        uint256 sharesBal = pool.shares(lp);
        vm.prank(lp);
        (uint256 a0, uint256 a1) = pool.removeLiquidity(sharesBal / 2);
        assertGt(a0, 0);
        assertGt(a1, 0);
    }

    function testFuzz_swapNeverExceedsReserves(uint256 amountIn) public {
        amountIn = bound(amountIn, 1, 100_000 ether);
        uint256 out = pool.getAmountOut(address(a), amountIn);
        assertLt(out, 20_000 ether);
    }
}
