"""Event-counting script for Dot 250 Step 1: Opening Gap (C_down and C_up).

STRICTLY COUNTS EVENTS ONLY.
Never reads or computes any price, return, or bar after event date `t`.
(`high`/`low`/`close` on date `t` are used ONLY for Step 7 `r_t` ceiling check
and Step 6 overlap exclusion via `detect_ceiling_events` / `detect_d1_events`.)

Datasets:
- IS: `data/research244/is` (`t` in 2017-01-01..2022-12-30, earlier bars as lookback)
- V:  `data/research244/v`  (`t` in 2023-01-01..2026-11-13, earlier bars as lookback; count-only)

Filter pipeline per Brief 250 §2:
  0. |gap_t| >= thr, where gap_t = open_t / close_{t-1} - 1, thr = band * 4 / 7
  1. Non-fund symbol (`not is_fund_symbol(symbol)`)
  2. Consecutive session on `sessions.csv` (`t-1` == immediately prior market session)
  3. Not limit-locked at open (`-band + 0.005 < gap_t < band - 0.005`)
  4. Liquidity: GTGD20 up to `t-1` >= 1B VND (`is_liquid(bars, i - 1)`)
  5. Chain start: `|gap_{t-1}| < thr` where `t-2` = symbol's immediately preceding bar
  6. Exclude Dot 245 E3 (`detect_ceiling_events`) and Dot 249 D1 (`detect_d1_events`)
  7. Exclude unfillable ceiling close (`r_t = close_t / close_{t-1} - 1 >= band - 0.005`)
  8. Calendar holding rule H=10 per direction (skip if `t <= prev_exit_date`, where `prev_exit_date = t_prev + 10`)

Outputs:
- `docs/research/dot250_kiemke/counts_gap.json`
- `docs/research/dot250_kiemke/events_is.csv` (IS events after Step 7: symbol,t,exchange,direction,gap_t)
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.research191_data import load_exchanges, load_stocks
from scripts.research191_exits import is_liquid
from scripts.research237_core import is_fund_symbol
from scripts.research245_core import detect_ceiling_events
from scripts.research249_core import detect_d1_events
from trading.stock_study import limit_rate

MIN_TURNOVER = 1_000_000_000.0  # 1 billion VND (GTGD20 up to t-1)
HOLDING_H = 10
OPEN_LIMIT_MARGIN = 0.005
CEILING_CLOSE_MARGIN = 0.005
EXCHANGES = ("HOSE", "HNX", "UPCOM")
DIRECTIONS = ("down", "up")

STAGES = (
    "0_gap_ge_thr",
    "1_no_fund",
    "2_consec_session",
    "3_not_limit_at_open",
    "4_liquid_gtgd20_1b",
    "5_chain_start",
    "6_exclude_245_249",
    "7_not_ceiling_close",
    "8_no_overlap_H10",
)


@dataclass(slots=True, frozen=True)
class GapEvent:
    symbol: str
    event_date: date
    exchange: str
    direction: str  # "down" or "up"
    gap_t: float
    r_t: float
    band: float


def load_sessions_csv(data_dir: Path) -> list[date]:
    sessions: list[date] = []
    with open(data_dir / "sessions.csv", "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            sessions.append(date.fromisoformat(row["date"].strip()))
    sessions.sort()
    return sessions


def _new_bucket() -> dict[str, Any]:
    return {
        "total": 0,
        "by_year": defaultdict(int),
        "by_exchange": defaultdict(int),
    }


def _new_dir_buckets() -> dict[str, dict[str, Any]]:
    return {
        "down": _new_bucket(),
        "up": _new_bucket(),
        "total": _new_bucket(),
    }


def _bump(buckets_by_dir: dict[str, dict[str, Any]], direction: str, yr: int, exch: str) -> None:
    for key in (direction, "total"):
        b = buckets_by_dir[key]
        b["total"] += 1
        b["by_year"][yr] += 1
        b["by_exchange"][exch] += 1


def _finalize_bucket(bucket: dict[str, Any]) -> dict[str, Any]:
    by_y = bucket["by_year"]
    by_e = bucket["by_exchange"]
    return {
        "total": bucket["total"],
        "by_year": {str(y): by_y[y] for y in sorted(by_y)},
        "by_exchange": {e: by_e[e] for e in EXCHANGES if by_e[e] > 0}
        | {e: by_e[e] for e in sorted(by_e) if e not in EXCHANGES},
    }


def _finalize_dir_buckets(buckets_by_dir: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {k: _finalize_bucket(buckets_by_dir[k]) for k in ("down", "up", "total")}


def apply_holding_rule_h10(
    events: list[GapEvent],
    sessions: list[date],
    horizon: int = HOLDING_H,
) -> tuple[list[GapEvent], dict[str, int]]:
    """Filter events per direction so `t <= prev_exit_date` is skipped (exit at t+H).

    Uses ONLY event_date and `sessions.csv` calendar (NO post-event prices/bars).
    """
    sess_idx = {d: i for i, d in enumerate(sessions)}
    last_s_idx = len(sessions) - 1
    sorted_evs = sorted(events, key=lambda e: (e.event_date, e.symbol, e.direction))

    active_exit_idx: dict[tuple[str, str], int] = {}
    kept: list[GapEvent] = []
    skipped_by_dir = {"down": 0, "up": 0}

    for ev in sorted_evs:
        s_idx = sess_idx.get(ev.event_date)
        if s_idx is None:
            continue
        key = (ev.symbol, ev.direction)
        prev_exit_idx = active_exit_idx.get(key)
        if prev_exit_idx is not None and s_idx <= prev_exit_idx:
            skipped_by_dir[ev.direction] += 1
            continue
        active_exit_idx[key] = min(s_idx + horizon, last_s_idx)
        kept.append(ev)

    return kept, skipped_by_dir


def count_dataset(
    name: str,
    data_dir: Path,
    start_date: date,
    end_date: date,
) -> tuple[dict[str, Any], list[GapEvent]]:
    sessions = load_sessions_csv(data_dir)
    sess_idx = {d: i for i, d in enumerate(sessions)}
    exchanges = load_exchanges(data_dir)
    bars_by_sym = load_stocks(data_dir, end=end_date)

    stage_buckets = {st: _new_dir_buckets() for st in STAGES}
    excl_245_buckets = _new_dir_buckets()
    excl_249_buckets = _new_dir_buckets()
    excl_both_245_249_raw_d1_buckets = _new_dir_buckets()
    excl_ceiling_close_buckets = _new_dir_buckets()

    step5_events: list[GapEvent] = []

    for sym in sorted(bars_by_sym):
        bars = bars_by_sym[sym]
        exch = (exchanges.get(sym, "") or "UNKNOWN").upper()
        band = limit_rate(exch)
        thr = band * (4.0 / 7.0)
        fund = is_fund_symbol(sym)

        for i, bar in enumerate(bars):
            if i == 0:
                continue
            if bar.date < start_date or bar.date > end_date:
                continue

            prev_bar = bars[i - 1]
            if prev_bar.close <= 0.0 or bar.open <= 0.0 or bar.close <= 0.0:
                continue

            gap_t = (bar.open / prev_bar.close) - 1.0
            if abs(gap_t) < thr:
                continue

            direction = "up" if gap_t >= thr else "down"
            yr = bar.date.year
            _bump(stage_buckets["0_gap_ge_thr"], direction, yr, exch)

            # Step 1: non-fund
            if fund:
                continue
            _bump(stage_buckets["1_no_fund"], direction, yr, exch)

            # Step 2: consecutive market session on sessions.csv
            s_idx = sess_idx.get(bar.date)
            prev_s_idx = sess_idx.get(prev_bar.date)
            if s_idx is None or prev_s_idx is None or s_idx != prev_s_idx + 1:
                continue
            _bump(stage_buckets["2_consec_session"], direction, yr, exch)

            # Step 3: not limit-locked at open
            if not ((-band + OPEN_LIMIT_MARGIN) < gap_t < (band - OPEN_LIMIT_MARGIN)):
                continue
            _bump(stage_buckets["3_not_limit_at_open"], direction, yr, exch)

            # Step 4: GTGD20 up to t-1 >= 1B VND
            if not is_liquid(bars, i - 1, min_turnover=MIN_TURNOVER):
                continue
            _bump(stage_buckets["4_liquid_gtgd20_1b"], direction, yr, exch)

            # Step 5: chain start (|gap_{t-1}| < thr; t-2 = symbol's immediately preceding bar)
            if i < 2:
                continue
            prev2_bar = bars[i - 2]
            if prev2_bar.close <= 0.0 or prev_bar.open <= 0.0:
                continue
            prev_gap = (prev_bar.open / prev2_bar.close) - 1.0
            if abs(prev_gap) >= thr:
                continue
            _bump(stage_buckets["5_chain_start"], direction, yr, exch)

            r_t = (bar.close / prev_bar.close) - 1.0
            step5_events.append(
                GapEvent(
                    symbol=sym,
                    event_date=bar.date,
                    exchange=exch,
                    direction=direction,
                    gap_t=gap_t,
                    r_t=r_t,
                    band=band,
                )
            )

    # Step 6: exclude Dot 245 E3 and Dot 249 D1
    ce_events = detect_ceiling_events(
        bars_by_symbol=bars_by_sym,
        exchanges=exchanges,
        sessions=sessions,
        min_turnover=MIN_TURNOVER,
        start_date=start_date,
    )
    ce_keys = {(ev.symbol, ev.event_date) for ev in ce_events}

    d1_events = detect_d1_events(
        bars_by_symbol=bars_by_sym,
        exchanges=exchanges,
        sessions=sessions,
        min_turnover=MIN_TURNOVER,
        start_date=start_date,
        exclude_245=True,
    )
    d1_keys = {(ev.symbol, ev.event_date) for ev in d1_events}

    d1_raw_events = detect_d1_events(
        bars_by_symbol=bars_by_sym,
        exchanges=exchanges,
        sessions=sessions,
        min_turnover=MIN_TURNOVER,
        start_date=start_date,
        exclude_245=False,
    )
    d1_raw_keys = {(ev.symbol, ev.event_date) for ev in d1_raw_events}

    step6_events: list[GapEvent] = []
    for ev in step5_events:
        key = (ev.symbol, ev.event_date)
        yr = ev.event_date.year
        in_245 = key in ce_keys
        in_249 = key in d1_keys
        if in_245:
            _bump(excl_245_buckets, ev.direction, yr, ev.exchange)
        if in_249:
            _bump(excl_249_buckets, ev.direction, yr, ev.exchange)
        if in_245 and key in d1_raw_keys:
            _bump(excl_both_245_249_raw_d1_buckets, ev.direction, yr, ev.exchange)
        if in_245 or in_249:
            continue
        _bump(stage_buckets["6_exclude_245_249"], ev.direction, yr, ev.exchange)
        step6_events.append(ev)

    # Step 7: exclude unfillable ceiling close (r_t >= band - 0.005)
    step7_events: list[GapEvent] = []
    for ev in step6_events:
        yr = ev.event_date.year
        if ev.r_t >= ev.band - CEILING_CLOSE_MARGIN:
            _bump(excl_ceiling_close_buckets, ev.direction, yr, ev.exchange)
            continue
        _bump(stage_buckets["7_not_ceiling_close"], ev.direction, yr, ev.exchange)
        step7_events.append(ev)

    step7_events.sort(key=lambda e: (e.event_date, e.symbol, e.direction))

    # Step 8: holding rule H=10 (calendar sessions, per direction)
    step8_events, skipped_h10 = apply_holding_rule_h10(step7_events, sessions, horizon=HOLDING_H)
    for ev in step8_events:
        _bump(stage_buckets["8_no_overlap_H10"], ev.direction, ev.event_date.year, ev.exchange)

    # Summary ratios after Step 7 (per direction)
    step7_summary: dict[str, Any] = {}
    for d_key in ("down", "up", "total"):
        fin = _finalize_bucket(stage_buckets["7_not_ceiling_close"][d_key])
        tot = fin["total"]
        y2022 = fin["by_year"].get("2022", 0)
        step7_summary[d_key] = {
            "total": tot,
            "by_exchange": fin["by_exchange"],
            "year_2022_count": y2022,
            "year_2022_share": round(y2022 / tot, 6) if tot > 0 else 0.0,
        }

    result: dict[str, Any] = {
        "dataset": name,
        "date_range": [start_date.isoformat(), end_date.isoformat()],
        "stages": {st: _finalize_dir_buckets(stage_buckets[st]) for st in STAGES},
        "exclusions": {
            "step6_dot245_E3_total_in_dataset": len(ce_events),
            "step6_dot249_D1_total_in_dataset": len(d1_events),
            "step6_excluded_by_dot245_E3": _finalize_dir_buckets(excl_245_buckets),
            "step6_excluded_by_dot249_D1": _finalize_dir_buckets(excl_249_buckets),
            "step6_overlap_both_245_and_raw_249": _finalize_dir_buckets(
                excl_both_245_249_raw_d1_buckets
            ),
            "step7_excluded_ceiling_close": _finalize_dir_buckets(excl_ceiling_close_buckets),
            "step8_skipped_holding_H10": skipped_h10,
        },
        "step7_summary": step7_summary,
    }
    return result, step7_events


def write_events_csv(events: list[GapEvent], out_csv: Path) -> None:
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with open(out_csv, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["symbol", "t", "exchange", "direction", "gap_t"])
        for ev in events:
            writer.writerow(
                [
                    ev.symbol,
                    ev.event_date.isoformat(),
                    ev.exchange,
                    ev.direction,
                    f"{ev.gap_t:.12f}",
                ]
            )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Count Dot 250 Opening Gap events (C_down and C_up) on IS and V without post-t prices"
    )
    parser.add_argument("--is-dir", type=Path, default=Path("data/research244/is"))
    parser.add_argument("--v-dir", type=Path, default=Path("data/research244/v"))
    parser.add_argument(
        "--out-json",
        type=Path,
        default=Path("docs/research/dot250_kiemke/counts_gap.json"),
    )
    parser.add_argument(
        "--out-csv",
        type=Path,
        default=Path("docs/research/dot250_kiemke/events_is.csv"),
    )
    args = parser.parse_args()

    res_is, is_step7_events = count_dataset(
        name="IS",
        data_dir=args.is_dir,
        start_date=date(2017, 1, 1),
        end_date=date(2022, 12, 30),
    )
    res_v, _ = count_dataset(
        name="V",
        data_dir=args.v_dir,
        start_date=date(2023, 1, 1),
        end_date=date(2026, 11, 13),
    )

    payload = {"IS": res_is, "V": res_v}
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    write_events_csv(is_step7_events, args.out_csv)
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
