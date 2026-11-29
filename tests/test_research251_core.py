"""Synthetic unit and mutation tests for Brief 251: High Cash Dividend Yield Rotation."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from scripts import research251_explore
from scripts.research188_core import deflated_sharpe
from scripts.research191_data import StockDailyBar
from scripts.research193_core import get_rebalance_dates, simulate_rotation
from scripts.research251_core import (
    CAGR_FLOOR,
    MDD_CAP,
    N_TRIALS_251,
    RebalanceInputRow,
    block_bootstrap_p,
    check_is_gates_251,
    check_plateau_251,
    compute_dsr_251,
    compute_monthly_ew_251,
    compute_monthly_returns_from_nav,
    evaluate_is_251,
    get_universe_at_r_251,
    load_rebalance_inputs,
    select_dy,
    sum_cash_dividends_12m,
)
from scripts.research251_explore import DEFAULT_DATA_DIR, main, run_exploration
from trading.paper_broker import FEE_RATE, SELL_TAX_RATE, SLIPPAGE_BPS


def _make_weekdays(start: date, end: date) -> list[date]:
    days: list[date] = []
    cur = start
    while cur <= end:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _make_bars(
    sym: str,
    dates: list[date],
    *,
    close_fn: Any = None,
    vol_fn: Any = None,
    default_close: float = 10_000.0,
    default_vol: float = 200_000.0,
) -> list[StockDailyBar]:
    """Create daily bars (default 10,000 * 200,000 = 2B VND/day)."""
    bars: list[StockDailyBar] = []
    for i, d in enumerate(dates):
        px = float(close_fn(i, d)) if close_fn else default_close
        vol = float(vol_fn(i, d)) if vol_fn else default_vol
        bars.append(
            StockDailyBar(
                symbol=sym,
                date=d,
                open=px,
                high=px,
                low=px,
                close=px,
                volume=vol,
            )
        )
    return bars


def _write_synthetic_is_and_inputs(
    data_dir: Path,
    inputs_path: Path,
    bars: list[StockDailyBar],
    exchanges: dict[str, str],
    sessions: list[date],
    rebal_rows: list[RebalanceInputRow],
) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    stocks_p = data_dir / "stocks_daily.csv.gz"
    with gzip.open(stocks_p, "wt", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "date", "open", "high", "low", "close", "volume"])
        for b in bars:
            w.writerow([b.symbol, b.date.isoformat(), b.open, b.high, b.low, b.close, b.volume])

    exch_p = data_dir / "exchanges.csv"
    with open(exch_p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "exchange"])
        for sym, ex in exchanges.items():
            w.writerow([sym, ex])

    sess_p = data_dir / "sessions.csv"
    with open(sess_p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date"])
        for s in sessions:
            w.writerow([s.isoformat()])

    manifest = {
        "files": {
            "stocks_daily.csv.gz": {"sha256": hashlib.sha256(stocks_p.read_bytes()).hexdigest()},
            "sessions.csv": {"sha256": hashlib.sha256(sess_p.read_bytes()).hexdigest()},
        }
    }
    (data_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    inputs_path.parent.mkdir(parents=True, exist_ok=True)
    with open(inputs_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["r", "r_minus", "symbol", "raw_close_r_minus", "cash_div_12m_vnd", "n_div_events"])
        for row in rebal_rows:
            w.writerow([
                row.r.isoformat(),
                row.r_minus.isoformat(),
                row.symbol,
                f"{row.raw_close_r_minus:.4f}",
                f"{row.cash_div_12m_vnd:.4f}",
                row.n_div_events,
            ])
    inp_manifest = {
        "sha256": {
            inputs_path.name: hashlib.sha256(inputs_path.read_bytes()).hexdigest(),
        }
    }
    (inputs_path.parent / "manifest.json").write_text(
        json.dumps(inp_manifest), encoding="utf-8"
    )


def test_sum_cash_dividends_12m_window_boundaries() -> None:
    r_minus = date(2020, 12, 30)
    events = [
        (r_minus - timedelta(days=365), 10_000.0),  # exact lower bound: EXCLUDED
        (r_minus - timedelta(days=364), 1_000.0),   # inside: INCLUDED
        (r_minus, 500.0),                           # exact upper bound: INCLUDED
        (r_minus + timedelta(days=1), 9_000.0),     # at r (after r_minus): EXCLUDED
    ]
    total, count = sum_cash_dividends_12m(events, r_minus)
    assert total == 1_500.0
    assert count == 2


def test_mutation_dy_and_universe_evaluated_at_r_minus_not_r() -> None:
    """Mutation: evaluating liquidity/250 bars at r instead of r^- fails this test."""
    sessions = _make_weekdays(date(2016, 1, 4), date(2016, 12, 30))
    assert len(sessions) >= 255
    r = sessions[-1]       # 2016-12-30
    r_minus = sessions[-2] # 2016-12-29

    # AAA has >= 250 bars and 2B turnover up to r_minus
    aaa = _make_bars("AAA", sessions, default_close=10_000.0, default_vol=200_000.0)
    # BBB has >= 250 bars up to r_minus, illiquid up to r_minus, spikes ONLY on r
    bbb = _make_bars(
        "BBB",
        sessions,
        default_close=10_000.0,
        vol_fn=lambda i, d: 5_000_000.0 if d == r else 10_000.0,
    )
    # CCC only reaches 250 bars AT r (249 bars up to r_minus)
    ccc = _make_bars("CCC", sessions[len(sessions) - 250 :], default_close=10_000.0, default_vol=200_000.0)

    inputs_by_r = {
        r: {
            "AAA": RebalanceInputRow(r, r_minus, "AAA", 10_000.0, 500.0, 1),
            "BBB": RebalanceInputRow(r, r_minus, "BBB", 10_000.0, 5_000.0, 1),
            "CCC": RebalanceInputRow(r, r_minus, "CCC", 10_000.0, 5_000.0, 1),
        }
    }
    picked = select_dy(
        r=r,
        sessions=sessions,
        bars_by_symbol={"AAA": aaa, "BBB": bbb, "CCC": ccc},
        inputs_by_r=inputs_by_r,
        n_stocks=3,
        min_turnover=1_000_000_000.0,
    )
    assert picked == ["AAA"]


def test_mutation_uses_raw_close_not_adjusted_close() -> None:
    """Mutation: using adjusted close from bars_by_symbol swaps AAA and BBB ranking."""
    sessions = _make_weekdays(date(2016, 1, 4), date(2016, 12, 30))
    r = sessions[-1]
    r_minus = sessions[-2]

    # Adjusted close makes BBB look cheaper (10k vs 50k), while raw_close_r_minus
    # makes AAA cheaper (10k vs 50k) so AAA has 5x higher DY.
    aaa = _make_bars("AAA", sessions, default_close=50_000.0, default_vol=200_000.0)
    bbb = _make_bars("BBB", sessions, default_close=10_000.0, default_vol=200_000.0)
    inputs_by_r = {
        r: {
            "AAA": RebalanceInputRow(r, r_minus, "AAA", 10_000.0, 1_000.0, 1),  # DY=0.10
            "BBB": RebalanceInputRow(r, r_minus, "BBB", 50_000.0, 1_000.0, 1),  # DY=0.02
        }
    }
    picked = select_dy(
        r=r,
        sessions=sessions,
        bars_by_symbol={"AAA": aaa, "BBB": bbb},
        inputs_by_r=inputs_by_r,
        n_stocks=1,
        min_turnover=1_000_000_000.0,
    )
    assert picked == ["AAA"]


def test_mutation_keeps_highest_dy_excludes_zero_and_tiebreaks_az() -> None:
    """Mutation: sorting lowest DY or keeping DY=0 fails this test."""
    sessions = _make_weekdays(date(2016, 1, 4), date(2016, 12, 30))
    r = sessions[-1]
    r_minus = sessions[-2]
    bars = {
        sym: _make_bars(sym, sessions)
        for sym in ("HI", "MID_B", "MID_A", "ZERO", "E1VFVN30", "FUEVFVND")
    }
    inputs_by_r = {
        r: {
            "HI": RebalanceInputRow(r, r_minus, "HI", 10_000.0, 1_500.0, 1),       # 0.15
            "MID_B": RebalanceInputRow(r, r_minus, "MID_B", 10_000.0, 800.0, 1),   # 0.08
            "MID_A": RebalanceInputRow(r, r_minus, "MID_A", 10_000.0, 800.0, 1),   # 0.08
            "ZERO": RebalanceInputRow(r, r_minus, "ZERO", 10_000.0, 0.0, 0),       # 0 -> excluded
            "E1VFVN30": RebalanceInputRow(r, r_minus, "E1VFVN30", 10_000.0, 5_000.0, 1),
            "FUEVFVND": RebalanceInputRow(r, r_minus, "FUEVFVND", 10_000.0, 5_000.0, 1),
        }
    }
    univ = get_universe_at_r_251(r, sessions, bars, inputs_by_r, min_turnover=1_000_000_000.0)
    assert univ == ["HI", "MID_A", "MID_B", "ZERO"]

    picked_3 = select_dy(r, sessions, bars, inputs_by_r, n_stocks=3, min_turnover=1_000_000_000.0)
    assert picked_3 == ["HI", "MID_A", "MID_B"]

    # Even with n_stocks=10, DY=0 and funds are excluded
    picked_10 = select_dy(r, sessions, bars, inputs_by_r, n_stocks=10, min_turnover=1_000_000_000.0)
    assert picked_10 == ["HI", "MID_A", "MID_B"]


def test_mutation_shortfall_holds_cash_at_zero_return() -> None:
    """Mutation: allocating 100% instead of 1/N when eligible < N fails hand-calc NAV."""
    sessions = _make_weekdays(date(2016, 1, 4), date(2017, 12, 29))
    r_2016 = max(d for d in sessions if d.year == 2016)
    r_2017 = max(d for d in sessions if d.year == 2017)
    r_minus_2016 = sessions[sessions.index(r_2016) - 1]

    # Only 1 eligible stock AAA; price stays 10k in 2016, rises to 20k on r_2017
    aaa = _make_bars(
        "AAA",
        sessions,
        close_fn=lambda _i, d: 20_000.0 if d >= r_2017 else 10_000.0,
    )
    inputs_by_r = {
        r_2016: {"AAA": RebalanceInputRow(r_2016, r_minus_2016, "AAA", 10_000.0, 1_000.0, 1)}
    }

    n_stocks = 10
    init_cap = 100_000_000.0
    sim = simulate_rotation(
        rebalance_dates=[r_2016, r_2017],
        bars_by_symbol={"AAA": aaa},
        sessions=sessions,
        exchanges={"AAA": "HOSE"},
        idea_type="I1_DIVYIELD",
        lookback=250,
        n_stocks=n_stocks,
        initial_capital=init_cap,
        min_turnover=1_000_000_000.0,
        select_fn=lambda r: select_dy(r, sessions, {"AAA": aaa}, inputs_by_r, n_stocks, 1_000_000_000.0),
    )

    s_bps = SLIPPAGE_BPS / 10_000.0
    buy_fee = FEE_RATE + s_bps
    sell_fee = FEE_RATE + SELL_TAX_RATE + s_bps
    alloc = init_cap / n_stocks  # 10% allocated, 90% cash at 0%
    shares = alloc / 10_000.0
    cash_after_buy = init_cap - alloc * (1.0 + buy_fee)
    expected_final_nav = cash_after_buy + shares * 20_000.0 * (1.0 - sell_fee)

    assert sim["final_nav"] == pytest.approx(expected_final_nav, rel=1e-12)
    assert sim["avg_syms_held"] == 1.0


def test_monthly_returns_ew_and_excess_hand_calculated() -> None:
    """Compare R_m, EW_m (with mid-year missing bar exclusion), and X_m vs hand calc."""
    sessions = _make_weekdays(date(2016, 1, 4), date(2017, 3, 31))
    monthly_l = get_rebalance_dates(sessions)
    l_1612 = next(d for d in monthly_l if (d.year, d.month) == (2016, 12))
    l_1701 = next(d for d in monthly_l if (d.year, d.month) == (2017, 1))
    l_1702 = next(d for d in monthly_l if (d.year, d.month) == (2017, 2))
    l_1703 = next(d for d in monthly_l if (d.year, d.month) == (2017, 3))
    r_minus_1612 = sessions[sessions.index(l_1612) - 1]

    def _px_aaa(_i: int, d: date) -> float:
        if d >= l_1703:
            return 12_100.0
        if d >= l_1702:
            return 11_000.0
        if d >= l_1701:
            return 10_500.0
        return 10_000.0

    def _px_bbb(_i: int, d: date) -> float:
        if d >= l_1703:
            return 10_400.0
        if d >= l_1702:
            return 10_200.0
        if d >= l_1701:
            return 10_000.0
        return 10_000.0

    aaa = _make_bars("AAA", sessions, close_fn=_px_aaa)
    bbb = _make_bars("BBB", sessions, close_fn=_px_bbb)
    # CCC misses l_1702 -> excluded from EW in 02/2017 and 03/2017, included in 01/2017
    ccc_all = _make_bars("CCC", sessions, close_fn=lambda _i, d: 10_200.0 if d >= l_1701 else 10_000.0)
    ccc = [b for b in ccc_all if b.date != l_1702]

    bars = {"AAA": aaa, "BBB": bbb, "CCC": ccc}
    inputs_by_r = {
        l_1612: {
            "AAA": RebalanceInputRow(l_1612, r_minus_1612, "AAA", 10_000.0, 2_000.0, 1),
            "BBB": RebalanceInputRow(l_1612, r_minus_1612, "BBB", 10_000.0, 500.0, 1),
            "CCC": RebalanceInputRow(l_1612, r_minus_1612, "CCC", 10_000.0, 0.0, 0),
        }
    }

    init_cap = 100_000_000.0
    sim = simulate_rotation(
        rebalance_dates=[l_1612, l_1703],
        bars_by_symbol=bars,
        sessions=sessions,
        exchanges={"AAA": "HOSE", "BBB": "HOSE", "CCC": "HOSE"},
        idea_type="I1_DIVYIELD",
        lookback=250,
        n_stocks=1,
        initial_capital=init_cap,
        min_turnover=1_000_000_000.0,
        select_fn=lambda r: select_dy(r, sessions, bars, inputs_by_r, 1, 1_000_000_000.0),
    )

    m_dates = [l_1612, l_1701, l_1702, l_1703]
    r_m = compute_monthly_returns_from_nav(sim["daily_nav"], m_dates)
    ew_m = compute_monthly_ew_251(
        monthly_dates=m_dates,
        annual_rebal_dates=[l_1612],
        bars_by_symbol=bars,
        sessions=sessions,
        inputs_by_r=inputs_by_r,
        min_turnover=1_000_000_000.0,
    )
    x_m = [r - ew for r, ew in zip(r_m, ew_m, strict=True)]

    s_bps = SLIPPAGE_BPS / 10_000.0
    buy_f = 1.0 + FEE_RATE + s_bps
    sell_f = 1.0 - FEE_RATE - SELL_TAX_RATE - s_bps
    nav0 = init_cap * (1.0 - (buy_f - 1.0))  # 100% AAA at 10_000 -> cash = 100M - 100M*(1+buy_fee)? Wait:
    # simulate_rotation: max_val_by_cash = cash / (1 + buy_fee) => nav_post = shares * 10000 = init_cap / (1 + buy_fee)
    nav0 = init_cap / buy_f
    shares = nav0 / 10_000.0
    nav1 = shares * 10_500.0
    nav2 = shares * 11_000.0
    nav3 = shares * 12_100.0 * sell_f
    exp_r_m = [nav1 / nav0 - 1.0, nav2 / nav1 - 1.0, nav3 / nav2 - 1.0]
    exp_ew_m = [
        (0.05 + 0.0 + 0.02) / 3.0,          # 01/2017: AAA, BBB, CCC
        ((11_000 / 10_500 - 1.0) + 0.02) / 2.0,  # 02/2017: CCC missing l_1702 -> dropped
        ((12_100 / 11_000 - 1.0) + (10_400 / 10_200 - 1.0)) / 2.0,  # 03/2017: CCC missing l_1702 -> dropped
    ]
    exp_x_m = [er - ee for er, ee in zip(exp_r_m, exp_ew_m, strict=True)]

    assert r_m == pytest.approx(exp_r_m, abs=1e-12)
    assert ew_m == pytest.approx(exp_ew_m, abs=1e-12)
    assert x_m == pytest.approx(exp_x_m, abs=1e-12)


def test_is_gates_2d_plateau_and_dsr_42() -> None:
    # 1) 4 gates
    ok_metrics = {"mean_X": 0.01, "p": 0.02, "mdd": MDD_CAP - 0.01, "cagr": CAGR_FLOOR + 0.01}
    passed, reasons = check_is_gates_251(ok_metrics, avg_syms_held=8.0, n_stocks=10)
    assert passed and reasons == []

    for bad_patch, avg_held in (
        ({"mean_X": 0.0}, 8.0),
        ({"p": 0.05}, 8.0),
        ({"mdd": MDD_CAP + 0.001}, 8.0),
        ({"cagr": CAGR_FLOOR - 0.001}, 8.0),
        ({}, 7.9),
    ):
        m = {**ok_metrics, **bad_patch}
        p_flag, _ = check_is_gates_251(m, avg_syms_held=avg_held, n_stocks=10)
        assert not p_flag

    # 2) 2D plateau across N and M
    def _entry(n: int, m: int, mean_x: float, sharpe: float) -> dict[str, Any]:
        return {"params": {"N": n, "M": m}, "metrics": {"mean_X": mean_x, "sharpe_X": sharpe}}

    all_ok = [
        _entry(10, 1_000_000_000, 0.01, 0.30),
        _entry(20, 1_000_000_000, 0.02, 0.50),  # peak: neighbors (10,1B), (30,1B), (20,5B)
        _entry(30, 1_000_000_000, 0.01, 0.26),
        _entry(10, 5_000_000_000, 0.01, 0.10),
        _entry(20, 5_000_000_000, 0.01, 0.26),
        _entry(30, 5_000_000_000, 0.01, 0.10),
    ]
    pl_ok, _ = check_plateau_251(all_ok[1], all_ok)
    assert pl_ok

    # Break M-neighbor (20, 5B) -> plateau fails
    bad_m = list(all_ok)
    bad_m[4] = _entry(20, 5_000_000_000, 0.01, 0.24)
    pl_bad_m, _ = check_plateau_251(bad_m[1], bad_m)
    assert not pl_bad_m

    # Break N-neighbor (10, 1B) with negative mean_X -> plateau fails
    bad_n = list(all_ok)
    bad_n[0] = _entry(10, 1_000_000_000, -0.001, 0.30)
    pl_bad_n, _ = check_plateau_251(bad_n[1], bad_n)
    assert not pl_bad_n

    # 3) DSR with n_trials=42 matches research188_core.deflated_sharpe
    assert N_TRIALS_251 == 42
    sharpes = [0.30, 0.50, 0.26, 0.10, 0.26, 0.10]
    dsr_251 = compute_dsr_251(0.50, 72, 0.1, 3.2, sharpes)
    ref_dsr = deflated_sharpe(
        sr=0.50,
        n_obs=72,
        skew=0.1,
        kurt=3.2,
        n_trials=42,
        sr_trials_var=float(np.var(sharpes, ddof=1)),
    )
    assert dsr_251 == pytest.approx(ref_dsr, rel=1e-12)
    assert dsr_251 < deflated_sharpe(0.50, 72, 0.1, 3.2, 36, float(np.var(sharpes, ddof=1)))

    # 4) 3-month block bootstrap deterministic check
    assert block_bootstrap_p([0.02] * 24, n_boot=500, seed=251) == 0.0
    assert block_bootstrap_p([-0.02] * 24, n_boot=500, seed=251) == 1.0


def test_unlock_guard_blocks_real_is_when_locked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert research251_explore.IS_UNLOCK == date(2026, 11, 29)
    monkeypatch.setattr(research251_explore, "IS_UNLOCK", None)
    with pytest.raises(RuntimeError, match="Refusing full IS profit run"):
        run_exploration(
            DEFAULT_DATA_DIR,
            research251_explore.DEFAULT_INPUTS_PATH,
            tmp_path / "blocked_none",
            selections_only=False,
            today=date(2026, 12, 5),
        )

    monkeypatch.setattr(research251_explore, "IS_UNLOCK", date(2026, 12, 1))
    with pytest.raises(RuntimeError, match="Refusing full IS profit run"):
        run_exploration(
            DEFAULT_DATA_DIR,
            research251_explore.DEFAULT_INPUTS_PATH,
            tmp_path / "blocked_early",
            selections_only=False,
            today=date(2026, 11, 29),
        )


def test_main_end_to_end_synthetic_selections_only_and_full_run(tmp_path: Path) -> None:
    sessions = _make_weekdays(date(2016, 1, 4), date(2022, 12, 30))
    year_ends = {y: max(d for d in sessions if d.year == y) for y in range(2016, 2023)}
    rebal_map = {
        year_ends[y]: sessions[sessions.index(year_ends[y]) - 1]
        for y in range(2016, 2022)
    }

    bars_all: list[StockDailyBar] = []
    rebal_rows: list[RebalanceInputRow] = []
    exchanges: dict[str, str] = {}
    for idx in range(1, 16):
        sym = f"S{idx:02d}"
        exchanges[sym] = "HOSE"
        # High turnover (>= 5B/day for S01..S12, 2B/day for S13..S15)
        vol = 600_000.0 if idx <= 12 else 200_000.0
        bars_all.extend(
            _make_bars(
                sym,
                sessions,
                close_fn=lambda i, _d, k=idx: 10_000.0 * (1.0 + 0.0005 * (i % 20) + 0.002 * k),
                default_vol=vol,
            )
        )
        for r_d, rm_d in rebal_map.items():
            rebal_rows.append(
                RebalanceInputRow(r_d, rm_d, sym, 10_000.0, float(100 * idx), 1)
            )

    data_dir = tmp_path / "is"
    inputs_path = tmp_path / "rebalance_inputs.csv"
    _write_synthetic_is_and_inputs(data_dir, inputs_path, bars_all, exchanges, sessions, rebal_rows)
    loaded = load_rebalance_inputs(inputs_path, verify_manifest=True)
    assert len(loaded) == 6

    # 1) --selections-only via main()
    sel_out = tmp_path / "out_sel"
    main(["--data-dir", str(data_dir), "--inputs-path", str(inputs_path), "--out-dir", str(sel_out), "--selections-only"])
    assert (sel_out / "selections.json").exists()
    assert not (sel_out / "is_report.md").exists()
    assert not (sel_out / "is_results.json").exists()
    sel_json = json.loads((sel_out / "selections.json").read_text(encoding="utf-8"))
    assert len(sel_json["rebalance_dates"]) == 6
    assert len(sel_json["configs"]) == 6
    first_cfg = next(iter(sel_json["configs"].values()))
    first_list = next(iter(first_cfg["selections"].values()))
    assert set(first_list[0].keys()) == {"rank", "symbol"}

    # 2) Full synthetic run via main() across all 72 months
    full_out = tmp_path / "out_full"
    main(["--data-dir", str(data_dir), "--inputs-path", str(inputs_path), "--out-dir", str(full_out), "--n-boot", "200"])
    assert (full_out / "selections.json").exists()
    assert (full_out / "is_report.md").exists()
    assert (full_out / "is_results.json").exists()
    res = json.loads((full_out / "is_results.json").read_text(encoding="utf-8"))
    assert res["n_months"] == 72
    assert res["n_trials"] == 42
    assert len(res["configs"]) == 6
    assert res["pbo"] is not None
    report_txt = (full_out / "is_report.md").read_text(encoding="utf-8")
    assert "IS bỏ năm 2022" in report_txt
    assert "N10_M1B" in report_txt
    assert callable(evaluate_is_251)
