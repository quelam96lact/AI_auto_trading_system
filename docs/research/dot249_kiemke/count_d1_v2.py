"""Re-count D1 (Intraday Floor-Touch Reversal) events for Dot 249 pre-registration.

STRICTLY COUNTS EVENTS ONLY.
Never reads or computes any price, return, or bar after event date `t`.
- `t-1` is the symbol's immediately preceding bar (`bars[i - 1]`), NOT requiring
  consecutive session on `sessions.csv` (matching Dot 245). First bar (`i == 0`) skipped.
- Uses `is_fund_symbol` (research237_core), `is_liquid` (research191_exits),
  `limit_rate` (trading.stock_study), and `load_stocks`/`load_exchanges` (research191_data).
- Holding rule `H=10` ("một mã đang giữ không vào lệnh mới") uses ONLY `(symbol, event_date)`
  and `sessions.csv` calendar (never accesses bars/prices after `t`).
- Step 4b excludes (symbol, date) pairs that are also Dot 245 E3 ceiling-lock events
  via `detect_ceiling_events` from `scripts.research245_core` on BOTH IS and V (count-only).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.research191_data import StockDailyBar, load_exchanges, load_stocks
from scripts.research191_exits import is_liquid
from scripts.research237_core import is_fund_symbol
from scripts.research245_core import detect_ceiling_events
from trading.stock_study import limit_rate

MIN_TURNOVER = 1_000_000_000.0  # 1 billion VND (GTGD20 up to t-1)
HOLDING_H = 10
FLOAT_EPS = 1e-12
EXCHANGES = ("HOSE", "HNX", "UPCOM")


def load_sessions_csv(data_dir: Path) -> list[date]:
    sessions: list[date] = []
    with open(data_dir / "sessions.csv", "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            sessions.append(date.fromisoformat(row["date"].strip()))
    sessions.sort()
    return sessions


def is_floor_touch(low_t: float, prev_close: float, band: float) -> bool:
    if prev_close <= 0.0 or low_t <= 0.0:
        return False
    l_t = (low_t / prev_close) - 1.0
    return (-band - 0.02 - FLOAT_EPS) <= l_t <= (-band + 0.005 + FLOAT_EPS)


def is_d1_bar(bar: StockDailyBar, prev_bar: StockDailyBar, band: float) -> bool:
    """D1 condition at `bar` relative to immediately preceding `prev_bar`."""
    if prev_bar.close <= 0.0 or bar.close <= 0.0 or bar.low <= 0.0:
        return False
    if not is_floor_touch(bar.low, prev_bar.close, band):
        return False
    r_t = (bar.close / prev_bar.close) - 1.0
    return bar.close >= prev_bar.close and r_t <= (band + 0.02 + FLOAT_EPS)


def _new_bucket() -> dict[str, Any]:
    return {
        "total": 0,
        "by_year": defaultdict(int),
        "by_exchange": defaultdict(int),
    }


def _bump(bucket: dict[str, Any], yr: int, exch: str) -> None:
    bucket["total"] += 1
    bucket["by_year"][yr] += 1
    bucket["by_exchange"][exch] += 1


def _finalize(bucket: dict[str, Any]) -> dict[str, Any]:
    by_y = bucket["by_year"]
    by_e = bucket["by_exchange"]
    return {
        "total": bucket["total"],
        "by_year": {str(y): by_y[y] for y in sorted(by_y)},
        "by_exchange": {e: by_e[e] for e in EXCHANGES if by_e[e] > 0}
        | {e: by_e[e] for e in sorted(by_e) if e not in EXCHANGES},
    }


def apply_holding_rule_h10(
    events: list[tuple[date, str, str]],
    sessions: list[date],
    horizon: int = HOLDING_H,
) -> tuple[list[tuple[date, str, str]], int, int]:
    """Filter events so a symbol already held for [t+1..t+H] cannot enter a new trade.

    Uses ONLY event_date and `sessions.csv` calendar (NO post-event prices/bars).
    Matches research245_core convention: entry at session `s_idx + 1`, exit at
    `min(s_idx + H, len(sessions) - 1)`, skip if `entry_date <= prev_exit_date`.
    """
    sess_idx = {d: i for i, d in enumerate(sessions)}
    sorted_evs = sorted(events, key=lambda x: (x[0], x[1]))
    active_exit_idx_by_sym: dict[str, int] = {}
    kept: list[tuple[date, str, str]] = []
    skipped_holding = 0
    no_next_session = 0

    last_s_idx = len(sessions) - 1
    for ev_date, sym, exch in sorted_evs:
        s_idx = sess_idx.get(ev_date)
        if s_idx is None:
            continue
        entry_idx = s_idx + 1
        if entry_idx > last_s_idx:
            # Event on final session of dataset: cannot check entry_date on calendar
            no_next_session += 1
            prev_exit_idx = active_exit_idx_by_sym.get(sym)
            if prev_exit_idx is not None and entry_idx <= prev_exit_idx:
                skipped_holding += 1
                continue
            kept.append((ev_date, sym, exch))
            continue

        prev_exit_idx = active_exit_idx_by_sym.get(sym)
        if prev_exit_idx is not None and entry_idx <= prev_exit_idx:
            skipped_holding += 1
            continue

        exit_idx = min(s_idx + horizon, last_s_idx)
        active_exit_idx_by_sym[sym] = exit_idx
        kept.append((ev_date, sym, exch))

    return kept, skipped_holding, no_next_session


def count_dataset(
    name: str,
    data_dir: Path,
    start_date: date,
    end_date: date,
) -> dict[str, Any]:
    sessions = load_sessions_csv(data_dir)
    exchanges = load_exchanges(data_dir)
    bars_by_sym = load_stocks(data_dir, end=end_date)

    stages = [
        "0_floor_touch_only",
        "1_raw_d1",
        "2_no_fund",
        "3_liquid_gtgd20_1b",
        "4_chain_start",
        "4b_exclude_245",
        "5_no_overlap_H10",
    ]
    buckets = {s: _new_bucket() for s in stages}

    chain_start_events: list[tuple[date, str, str]] = []

    for sym in sorted(bars_by_sym):
        bars = bars_by_sym[sym]
        exch = (exchanges.get(sym, "") or "UNKNOWN").upper()
        band = limit_rate(exch)
        fund = is_fund_symbol(sym)

        for i, bar in enumerate(bars):
            if i == 0:
                continue
            if bar.date < start_date or bar.date > end_date:
                continue

            prev_bar = bars[i - 1]
            if prev_bar.close <= 0.0 or bar.close <= 0.0 or bar.low <= 0.0:
                continue

            yr = bar.date.year

            if not is_floor_touch(bar.low, prev_bar.close, band):
                continue
            _bump(buckets["0_floor_touch_only"], yr, exch)

            if not is_d1_bar(bar, prev_bar, band):
                continue
            _bump(buckets["1_raw_d1"], yr, exch)

            if fund:
                continue
            _bump(buckets["2_no_fund"], yr, exch)

            if not is_liquid(bars, i - 1, min_turnover=MIN_TURNOVER):
                continue
            _bump(buckets["3_liquid_gtgd20_1b"], yr, exch)

            # Chain start: bar t-1 did NOT satisfy D1
            if i >= 2 and is_d1_bar(prev_bar, bars[i - 2], band):
                continue
            _bump(buckets["4_chain_start"], yr, exch)
            chain_start_events.append((bar.date, sym, exch))

    # Step 4b: exclude (symbol, date) pairs that are also Dot 245 E3 ceiling-lock events
    ce_events = detect_ceiling_events(
        bars_by_symbol=bars_by_sym,
        exchanges=exchanges,
        sessions=sessions,
        min_turnover=MIN_TURNOVER,
        start_date=start_date,
    )
    ce_keys = {(ev.symbol, ev.event_date) for ev in ce_events}

    after_4b_events: list[tuple[date, str, str]] = []
    overlap_4_with_245 = 0
    for ev_date, sym, exch in chain_start_events:
        if (sym, ev_date) in ce_keys:
            overlap_4_with_245 += 1
            continue
        _bump(buckets["4b_exclude_245"], ev_date.year, exch)
        after_4b_events.append((ev_date, sym, exch))

    kept_h10, skipped_h10, on_last_session = apply_holding_rule_h10(
        after_4b_events, sessions, horizon=HOLDING_H
    )
    for ev_date, sym, exch in kept_h10:
        _bump(buckets["5_no_overlap_H10"], ev_date.year, exch)

    result: dict[str, Any] = {
        "dataset": name,
        "date_range": [start_date.isoformat(), end_date.isoformat()],
        "stages": {s: _finalize(buckets[s]) for s in stages},
        "exclude_245": {
            "total_245_E3_events": len(ce_events),
            "excluded_from_4_chain_start": overlap_4_with_245,
            "remaining_4b": len(after_4b_events),
        },
        "holding_rule_H10": {
            "before_H10_after_4b": len(after_4b_events),
            "after_H10": len(kept_h10),
            "skipped_holding": skipped_h10,
            "events_on_last_session": on_last_session,
        },
    }

    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Re-count D1 (Dot 249) on IS and V without reading post-event prices")
    parser.add_argument("--is-dir", type=Path, default=Path("data/research244/is"))
    parser.add_argument("--v-dir", type=Path, default=Path("data/research244/v"))
    parser.add_argument(
        "--out-json",
        type=Path,
        default=Path("docs/research/dot249_kiemke/counts_d1_v2.json"),
    )
    args = parser.parse_args()

    res_is = count_dataset(
        name="IS",
        data_dir=args.is_dir,
        start_date=date(2017, 1, 1),
        end_date=date(2022, 12, 30),
    )
    res_v = count_dataset(
        name="V",
        data_dir=args.v_dir,
        start_date=date(2023, 1, 1),
        end_date=date(2026, 11, 13),
    )

    payload = {"IS": res_is, "V": res_v}
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
