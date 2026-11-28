"""Step 5.2 Oracle: row-by-row (symbol, event_date) comparison on IS between
Builder's `scripts.research249_core.detect_d1_events` (after Step 4b) and
Researcher's `count_d1_v2.py` Step 4b.

STRICTLY COUNT/EVENT COMPARISON ONLY.
- Reads ONLY IS (`data/research244/is`, up to 2022-12-30). Never touches `v`.
- Never reads or computes any price/return after event date `t`.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from count_d1_v2 import MIN_TURNOVER, is_d1_bar, load_sessions_csv
from scripts.research191_data import load_exchanges, load_stocks
from scripts.research191_exits import is_liquid
from scripts.research237_core import is_fund_symbol
from scripts.research245_core import detect_ceiling_events
from scripts.research249_core import detect_d1_events
from trading.stock_study import limit_rate

IS_DIR = Path("data/research244/is")
START_DATE = date(2017, 1, 1)
END_DATE = date(2022, 12, 30)


def collect_researcher_4b(
    data_dir: Path,
) -> list[tuple[str, date, str]]:
    """Collect Researcher Step 4b (symbol, event_date, exchange) using count_d1_v2 logic."""
    sessions = load_sessions_csv(data_dir)
    exchanges = load_exchanges(data_dir)
    bars_by_sym = load_stocks(data_dir, end=END_DATE)

    chain_start_events: list[tuple[str, date, str]] = []
    for sym in sorted(bars_by_sym):
        bars = bars_by_sym[sym]
        exch = (exchanges.get(sym, "") or "UNKNOWN").upper()
        band = limit_rate(exch)
        fund = is_fund_symbol(sym)
        if fund:
            continue

        for i, bar in enumerate(bars):
            if i == 0:
                continue
            if bar.date < START_DATE or bar.date > END_DATE:
                continue
            prev_bar = bars[i - 1]
            if not is_d1_bar(bar, prev_bar, band):
                continue
            if not is_liquid(bars, i - 1, min_turnover=MIN_TURNOVER):
                continue
            if i >= 2 and is_d1_bar(prev_bar, bars[i - 2], band):
                continue
            chain_start_events.append((sym, bar.date, exch))

    ce_events = detect_ceiling_events(
        bars_by_symbol=bars_by_sym,
        exchanges=exchanges,
        sessions=sessions,
        min_turnover=MIN_TURNOVER,
        start_date=START_DATE,
    )
    ce_keys = {(ev.symbol, ev.event_date) for ev in ce_events}
    return [ev for ev in chain_start_events if (ev[0], ev[1]) not in ce_keys]


def main() -> None:
    sessions = load_sessions_csv(IS_DIR)
    exchanges = load_exchanges(IS_DIR)
    bars_by_sym = load_stocks(IS_DIR, end=END_DATE)

    builder_evs = detect_d1_events(
        bars_by_symbol=bars_by_sym,
        exchanges=exchanges,
        sessions=sessions,
        min_turnover=MIN_TURNOVER,
        start_date=START_DATE,
        exclude_245=True,
    )
    researcher_evs = collect_researcher_4b(IS_DIR)

    b_keys_list = [(ev.symbol, ev.event_date) for ev in builder_evs]
    r_keys_list = [(sym, d) for sym, d, _ in researcher_evs]

    b_dups = [k for k, c in Counter(b_keys_list).items() if c > 1]
    r_dups = [k for k, c in Counter(r_keys_list).items() if c > 1]

    b_map = {(ev.symbol, ev.event_date): ev.exchange for ev in builder_evs}
    r_map = {(sym, d): exch for sym, d, exch in researcher_evs}

    b_set = set(b_map)
    r_set = set(r_map)

    matched = sorted(b_set & r_set)
    builder_only = sorted(b_set - r_set)
    researcher_only = sorted(r_set - b_set)
    exchange_mismatches = [
        {"symbol": sym, "date": d.isoformat(), "builder_exch": b_map[(sym, d)], "researcher_exch": r_map[(sym, d)]}
        for sym, d in matched
        if b_map[(sym, d)].upper() != r_map[(sym, d)].upper()
    ]

    # Cross-check against docs/research/dot249_kiemke/counts_d1_v2.json
    counts_v2_path = Path("docs/research/dot249_kiemke/counts_d1_v2.json")
    counts_v2_match = None
    if counts_v2_path.exists():
        v2_data = json.loads(counts_v2_path.read_text(encoding="utf-8"))
        v2_4b = v2_data["IS"]["stages"]["4b_exclude_245"]
        r_by_year = dict(sorted(Counter(str(d.year) for _, d in r_set).items()))
        r_by_exch = dict(sorted(Counter(r_map[k] for k in r_set).items()))
        counts_v2_match = (
            len(r_set) == v2_4b["total"]
            and r_by_year == v2_4b["by_year"]
            and r_by_exch == dict(sorted(v2_4b["by_exchange"].items()))
        )

    # Cross-check against Builder's docs/research/dot249/events_summary.json if present
    b_summary_path = Path("docs/research/dot249/events_summary.json")
    builder_summary_match = None
    if b_summary_path.exists():
        bs = json.loads(b_summary_path.read_text(encoding="utf-8"))
        b_by_year = dict(sorted(Counter(str(d.year) for _, d in b_set).items()))
        bs_by_year = {str(k): v for k, v in bs["by_year"].items()}
        builder_summary_match = (len(b_set) == bs["total_events"] and b_by_year == bs_by_year)

    out = {
        "builder_total": len(b_keys_list),
        "researcher_total": len(r_keys_list),
        "builder_duplicates": len(b_dups),
        "researcher_duplicates": len(r_dups),
        "matched_count": len(matched),
        "builder_only_count": len(builder_only),
        "researcher_only_count": len(researcher_only),
        "exchange_mismatch_count": len(exchange_mismatches),
        "counts_d1_v2_json_match": counts_v2_match,
        "builder_events_summary_json_match": builder_summary_match,
        "builder_only_samples_max20": [
            {"symbol": sym, "date": d.isoformat()} for sym, d in builder_only[:20]
        ],
        "researcher_only_samples_max20": [
            {"symbol": sym, "date": d.isoformat()} for sym, d in researcher_only[:20]
        ],
        "exchange_mismatches_max20": exchange_mismatches[:20],
    }

    out_path = Path("docs/research/dot249_kiemke/oracle_compare.json")
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
