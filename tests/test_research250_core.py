"""Synthetic unit tests for Brief 250: Opening Gap C_down / C_up (ATC entry at t)."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from scripts import research250_explore
from scripts.research191_data import StockDailyBar
from scripts.research245_core import SimulationResult245, Trade245
from scripts.research250_core import (
    IS_END_DATE,
    MIN_TURNOVER_250,
    N_TRIALS_250,
    SEED_250,
    GapEvent,
    build_sessions,
    detect_gap_events,
    detect_gap_events_with_stats,
    evaluate_is_gates_250,
    gap_threshold,
    is_close_at_ceiling,
    is_gap_threshold_met,
    is_open_not_at_limit,
    load_is_data,
    simulate_horizon_atc,
)
from scripts.research250_explore import DEFAULT_DATA_DIR, main, run_exploration
from trading.paper_broker import FEE_RATE, SELL_TAX_RATE, SLIPPAGE_BPS


def _make_weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _make_liquid_bars(
    symbol: str,
    dates: list[date],
    *,
    base_price: float = 10_000.0,
    volume: float = 200_000.0,
) -> list[StockDailyBar]:
    """Create flat liquid bars (10,000 * 200,000 = 2B VND/day >= 1B)."""
    return [
        StockDailyBar(
            symbol=symbol,
            date=d,
            open=base_price,
            high=base_price,
            low=base_price,
            close=base_price,
            volume=volume,
        )
        for d in dates
    ]


def _write_synthetic_dataset(
    root: Path,
    bars: list[StockDailyBar],
    exchanges: dict[str, str],
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    stocks_p = root / "stocks_daily.csv"
    with open(stocks_p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "date", "open", "high", "low", "close", "volume"])
        for b in bars:
            w.writerow([b.symbol, b.date.isoformat(), b.open, b.high, b.low, b.close, b.volume])

    exch_p = root / "exchanges.csv"
    with open(exch_p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "exchange"])
        for sym, ex in exchanges.items():
            w.writerow([sym, ex])

    sha = hashlib.sha256(stocks_p.read_bytes()).hexdigest()
    (root / "manifest.json").write_text(
        json.dumps({"stocks_daily.csv": {"sha256": sha}}),
        encoding="utf-8",
    )


def test_gap_threshold_and_open_limit_boundaries_all_exchanges() -> None:
    # HOSE 7%: thr = 0.04, open limit (-0.065, +0.065)
    # HNX 10%: thr = 0.10 * 4/7, open limit (-0.095, +0.095)
    # UPCOM 15%: thr = 0.15 * 4/7, open limit (-0.145, +0.145)
    for band in (0.07, 0.10, 0.15):
        thr = gap_threshold(band)
        assert thr == pytest.approx(band * 4.0 / 7.0, rel=1e-12)

        assert is_gap_threshold_met(-thr, band, "down")
        assert not is_gap_threshold_met(-thr + 1e-4, band, "down")
        assert is_gap_threshold_met(thr, band, "up")
        assert not is_gap_threshold_met(thr - 1e-4, band, "up")

        lo = -band + 0.005
        hi = band - 0.005
        assert not is_open_not_at_limit(lo, band)
        assert not is_open_not_at_limit(hi, band)
        assert is_open_not_at_limit(lo + 1e-4, band)
        assert is_open_not_at_limit(hi - 1e-4, band)

    dates = _make_weekdays(date(2022, 1, 3), 30)
    universe: dict[str, list[StockDailyBar]] = {}
    exchanges = {"H_HOSE": "HOSE", "H_HNX": "HNX", "H_UPC": "UPCOM"}
    for sym, exch in exchanges.items():
        bars = _make_liquid_bars(sym, dates, base_price=10_000.0, volume=200_000.0)
        band = {"HOSE": 0.07, "HNX": 0.10, "UPCOM": 0.15}[exch]
        thr = band * 4.0 / 7.0
        # Day 21: exact -thr -> IN; Day 23: exact -band + 0.005 -> OUT
        bars[21] = StockDailyBar(sym, dates[21], 10_000.0 * (1.0 - thr), 10_000.0, 9_000.0, 9_800.0, 200_000.0)
        bars[22] = StockDailyBar(sym, dates[22], 9_800.0, 10_000.0, 9_700.0, 10_000.0, 200_000.0)
        bars[23] = StockDailyBar(sym, dates[23], 10_000.0 * (1.0 - band + 0.005), 10_000.0, 9_000.0, 9_800.0, 200_000.0)
        # Day 25: exact +thr -> IN (up); Day 27: exact +band - 0.005 -> OUT (up)
        bars[24] = StockDailyBar(sym, dates[24], 9_800.0, 10_000.0, 9_700.0, 10_000.0, 200_000.0)
        bars[25] = StockDailyBar(sym, dates[25], 10_000.0 * (1.0 + thr), 10_700.0, 10_000.0, 10_100.0, 200_000.0)
        bars[26] = StockDailyBar(sym, dates[26], 10_100.0, 10_100.0, 10_000.0, 10_000.0, 200_000.0)
        bars[27] = StockDailyBar(sym, dates[27], 10_000.0 * (1.0 + band - 0.005), 10_700.0, 10_000.0, 10_100.0, 200_000.0)
        universe[sym] = bars

    down_evs = detect_gap_events(universe, exchanges, direction="down")
    up_evs = detect_gap_events(universe, exchanges, direction="up")
    assert {(e.symbol, e.event_date) for e in down_evs} == {
        (sym, dates[21]) for sym in exchanges
    }
    assert {(e.symbol, e.event_date) for e in up_evs} == {
        (sym, dates[25]) for sym in exchanges
    }


def test_non_consecutive_session_and_chain_start() -> None:
    dates = _make_weekdays(date(2022, 1, 3), 32)
    ref_bars = _make_liquid_bars("REF", dates, base_price=10_000.0, volume=200_000.0)

    # 1) Missing session t-1 (AAA halted on dates[21], gaps down on dates[22]) -> excluded
    aaa_full = _make_liquid_bars("AAA", dates, base_price=10_000.0, volume=200_000.0)
    aaa_full[22] = StockDailyBar("AAA", dates[22], 9_500.0, 9_800.0, 9_400.0, 9_700.0, 200_000.0)
    aaa_bars = [b for i, b in enumerate(aaa_full) if i != 21]

    # 2) Chain start: consecutive gaps (same-dir and opposite-dir) -> only first passes
    bbb = _make_liquid_bars("BBB", dates, base_price=10_000.0, volume=200_000.0)
    bbb[21] = StockDailyBar("BBB", dates[21], 9_500.0, 10_000.0, 9_400.0, 10_000.0, 200_000.0)
    bbb[22] = StockDailyBar("BBB", dates[22], 9_500.0, 10_000.0, 9_400.0, 10_000.0, 200_000.0)
    # Opposite-dir prior gap: Day 25 gap up (+5%), Day 26 gap down (-5%) -> |gap_{t-1}| >= thr
    bbb[25] = StockDailyBar("BBB", dates[25], 10_500.0, 10_550.0, 10_000.0, 10_000.0, 200_000.0)
    bbb[26] = StockDailyBar("BBB", dates[26], 9_500.0, 9_800.0, 9_400.0, 9_700.0, 200_000.0)

    universe = {"REF": ref_bars, "AAA": aaa_bars, "BBB": bbb}
    sessions = build_sessions(universe)
    evs, counts = detect_gap_events_with_stats(
        universe,
        {"REF": "HOSE", "AAA": "HOSE", "BBB": "HOSE"},
        direction="down",
        sessions=sessions,
    )
    assert [(e.symbol, e.event_date) for e in evs] == [("BBB", dates[21])]
    assert counts["excluded_non_consec"] == 1
    assert counts["excluded_not_chain_start"] == 2


def test_liquidity_t_minus_1_funds_pre_2017_and_is_loader() -> None:
    dates = _make_weekdays(date(2022, 1, 3), 26)
    # 1) Illiquid up to t-1 even with huge volume spike at t
    ill = _make_liquid_bars("ILL", dates, base_price=10_000.0, volume=50_000.0)
    ill[21] = StockDailyBar("ILL", dates[21], 9_500.0, 9_800.0, 9_400.0, 9_700.0, 5_000_000.0)

    # 2) Fund symbol excluded
    etf = _make_liquid_bars("E1VFVN30", dates, base_price=10_000.0, volume=200_000.0)
    etf[21] = StockDailyBar("E1VFVN30", dates[21], 9_500.0, 9_800.0, 9_400.0, 9_700.0, 200_000.0)

    evs, counts = detect_gap_events_with_stats(
        {"ILL": ill, "E1VFVN30": etf},
        {"ILL": "HOSE", "E1VFVN30": "HOSE"},
        direction="down",
    )
    assert evs == []
    assert counts["excluded_illiquid"] == 1
    assert counts["excluded_fund"] == 1

    # 3) Pre-2017 excluded while 2016 serves as liquidity/chain base
    d_2016 = _make_weekdays(date(2016, 11, 1), 30)
    d_2017 = _make_weekdays(date(2017, 1, 2), 10)
    all_dates = d_2016 + d_2017
    b16 = _make_liquid_bars("CCC", all_dates, base_price=10_000.0, volume=200_000.0)
    b16[22] = StockDailyBar("CCC", all_dates[22], 9_500.0, 9_800.0, 9_400.0, 10_000.0, 200_000.0)
    b16[35] = StockDailyBar("CCC", all_dates[35], 9_500.0, 9_800.0, 9_400.0, 9_700.0, 200_000.0)
    evs_17 = detect_gap_events({"CCC": b16}, {"CCC": "HOSE"}, direction="down")
    assert [e.event_date for e in evs_17] == [all_dates[35]]


def test_is_loader_rejects_dates_after_2022_12_30(tmp_path: Path) -> None:
    bars = [
        StockDailyBar("AAA", date(2022, 12, 30), 10.0, 10.0, 10.0, 10.0, 1000.0),
        StockDailyBar("AAA", date(2022, 12, 31), 10.0, 10.0, 10.0, 10.0, 1000.0),
    ]
    _write_synthetic_dataset(tmp_path, bars, {"AAA": "HOSE"})
    with pytest.raises(ValueError):
        load_is_data(tmp_path)


def test_excludes_245_e3_and_249_d1_and_close_ceiling_with_counts() -> None:
    dates = _make_weekdays(date(2022, 1, 3), 34)
    # C_up cases on HOSE:
    # Day 21: gap_up +5% AND closes locked at ceiling (10_700 == high) -> 245 E3 overlap
    # Day 23: gap_up +5% AND touches floor 9_300 then closes 10_050 -> 249 D1 overlap
    # Day 25: gap_up +5%, NOT locked (high=10_700, close=10_650 -> r_t=0.065 >= 0.065) -> close_ceiling
    # Day 27: gap_up +5%, close=10_649 (r_t=0.0649 < 0.065) -> VALID C_up event
    bars = _make_liquid_bars("AAA", dates, base_price=10_000.0, volume=200_000.0)
    bars[21] = StockDailyBar("AAA", dates[21], 10_500.0, 10_700.0, 10_400.0, 10_700.0, 200_000.0)
    bars[22] = StockDailyBar("AAA", dates[22], 10_700.0, 10_700.0, 10_000.0, 10_000.0, 200_000.0)
    bars[23] = StockDailyBar("AAA", dates[23], 10_500.0, 10_550.0, 9_300.0, 10_050.0, 200_000.0)
    bars[24] = StockDailyBar("AAA", dates[24], 10_050.0, 10_050.0, 10_000.0, 10_000.0, 200_000.0)
    bars[25] = StockDailyBar("AAA", dates[25], 10_500.0, 10_700.0, 10_400.0, 10_650.0, 200_000.0)
    bars[26] = StockDailyBar("AAA", dates[26], 10_650.0, 10_650.0, 10_000.0, 10_000.0, 200_000.0)
    bars[27] = StockDailyBar("AAA", dates[27], 10_500.0, 10_650.0, 10_400.0, 10_649.0, 200_000.0)

    assert is_close_at_ceiling(0.065, 0.07)
    assert not is_close_at_ceiling(0.0649, 0.07)

    evs, counts = detect_gap_events_with_stats({"AAA": bars}, {"AAA": "HOSE"}, direction="up")
    assert [e.event_date for e in evs] == [dates[27]]
    assert counts["candidates_chain_start"] == 4
    assert counts["excluded_245_e3"] == 1
    assert counts["excluded_249_d1"] == 1
    assert counts["excluded_close_ceiling"] == 1
    assert counts["final_events"] == 1

    # Also verify C_down + D1 overlap and C_down + close ceiling exclusion
    bbb = _make_liquid_bars("BBB", dates, base_price=10_000.0, volume=200_000.0)
    bbb[21] = StockDailyBar("BBB", dates[21], 9_500.0, 10_050.0, 9_300.0, 10_000.0, 200_000.0)
    bbb[23] = StockDailyBar("BBB", dates[23], 9_500.0, 10_700.0, 9_500.0, 10_660.0, 200_000.0)
    bbb[24] = StockDailyBar("BBB", dates[24], 10_660.0, 10_660.0, 10_000.0, 10_000.0, 200_000.0)
    bbb[25] = StockDailyBar("BBB", dates[25], 9_500.0, 9_800.0, 9_400.0, 9_700.0, 200_000.0)
    evs_dn, counts_dn = detect_gap_events_with_stats({"BBB": bbb}, {"BBB": "HOSE"}, direction="down")
    assert [e.event_date for e in evs_dn] == [dates[25]]
    assert counts_dn["excluded_249_d1"] == 1
    assert counts_dn["excluded_close_ceiling"] == 1


def test_simulate_horizon_atc_hand_calculated_entry_exit_holding_and_ew() -> None:
    dates = _make_weekdays(date(2022, 1, 3), 32)
    aaa = _make_liquid_bars("AAA", dates, base_price=10_000.0, volume=200_000.0)
    bbb = _make_liquid_bars("BBB", dates, base_price=10_000.0, volume=200_000.0)
    # Illiquid at t-1 (spiked at t=21 only) -> MUST be excluded from EW
    ill = _make_liquid_bars("ILL", dates, base_price=10_000.0, volume=50_000.0)
    ill[21] = StockDailyBar("ILL", dates[21], 10_000.0, 10_000.0, 10_000.0, 10_000.0, 5_000_000.0)
    ill[24] = StockDailyBar("ILL", dates[24], 15_000.0, 15_000.0, 15_000.0, 15_000.0, 50_000.0)
    # Fund symbol (liquid) -> MUST be excluded from EW
    etf = _make_liquid_bars("E1VFVN30", dates, base_price=10_000.0, volume=200_000.0)
    etf[24] = StockDailyBar("E1VFVN30", dates[24], 15_000.0, 15_000.0, 15_000.0, 15_000.0, 200_000.0)

    # Event at t = dates[21]: open=9_500, close_t=9_600 (ATC entry)
    aaa[21] = StockDailyBar("AAA", dates[21], 9_500.0, 9_700.0, 9_400.0, 9_600.0, 200_000.0)
    aaa[22] = StockDailyBar("AAA", dates[22], 9_650.0, 9_900.0, 9_600.0, 9_800.0, 200_000.0)  # t+1
    aaa[23] = StockDailyBar("AAA", dates[23], 9_850.0, 10_300.0, 9_800.0, 10_200.0, 200_000.0)  # t+2
    aaa[24] = StockDailyBar("AAA", dates[24], 10_200.0, 10_600.0, 10_150.0, 10_500.0, 200_000.0)  # t+3

    # EW universe at t=21..t+3 consists ONLY of AAA and BBB (liquid at t-1 = dates[20])
    # AAA close[21]=9600 -> close[24]=10500 (ret = 10500/9600 - 1 = 0.09375)
    # BBB close[21]=10000 -> close[24]=10300 (ret = 0.03)
    bbb[23] = StockDailyBar("BBB", dates[23], 10_000.0, 10_150.0, 10_000.0, 10_100.0, 200_000.0)
    bbb[24] = StockDailyBar("BBB", dates[24], 10_100.0, 10_350.0, 10_100.0, 10_300.0, 200_000.0)

    universe = {"AAA": aaa, "BBB": bbb, "ILL": ill, "E1VFVN30": etf}
    sessions = build_sessions(universe)
    ev1 = GapEvent("AAA", dates[21], "HOSE", "down", 0.07, 0.04, -0.05, -0.04, 9_500.0, 9_600.0)
    # Holding rule: ev_overlap at dates[24] (== exit_date) skipped; ev_after at dates[25] (> exit_date) enters
    ev_overlap = GapEvent("AAA", dates[24], "HOSE", "down", 0.07, 0.04, -0.05, -0.04, 10_200.0, 10_500.0)
    ev_after = GapEvent("AAA", dates[25], "HOSE", "down", 0.07, 0.04, -0.05, -0.04, 10_000.0, 10_000.0)

    sim = simulate_horizon_atc([ev1, ev_overlap, ev_after], universe, sessions, horizon=3)
    assert sim.skipped_holding == 1
    assert sim.skipped_missing_entry == 0
    assert sim.skipped_missing_exit == 0
    assert len(sim.trades) == 2

    tr = sim.trades[0]
    assert tr.event_date == dates[21]
    assert tr.entry_date == dates[21]
    assert tr.entry_open == 9_600.0
    assert tr.exit_date == dates[24]
    assert tr.exit_close == 10_500.0

    s_bps = SLIPPAGE_BPS / 10_000.0
    buy_f = 1.0 + FEE_RATE + s_bps
    sell_f = 1.0 - FEE_RATE - SELL_TAX_RATE - s_bps
    expected_r_net = (10_500.0 * sell_f) / (9_600.0 * buy_f) - 1.0
    expected_r_ew = (((10_500.0 / 9_600.0) - 1.0) + ((10_300.0 / 10_000.0) - 1.0)) / 2.0
    expected_x = expected_r_net - expected_r_ew
    assert tr.r_net == pytest.approx(expected_r_net, abs=1e-12)
    assert tr.r_ew == pytest.approx(expected_r_ew, abs=1e-12)
    assert tr.excess_x == pytest.approx(expected_x, abs=1e-12)

    # Fallback [t+2, t+H]: missing t+3 bar -> sells at t+2 (earliest sellable from t)
    aaa_no_t3 = [b for i, b in enumerate(aaa) if i != 24]
    uni_fb = {"AAA": aaa_no_t3, "BBB": bbb}
    sim_fb = simulate_horizon_atc([ev1], uni_fb, sessions, horizon=3)
    assert len(sim_fb.trades) == 1
    assert sim_fb.trades[0].exit_date == dates[23]
    assert sim_fb.trades[0].exit_close == 10_200.0
    fb_r_ew = (((10_200.0 / 9_600.0) - 1.0) + ((10_100.0 / 10_000.0) - 1.0)) / 2.0
    assert sim_fb.trades[0].r_ew == pytest.approx(fb_r_ew, abs=1e-12)

    # Missing both t+2 and t+3 (t+1 present) -> MUST NOT sell at t+1 -> skipped_missing_exit
    aaa_no_t2_t3 = [b for i, b in enumerate(aaa) if i not in (23, 24)]
    uni_miss = {"AAA": aaa_no_t2_t3, "BBB": bbb}
    sim_miss = simulate_horizon_atc([ev1], uni_miss, sessions, horizon=3)
    assert sim_miss.trades == []
    assert sim_miss.skipped_missing_exit == 1


def test_direction_n_trials_and_seeds() -> None:
    assert N_TRIALS_250 == {"down": 37, "up": 38}
    assert SEED_250 == {"down": 250, "up": 251}

    base_xs = {
        3: [0.010 + 0.005 * (i % 3) for i in range(20)],
        5: [0.025 + 0.004 * (i % 4) for i in range(20)],
        10: [0.008 + 0.006 * (i % 5) for i in range(20)],
    }
    sims_by_h: dict[int, SimulationResult245] = {}
    for h, xs in base_xs.items():
        trades = [
            Trade245(
                symbol="AAA",
                horizon=h,
                exchange="HOSE",
                event_date=date(2022, 1 + (i // 4), 3 + (i % 4) * 5),
                entry_date=date(2022, 1 + (i // 4), 3 + (i % 4) * 5),
                exit_date=date(2022, 1 + (i // 4), 8 + (i % 4) * 5),
                entry_open=10_000.0,
                exit_close=10_000.0 * (1.0 + x),
                r_net=x,
                r_ew=0.0,
                excess_x=x,
            )
            for i, x in enumerate(xs)
        ]
        sims_by_h[h] = SimulationResult245(
            horizon=h,
            trades=trades,
            skipped_missing_entry=0,
            skipped_missing_exit=0,
            skipped_holding=0,
        )

    gate_dn = evaluate_is_gates_250(sims_by_h, direction="down", n_boot=200)
    gate_up = evaluate_is_gates_250(sims_by_h, direction="up", n_boot=200)
    assert gate_dn["n_trials"] == 37
    assert gate_up["n_trials"] == 38
    assert gate_up["dsr"] < gate_dn["dsr"]


def test_unlock_guard_blocks_real_is_when_locked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert research250_explore.IS_UNLOCK == date(2026, 11, 29)
    monkeypatch.setattr(research250_explore, "IS_UNLOCK", None)
    with pytest.raises(RuntimeError, match="Refusing full IS profit run"):
        run_exploration(
            DEFAULT_DATA_DIR,
            tmp_path / "blocked_none",
            direction="down",
            events_only=False,
            today=date(2026, 12, 5),
        )

    monkeypatch.setattr(research250_explore, "IS_UNLOCK", date(2026, 12, 1))
    with pytest.raises(RuntimeError, match="Refusing full IS profit run"):
        run_exploration(
            DEFAULT_DATA_DIR,
            tmp_path / "blocked_early",
            direction="up",
            events_only=False,
            today=date(2026, 11, 29),
        )


def test_main_end_to_end_synthetic_both_directions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dates = _make_weekdays(date(2022, 1, 3), 120)
    aaa = _make_liquid_bars("AAA", dates, base_price=10_000.0, volume=200_000.0)
    bbb = _make_liquid_bars("BBB", dates, base_price=10_000.0, volume=200_000.0)
    for idx in (22, 44, 66, 88, 105):
        # C_down on AAA
        aaa[idx] = StockDailyBar("AAA", dates[idx], 9_500.0, 9_800.0, 9_400.0, 9_700.0, 200_000.0)
        aaa[idx + 1] = StockDailyBar("AAA", dates[idx + 1], 9_750.0, 10_050.0, 9_700.0, 10_000.0, 200_000.0)
        # C_up on BBB
        bbb[idx] = StockDailyBar("BBB", dates[idx], 10_500.0, 10_600.0, 10_200.0, 10_300.0, 200_000.0)
        bbb[idx + 1] = StockDailyBar("BBB", dates[idx + 1], 10_250.0, 10_300.0, 9_950.0, 10_000.0, 200_000.0)

    data_dir = tmp_path / "data"
    _write_synthetic_dataset(data_dir, aaa + bbb, {"AAA": "HOSE", "BBB": "HOSE"})
    monkeypatch.setattr(research250_explore, "DEFAULT_OUT_ROOT", tmp_path / "dot250")

    for direction, expected_trials in (("down", 37), ("up", 38)):
        out_dir = tmp_path / "dot250" / direction
        csv_path = out_dir / "events.csv"
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "research250_explore",
                "--direction",
                direction,
                "--data-dir",
                str(data_dir),
                "--events-only",
                "--events-csv",
                str(csv_path),
            ],
        )
        main()
        assert (out_dir / "events_summary.json").exists()
        assert csv_path.exists()
        ev_sum = json.loads((out_dir / "events_summary.json").read_text(encoding="utf-8"))
        assert ev_sum["direction"] == direction
        assert ev_sum["total_events"] == 5

        monkeypatch.setattr(
            sys,
            "argv",
            [
                "research250_explore",
                "--direction",
                direction,
                "--data-dir",
                str(data_dir),
                "--n-boot",
                "200",
            ],
        )
        main()
        assert (out_dir / "is_report.md").exists()
        assert (out_dir / "is_results.json").exists()
        res = json.loads((out_dir / "is_results.json").read_text(encoding="utf-8"))
        assert res["direction"] == direction
        assert res["gate_result"]["n_trials"] == expected_trials
        assert res["gate_result"]["pbo"] is not None
        assert set(res["gate_result"]["stats_by_h"].keys()) == {"3", "5", "10"}
        assert "no_2022_summary" in res
        assert MIN_TURNOVER_250 == 1_000_000_000.0
        assert IS_END_DATE == date(2022, 12, 30)
