"""Test suite cho scripts/measure_benchmark_capital.py — Brief đợt 254.

Kiểm chứng trên nến dựng tay (không đọc DB):
(a) lot=100 không bao giờ mua/bán lẻ lô (mọi lệnh có qty là bội số 100).
(b) NAV 50e6, giá 31.800 -> mua đúng 200 ccq.
(c) |chênh| < 100 -> không đặt lệnh xoay năm.
(d) r=0 và không có ETF -> NAV không đổi.
(e) Bất biến theo vốn khi lot=0 (50e6 và 100e6 cho cùng CAGR, MDD, tỷ trọng ETF).
"""

from __future__ import annotations

import math
from datetime import date, datetime

from scripts.measure_benchmark_capital import (
    simulate_benchmark,
    summarize_benchmark,
    verify_dot_165,
)
from trading.calendar_vn import TZ
from trading.models import Bar


def _make_bar(
    d: date,
    open_: float,
    close: float | None = None,
    symbol: str = "E1VFVN30",
) -> Bar:
    c = open_ if close is None else close
    ts = datetime(d.year, d.month, d.day, 0, 0, tzinfo=TZ)
    return Bar(
        symbol=symbol,
        ts=ts,
        open=open_,
        high=max(open_, c),
        low=min(open_, c),
        close=c,
        volume=10_000.0,
    )


def test_a_lot_100_never_trades_odd_lots():
    """(a) lot=100 không bao giờ mua/bán lẻ lô."""
    bars = [
        _make_bar(date(2024, 1, 2), 20_000.0, 20_500.0),
        _make_bar(date(2024, 12, 31), 20_500.0, 22_000.0),
        _make_bar(date(2025, 1, 2), 35_000.0, 35_000.0),  # giá tăng mạnh -> kích hoạt bán bớt
        _make_bar(date(2026, 1, 5), 10_000.0, 10_000.0),  # giá giảm mạnh -> kích hoạt mua thêm
    ]
    res = simulate_benchmark(bars, capital=50_000_000.0, lot=100, r=0.06, w=0.15)
    assert res.n_trades >= 2
    for t in res.trades:
        assert t.qty > 0
        assert t.qty == int(t.qty)
        assert int(t.qty) % 100 == 0


def test_b_nav_50m_price_31800_buys_exact_200_units():
    """(b) NAV 50e6, giá 31.800 -> floor(0.15 * 50e6 / 31800 / 100) * 100 = 200 ccq."""
    bars = [
        _make_bar(date(2026, 1, 5), 31_800.0, 31_800.0),
        _make_bar(date(2026, 1, 6), 31_800.0, 31_800.0),
    ]
    res = simulate_benchmark(bars, capital=50_000_000.0, lot=100, r=0.06, w=0.15)
    assert res.n_trades == 1
    first_trade = res.trades[0]
    assert first_trade.side == "BUY"
    assert first_trade.qty == 200.0
    assert math.isclose(first_trade.notional, 200.0 * 31_800.0, abs_tol=1e-6)


def test_c_annual_rebalance_skipped_when_diff_under_100():
    """(c) |chênh| < 100 -> không đặt lệnh xoay năm."""
    # Tại 50e6, giá 31.800 -> target ban đầu = 235.85 -> mua 200 ccq.
    # Sang đầu năm sau, giá = 30.000, r = 0 -> gross_open = 50M - 200*1800 = 49.64M
    # -> raw target = 0.15 * 49.64M / 30000 = 248.2 -> floor 100 = 200 -> diff = 0 (< 100) -> không đặt lệnh.
    bars = [
        _make_bar(date(2024, 1, 2), 31_800.0, 31_800.0),
        _make_bar(date(2024, 12, 31), 31_800.0, 30_000.0),
        _make_bar(date(2025, 1, 2), 30_000.0, 30_000.0),
        _make_bar(date(2025, 12, 31), 30_000.0, 30_000.0),
    ]
    res = simulate_benchmark(bars, capital=50_000_000.0, lot=100, r=0.0, w=0.15)
    assert res.n_trades == 1
    assert res.trades[0].day == date(2024, 1, 2)
    assert res.trades[0].qty == 200.0


def test_d_zero_rate_and_no_etf_keeps_nav_constant():
    """(d) r=0 và không có ETF -> NAV không đổi."""
    bars = [
        _make_bar(date(2024, 1, 2), 30_000.0, 31_000.0),
        _make_bar(date(2024, 6, 3), 35_000.0, 28_000.0),
        _make_bar(date(2025, 1, 2), 25_000.0, 26_000.0),
    ]
    # Trường hợp 1: w=0.0, r=0.0
    res_w0 = simulate_benchmark(bars, capital=50_000_000.0, lot=100, r=0.0, w=0.0)
    assert res_w0.n_trades == 0
    assert res_w0.total_cost == 0.0
    for eq in res_w0.equity_curve:
        assert math.isclose(eq, 50_000_000.0, rel_tol=0.0, abs_tol=1e-9)

    # Trường hợp 2: w=0.15 nhưng vốn quá nhỏ không đủ mua 1 lô 100 ccq (0.15 * 1M / 30k = 5 < 100)
    res_small = simulate_benchmark(bars, capital=1_000_000.0, lot=100, r=0.0, w=0.15)
    assert res_small.n_trades == 0
    assert res_small.total_cost == 0.0
    for eq in res_small.equity_curve:
        assert math.isclose(eq, 1_000_000.0, rel_tol=0.0, abs_tol=1e-9)


def test_e_lot_0_is_scale_invariant_between_50m_and_100m():
    """Khi lot=0, vốn 50M và 100M cho cùng CAGR, MDD và tỷ trọng ETF trung bình."""
    bars = [
        _make_bar(date(2024, 1, 2), 20_000.0, 20_500.0),
        _make_bar(date(2024, 6, 3), 22_000.0, 21_000.0),
        _make_bar(date(2025, 1, 2), 24_000.0, 23_500.0),
        _make_bar(date(2025, 12, 31), 25_000.0, 25_500.0),
    ]
    s50 = summarize_benchmark(simulate_benchmark(bars, capital=50_000_000.0, lot=0, r=0.06))
    s100 = summarize_benchmark(simulate_benchmark(bars, capital=100_000_000.0, lot=0, r=0.06))

    assert math.isclose(s50["cagr"], s100["cagr"], rel_tol=0.0, abs_tol=1e-12)
    assert math.isclose(s50["mdd"], s100["mdd"], rel_tol=0.0, abs_tol=1e-12)
    assert math.isclose(s50["avg_etf_weight"], s100["avg_etf_weight"], rel_tol=0.0, abs_tol=1e-12)
    assert math.isclose(s100["total_cost"], 2.0 * s50["total_cost"], rel_tol=1e-9, abs_tol=1e-6)


def test_verify_dot_165_fails_on_mismatched_series():
    """verify_dot_165 trả False khi chuỗi giá không khớp số Đợt 165."""
    flat_bars = [
        _make_bar(date(2017, 1, 3), 10_000.0, 10_000.0),
        _make_bar(date(2022, 12, 30), 10_000.0, 10_000.0),
    ]
    ok, msgs = verify_dot_165(flat_bars, flat_bars)
    assert ok is False
    assert any("KHONG KHOP" in m for m in msgs)
