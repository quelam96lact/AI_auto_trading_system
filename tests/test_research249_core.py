"""Synthetic unit tests for Brief 249: Intraday Floor-Touch Reversal (D1)."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from scripts import research249_explore
from scripts.research191_data import StockDailyBar
from scripts.research245_core import (
    SimulationResult245,
    Trade245,
    evaluate_is_gates,
)
from scripts.research249_core import (
    BOOT_SEED_249,
    DEFAULT_N_TRIALS_249,
    IS_END_DATE,
    MIN_TURNOVER_249,
    build_sessions,
    detect_d1_events,
    evaluate_is_gates_249,
    is_floor_touch,
    load_is_data,
)
from scripts.research249_explore import DEFAULT_DATA_DIR, main, run_exploration
from scripts.trial_ledger import PRIOR_NEGATIVE_FAMILIES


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


def test_floor_touch_band_boundaries_all_exchanges() -> None:
    # HOSE 7%: [-0.09, -0.065]
    assert is_floor_touch(-0.09, 0.07)
    assert is_floor_touch(-0.065, 0.07)
    assert not is_floor_touch(-0.0901, 0.07)
    assert not is_floor_touch(-0.0649, 0.07)

    # HNX 10%: [-0.12, -0.095]
    assert is_floor_touch(-0.12, 0.10)
    assert is_floor_touch(-0.095, 0.10)
    assert not is_floor_touch(-0.1201, 0.10)
    assert not is_floor_touch(-0.0949, 0.10)

    # UPCOM 15%: [-0.17, -0.145]
    assert is_floor_touch(-0.17, 0.15)
    assert is_floor_touch(-0.145, 0.15)
    assert not is_floor_touch(-0.1701, 0.15)
    assert not is_floor_touch(-0.1449, 0.15)


def test_recovery_close_equal_prev_is_event_and_below_prev_is_not() -> None:
    dates = _make_weekdays(date(2022, 1, 3), 26)
    bars = _make_liquid_bars("AAA", dates, base_price=10_000.0, volume=200_000.0)
    # Day 21: low = 9_300 (-7%), close = 10_000 (== close_{t-1}) -> IS event
    bars[21] = StockDailyBar("AAA", dates[21], 9_500.0, 10_100.0, 9_300.0, 10_000.0, 200_000.0)
    # Day 23: low = 9_300 (-7%), close = 9_990 (< close_{t-1}) -> NOT event
    bars[23] = StockDailyBar("AAA", dates[23], 9_500.0, 10_000.0, 9_300.0, 9_990.0, 200_000.0)

    events = detect_d1_events({"AAA": bars}, {"AAA": "HOSE"})
    assert [e.event_date for e in events] == [dates[21]]


def test_t_minus_1_is_symbol_prev_bar_across_exchange_holiday_or_halt() -> None:
    dates = _make_weekdays(date(2022, 1, 3), 28)
    hnx_bars = _make_liquid_bars("HNX1", dates, base_price=10_000.0, volume=200_000.0)
    hose_full = _make_liquid_bars("AAA", dates, base_price=10_000.0, volume=200_000.0)
    # AAA misses dates[21] (halt/holiday), touches floor on dates[22] vs dates[20] close (10_000)
    hose_full[22] = StockDailyBar("AAA", dates[22], 9_500.0, 10_100.0, 9_300.0, 10_050.0, 200_000.0)
    hose_bars = [b for i, b in enumerate(hose_full) if i != 21]

    universe = {"AAA": hose_bars, "HNX1": hnx_bars}
    sessions = build_sessions(universe)
    assert dates[21] in sessions
    events = detect_d1_events(universe, {"AAA": "HOSE", "HNX1": "HNX"}, sessions=sessions)
    assert [e.event_date for e in events] == [dates[22]]


def test_chain_start_liquidity_t_minus_1_funds_first_bar_and_pre_2017() -> None:
    # 1) Chain start: consecutive D1 bars -> only first in chain
    dates = _make_weekdays(date(2022, 1, 3), 26)
    bars = _make_liquid_bars("AAA", dates, base_price=10_000.0, volume=200_000.0)
    bars[21] = StockDailyBar("AAA", dates[21], 9_500.0, 10_100.0, 9_300.0, 10_000.0, 200_000.0)
    bars[22] = StockDailyBar("AAA", dates[22], 9_500.0, 10_100.0, 9_300.0, 10_000.0, 200_000.0)
    assert [e.event_date for e in detect_d1_events({"AAA": bars}, {"AAA": "HOSE"})] == [dates[21]]

    # 2) Liquidity uses up to t-1 only (spike at t does not qualify)
    illiq = _make_liquid_bars("ILL", dates, base_price=10_000.0, volume=50_000.0)
    illiq[21] = StockDailyBar("ILL", dates[21], 9_500.0, 10_100.0, 9_300.0, 10_000.0, 5_000_000.0)
    assert detect_d1_events({"ILL": illiq}, {"ILL": "HOSE"}) == []

    # 3) Excludes funds and first bar (i == 0)
    etf = _make_liquid_bars("E1VFVN30", dates, base_price=10_000.0, volume=200_000.0)
    etf[21] = StockDailyBar("E1VFVN30", dates[21], 9_500.0, 10_100.0, 9_300.0, 10_000.0, 200_000.0)
    assert detect_d1_events({"E1VFVN30": etf}, {"E1VFVN30": "HOSE"}) == []

    short_bars = [
        StockDailyBar("BBB", dates[0], 9_500.0, 10_100.0, 9_300.0, 10_000.0, 200_000.0),
    ]
    assert detect_d1_events({"BBB": short_bars}, {"BBB": "HOSE"}) == []

    # 4) Excludes events before 2017-01-01 while using 2016 as chain/liquidity base
    d_2016 = _make_weekdays(date(2016, 11, 1), 30)
    d_2017 = _make_weekdays(date(2017, 1, 2), 10)
    all_dates = d_2016 + d_2017
    b16 = _make_liquid_bars("CCC", all_dates, base_price=10_000.0, volume=200_000.0)
    b16[22] = StockDailyBar("CCC", all_dates[22], 9_500.0, 10_100.0, 9_300.0, 10_000.0, 200_000.0)
    b16[35] = StockDailyBar("CCC", all_dates[35], 9_500.0, 10_100.0, 9_300.0, 10_000.0, 200_000.0)
    evs = detect_d1_events({"CCC": b16}, {"CCC": "HOSE"})
    assert [e.event_date for e in evs] == [all_dates[35]]


def test_step_4b_excludes_245_e3_after_chain_start() -> None:
    """Floor touch + ceiling lock on same bar is excluded by Step 4b, but still counts for chain-start."""
    dates = _make_weekdays(date(2022, 1, 3), 26)
    bars = _make_liquid_bars("AAA", dates, base_price=10_000.0, volume=200_000.0)
    # Day 21: touches floor (9_300) AND closes locked at ceiling (10_700 == high) -> both D1 & E3
    bars[21] = StockDailyBar("AAA", dates[21], 9_300.0, 10_700.0, 9_300.0, 10_700.0, 200_000.0)
    # Day 22: touches floor vs 10_700 (9_951) and recovers to 10_700 -> D1, but t-1 (Day 21) was D1 so NOT chain-start!
    bars[22] = StockDailyBar("AAA", dates[22], 10_000.0, 10_750.0, 9_951.0, 10_700.0, 200_000.0)

    # Without 4b exclusion, Day 21 is detected (and blocks Day 22 as chain-start)
    evs_no_4b = detect_d1_events({"AAA": bars}, {"AAA": "HOSE"}, exclude_245=False)
    assert [e.event_date for e in evs_no_4b] == [dates[21]]

    # With 4b exclusion (default), Day 21 is excluded AND Day 22 stays excluded
    evs_4b = detect_d1_events({"AAA": bars}, {"AAA": "HOSE"}, exclude_245=True)
    assert evs_4b == []


def test_is_loader_rejects_dates_after_2022_12_30(tmp_path: Path) -> None:
    bars = [
        StockDailyBar("AAA", date(2022, 12, 30), 10.0, 10.0, 10.0, 10.0, 1000.0),
        StockDailyBar("AAA", date(2022, 12, 31), 10.0, 10.0, 10.0, 10.0, 1000.0),
    ]
    _write_synthetic_dataset(tmp_path, bars, {"AAA": "HOSE"})

    with pytest.raises(ValueError):
        load_is_data(tmp_path)

    with pytest.raises(ValueError, match="exceeds maximum allowed"):
        load_is_data(tmp_path, end=date(2023, 1, 2))


def test_unlock_guard_blocks_real_is_when_locked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Gia tri that: Lead dat 29/11 (chu du an doi moc); nhanh None van duoc kiem
    assert research249_explore.IS_UNLOCK == date(2026, 11, 29)
    monkeypatch.setattr(research249_explore, "IS_UNLOCK", None)
    with pytest.raises(RuntimeError, match="Refusing full IS profit run"):
        run_exploration(
            DEFAULT_DATA_DIR,
            tmp_path / "blocked_none",
            events_only=False,
            today=date(2026, 12, 5),
        )

    # Khi IS_UNLOCK = 29/11, ngay truoc moc van bi chan
    monkeypatch.setattr(research249_explore, "IS_UNLOCK", date(2026, 11, 29))
    with pytest.raises(RuntimeError, match="Refusing full IS profit run"):
        run_exploration(
            DEFAULT_DATA_DIR,
            tmp_path / "blocked_early",
            events_only=False,
            today=date(2026, 11, 28),
        )


def test_main_end_to_end_synthetic_produces_all_report_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dates = _make_weekdays(date(2022, 1, 3), 120)
    aaa = _make_liquid_bars("AAA", dates, base_price=10_000.0, volume=200_000.0)
    bbb = _make_liquid_bars("BBB", dates, base_price=10_000.0, volume=200_000.0)
    for idx in (22, 44, 66, 88, 105):
        aaa[idx] = StockDailyBar("AAA", dates[idx], 9_500.0, 10_100.0, 9_300.0, 10_050.0, 200_000.0)
        aaa[idx + 1] = StockDailyBar("AAA", dates[idx + 1], 10_100.0, 10_400.0, 10_050.0, 10_300.0, 200_000.0)
        for k in range(2, 11):
            if idx + k < len(aaa):
                aaa[idx + k] = StockDailyBar("AAA", dates[idx + k], 10_300.0, 10_500.0, 10_250.0, 10_400.0, 200_000.0)

    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _write_synthetic_dataset(data_dir, aaa + bbb, {"AAA": "HOSE", "BBB": "HOSE"})

    # 1) --events-only via main()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "research249_explore",
            "--data-dir",
            str(data_dir),
            "--out-dir",
            str(out_dir),
            "--events-only",
            "--events-csv",
            str(out_dir / "events.csv"),
        ],
    )
    main()
    assert (out_dir / "events_summary.json").exists()
    assert (out_dir / "events.csv").exists()
    ev_summary = json.loads((out_dir / "events_summary.json").read_text(encoding="utf-8"))
    assert ev_summary["total_events"] == 5

    # 2) Full synthetic run via main()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "research249_explore",
            "--data-dir",
            str(data_dir),
            "--out-dir",
            str(out_dir),
            "--n-boot",
            "200",
        ],
    )
    main()
    assert (out_dir / "is_report.md").exists()
    assert (out_dir / "is_results.json").exists()

    results = json.loads((out_dir / "is_results.json").read_text(encoding="utf-8"))
    gate = results["gate_result"]
    assert gate["n_trials"] == DEFAULT_N_TRIALS_249 == 36
    assert gate["pbo"] is not None
    assert set(gate["stats_by_h"].keys()) == {"3", "5", "10"}
    assert BOOT_SEED_249 == 249
    assert IS_END_DATE == date(2022, 12, 30)
    assert MIN_TURNOVER_249 == 1_000_000_000.0


def test_evaluate_is_gates_249_n_trials_override() -> None:
    """Explicit n_trials=37 matches 245 after ledger 34; n_trials=36 is pinned 249 default."""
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
                entry_date=date(2022, 1 + (i // 4), 4 + (i % 4) * 5),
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

    gate_245 = evaluate_is_gates(sims_by_h, n_boot=200, seed=BOOT_SEED_249)
    gate_36 = evaluate_is_gates_249(sims_by_h, n_boot=200, seed=BOOT_SEED_249, n_trials=36)
    n_ledger = 3 + PRIOR_NEGATIVE_FAMILIES  # 245 suy ra tu so ho da thu
    gate_ledger = evaluate_is_gates_249(sims_by_h, n_boot=200, seed=BOOT_SEED_249, n_trials=n_ledger)

    assert gate_245["n_trials"] == n_ledger
    assert gate_36["n_trials"] == 36

    assert gate_ledger["n_trials"] == n_ledger
    assert gate_ledger["dsr"] == pytest.approx(gate_245["dsr"], rel=1e-12)
    assert gate_ledger["is_pass"] == gate_245["is_pass"]
    assert gate_ledger["best_h"] == gate_245["best_h"]

    assert gate_ledger["dsr"] < gate_36["dsr"]
    assert gate_ledger["stats_by_h"] == gate_36["stats_by_h"]
    assert gate_ledger["best_h"] == gate_36["best_h"]
    assert gate_ledger["plateau_pass"] == gate_36["plateau_pass"]
    assert gate_ledger["pbo"] == gate_36["pbo"]
