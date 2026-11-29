"""Dot 251 Step 2: Cash-dividend coverage & quality audit (counts & aggregates only).

STRICTLY COUNTS & AGGREGATES ONLY:
- Never reads or computes any price after the rebalance date of each split
  (IS <= 2021-12-31, V <= 2025-12-31).
- Never computes dividend yield or forward returns.
- Never writes raw SSI rows into `docs/` (only aggregate counts, quantiles,
  and the 30 symbol names with 0 cash-dividend rows for cross-checking).
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np

EXCHANGES = ("HOSE", "HNX", "UPCOM")
THRESHOLDS: tuple[tuple[str, float], ...] = (
    ("1b", 1_000_000_000.0),
    ("5b", 5_000_000_000.0),
)
ONE_YEAR_DAYS = 365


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
    """Load close & volume strictly up to `max_date` (no post-rebalance prices)."""
    bars_by_sym: dict[str, list[Bar]] = defaultdict(list)
    with gzip.open(data_dir / "stocks_daily.csv.gz", "rt", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            d = date.fromisoformat(row["date"].strip())
            if d > max_date:
                continue
            bars_by_sym[row["symbol"].strip()].append(
                Bar(date=d, close=float(row["close"]), volume=float(row["volume"]))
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


def load_cash_dividends(csv_path: Path) -> tuple[dict[str, list[date]], dict[int, list[float]], dict[tuple[str, int], int]]:
    """Load exright dates per symbol, vnd_per_share by year, and (symbol, year) counts."""
    dates_by_sym: dict[str, list[date]] = defaultdict(list)
    vnd_by_year: dict[int, list[float]] = defaultdict(list)
    count_by_sym_year: dict[tuple[str, int], int] = defaultdict(int)

    with open(csv_path, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            sym = row["symbol"].strip()
            ex_d = date.fromisoformat(row["exright_date"].strip())
            vnd = float(row["vnd_per_share"])
            dates_by_sym[sym].append(ex_d)
            vnd_by_year[ex_d.year].append(vnd)
            count_by_sym_year[(sym, ex_d.year)] += 1

    for ds in dates_by_sym.values():
        ds.sort()
    return dict(dates_by_sym), dict(vnd_by_year), dict(count_by_sym_year)


def has_div_in_window(ex_dates: list[date], start_excl: date, end_incl: date) -> bool:
    return any(start_excl < d <= end_incl for d in ex_dates)


def has_3y_rolling(ex_dates: list[date], r_date: date) -> bool:
    return (
        has_div_in_window(ex_dates, r_date - timedelta(days=ONE_YEAR_DAYS), r_date)
        and has_div_in_window(
            ex_dates, r_date - timedelta(days=2 * ONE_YEAR_DAYS), r_date - timedelta(days=ONE_YEAR_DAYS)
        )
        and has_div_in_window(
            ex_dates, r_date - timedelta(days=3 * ONE_YEAR_DAYS), r_date - timedelta(days=2 * ONE_YEAR_DAYS)
        )
    )


def has_3y_calendar(ex_dates: list[date], r_date: date) -> bool:
    years_present = {d.year for d in ex_dates if d <= r_date}
    y = r_date.year
    return (y in years_present) and ((y - 1) in years_present) and ((y - 2) in years_present)


def _rate(num: int, den: int) -> float:
    return round(num / den, 6) if den > 0 else 0.0


def analyze_split(
    name: str,
    data_dir: Path,
    rebal_years: range,
    div_dates_by_sym: dict[str, list[date]],
    max_gtgd20_by_sym: dict[str, float],
    exch_by_sym: dict[str, str],
) -> dict[str, Any]:
    prelim_max = date(max(rebal_years), 12, 31)
    sessions = load_sessions_csv(data_dir, max_date=prelim_max)
    rebal_dates = rebalance_dates_for_years(sessions, rebal_years)
    max_rebal = max(rebal_dates)

    exchanges = load_exchanges_csv(data_dir)
    exch_by_sym.update(exchanges)
    bars_by_sym = load_bars_up_to(data_dir, max_date=max_rebal)
    date_to_idx = {
        sym: {b.date: idx for idx, b in enumerate(bars)}
        for sym, bars in bars_by_sym.items()
    }

    rebal_records: list[dict[str, Any]] = []

    for r_date in rebal_dates:
        # Build eligible universe per threshold at r_date
        univ_by_tier: dict[str, list[tuple[str, str]]] = {lbl: [] for lbl, _ in THRESHOLDS}

        for sym in sorted(bars_by_sym):
            if is_fund_symbol(sym):
                continue
            idx_r = date_to_idx[sym].get(r_date)
            if idx_r is None or idx_r < 19:
                continue
            bars = bars_by_sym[sym]
            gtgd20 = sum(b.close * b.volume for b in bars[idx_r - 19 : idx_r + 1]) / 20.0
            if gtgd20 > max_gtgd20_by_sym.get(sym, -1.0):
                max_gtgd20_by_sym[sym] = gtgd20
            exch = exchanges.get(sym, "UNKNOWN")
            for lbl, min_turn in THRESHOLDS:
                if gtgd20 >= min_turn:
                    univ_by_tier[lbl].append((sym, exch))

        tier_stats: dict[str, Any] = {}
        start_1y = r_date - timedelta(days=ONE_YEAR_DAYS)
        for lbl, _ in THRESHOLDS:
            items = univ_by_tier[lbl]
            exch_univ = {e: 0 for e in EXCHANGES}
            exch_cov_1y = {e: 0 for e in EXCHANGES}
            exch_cov_3y_roll = {e: 0 for e in EXCHANGES}
            exch_cov_3y_cal = {e: 0 for e in EXCHANGES}

            cov_1y_total = 0
            cov_3y_roll_total = 0
            cov_3y_cal_total = 0

            for sym, exch in items:
                exch_univ[exch] = exch_univ.get(exch, 0) + 1
                ex_dates = div_dates_by_sym.get(sym, [])
                if has_div_in_window(ex_dates, start_1y, r_date):
                    cov_1y_total += 1
                    exch_cov_1y[exch] = exch_cov_1y.get(exch, 0) + 1
                if has_3y_rolling(ex_dates, r_date):
                    cov_3y_roll_total += 1
                    exch_cov_3y_roll[exch] = exch_cov_3y_roll.get(exch, 0) + 1
                if has_3y_calendar(ex_dates, r_date):
                    cov_3y_cal_total += 1
                    exch_cov_3y_cal[exch] = exch_cov_3y_cal.get(exch, 0) + 1

            univ_total = len(items)
            by_exch_out = {}
            for e in EXCHANGES:
                u_e = exch_univ[e]
                by_exch_out[e] = {
                    "universe": u_e,
                    "has_cash_div_1y": exch_cov_1y[e],
                    "rate_1y": _rate(exch_cov_1y[e], u_e),
                    "has_cash_div_3y_rolling": exch_cov_3y_roll[e],
                    "rate_3y_rolling": _rate(exch_cov_3y_roll[e], u_e),
                    "has_cash_div_3y_calendar": exch_cov_3y_cal[e],
                    "rate_3y_calendar": _rate(exch_cov_3y_cal[e], u_e),
                }

            tier_stats[lbl] = {
                "universe": univ_total,
                "has_cash_div_1y": cov_1y_total,
                "rate_1y": _rate(cov_1y_total, univ_total),
                "has_cash_div_3y_rolling": cov_3y_roll_total,
                "rate_3y_rolling": _rate(cov_3y_roll_total, univ_total),
                "has_cash_div_3y_calendar": cov_3y_cal_total,
                "rate_3y_calendar": _rate(cov_3y_cal_total, univ_total),
                "by_exchange": by_exch_out,
            }

        rebal_records.append(
            {
                "rebalance_date": r_date.isoformat(),
                "holding_year": r_date.year + 1,
                "by_threshold": tier_stats,
            }
        )

    return {"dataset": name, "by_rebalance_date": rebal_records}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Dot 251 Step 2: Cash-dividend coverage audit (no returns, no post-rebalance prices)"
    )
    parser.add_argument("--is-dir", type=Path, default=Path("data/research244/is"))
    parser.add_argument("--v-dir", type=Path, default=Path("data/research244/v"))
    parser.add_argument(
        "--div-csv",
        type=Path,
        default=Path("data/corporate_actions/cash_dividends.csv"),
    )
    parser.add_argument(
        "--lookup-1b",
        type=Path,
        default=Path("docs/research/dot251_kiemke/symbols_to_lookup_1b.txt"),
    )
    parser.add_argument("--out-dir", type=Path, default=Path("docs/research/dot251_kiemke"))
    args = parser.parse_args()

    div_dates_by_sym, vnd_by_year, count_by_sym_year = load_cash_dividends(args.div_csv)
    max_gtgd20_by_sym: dict[str, float] = {}
    exch_by_sym: dict[str, str] = {}

    res_is = analyze_split("IS", args.is_dir, range(2016, 2022), div_dates_by_sym, max_gtgd20_by_sym, exch_by_sym)
    res_v = analyze_split("V", args.v_dir, range(2022, 2026), div_dates_by_sym, max_gtgd20_by_sym, exch_by_sym)

    # Item 2: symbols in symbols_to_lookup_1b.txt with zero rows in cash_dividends.csv (2016..2026)
    lookup_1b_syms = [
        line.strip()
        for line in args.lookup_1b.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    no_div_syms = [s for s in lookup_1b_syms if s not in div_dates_by_sym]
    no_div_by_exch = {e: 0 for e in EXCHANGES}
    for s in no_div_syms:
        e = exch_by_sym.get(s, "UNKNOWN")
        no_div_by_exch[e] = no_div_by_exch.get(e, 0) + 1

    no_div_ranked = sorted(
        no_div_syms,
        key=lambda s: (-max_gtgd20_by_sym.get(s, 0.0), s),
    )
    top30_no_div_symbols = no_div_ranked[:30]

    # Item 3: vnd_per_share distribution by year + count of symbols with > 4 payouts in a year
    vnd_dist_by_year: dict[str, Any] = {}
    gt4_by_year: dict[str, int] = {}
    gt4_distinct_syms: set[str] = set()
    for yr in sorted(vnd_by_year):
        arr = np.array(vnd_by_year[yr], dtype=float)
        yr_gt4 = [sym for (sym, y), cnt in count_by_sym_year.items() if y == yr and cnt > 4]
        gt4_by_year[str(yr)] = len(yr_gt4)
        gt4_distinct_syms.update(yr_gt4)
        vnd_dist_by_year[str(yr)] = {
            "count": int(arr.size),
            "min": float(np.min(arr)),
            "p50": float(np.percentile(arr, 50)),
            "p99": float(np.percentile(arr, 99)),
            "max": float(np.max(arr)),
            "symbols_with_gt4_payouts": len(yr_gt4),
        }

    mandatory_note = (
        "Giá trong data/research244 là giá ĐÃ ĐIỀU CHỈNH ngược; lợi suất cổ tức = tiền mặt thô / giá thô. "
        "Chia cổ tức tiền mặt thô cho giá đã điều chỉnh là lỗi nhìn-trước-tương-lai (hệ số điều chỉnh phụ thuộc "
        "vào các sự kiện quyền xảy ra sau ngày xoay r). Bước này KHÔNG tính lợi suất; không có nguồn giá thô "
        "nội bộ không dùng DB/API để đo độ lệch trực tiếp nên ghi nhận: cần nguồn giá thô."
    )

    payload = {
        "coverage": {
            "IS": res_is,
            "V": res_v,
        },
        "no_cash_dividend_in_1b_union": {
            "lookup_1b_total": len(lookup_1b_syms),
            "no_dividend_count": len(no_div_syms),
            "no_dividend_rate": _rate(len(no_div_syms), len(lookup_1b_syms)),
            "by_exchange": {e: no_div_by_exch[e] for e in EXCHANGES if no_div_by_exch.get(e, 0) > 0}
            | {e: no_div_by_exch[e] for e in sorted(no_div_by_exch) if e not in EXCHANGES and no_div_by_exch[e] > 0},
            "top30_by_max_gtgd20_symbols": top30_no_div_symbols,
        },
        "vnd_per_share_by_year": vnd_dist_by_year,
        "payouts_gt4_summary": {
            "symbol_year_cases_gt4": sum(gt4_by_year.values()),
            "distinct_symbols_ever_gt4_in_year": len(gt4_distinct_syms),
            "by_year": gt4_by_year,
        },
        "price_adjustment_note": mandatory_note,
        "raw_price_deviation_status": "cần nguồn giá thô",
    }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "coverage.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # Render concise markdown report (aggregates & symbol names only, zero raw SSI rows)
    md_lines = [
        "# Đợt 251 Bước 2 — Kiểm độ phủ dữ liệu cổ tức tiền mặt",
        "",
        f"> **Lưu ý bắt buộc:** {mandatory_note}",
        "> **Trạng thái đo lệch giá đã điều chỉnh vs giá thô:** **cần nguồn giá thô**.",
        "",
        "## 1. Độ phủ cổ tức tiền mặt tại các ngày xoay",
        "",
        "- Cửa sổ 1 năm: `exright_date ∈ (r - 365 ngày, r]`.",
        "- Cửa sổ 3 năm liền trước: báo cả hai cách đếm — **3×365 ngày** (`(r-1095d, r-730d]`, `(r-730d, r-365d]`, `(r-365d, r]`) và **3 năm lịch** (`r.year-2..r.year` tới `r`). Lưu ý `cash_dividends.csv` bắt đầu từ `2016-01-05` nên `2016-12-30` và `2017-12-29` đều có 0 mã đủ 3 năm.",
        "",
        "| Tập | Ngày xoay (`r`) | Ngưỡng | Universe | Có CT 1Y (%) | Theo sàn 1Y (HOSE / HNX / UPCOM) | Có CT 3Y rolling (%) | Có CT 3Y lịch (%) |",
        "|:---|:---|:---|---:|---:|:---|---:|---:|",
    ]
    for split_name, split_data in (("IS", res_is), ("V", res_v)):
        for rec in split_data["by_rebalance_date"]:
            r_d = rec["rebalance_date"]
            for lbl in ("1b", "5b"):
                st = rec["by_threshold"][lbl]
                be = st["by_exchange"]
                ex_str = " / ".join(
                    f"{be[e]['has_cash_div_1y']}/{be[e]['universe']}" for e in EXCHANGES
                )
                md_lines.append(
                    f"| {split_name} | {r_d} | {lbl.upper()} | {st['universe']} "
                    f"| {st['has_cash_div_1y']} ({st['rate_1y']*100:.1f}%) "
                    f"| {ex_str} "
                    f"| {st['has_cash_div_3y_rolling']} ({st['rate_3y_rolling']*100:.1f}%) "
                    f"| {st['has_cash_div_3y_calendar']} ({st['rate_3y_calendar']*100:.1f}%) |"
                )

    no_div = payload["no_cash_dividend_in_1b_union"]
    md_lines.extend(
        [
            "",
            "## 2. Mã trong `symbols_to_lookup_1b.txt` không có cổ tức tiền mặt (2016–2026)",
            "",
            f"- Tổng số mã không có dòng nào trong `cash_dividends.csv`: **{no_div['no_dividend_count']} / {no_div['lookup_1b_total']}** ({no_div['no_dividend_rate']*100:.2f}%).",
            "- Theo sàn: " + ", ".join(f"{k}: {v}" for k, v in no_div["by_exchange"].items()) + ".",
            "- **30 mã có GTGD20 lớn nhất cần tra chéo (chỉ tên mã):**",
            "  " + ", ".join(top30_no_div_symbols),
            "",
            "## 3. Phân bố `vnd_per_share` theo năm và số mã > 4 lần trả/năm",
            "",
            "| Năm | Số sự kiện | Min | p50 | p99 | Max | Số mã > 4 lần trả/năm |",
            "|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for yr_str, stats in vnd_dist_by_year.items():
        md_lines.append(
            f"| {yr_str} | {stats['count']} | {stats['min']:.0f} | {stats['p50']:.0f} | {stats['p99']:.0f} | {stats['max']:.0f} | {stats['symbols_with_gt4_payouts']} |"
        )
    md_lines.extend(
        [
            "",
            f"- Tổng số trường hợp `(mã, năm)` có `> 4` lần trả trong một năm: **{payload['payouts_gt4_summary']['symbol_year_cases_gt4']}** (gồm **{payload['payouts_gt4_summary']['distinct_symbols_ever_gt4_in_year']}** mã riêng biệt).",
            "",
            "## Lệnh chạy lại",
            "",
            "```bash",
            "uv run python docs/research/dot251_kiemke/coverage.py",
            "```",
        ]
    )

    (args.out_dir / "coverage.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
