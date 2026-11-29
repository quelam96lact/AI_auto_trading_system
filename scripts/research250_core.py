"""Core logic for Brief 250: Opening Gap (C_down / C_up, ATC entry at t) — IS-only infra.

Implements:
- §2: Opening gap event detection for direction in {"down", "up"}:
      thr = band * 4 / 7, open not at limit (-band + 0.005 < gap_t < band - 0.005),
      consecutive market session (t-1 == sessions[s_idx - 1]),
      chain-start (|gap_{t-1}| < thr with t-2 = symbol's prev bar),
      exclude fund certificates, GTGD20 up to t-1 >= 1B VND,
      IS window >= 2017-01-01, exclude overlaps with Dot 245 E3 and Dot 249 D1,
      and exclude unfillable ATC buys at ceiling (r_t >= band - 0.005) with per-reason counts.
- §3: ATC trade simulation (`simulate_horizon_atc`) entering at close_t (entry_date = t),
      exiting at close[t+H] or latest bar in [t+2, t+H] (T+2 settlement from t),
      no overlapping holds per symbol (t <= prev_exit), transaction costs via
      research245_core.compute_trade_net_return, and Equal-Weighted benchmark
      (close_t -> close_exit, non-fund universe with GTGD20 up to t-1 >= 1B VND).
      Returns Trade245 with `entry_open` storing close_t and `entry_date` storing t.
- §4: Reuses research245_core / research249_core gate evaluation with pinned
      N_TRIALS_250 = {"down": 37, "up": 38} and SEED_250 = {"down": 250, "up": 251}.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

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
    Trade245,
    build_sessions,
    compute_trade_net_return,
    detect_ceiling_events,
    evaluate_is_gates,
    load_is_data,
)
from scripts.research249_core import detect_d1_events, evaluate_is_gates_249
from trading.stock_study import limit_rate

VALID_DIRECTIONS: tuple[str, str] = ("down", "up")
MIN_TURNOVER_250 = MIN_TURNOVER_245
GAP_SCALE = 4.0 / 7.0
OPEN_LIMIT_TOL = 0.005
CLOSE_CEIL_TOL = 0.005
N_TRIALS_250: dict[str, int] = {"down": 37, "up": 38}
SEED_250: dict[str, int] = {"down": 250, "up": 251}
_FLOAT_EPS = 1e-12


@dataclass(slots=True)
class GapEvent:
    """Detected C_down / C_up opening-gap event at session t."""

    symbol: str
    event_date: date
    exchange: str
    direction: str
    band: float
    thr: float
    gap_t: float
    r_t: float
    open_t: float
    close_t: float


def validate_direction(direction: str) -> str:
    """Validate gap direction ('down' or 'up')."""
    if direction not in VALID_DIRECTIONS:
        raise ValueError(
            f"direction must be one of {VALID_DIRECTIONS}, got {direction!r}"
        )
    return direction


def gap_threshold(band: float) -> float:
    """Return scaled opening-gap threshold thr = band * 4 / 7."""
    return band * GAP_SCALE


def is_open_not_at_limit(gap_t: float, band: float) -> bool:
    """Return True if -band + 0.005 < gap_t < band - 0.005 (strict, with float tol)."""
    return (-band + OPEN_LIMIT_TOL + _FLOAT_EPS) < gap_t < (
        band - OPEN_LIMIT_TOL - _FLOAT_EPS
    )


def is_gap_threshold_met(gap_t: float, band: float, direction: str) -> bool:
    """Return True if gap_t meets the directional threshold (C_down <= -thr, C_up >= thr)."""
    validate_direction(direction)
    thr = gap_threshold(band)
    if direction == "down":
        return gap_t <= (-thr + _FLOAT_EPS)
    return gap_t >= (thr - _FLOAT_EPS)


def is_close_at_ceiling(r_t: float, band: float) -> bool:
    """Return True if r_t >= band - 0.005 (ATC buy unfillable at ceiling)."""
    return r_t >= (band - CLOSE_CEIL_TOL - _FLOAT_EPS)


def detect_gap_events_with_stats(
    bars_by_symbol: dict[str, list[StockDailyBar]],
    exchanges: dict[str, str],
    direction: str,
    sessions: list[date] | None = None,
    min_turnover: float = MIN_TURNOVER_250,
    start_date: date | None = IS_EVENT_START_DATE,
    exclude_overlaps: bool = True,
    exclude_close_ceiling: bool = True,
) -> tuple[list[GapEvent], dict[str, int]]:
    """Detect §2 opening-gap events and return (events, per_reason_exclusion_counts)."""
    validate_direction(direction)
    sess_list = sessions if sessions is not None else build_sessions(bars_by_symbol)
    sess_idx = {d: idx for idx, d in enumerate(sess_list)}

    counts: dict[str, int] = {
        "raw_direction_gap": 0,
        "excluded_fund": 0,
        "excluded_non_consec": 0,
        "excluded_open_limit": 0,
        "excluded_illiquid": 0,
        "excluded_not_chain_start": 0,
        "candidates_chain_start": 0,
        "excluded_245_e3": 0,
        "excluded_249_d1": 0,
        "excluded_close_ceiling": 0,
        "final_events": 0,
    }

    candidates: list[GapEvent] = []
    for sym, bars in bars_by_symbol.items():
        exch = exchanges.get(sym, "")
        band = limit_rate(exch)
        thr = gap_threshold(band)
        is_fund = is_fund_symbol(sym)

        for i, bar in enumerate(bars):
            if i == 0:
                continue
            if start_date is not None and bar.date < start_date:
                continue

            prev_bar = bars[i - 1]
            if prev_bar.close <= 0.0 or bar.open <= 0.0 or bar.close <= 0.0:
                continue

            gap_t = (bar.open / prev_bar.close) - 1.0
            if not is_gap_threshold_met(gap_t, band, direction):
                continue

            counts["raw_direction_gap"] += 1
            if is_fund:
                counts["excluded_fund"] += 1
                continue

            s_t = sess_idx.get(bar.date)
            s_prev = sess_idx.get(prev_bar.date)
            if s_t is None or s_prev is None or s_t != s_prev + 1:
                counts["excluded_non_consec"] += 1
                continue

            if not is_open_not_at_limit(gap_t, band):
                counts["excluded_open_limit"] += 1
                continue

            if not is_liquid(bars, i - 1, min_turnover=min_turnover):
                counts["excluded_illiquid"] += 1
                continue

            if i < 2 or bars[i - 2].close <= 0.0 or prev_bar.open <= 0.0:
                counts["excluded_not_chain_start"] += 1
                continue
            gap_prev = (prev_bar.open / bars[i - 2].close) - 1.0
            if abs(gap_prev) >= (thr - _FLOAT_EPS):
                counts["excluded_not_chain_start"] += 1
                continue

            r_t = (bar.close / prev_bar.close) - 1.0
            counts["candidates_chain_start"] += 1
            candidates.append(
                GapEvent(
                    symbol=sym,
                    event_date=bar.date,
                    exchange=exch or "UNKNOWN",
                    direction=direction,
                    band=band,
                    thr=thr,
                    gap_t=gap_t,
                    r_t=r_t,
                    open_t=bar.open,
                    close_t=bar.close,
                )
            )

    events = candidates
    if exclude_overlaps and events:
        ce_events = detect_ceiling_events(
            bars_by_symbol=bars_by_symbol,
            exchanges=exchanges,
            sessions=sess_list,
            min_turnover=min_turnover,
            start_date=start_date,
        )
        ce_keys = {(ev.symbol, ev.event_date) for ev in ce_events}
        after_245: list[GapEvent] = []
        for ev in events:
            if (ev.symbol, ev.event_date) in ce_keys:
                counts["excluded_245_e3"] += 1
            else:
                after_245.append(ev)

        d1_events = detect_d1_events(
            bars_by_symbol=bars_by_symbol,
            exchanges=exchanges,
            sessions=sess_list,
            min_turnover=min_turnover,
            start_date=start_date,
            exclude_245=True,
        )
        d1_keys = {(ev.symbol, ev.event_date) for ev in d1_events}
        after_249: list[GapEvent] = []
        for ev in after_245:
            if (ev.symbol, ev.event_date) in d1_keys:
                counts["excluded_249_d1"] += 1
            else:
                after_249.append(ev)
        events = after_249

    if exclude_close_ceiling and events:
        fillable: list[GapEvent] = []
        for ev in events:
            if is_close_at_ceiling(ev.r_t, ev.band):
                counts["excluded_close_ceiling"] += 1
            else:
                fillable.append(ev)
        events = fillable

    events.sort(key=lambda e: (e.event_date, e.symbol))
    counts["final_events"] = len(events)
    return events, counts


def detect_gap_events(
    bars_by_symbol: dict[str, list[StockDailyBar]],
    exchanges: dict[str, str],
    direction: str,
    sessions: list[date] | None = None,
    min_turnover: float = MIN_TURNOVER_250,
    start_date: date | None = IS_EVENT_START_DATE,
    exclude_overlaps: bool = True,
    exclude_close_ceiling: bool = True,
) -> list[GapEvent]:
    """Detect §2 opening-gap events for direction in {'down', 'up'}."""
    events, _ = detect_gap_events_with_stats(
        bars_by_symbol=bars_by_symbol,
        exchanges=exchanges,
        direction=direction,
        sessions=sessions,
        min_turnover=min_turnover,
        start_date=start_date,
        exclude_overlaps=exclude_overlaps,
        exclude_close_ceiling=exclude_close_ceiling,
    )
    return events


def compute_ew_return_atc(
    event_date: date,
    exit_date: date,
    bars_by_symbol: dict[str, list[StockDailyBar]],
    bar_idx_by_sym: dict[str, dict[date, int]],
    min_turnover: float = MIN_TURNOVER_250,
) -> float | None:
    """Compute Equal-Weighted return from close[t] to close[exit_date].

    Universe: non-fund symbols with bars at event_date (t) and exit_date,
    and GTGD20 up to t-1 (symbol's bar immediately preceding t) >= min_turnover.
    """
    rets: list[float] = []
    for sym, bars in bars_by_symbol.items():
        if is_fund_symbol(sym):
            continue
        idx_map = bar_idx_by_sym[sym]
        idx_t = idx_map.get(event_date)
        idx_exit = idx_map.get(exit_date)
        if idx_t is None or idx_t < 1 or idx_exit is None:
            continue
        if not is_liquid(bars, idx_t - 1, min_turnover=min_turnover):
            continue
        entry_px = bars[idx_t].close
        exit_px = bars[idx_exit].close
        if entry_px <= 0.0 or exit_px <= 0.0:
            continue
        rets.append((exit_px / entry_px) - 1.0)

    if not rets:
        return None
    return sum(rets) / len(rets)


def simulate_horizon_atc(
    events: list[GapEvent],
    bars_by_symbol: dict[str, list[StockDailyBar]],
    sessions: list[date],
    horizon: int,
    min_turnover: float = MIN_TURNOVER_250,
) -> SimulationResult245:
    """Simulate ATC-entry trades for H in {3, 5, 10} (§3).

    - Entry at close_t of session t (`entry_date = t`, stored in `Trade245.entry_open`
      and `Trade245.entry_date` so 245 statistics/gates can be reused unchanged).
    - Exit at close[t+H], or latest available bar in [t+2, t+H] (T+2 from t).
    - Overlapping holds skipped if entry date t <= previous trade's exit_date.
    - EW benchmark uses close_t -> close_exit over non-fund symbols with GTGD20 up to t-1.
    """
    if horizon < 2:
        raise ValueError(
            f"horizon must be >= 2 (T+2 earliest sellable at t+2), got {horizon}"
        )

    sess_idx = {d: i for i, d in enumerate(sessions)}
    bar_idx_by_sym = {
        sym: {b.date: i for i, b in enumerate(bars)}
        for sym, bars in bars_by_symbol.items()
    }

    sorted_events = sorted(events, key=lambda e: (e.event_date, e.symbol))
    active_exit_by_sym: dict[str, date] = {}
    trades: list[Trade245] = []
    skipped_missing_entry = 0
    skipped_missing_exit = 0
    skipped_holding = 0

    for ev in sorted_events:
        entry_date = ev.event_date
        s_idx = sess_idx.get(entry_date)
        if s_idx is None:
            skipped_missing_entry += 1
            continue

        prev_exit = active_exit_by_sym.get(ev.symbol)
        if prev_exit is not None and entry_date <= prev_exit:
            skipped_holding += 1
            continue

        sym_bars = bars_by_symbol.get(ev.symbol, [])
        sym_idx_map = bar_idx_by_sym.get(ev.symbol, {})
        entry_bar_idx = sym_idx_map.get(entry_date)
        if entry_bar_idx is None:
            skipped_missing_entry += 1
            continue
        entry_close = sym_bars[entry_bar_idx].close
        if entry_close <= 0.0:
            skipped_missing_entry += 1
            continue

        max_exit_s_idx = min(s_idx + horizon, len(sessions) - 1)
        exit_date: date | None = None
        exit_close = 0.0
        for k in range(max_exit_s_idx, s_idx + 1, -1):
            cand_date = sessions[k]
            cand_bar_idx = sym_idx_map.get(cand_date)
            if cand_bar_idx is not None and sym_bars[cand_bar_idx].close > 0.0:
                exit_date = cand_date
                exit_close = sym_bars[cand_bar_idx].close
                break

        if exit_date is None:
            skipped_missing_exit += 1
            continue

        r_net = compute_trade_net_return(entry_close, exit_close)
        r_ew_opt = compute_ew_return_atc(
            event_date=ev.event_date,
            exit_date=exit_date,
            bars_by_symbol=bars_by_symbol,
            bar_idx_by_sym=bar_idx_by_sym,
            min_turnover=min_turnover,
        )
        r_ew = r_ew_opt if r_ew_opt is not None else 0.0
        excess_x = r_net - r_ew

        trades.append(
            Trade245(
                symbol=ev.symbol,
                horizon=horizon,
                exchange=ev.exchange,
                event_date=ev.event_date,
                entry_date=entry_date,
                exit_date=exit_date,
                entry_open=entry_close,
                exit_close=exit_close,
                r_net=r_net,
                r_ew=r_ew,
                excess_x=excess_x,
            )
        )
        active_exit_by_sym[ev.symbol] = exit_date

    return SimulationResult245(
        horizon=horizon,
        trades=trades,
        skipped_missing_entry=skipped_missing_entry,
        skipped_missing_exit=skipped_missing_exit,
        skipped_holding=skipped_holding,
    )


def evaluate_is_gates_250(
    sims_by_h: dict[int, SimulationResult245],
    direction: str,
    n_boot: int = BOOT_N,
    seed: int | None = None,
    n_trials: int | None = None,
) -> dict[str, Any]:
    """Evaluate §4 IS gates using direction-specific pinned seed and n_trials."""
    validate_direction(direction)
    eff_seed = SEED_250[direction] if seed is None else seed
    eff_trials = N_TRIALS_250[direction] if n_trials is None else n_trials
    return evaluate_is_gates_249(
        sims_by_h,
        n_boot=n_boot,
        seed=eff_seed,
        n_trials=eff_trials,
    )


__all__ = [
    "BOOT_N",
    "CLOSE_CEIL_TOL",
    "DSR_THRESHOLD",
    "GAP_SCALE",
    "HOLDING_HORIZONS",
    "HOLM_ALPHA",
    "IS_END_DATE",
    "IS_EVENT_START_DATE",
    "MIN_IS_TRADES",
    "MIN_TURNOVER_250",
    "N_TRIALS_250",
    "OPEN_LIMIT_TOL",
    "SEED_250",
    "VALID_DIRECTIONS",
    "GapEvent",
    "SimulationResult245",
    "Trade245",
    "build_sessions",
    "compute_ew_return_atc",
    "compute_trade_net_return",
    "detect_gap_events",
    "detect_gap_events_with_stats",
    "evaluate_is_gates",
    "evaluate_is_gates_250",
    "gap_threshold",
    "is_close_at_ceiling",
    "is_gap_threshold_met",
    "is_open_not_at_limit",
    "load_is_data",
    "simulate_horizon_atc",
    "validate_direction",
]
