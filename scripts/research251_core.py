"""Core logic for Brief 251: High Cash Dividend Yield Annual Rotation Portfolio (IS-only infra).

Implements:
- §1.3: Loader for rebalance_inputs.csv (with optional manifest.json sha256 check)
        and 12-month cash dividend sum helper over (r_minus - 365d, r_minus].
- §2.1-2.3: Annual rebalance dates (year-end 2016..2021, liquidate 2022-12-30),
        universe eligibility at r_minus (non-fund, bar at r_minus, >= 250 bars,
        is_liquid(M), present in rebalance_inputs.csv), and select_dy(r, N, M)
        ranking DY = cash_div_12m_vnd / raw_close_r_minus > 0 descending (A->Z tiebreak).
- §2.4: Monthly portfolio returns R_m from simulate_rotation daily_nav at month-ends,
        monthly Equal-Weighted benchmark EW_m from nearest preceding r's §2.2 universe
        (no fees, dropping stocks missing a bar in month m), and excess X_m = R_m - EW_m.
- §3: 3-month moving-block bootstrap (10,000, seed 251), 2D plateau check,
        4 IS gates (mean_X>0 & p<0.05, MDD <= 2/3 * 47.67%, CAGR >= 8.29%, avg_syms >= 0.8*N),
        PBO via trial_ledger, and DSR via research188_core.deflated_sharpe (n_trials = 42).
"""

from __future__ import annotations

import csv
import json
import random
from bisect import bisect_left
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from scripts.research188_core import deflated_sharpe
from scripts.research191_data import StockDailyBar, compute_file_sha256
from scripts.research191_exits import is_liquid
from scripts.research193_core import (
    calculate_rotation_metrics,
    get_rebalance_dates,
    is_ceiling_locked,
    simulate_rotation,
)
from scripts.research237_core import is_fund_symbol
from scripts.research245_core import IS_END_DATE, build_sessions, load_is_data
from scripts.trial_ledger import pbo_for_exploration

LONG_WINDOW = 250
IDEA_ID = "I1_DIVYIELD"
IS_FIRST_MONTH = (2016, 12)
IS_LAST_MONTH = (2022, 12)
REBALANCE_YEARS: tuple[int, ...] = (2016, 2017, 2018, 2019, 2020, 2021)
FINAL_YEAR = 2022

N_VALUES: tuple[int, ...] = (10, 20, 30)
M_VALUES: tuple[int, ...] = (1_000_000_000, 5_000_000_000)
GRID_251: dict[str, list[int]] = {
    "N": list(N_VALUES),
    "M": list(M_VALUES),
}

ETF_IS_CAGR = 0.0929
ETF_IS_MDD = 0.4767
MDD_CAP = (2.0 / 3.0) * ETF_IS_MDD
CAGR_FLOOR = ETF_IS_CAGR - 0.01  # 0.0829
BENCH_15_85_CAGR = 0.0704
BENCH_15_85_MDD = 0.0479
MIN_HOLD_RATIO = 0.8

BLOCK_MONTHS = 3
BOOT_N_251 = 10_000
SEED_251 = 251
N_TRIALS_251 = 42  # 6 configs + 36 prior negative families
DSR_THRESHOLD = 0.95
ALPHA_P = 0.05


@dataclass(frozen=True, slots=True)
class RebalanceInputRow:
    """One symbol's pre-computed raw price and 12m cash dividend row at rebalance date r."""

    r: date
    r_minus: date
    symbol: str
    raw_close_r_minus: float
    cash_div_12m_vnd: float
    n_div_events: int


def sum_cash_dividends_12m(
    events: Sequence[tuple[date, float]],
    r_minus: date,
) -> tuple[float, int]:
    """Sum vnd_per_share with exright_date in (r_minus - 365 days, r_minus]."""
    cutoff = r_minus - timedelta(days=365)
    total = 0.0
    count = 0
    for ex_date, vnd in events:
        if cutoff < ex_date <= r_minus and vnd > 0.0:
            total += float(vnd)
            count += 1
    return total, count


def compute_dy(cash_div_12m_vnd: float, raw_close_r_minus: float) -> float:
    """Compute trailing 12-month cash dividend yield DY = cash_div_12m_vnd / raw_close_r_minus."""
    if raw_close_r_minus <= 0.0 or cash_div_12m_vnd <= 0.0:
        return 0.0
    return float(cash_div_12m_vnd / raw_close_r_minus)


def load_rebalance_inputs(
    csv_path: Path | str,
    *,
    verify_manifest: bool = True,
) -> dict[date, dict[str, RebalanceInputRow]]:
    """Load rebalance_inputs.csv indexed by inputs_by_r[r_date][symbol]."""
    p = Path(csv_path)
    if not p.exists():
        raise FileNotFoundError(f"Missing rebalance_inputs.csv: {p}")

    manifest_p = p.parent / "manifest.json"
    if verify_manifest and manifest_p.exists():
        manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
        sha_map = manifest.get("sha256", {})
        expected_sha = sha_map.get(p.name)
        if expected_sha:
            actual_sha = compute_file_sha256(p)
            if actual_sha != expected_sha:
                raise ValueError(
                    f"Checksum mismatch for {p.name}: expected {expected_sha}, got {actual_sha}"
                )

    by_r: dict[date, dict[str, RebalanceInputRow]] = {}
    with open(p, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for raw_row in reader:
            r_d = date.fromisoformat(raw_row["r"].strip())
            r_m = date.fromisoformat(raw_row["r_minus"].strip())
            sym = raw_row["symbol"].strip().upper()
            raw_close = float(raw_row["raw_close_r_minus"])
            cash_div = float(raw_row["cash_div_12m_vnd"])
            n_ev = int(raw_row["n_div_events"])
            row = RebalanceInputRow(
                r=r_d,
                r_minus=r_m,
                symbol=sym,
                raw_close_r_minus=raw_close,
                cash_div_12m_vnd=cash_div,
                n_div_events=n_ev,
            )
            by_r.setdefault(r_d, {})[sym] = row
    return by_r


def _find_bar_index(b_list: list[StockDailyBar], target_date: date) -> int | None:
    idx = bisect_left(b_list, target_date, key=lambda b: b.date)
    if idx < len(b_list) and b_list[idx].date == target_date:
        return idx
    return None


def _get_r_minus(r: date, sessions: list[date]) -> date | None:
    idx = bisect_left(sessions, r)
    if idx >= len(sessions) or sessions[idx] != r or idx < 1:
        return None
    return sessions[idx - 1]


def get_monthly_dates(
    sessions: list[date],
    first_ym: tuple[int, int] = IS_FIRST_MONTH,
    last_ym: tuple[int, int] = IS_LAST_MONTH,
) -> list[date]:
    """Return month-end sessions L(M) within [first_ym, last_ym] inclusive."""
    all_l = get_rebalance_dates(sessions)
    return [d for d in all_l if first_ym <= (d.year, d.month) <= last_ym]


def get_annual_rebalance_dates(
    sessions: list[date],
    rebalance_years: tuple[int, ...] = REBALANCE_YEARS,
    final_year: int = FINAL_YEAR,
) -> list[date]:
    """Return year-end sessions for rebalance_years plus final_year liquidation date."""
    by_year: dict[int, date] = {}
    for d in get_rebalance_dates(sessions):
        if d.month == 12:
            by_year[d.year] = d
    # Fallback if final_year or a rebalance year ended earlier in synthetic data
    if not by_year:
        for d in sessions:
            by_year[d.year] = d
    else:
        for d in sessions:
            if d.year not in by_year or d > by_year[d.year]:
                by_year[d.year] = d

    target_years = list(rebalance_years) + [final_year]
    dates = [by_year[y] for y in target_years if y in by_year]
    return dates


def get_universe_at_r_251(
    r: date,
    sessions: list[date],
    bars_by_symbol: dict[str, list[StockDailyBar]],
    inputs_by_r: dict[date, dict[str, RebalanceInputRow]],
    min_turnover: float,
    long_window: int = LONG_WINDOW,
) -> list[str]:
    """Return A->Z sorted §2.2 universe symbols at annual rebalance date r.

    Eligibility at r_minus (session immediately preceding r on sessions):
    - Not a fund certificate (is_fund_symbol(sym) is False).
    - Has a bar at r_minus with >= long_window (250) bars up to r_minus (idx >= 249).
    - Passes is_liquid(bars, idx, min_turnover=min_turnover) at r_minus.
    - Present in rebalance_inputs.csv at r with raw_close_r_minus > 0.
    """
    r_minus = _get_r_minus(r, sessions)
    if r_minus is None:
        return []
    r_inputs = inputs_by_r.get(r, {})
    if not r_inputs:
        return []

    universe: list[str] = []
    min_idx = long_window - 1
    for sym, b_list in bars_by_symbol.items():
        if is_fund_symbol(sym):
            continue
        inp = r_inputs.get(sym)
        if inp is None or inp.raw_close_r_minus <= 0.0:
            continue
        t_idx = _find_bar_index(b_list, r_minus)
        if t_idx is None or t_idx < min_idx:
            continue
        if not is_liquid(b_list, t_idx, min_turnover=min_turnover):
            continue
        universe.append(sym)

    universe.sort()
    return universe


def select_dy(
    r: date,
    sessions: list[date],
    bars_by_symbol: dict[str, list[StockDailyBar]],
    inputs_by_r: dict[date, dict[str, RebalanceInputRow]],
    n_stocks: int,
    min_turnover: float,
    long_window: int = LONG_WINDOW,
) -> list[str]:
    """Select top N symbols by highest DY = cash_div_12m_vnd / raw_close_r_minus (§2.3).

    Excludes DY <= 0; breaks ties A->Z; returns fewer than N if eligible < N.
    """
    if n_stocks <= 0:
        return []
    universe = get_universe_at_r_251(
        r=r,
        sessions=sessions,
        bars_by_symbol=bars_by_symbol,
        inputs_by_r=inputs_by_r,
        min_turnover=min_turnover,
        long_window=long_window,
    )
    r_inputs = inputs_by_r.get(r, {})
    scored: list[tuple[float, str]] = []
    for sym in universe:
        inp = r_inputs[sym]
        dy = compute_dy(inp.cash_div_12m_vnd, inp.raw_close_r_minus)
        if dy <= 0.0:
            continue
        scored.append((dy, sym))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [sym for _dy, sym in scored[:n_stocks]]


def compute_monthly_returns_from_nav(
    daily_nav: dict[date, float],
    monthly_dates: list[date],
) -> list[float]:
    """Compute monthly returns R_m = daily_nav[L(m)] / daily_nav[L(m-1)] - 1 (§2.4)."""
    if len(monthly_dates) < 2:
        return []
    rets: list[float] = []
    for idx in range(1, len(monthly_dates)):
        prev_d = monthly_dates[idx - 1]
        curr_d = monthly_dates[idx]
        prev_nav = daily_nav.get(prev_d, 0.0)
        curr_nav = daily_nav.get(curr_d, 0.0)
        r_m = (curr_nav / prev_nav) - 1.0 if prev_nav > 0.0 else 0.0
        rets.append(float(r_m))
    return rets


def compute_monthly_ew_251(
    monthly_dates: list[date],
    annual_rebal_dates: list[date],
    bars_by_symbol: dict[str, list[StockDailyBar]],
    sessions: list[date],
    inputs_by_r: dict[date, dict[str, RebalanceInputRow]],
    min_turnover: float,
    long_window: int = LONG_WINDOW,
) -> list[float]:
    """Compute monthly EW benchmark (§2.4).

    For month m from L(m-1) to L(m), uses the §2.2 universe at the most recent
    annual rebalance date r <= L(m-1). Average gross close(L(m)) / close(L(m-1)) - 1
    over symbols having valid bars on both L(m-1) and L(m); drops symbols missing
    mid-year bars in that month.
    """
    if len(monthly_dates) < 2 or not annual_rebal_dates:
        return []

    trade_rebal_dates = sorted(annual_rebal_dates)
    univ_cache: dict[date, list[str]] = {}
    sym_date_bar: dict[str, dict[date, StockDailyBar]] = {
        sym: {b.date: b for b in b_list} for sym, b_list in bars_by_symbol.items()
    }

    ew_rets: list[float] = []
    for idx in range(1, len(monthly_dates)):
        prev_d = monthly_dates[idx - 1]
        curr_d = monthly_dates[idx]
        # Latest annual rebalance date r <= prev_d
        r_idx = bisect_left(trade_rebal_dates, prev_d)
        if r_idx < len(trade_rebal_dates) and trade_rebal_dates[r_idx] == prev_d:
            nearest_r = trade_rebal_dates[r_idx]
        elif r_idx > 0:
            nearest_r = trade_rebal_dates[r_idx - 1]
        else:
            ew_rets.append(0.0)
            continue

        if nearest_r not in univ_cache:
            univ_cache[nearest_r] = get_universe_at_r_251(
                r=nearest_r,
                sessions=sessions,
                bars_by_symbol=bars_by_symbol,
                inputs_by_r=inputs_by_r,
                min_turnover=min_turnover,
                long_window=long_window,
            )

        stock_rets: list[float] = []
        for sym in univ_cache[nearest_r]:
            d_map = sym_date_bar.get(sym, {})
            b_prev = d_map.get(prev_d)
            b_curr = d_map.get(curr_d)
            if (
                b_prev is None
                or b_curr is None
                or b_prev.close <= 0.0
                or b_curr.close <= 0.0
            ):
                continue
            stock_rets.append((b_curr.close / b_prev.close) - 1.0)

        ew_m = float(np.mean(stock_rets)) if stock_rets else 0.0
        ew_rets.append(ew_m)

    return ew_rets


def block_bootstrap_p(
    series: Sequence[float],
    *,
    block_size: int = BLOCK_MONTHS,
    n_boot: int = BOOT_N_251,
    seed: int = SEED_251,
) -> float:
    """One-sided moving-block bootstrap p-value: fraction of sample means <= 0."""
    n = len(series)
    if n == 0:
        return 1.0
    arr = list(series)
    eff_block = max(1, min(block_size, n))
    starts = list(range(max(1, n - eff_block + 1)))
    rng = random.Random(seed)

    le_zero = 0
    for _ in range(n_boot):
        sample: list[float] = []
        while len(sample) < n:
            s0 = rng.choice(starts)
            sample.extend(arr[s0 : s0 + eff_block])
        if (sum(sample[:n]) / n) <= 0.0:
            le_zero += 1
    return le_zero / n_boot


def config_key(n_stocks: int, min_turnover: float) -> str:
    """Canonical config key like 'N10_M1B' or 'N20_M5B'."""
    billions = round(min_turnover / 1_000_000_000)
    return f"N{int(n_stocks)}_M{billions}B"


def get_grid_neighbors_251(
    params: dict[str, int],
    grid: dict[str, list[int]] = GRID_251,
) -> list[dict[str, int]]:
    """Return +/- 1 step neighbors along N and M on the 2D grid."""
    neighbors: list[dict[str, int]] = []
    for axis, values in grid.items():
        idx = values.index(int(params[axis]))
        if idx > 0:
            nb = dict(params)
            nb[axis] = values[idx - 1]
            neighbors.append(nb)
        if idx < len(values) - 1:
            nb = dict(params)
            nb[axis] = values[idx + 1]
            neighbors.append(nb)
    return neighbors


def check_plateau_251(
    best_entry: dict[str, Any],
    all_entries: list[dict[str, Any]],
    grid: dict[str, list[int]] = GRID_251,
) -> tuple[bool, list[str]]:
    """Verify §3.2 2D plateau: all +/-1 neighbors have mean_X > 0 and sharpe_X >= 0.5 * peak."""
    by_key = {(int(e["params"]["N"]), int(e["params"]["M"])): e for e in all_entries}
    best_sharpe = float(best_entry["metrics"]["sharpe_X"])
    best_mean = float(best_entry["metrics"]["mean_X"])
    fail_reasons: list[str] = []

    if best_mean <= 0.0 or best_sharpe <= 0.0:
        fail_reasons.append(
            f"best {best_entry['params']}: mean_X={best_mean*100:.2f}%, sharpe_X={best_sharpe:.4f} <= 0"
        )

    target_sharpe = 0.5 * best_sharpe
    for nb in get_grid_neighbors_251(best_entry["params"], grid):
        nb_entry = by_key.get((int(nb["N"]), int(nb["M"])))
        if nb_entry is None:
            fail_reasons.append(f"{nb}: missing config result")
            continue
        m = nb_entry["metrics"]
        if m["mean_X"] <= 0.0 or m["sharpe_X"] < target_sharpe:
            fail_reasons.append(
                f"{nb}: mean_X={m['mean_X']*100:.2f}%, sharpe_X={m['sharpe_X']:.4f} "
                f"(need mean_X > 0 and sharpe_X >= {target_sharpe:.4f})"
            )
    return (len(fail_reasons) == 0), fail_reasons


def check_is_gates_251(
    metrics: dict[str, Any],
    avg_syms_held: float,
    n_stocks: int,
    *,
    mdd_cap: float = MDD_CAP,
    cagr_floor: float = CAGR_FLOOR,
    alpha_p: float = ALPHA_P,
    min_hold_ratio: float = MIN_HOLD_RATIO,
) -> tuple[bool, list[str]]:
    """Verify the 4 IS portfolio gates in §3.3."""
    fail_reasons: list[str] = []
    mean_x = float(metrics["mean_X"])
    p_val = float(metrics["p"])
    mdd = float(metrics["mdd"])
    cagr = float(metrics["cagr"])
    min_syms = min_hold_ratio * n_stocks

    if not (mean_x > 0.0 and p_val < alpha_p):
        fail_reasons.append(
            f"mean_X={mean_x*100:.2f}%, p={p_val:.4f} (need mean_X > 0 and p < {alpha_p})"
        )
    if mdd > mdd_cap:
        fail_reasons.append(f"MDD={mdd*100:.2f}% > {mdd_cap*100:.2f}% (2/3 ETF MDD)")
    if cagr < cagr_floor:
        fail_reasons.append(
            f"CAGR={cagr*100:.2f}% < {cagr_floor*100:.2f}% (ETF CAGR - 1pp)"
        )
    if avg_syms_held < min_syms:
        fail_reasons.append(f"avg_syms_held={avg_syms_held:.2f} < {min_syms:.2f}")

    return (len(fail_reasons) == 0), fail_reasons


def compute_dsr_251(
    sharpe_x: float,
    n_months: int,
    skew: float,
    kurt: float,
    grid_sharpes: Sequence[float],
    n_trials: int = N_TRIALS_251,
) -> float:
    """Compute DSR using research188_core.deflated_sharpe with n_trials = 42 (§3.4)."""
    sr_trials_var = (
        float(np.var(list(grid_sharpes), ddof=1)) if len(grid_sharpes) > 1 else 0.0
    )
    return deflated_sharpe(
        sr=sharpe_x,
        n_obs=n_months,
        skew=skew,
        kurt=kurt,
        n_trials=n_trials,
        sr_trials_var=sr_trials_var,
    )


def summarize_by_year_and_no_2022(
    month_dates: Sequence[date],
    monthly_r: Sequence[float],
    monthly_ew: Sequence[float],
    x_series: Sequence[float],
) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    """Descriptive per-year and ex-2022 monthly summary (§3.1)."""
    by_yr: dict[int, list[tuple[float, float, float]]] = {}
    for d, r_m, ew_m, x_m in zip(month_dates, monthly_r, monthly_ew, x_series, strict=True):
        by_yr.setdefault(d.year, []).append((r_m, ew_m, x_m))

    def _agg(rows: list[tuple[float, float, float]]) -> dict[str, Any]:
        if not rows:
            return {
                "n": 0,
                "return_R": 0.0,
                "return_EW": 0.0,
                "mean_X": 0.0,
                "sharpe_X": 0.0,
            }
        rs = [t[0] for t in rows]
        ews = [t[1] for t in rows]
        xs = np.asarray([t[2] for t in rows], dtype=float)
        mean_x = float(np.mean(xs))
        std_x = float(np.std(xs, ddof=1)) if len(xs) > 1 else 0.0
        sharpe_x = (mean_x / std_x) if std_x > 0.0 else 0.0
        comp_r = float(np.prod([1.0 + v for v in rs]) - 1.0)
        comp_ew = float(np.prod([1.0 + v for v in ews]) - 1.0)
        return {
            "n": len(rows),
            "return_R": comp_r,
            "return_EW": comp_ew,
            "mean_X": mean_x,
            "sharpe_X": sharpe_x,
        }

    year_summary = {yr: _agg(rows) for yr, rows in sorted(by_yr.items())}
    no_2022_rows = [
        row for yr, rows in sorted(by_yr.items()) if yr != 2022 for row in rows
    ]
    return year_summary, _agg(no_2022_rows)


def evaluate_is_251(
    bars_by_symbol: dict[str, list[StockDailyBar]],
    exchanges: dict[str, str],
    sessions: list[date],
    inputs_by_r: dict[date, dict[str, RebalanceInputRow]],
    *,
    n_boot: int = BOOT_N_251,
    seed: int = SEED_251,
    n_trials: int = N_TRIALS_251,
    grid: dict[str, list[int]] = GRID_251,
    rebalance_years: tuple[int, ...] = REBALANCE_YEARS,
    final_year: int = FINAL_YEAR,
    first_ym: tuple[int, int] = IS_FIRST_MONTH,
    last_ym: tuple[int, int] = IS_LAST_MONTH,
    select_symbols_fn: Callable[..., list[str]] = select_dy,
) -> dict[str, Any]:
    """Run full §2-§3 evaluation across the 6-config grid."""
    annual_dates = get_annual_rebalance_dates(
        sessions, rebalance_years=rebalance_years, final_year=final_year
    )
    monthly_dates = get_monthly_dates(sessions, first_ym=first_ym, last_ym=last_ym)
    if len(annual_dates) < 2 or len(monthly_dates) < 2:
        raise ValueError(
            f"Insufficient annual ({len(annual_dates)}) or monthly ({len(monthly_dates)}) dates"
        )

    ew_by_m: dict[int, list[float]] = {}
    configs: list[dict[str, Any]] = []
    selections_by_cfg: dict[str, dict[str, Any]] = {}

    for n_stocks in grid["N"]:
        for m_turn in grid["M"]:
            if m_turn not in ew_by_m:
                ew_by_m[m_turn] = compute_monthly_ew_251(
                    monthly_dates=monthly_dates,
                    annual_rebal_dates=annual_dates[:-1],
                    bars_by_symbol=bars_by_symbol,
                    sessions=sessions,
                    inputs_by_r=inputs_by_r,
                    min_turnover=m_turn,
                )
            monthly_ew = ew_by_m[m_turn]

            selected_record: dict[str, list[dict[str, Any]]] = {}

            def _make_select(
                n_val: int = n_stocks,
                m_val: int = m_turn,
                rec: dict[str, list[dict[str, Any]]] = selected_record,
            ) -> Callable[[date], list[str]]:
                def _sel(r_date: date) -> list[str]:
                    syms = select_symbols_fn(
                        r=r_date,
                        sessions=sessions,
                        bars_by_symbol=bars_by_symbol,
                        inputs_by_r=inputs_by_r,
                        n_stocks=n_val,
                        min_turnover=m_val,
                    )
                    rec[r_date.isoformat()] = [
                        {"rank": i + 1, "symbol": s} for i, s in enumerate(syms)
                    ]
                    return syms

                return _sel

            sim = simulate_rotation(
                rebalance_dates=annual_dates,
                bars_by_symbol=bars_by_symbol,
                sessions=sessions,
                exchanges=exchanges,
                idea_type=IDEA_ID,
                lookback=LONG_WINDOW,
                n_stocks=n_stocks,
                min_turnover=m_turn,
                select_fn=_make_select(),
            )

            monthly_r = compute_monthly_returns_from_nav(sim["daily_nav"], monthly_dates)
            metrics = calculate_rotation_metrics(
                monthly_r=monthly_r,
                monthly_ew=monthly_ew,
                rebalance_dates=monthly_dates,
                portfolio_metrics=sim,
                seed=seed,
            )
            metrics["p"] = block_bootstrap_p(
                metrics["x_series"],
                block_size=BLOCK_MONTHS,
                n_boot=n_boot,
                seed=seed,
            )

            by_year, no_2022 = summarize_by_year_and_no_2022(
                monthly_dates[1:], monthly_r, monthly_ew, metrics["x_series"]
            )
            key = config_key(n_stocks, m_turn)
            cfg_entry = {
                "key": key,
                "params": {"N": n_stocks, "M": m_turn},
                "metrics": metrics,
                "sim": {
                    "cagr": float(sim["cagr"]),
                    "mdd": float(sim["mdd"]),
                    "calmar": float(sim["calmar"]),
                    "final_nav": float(sim["final_nav"]),
                    "total_fees": float(sim["total_fees"]),
                    "annual_fee_pct": float(sim["annual_fee_pct"]),
                    "mean_turnover": float(sim["mean_turnover"]),
                    "avg_syms_held": float(sim["avg_syms_held"]),
                },
                "by_year": by_year,
                "no_2022": no_2022,
            }
            configs.append(cfg_entry)
            selections_by_cfg[key] = {
                "N": n_stocks,
                "M": m_turn,
                "selections": selected_record,
            }

    best = max(configs, key=lambda c: c["metrics"]["sharpe_X"])
    plateau_pass, plateau_reasons = check_plateau_251(best, configs, grid)
    gates_pass, gate_reasons = check_is_gates_251(
        best["metrics"],
        best["sim"]["avg_syms_held"],
        int(best["params"]["N"]),
    )

    grid_sharpes = [float(c["metrics"]["sharpe_X"]) for c in configs]
    dsr_val = compute_dsr_251(
        sharpe_x=float(best["metrics"]["sharpe_X"]),
        n_months=int(best["metrics"]["n"]),
        skew=float(best["metrics"]["skew"]),
        kurt=float(best["metrics"]["kurt"]),
        grid_sharpes=grid_sharpes,
        n_trials=n_trials,
    )
    dsr_pass = dsr_val >= DSR_THRESHOLD

    x_mat = np.column_stack(
        [np.asarray(c["metrics"]["x_series"], dtype=float) for c in configs]
    )
    pbo_val: float | None = (
        pbo_for_exploration(x_mat) if x_mat.shape[0] >= 4 and x_mat.shape[1] >= 2 else None
    )

    is_pass = plateau_pass and gates_pass and dsr_pass
    return {
        "annual_rebalance_dates": [d.isoformat() for d in annual_dates[:-1]],
        "liquidation_date": annual_dates[-1].isoformat(),
        "n_months": len(monthly_dates) - 1,
        "configs": configs,
        "best_key": best["key"],
        "best_params": best["params"],
        "plateau_pass": plateau_pass,
        "plateau_reasons": plateau_reasons,
        "gates_pass": gates_pass,
        "gate_reasons": gate_reasons,
        "n_trials": n_trials,
        "dsr": dsr_val,
        "dsr_pass": dsr_pass,
        "pbo": pbo_val,
        "is_pass": is_pass,
        "selections": {
            "rebalance_dates": [d.isoformat() for d in annual_dates[:-1]],
            "configs": selections_by_cfg,
        },
    }


__all__ = [
    "ALPHA_P",
    "BENCH_15_85_CAGR",
    "BENCH_15_85_MDD",
    "BLOCK_MONTHS",
    "BOOT_N_251",
    "CAGR_FLOOR",
    "DSR_THRESHOLD",
    "ETF_IS_CAGR",
    "ETF_IS_MDD",
    "FINAL_YEAR",
    "GRID_251",
    "IDEA_ID",
    "IS_END_DATE",
    "IS_FIRST_MONTH",
    "IS_LAST_MONTH",
    "LONG_WINDOW",
    "MDD_CAP",
    "MIN_HOLD_RATIO",
    "M_VALUES",
    "N_TRIALS_251",
    "N_VALUES",
    "REBALANCE_YEARS",
    "SEED_251",
    "RebalanceInputRow",
    "block_bootstrap_p",
    "build_sessions",
    "check_is_gates_251",
    "check_plateau_251",
    "compute_dsr_251",
    "compute_dy",
    "compute_monthly_ew_251",
    "compute_monthly_returns_from_nav",
    "config_key",
    "evaluate_is_251",
    "get_annual_rebalance_dates",
    "get_grid_neighbors_251",
    "get_monthly_dates",
    "get_universe_at_r_251",
    "is_ceiling_locked",
    "load_is_data",
    "load_rebalance_inputs",
    "select_dy",
    "sum_cash_dividends_12m",
    "summarize_by_year_and_no_2022",
]
