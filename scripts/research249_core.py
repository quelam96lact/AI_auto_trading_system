"""Core logic for Brief 249: Intraday Floor-Touch Reversal (D1) — IS-only infra.

Implements:
- §2: D1 event detection (intraday floor-touch -band - 0.02 <= l_t <= -band + 0.005,
      recovery close_t >= close_{t-1} and r_t <= band + 0.02, first in chain,
      exclude fund certificates, skip first bar, GTGD20 up to t-1 >= 1B VND,
      IS window >= 2017-01-01, and Step 4b exclusion of Dot 245 E3 events).
- §3-§4: Reuses load_is_data, build_sessions, simulate_horizon, and evaluate_is_gates
      from scripts.research245_core by import (no copy/modification of 245),
      with seed 249 and explicit n_trials = 3 + PRIOR_NEGATIVE_FAMILIES + 1 (36).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
from scipy.stats import kurtosis, skew

from scripts.overfit_core import deflated_sharpe
from scripts.research191_data import StockDailyBar
from scripts.research191_exits import is_liquid
from scripts.research237_core import is_fund_symbol
from scripts.research245_core import (
    BOOT_N,
    DSR_THRESHOLD,
    HOLDING_HORIZONS,
    HOLM_ALPHA,
    IS_END_DATE,
    IS_EVENT_START_DATE,
    MIN_IS_TRADES,
    MIN_TURNOVER_245,
    SimulationResult245,
    build_sessions,
    detect_ceiling_events,
    evaluate_is_gates,
    load_is_data,
    simulate_horizon,
)
from scripts.trial_ledger import PRIOR_NEGATIVE_FAMILIES
from trading.stock_study import limit_rate

MIN_TURNOVER_249 = MIN_TURNOVER_245
FLOOR_LOWER_TOL = 0.02
FLOOR_UPPER_TOL = 0.005
RECOVERY_UPPER_TOL = 0.02
BOOT_SEED_249 = 249
# Explicit n_trials = 3 horizons + PRIOR_NEGATIVE_FAMILIES (32) + 1 (Dot 245);
# Lead will confirm final value after Dot 245 IS conclusion.
DEFAULT_N_TRIALS_249 = len(HOLDING_HORIZONS) + PRIOR_NEGATIVE_FAMILIES + 1
_FLOAT_EPS = 1e-12


@dataclass(slots=True)
class FloorTouchEvent:
    """Detected D1 event carrying symbol, event_date, exchange for simulate_horizon."""

    symbol: str
    event_date: date
    exchange: str
    band: float
    l_t: float
    r_t: float
    low_t: float
    close_t: float


def is_floor_touch(l_t: float, band: float) -> bool:
    """Return True if l_t = low_t / close_{t-1} - 1 is in [-band - 0.02, -band + 0.005]."""
    return (-band - FLOOR_LOWER_TOL - _FLOAT_EPS) <= l_t <= (
        -band + FLOOR_UPPER_TOL + _FLOAT_EPS
    )


def is_d1_bar(bar: StockDailyBar, prev_bar: StockDailyBar, band: float) -> bool:
    """Return True if `bar` satisfies D1 floor-touch + recovery vs `prev_bar`."""
    if prev_bar.close <= 0.0 or bar.close <= 0.0 or bar.low <= 0.0:
        return False
    l_t = (bar.low / prev_bar.close) - 1.0
    if not is_floor_touch(l_t, band):
        return False
    r_t = (bar.close / prev_bar.close) - 1.0
    return bar.close >= prev_bar.close and r_t <= (band + RECOVERY_UPPER_TOL + _FLOAT_EPS)


def detect_d1_events(
    bars_by_symbol: dict[str, list[StockDailyBar]],
    exchanges: dict[str, str],
    sessions: list[date] | None = None,
    min_turnover: float = MIN_TURNOVER_249,
    start_date: date | None = IS_EVENT_START_DATE,
    exclude_245: bool = True,
) -> list[FloorTouchEvent]:
    """Detect D1 intraday floor-touch reversal events (§2) across the universe.

    Criteria at bar i (date t) for symbol m:
    - Not a fund certificate (is_fund_symbol(m) is False).
    - Not the symbol's first bar in the dataset (i >= 1).
    - Event date t >= start_date (default 2017-01-01 for IS window).
    - t-1 is the symbol's immediately preceding bar (bars[i - 1]), independent of
      market-wide sessions.
    - Floor touch: -band - 0.02 <= low_t / close_{t-1} - 1 <= -band + 0.005.
    - Recovery: close_t >= close_{t-1} and r_t <= band + 0.02.
    - Liquidity: 20-session avg turnover (close * volume) up to t-1 >= min_turnover.
    - First in chain: symbol's preceding bar t-1 did NOT satisfy D1 (vs bars[i - 2]).
    - Step 4b (when exclude_245=True): exclude (m, t) that are also Dot 245 E3 events
      via research245_core.detect_ceiling_events, applied after chain-start.
    """
    candidates: list[FloorTouchEvent] = []
    for sym, bars in bars_by_symbol.items():
        if is_fund_symbol(sym):
            continue
        exch = exchanges.get(sym, "")
        band = limit_rate(exch)

        for i, bar in enumerate(bars):
            if i == 0:
                continue
            if start_date is not None and bar.date < start_date:
                continue

            prev_bar = bars[i - 1]
            if not is_d1_bar(bar, prev_bar, band):
                continue

            if not is_liquid(bars, i - 1, min_turnover=min_turnover):
                continue

            # First in chain: symbol's immediately preceding bar (i - 1) must not satisfy D1
            if i >= 2 and is_d1_bar(prev_bar, bars[i - 2], band):
                continue

            l_t = (bar.low / prev_bar.close) - 1.0
            r_t = (bar.close / prev_bar.close) - 1.0
            candidates.append(
                FloorTouchEvent(
                    symbol=sym,
                    event_date=bar.date,
                    exchange=exch or "UNKNOWN",
                    band=band,
                    l_t=l_t,
                    r_t=r_t,
                    low_t=bar.low,
                    close_t=bar.close,
                )
            )

    if exclude_245:
        ce_events = detect_ceiling_events(
            bars_by_symbol=bars_by_symbol,
            exchanges=exchanges,
            sessions=sessions,
            min_turnover=min_turnover,
            start_date=start_date,
        )
        ce_keys = {(ev.symbol, ev.event_date) for ev in ce_events}
        events = [ev for ev in candidates if (ev.symbol, ev.event_date) not in ce_keys]
    else:
        events = candidates

    events.sort(key=lambda e: (e.event_date, e.symbol))
    return events


def evaluate_is_gates_249(
    sims_by_h: dict[int, SimulationResult245],
    n_boot: int = BOOT_N,
    seed: int = BOOT_SEED_249,
    n_trials: int = DEFAULT_N_TRIALS_249,
) -> dict[str, Any]:
    """Evaluate §4 IS gates by delegating to research245_core.evaluate_is_gates
    and applying the explicit n_trials for DSR.
    """
    gate = evaluate_is_gates(sims_by_h, n_boot=n_boot, seed=seed)

    stats_by_h = gate["stats_by_h"]
    best_h = gate["best_h"]
    best_stats = stats_by_h[best_h]

    best_xs = np.asarray(
        [t.excess_x for t in sims_by_h[best_h].trades], dtype=float
    )
    n_obs = len(best_xs)
    if n_obs > 2 and float(np.std(best_xs, ddof=1)) > 0.0:
        sr_skew = float(skew(best_xs, bias=False))
        sr_kurt = float(kurtosis(best_xs, fisher=False, bias=False))
    else:
        sr_skew = 0.0
        sr_kurt = 3.0

    sharpes = [stats_by_h[h]["sharpe_x"] for h in HOLDING_HORIZONS]
    sr_trials_var = float(np.var(sharpes, ddof=1)) if len(sharpes) > 1 else 0.0
    dsr_val = deflated_sharpe(
        sr=best_stats["sharpe_x"],
        n_obs=n_obs,
        skew=sr_skew,
        kurt=sr_kurt,
        n_trials=n_trials,
        sr_trials_var=sr_trials_var,
    )

    is_pass = (
        best_stats["n"] >= MIN_IS_TRADES
        and best_stats["mean_x"] > 0.0
        and best_stats["p_holm"] < HOLM_ALPHA
        and gate["plateau_pass"]
        and dsr_val >= DSR_THRESHOLD
    )

    gate["n_trials"] = n_trials
    gate["dsr"] = dsr_val
    gate["is_pass"] = is_pass
    return gate


__all__ = [
    "BOOT_N",
    "BOOT_SEED_249",
    "DEFAULT_N_TRIALS_249",
    "DSR_THRESHOLD",
    "HOLDING_HORIZONS",
    "HOLM_ALPHA",
    "IS_END_DATE",
    "IS_EVENT_START_DATE",
    "MIN_IS_TRADES",
    "MIN_TURNOVER_249",
    "FloorTouchEvent",
    "SimulationResult245",
    "build_sessions",
    "detect_d1_events",
    "evaluate_is_gates_249",
    "is_d1_bar",
    "is_floor_touch",
    "load_is_data",
    "simulate_horizon",
]
