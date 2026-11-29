"""Dot 251 Step 0: Universe & dividend-lookup size inventory for annual-rebalance cash dividend strategy.

STRICTLY COUNTS ONLY. Never reads prices after the final rebalance date of each split
(IS <= 2021-12-31, V <= 2025-12-31), and never computes any returns.

Rebalance dates = last session of each year on `sessions.csv`:
- IS (`data/research244/is`): 2016..2021 (holding years 2017..2022)
- V  (`data/research244/v`):  2022..2025 (holding years 2023..2026; count-only)

For each rebalance date:
- Non-fund symbols (`not is_fund_symbol`: excludes E1VFVN30 and FU*) having a bar on the rebalance date.
- Counts by GTGD20 up to and including rebalance date >= {1B, 5B, 10B} VND, broken down by exchange.
- Counts of symbols with >= 250 symbol bars up to and including the rebalance date (both overall and within each liquidity tier).

Outputs (under `docs/research/dot251_kiemke/`):
- `counts_universe.json`
- `symbols_to_lookup_1b.txt` (A-Z sorted union across IS + V rebalance dates at >= 1B VND)
- `symbols_to_lookup_5b.txt` (A-Z sorted union across IS + V rebalance dates at >= 5B VND)
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

EXCHANGES = ("HOSE", "HNX", "UPCOM")
THRESHOLDS: tuple[tuple[str, float], ...] = (
    ("1b", 1_000_000_000.0),
    ("5b", 5_000_000_000.0),
    ("10b", 10_000_000_000.0),
)
MIN_HISTORY_BARS = 250


@dataclass(slots=True, frozen=True)
class Bar:
    date: date
    close: float
    volume: float


def is_fund_symbol(symbol: str) -> bool:
    return symbol == "E1VFVN30" or symbol.startswith("FU")


def load_sessions_csv(data_dir: Path, max_date: date) -> list[date]:
    sessions: list[date] = []
    with open(data_dir / "sessions.csv", "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            d = date.fromisoformat(row["date"].strip())
            if d <= max_date:
                sessions.append(d)
    sessions.sort()
    return sessions


def load_exchanges_csv(data_dir: Path) -> dict[str, str]:
    exchanges: dict[str, str] = {}
    with open(data_dir / "exchanges.csv", "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            exchanges[row["symbol"].strip()] = (row["exchange"] or "UNKNOWN").strip().upper()
    return exchanges


def load_bars_up_to(data_dir: Path, max_date: date) -> dict[str, list[Bar]]:
    """Load close & volume strictly up to `max_date` (no post-rebalance prices read)."""
    bars_by_sym: dict[str, list[Bar]] = defaultdict(list)
    with gzip.open(data_dir / "stocks_daily.csv.gz", "rt", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            d = date.fromisoformat(row["date"].strip())
            if d > max_date:
                continue
            bars_by_sym[row["symbol"].strip()].append(
                Bar(
                    date=d,
                    close=float(row["close"]),
                    volume=float(row["volume"]),
                )
            )
    for b_list in bars_by_sym.values():
        b_list.sort(key=lambda b: b.date)
    return dict(bars_by_sym)


def rebalance_dates_for_years(sessions: list[date], years: range) -> list[date]:
    by_year: dict[int, list[date]] = defaultdict(list)
    for d in sessions:
        if d.year in years:
            by_year[d.year].append(d)
    return [by_year[y][-1] for y in sorted(by_year)]


def _new_exch_counter() -> dict[str, int]:
    return {e: 0 for e in EXCHANGES}


def _bump_exch(counter: dict[str, int], exch: str) -> None:
    counter[exch] = counter.get(exch, 0) + 1


def _finalize_exch(counter: dict[str, int]) -> dict[str, int]:
    ordered = {e: counter[e] for e in EXCHANGES if e in counter}
    for k in sorted(counter):
        if k not in ordered and counter[k] > 0:
            ordered[k] = counter[k]
    ordered["total"] = sum(ordered.values())
    return ordered


def analyze_split(
    name: str,
    data_dir: Path,
    rebal_years: range,
) -> tuple[dict[str, Any], set[str], set[str]]:
    prelim_max = date(max(rebal_years), 12, 31)
    sessions = load_sessions_csv(data_dir, max_date=prelim_max)
    rebal_dates = rebalance_dates_for_years(sessions, rebal_years)
    max_rebal = max(rebal_dates)

    exchanges = load_exchanges_csv(data_dir)
    bars_by_sym = load_bars_up_to(data_dir, max_date=max_rebal)
    date_to_idx = {
        sym: {b.date: idx for idx, b in enumerate(bars)}
        for sym, bars in bars_by_sym.items()
    }

    union_1b: set[str] = set()
    union_5b: set[str] = set()
    rebal_records: list[dict[str, Any]] = []

    for r_date in rebal_dates:
        sessions_in_dataset_up_to = sum(1 for d in sessions if d <= r_date)
        with_bar_exch = _new_exch_counter()
        ge_250_all_exch = _new_exch_counter()
        tier_exch = {label: _new_exch_counter() for label, _ in THRESHOLDS}
        tier_ge_250_exch = {label: _new_exch_counter() for label, _ in THRESHOLDS}

        for sym in sorted(bars_by_sym):
            if is_fund_symbol(sym):
                continue
            idx_r = date_to_idx[sym].get(r_date)
            if idx_r is None:
                continue

            bars = bars_by_sym[sym]
            exch = exchanges.get(sym, "UNKNOWN")
            has_250 = (idx_r + 1) >= MIN_HISTORY_BARS

            _bump_exch(with_bar_exch, exch)
            if has_250:
                _bump_exch(ge_250_all_exch, exch)

            if idx_r < 19:
                continue
            gtgd20 = sum(b.close * b.volume for b in bars[idx_r - 19 : idx_r + 1]) / 20.0

            for label, min_turn in THRESHOLDS:
                if gtgd20 >= min_turn:
                    _bump_exch(tier_exch[label], exch)
                    if has_250:
                        _bump_exch(tier_ge_250_exch[label], exch)
                    if label == "1b":
                        union_1b.add(sym)
                    elif label == "5b":
                        union_5b.add(sym)

        rebal_records.append(
            {
                "rebalance_date": r_date.isoformat(),
                "holding_year": r_date.year + 1,
                "sessions_in_dataset_up_to_rebal": sessions_in_dataset_up_to,
                "non_fund_with_bar": _finalize_exch(with_bar_exch),
                "non_fund_ge_250_bars": _finalize_exch(ge_250_all_exch),
                "by_threshold": {
                    label: {
                        "all": _finalize_exch(tier_exch[label]),
                        "ge_250_bars": _finalize_exch(tier_ge_250_exch[label]),
                    }
                    for label, _ in THRESHOLDS
                },
            }
        )

    return (
        {
            "dataset": name,
            "rebalance_dates": [r.isoformat() for r in rebal_dates],
            "union_1b_count": len(union_1b),
            "union_5b_count": len(union_5b),
            "by_rebalance_date": rebal_records,
        },
        union_1b,
        union_5b,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Count Dot 251 annual-rebalance universe and dividend lookup symbol lists"
    )
    parser.add_argument("--is-dir", type=Path, default=Path("data/research244/is"))
    parser.add_argument("--v-dir", type=Path, default=Path("data/research244/v"))
    parser.add_argument("--out-dir", type=Path, default=Path("docs/research/dot251_kiemke"))
    args = parser.parse_args()

    res_is, is_1b, is_5b = analyze_split("IS", args.is_dir, range(2016, 2022))
    res_v, v_1b, v_5b = analyze_split("V", args.v_dir, range(2022, 2026))

    union_1b_sorted = sorted(is_1b | v_1b)
    union_5b_sorted = sorted(is_5b | v_5b)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "symbols_to_lookup_1b.txt").write_text(
        "\n".join(union_1b_sorted) + ("\n" if union_1b_sorted else ""),
        encoding="utf-8",
    )
    (args.out_dir / "symbols_to_lookup_5b.txt").write_text(
        "\n".join(union_5b_sorted) + ("\n" if union_5b_sorted else ""),
        encoding="utf-8",
    )

    payload = {
        "IS": res_is,
        "V": res_v,
        "union_across_IS_and_V": {
            "1b_count": len(union_1b_sorted),
            "5b_count": len(union_5b_sorted),
            "1b_only_in_IS": len(is_1b - v_1b),
            "1b_only_in_V": len(v_1b - is_1b),
            "1b_in_both": len(is_1b & v_1b),
            "5b_only_in_IS": len(is_5b - v_5b),
            "5b_only_in_V": len(v_5b - is_5b),
            "5b_in_both": len(is_5b & v_5b),
        },
    }
    (args.out_dir / "counts_universe.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
