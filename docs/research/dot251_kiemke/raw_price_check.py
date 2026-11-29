"""Dot 251 Step 3: SSI marketFile raw-price coverage & date-alignment check.

STRICTLY COUNTS & DATE-ALIGNMENT ONLY.
- Never computes dividend yields, portfolio returns, or rankings.
- Never writes raw SSI rows into `docs/` (only aggregate counts, match rates,
  and missing symbol names at rebalance dates).
- Run with:
  `uv run --no-project --with pyarrow --with pandas python docs/research/dot251_kiemke/raw_price_check.py`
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

import pandas as pd

EXCHANGES = ("HOSE", "HNX", "UPCOM")
THRESHOLDS: tuple[tuple[str, float], ...] = (
    ("1b", 1_000_000_000.0),
    ("5b", 5_000_000_000.0),
)
RATIO_CHANGE_TOL = 1e-4
RET_MATCH_TOL = 1e-3


@dataclass(slots=True, frozen=True)
class Bar244:
    date: date
    close: float
    volume: float


@dataclass(slots=True, frozen=True)
class SsiBar:
    vn_date: date
    utc_date: date
    close_raw: float
    close_adj: float


def is_fund_symbol(symbol: str) -> bool:
    return symbol == "E1VFVN30" or symbol.startswith("FU")


def load_sessions_csv(data_dir: Path, max_date: date | None = None) -> list[date]:
    sessions: list[date] = []
    with open(data_dir / "sessions.csv", "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            d = date.fromisoformat(row["date"].strip())
            if max_date is None or d <= max_date:
                sessions.append(d)
    sessions.sort()
    return sessions


def load_exchanges_csv(data_dir: Path) -> dict[str, str]:
    exchanges: dict[str, str] = {}
    with open(data_dir / "exchanges.csv", "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            exchanges[row["symbol"].strip()] = (row["exchange"] or "UNKNOWN").strip().upper()
    return exchanges


def load_bars_244(data_dir: Path, max_date: date | None = None) -> dict[str, list[Bar244]]:
    bars_by_sym: dict[str, list[Bar244]] = defaultdict(list)
    with gzip.open(data_dir / "stocks_daily.csv.gz", "rt", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            d = date.fromisoformat(row["date"].strip())
            if max_date is not None and d > max_date:
                continue
            bars_by_sym[row["symbol"].strip()].append(
                Bar244(date=d, close=float(row["close"]), volume=float(row["volume"]))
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


def load_ssi_parquet(parquet_path: Path) -> tuple[list[SsiBar], int, int, int]:
    """Load one SSI parquet file -> (deduped sorted SsiBar list, null_cnt, le_zero_cnt, dup_cnt)."""
    df = pd.read_parquet(
        parquet_path,
        columns=["trading_date", "close_price", "close_price_adjusted"],
    )
    if df.empty:
        return [], 0, 0, 0

    df = df.sort_values("trading_date", kind="mergesort")
    utc_dates = df["trading_date"].dt.date.tolist()
    vn_dates = (df["trading_date"] + pd.Timedelta(hours=7)).dt.date.tolist()
    cp_raw_list = df["close_price"].tolist()
    cp_adj_list = df["close_price_adjusted"].tolist()

    null_cnt = 0
    le_zero_cnt = 0
    dup_cnt = 0
    by_vn_date: dict[date, SsiBar] = {}

    for vn_d, utc_d, raw_v, adj_v in zip(vn_dates, utc_dates, cp_raw_list, cp_adj_list, strict=True):
        if raw_v is None or pd.isna(raw_v):
            null_cnt += 1
            continue
        raw_f = float(raw_v)
        adj_f = float(adj_v) if (adj_v is not None and not pd.isna(adj_v)) else 0.0
        if raw_f <= 0.0:
            le_zero_cnt += 1
        if vn_d in by_vn_date:
            dup_cnt += 1
        by_vn_date[vn_d] = SsiBar(
            vn_date=vn_d,
            utc_date=utc_d,
            close_raw=raw_f,
            close_adj=adj_f,
        )

    bars = [by_vn_date[d] for d in sorted(by_vn_date)]
    return bars, null_cnt, le_zero_cnt, dup_cnt


def _rate(num: int, den: int) -> float:
    return round(num / den, 6) if den > 0 else 0.0


def check_rebalance_coverage(
    split_name: str,
    data_dir: Path,
    rebal_years: range,
    ssi_close_by_sym: dict[str, dict[date, float]],
) -> tuple[dict[str, Any], dict[str, set[str]]]:
    prelim_max = date(max(rebal_years), 12, 31)
    sessions = load_sessions_csv(data_dir, max_date=prelim_max)
    rebal_dates = rebalance_dates_for_years(sessions, rebal_years)
    max_rebal = max(rebal_dates)
    exchanges = load_exchanges_csv(data_dir)
    bars_by_sym = load_bars_244(data_dir, max_date=max_rebal)
    date_to_idx = {
        sym: {b.date: idx for idx, b in enumerate(bars)}
        for sym, bars in bars_by_sym.items()
    }

    missing_union: dict[str, set[str]] = {"1b": set(), "5b": set()}
    records: list[dict[str, Any]] = []

    for r_date in rebal_dates:
        univ_by_tier: dict[str, list[tuple[str, str]]] = {lbl: [] for lbl, _ in THRESHOLDS}
        for sym in sorted(bars_by_sym):
            if is_fund_symbol(sym):
                continue
            idx_r = date_to_idx[sym].get(r_date)
            if idx_r is None or idx_r < 19:
                continue
            bars = bars_by_sym[sym]
            gtgd20 = sum(b.close * b.volume for b in bars[idx_r - 19 : idx_r + 1]) / 20.0
            exch = exchanges.get(sym, "UNKNOWN")
            for lbl, min_turn in THRESHOLDS:
                if gtgd20 >= min_turn:
                    univ_by_tier[lbl].append((sym, exch))

        tier_out: dict[str, Any] = {}
        for lbl, _ in THRESHOLDS:
            items = univ_by_tier[lbl]
            covered = 0
            missing_syms: list[str] = []
            missing_by_exch = {e: 0 for e in EXCHANGES}

            for sym, exch in items:
                raw_c = ssi_close_by_sym.get(sym, {}).get(r_date)
                if raw_c is not None and raw_c > 0.0:
                    covered += 1
                else:
                    missing_syms.append(sym)
                    missing_by_exch[exch] = missing_by_exch.get(exch, 0) + 1
                    missing_union[lbl].add(sym)

            missing_syms.sort()
            tier_out[lbl] = {
                "universe": len(items),
                "covered_raw_gt0": covered,
                "coverage_rate": _rate(covered, len(items)),
                "missing_count": len(missing_syms),
                "missing_by_exchange": {e: missing_by_exch[e] for e in EXCHANGES if missing_by_exch.get(e, 0) > 0}
                | {e: missing_by_exch[e] for e in sorted(missing_by_exch) if e not in EXCHANGES and missing_by_exch[e] > 0},
                "missing_symbols": missing_syms,
            }

        records.append(
            {
                "rebalance_date": r_date.isoformat(),
                "holding_year": r_date.year + 1,
                "by_threshold": tier_out,
            }
        )

    return {"dataset": split_name, "by_rebalance_date": records}, missing_union


def lookup_r244(
    d_prev: date,
    d_curr: date,
    is_closes: dict[date, float],
    v_closes: dict[date, float],
) -> float | None:
    """Compute r_244 = close_t / close_{t-1} - 1 within the same split (IS or V)."""
    c1 = is_closes.get(d_curr)
    c0 = is_closes.get(d_prev)
    if c1 is not None and c0 is not None and c0 > 0.0 and c1 > 0.0:
        return (c1 / c0) - 1.0
    c1_v = v_closes.get(d_curr)
    c0_v = v_closes.get(d_prev)
    if c1_v is not None and c0_v is not None and c0_v > 0.0 and c1_v > 0.0:
        return (c1_v / c0_v) - 1.0
    return None


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Dot 251 Step 3: Check SSI marketFile raw-price coverage and date alignment"
    )
    parser.add_argument("--is-dir", type=Path, default=Path("data/research244/is"))
    parser.add_argument("--v-dir", type=Path, default=Path("data/research244/v"))
    parser.add_argument("--ssi-dir", type=Path, default=Path("data/ssi_marketfile/1d"))
    parser.add_argument("--out-dir", type=Path, default=Path("docs/research/dot251_kiemke"))
    args = parser.parse_args()

    # Load all SSI parquets
    parquet_files = sorted(args.ssi_dir.glob("*.parquet"))
    ssi_bars_by_sym: dict[str, list[SsiBar]] = {}
    ssi_close_by_sym: dict[str, dict[date, float]] = {}
    ssi_all_vn_dates: set[date] = set()

    null_syms: dict[str, int] = {}
    le_zero_syms: dict[str, int] = {}
    dup_date_syms: dict[str, int] = {}
    total_ssi_rows = 0
    total_le_zero_rows = 0

    for pq in parquet_files:
        sym = pq.stem
        bars, null_cnt, le_zero_cnt, dup_cnt = load_ssi_parquet(pq)
        ssi_bars_by_sym[sym] = bars
        ssi_close_by_sym[sym] = {b.vn_date: b.close_raw for b in bars}
        for b in bars:
            ssi_all_vn_dates.add(b.vn_date)
        total_ssi_rows += len(bars)
        if null_cnt > 0:
            null_syms[sym] = null_cnt
        if le_zero_cnt > 0:
            le_zero_syms[sym] = le_zero_cnt
            total_le_zero_rows += le_zero_cnt
        if dup_cnt > 0:
            dup_date_syms[sym] = dup_cnt

    # 1. Coverage at rebalance dates
    cov_is, miss_is = check_rebalance_coverage("IS", args.is_dir, range(2016, 2022), ssi_close_by_sym)
    cov_v, miss_v = check_rebalance_coverage("V", args.v_dir, range(2022, 2026), ssi_close_by_sym)

    exch_all = load_exchanges_csv(args.is_dir)
    exch_all.update(load_exchanges_csv(args.v_dir))

    def _summarize_missing_union(syms: set[str]) -> dict[str, Any]:
        by_e = {e: 0 for e in EXCHANGES}
        for s in syms:
            e = exch_all.get(s, "UNKNOWN")
            by_e[e] = by_e.get(e, 0) + 1
        return {
            "count": len(syms),
            "by_exchange": {k: by_e[k] for k in EXCHANGES if by_e.get(k, 0) > 0}
            | {k: by_e[k] for k in sorted(by_e) if k not in EXCHANGES and by_e[k] > 0},
            "symbols": sorted(syms),
        }

    # 2 & 3. Load full IS + V bars and sessions (ONLY for date alignment and session diff)
    is_sessions = load_sessions_csv(args.is_dir)
    v_sessions = load_sessions_csv(args.v_dir)
    all_r244_sessions = sorted(set(is_sessions) | set(v_sessions))
    r244_sess_idx = {d: i for i, d in enumerate(all_r244_sessions)}
    r244_max_date = all_r244_sessions[-1]
    r244_min_date = all_r244_sessions[0]

    is_bars = load_bars_244(args.is_dir)
    v_bars = load_bars_244(args.v_dir)

    is_close_map = {sym: {b.date: b.close for b in bl} for sym, bl in is_bars.items()}
    v_close_map = {sym: {b.date: b.close for b in bl} for sym, bl in v_bars.items()}

    # 2. Return & date-alignment check on non-event consecutive SSI bars
    modes = ("exact_vn", "sess_minus_1", "sess_plus_1", "cal_minus_1", "cal_plus_1", "raw_utc_no_shift")
    compared_cnt = {m: 0 for m in modes}
    matched_cnt = {m: 0 for m in modes}
    non_event_pairs_total = 0

    for sym, s_bars in ssi_bars_by_sym.items():
        ic = is_close_map.get(sym, {})
        vc = v_close_map.get(sym, {})
        for i in range(1, len(s_bars)):
            b0 = s_bars[i - 1]
            b1 = s_bars[i]
            if b0.close_raw <= 0.0 or b1.close_raw <= 0.0 or b0.close_adj <= 0.0 or b1.close_adj <= 0.0:
                continue
            ratio0 = b0.close_raw / b0.close_adj
            ratio1 = b1.close_raw / b1.close_adj
            if abs((ratio1 / ratio0) - 1.0) > RATIO_CHANGE_TOL:
                continue

            non_event_pairs_total += 1
            r_ssi = (b1.close_raw / b0.close_raw) - 1.0

            # Exact VN date
            r_0 = lookup_r244(b0.vn_date, b1.vn_date, ic, vc)
            if r_0 is not None:
                compared_cnt["exact_vn"] += 1
                if abs(r_ssi - r_0) < RET_MATCH_TOL:
                    matched_cnt["exact_vn"] += 1

            # Market-session shift -1 and +1
            i0 = r244_sess_idx.get(b0.vn_date)
            i1 = r244_sess_idx.get(b1.vn_date)
            if i0 is not None and i1 is not None:
                if i0 - 1 >= 0 and i1 - 1 >= 0:
                    r_sm1 = lookup_r244(all_r244_sessions[i0 - 1], all_r244_sessions[i1 - 1], ic, vc)
                    if r_sm1 is not None:
                        compared_cnt["sess_minus_1"] += 1
                        if abs(r_ssi - r_sm1) < RET_MATCH_TOL:
                            matched_cnt["sess_minus_1"] += 1
                if i0 + 1 < len(all_r244_sessions) and i1 + 1 < len(all_r244_sessions):
                    r_sp1 = lookup_r244(all_r244_sessions[i0 + 1], all_r244_sessions[i1 + 1], ic, vc)
                    if r_sp1 is not None:
                        compared_cnt["sess_plus_1"] += 1
                        if abs(r_ssi - r_sp1) < RET_MATCH_TOL:
                            matched_cnt["sess_plus_1"] += 1

            # Calendar shift -1 and +1
            r_cm1 = lookup_r244(b0.vn_date - timedelta(days=1), b1.vn_date - timedelta(days=1), ic, vc)
            if r_cm1 is not None:
                compared_cnt["cal_minus_1"] += 1
                if abs(r_ssi - r_cm1) < RET_MATCH_TOL:
                    matched_cnt["cal_minus_1"] += 1

            r_cp1 = lookup_r244(b0.vn_date + timedelta(days=1), b1.vn_date + timedelta(days=1), ic, vc)
            if r_cp1 is not None:
                compared_cnt["cal_plus_1"] += 1
                if abs(r_ssi - r_cp1) < RET_MATCH_TOL:
                    matched_cnt["cal_plus_1"] += 1

            # Raw UTC date (no +7h shift)
            r_utc = lookup_r244(b0.utc_date, b1.utc_date, ic, vc)
            if r_utc is not None:
                compared_cnt["raw_utc_no_shift"] += 1
                if abs(r_ssi - r_utc) < RET_MATCH_TOL:
                    matched_cnt["raw_utc_no_shift"] += 1

    alignment_summary = {
        m: {
            "compared_pairs": compared_cnt[m],
            "matched_pairs_lt_1e3": matched_cnt[m],
            "match_rate": _rate(matched_cnt[m], compared_cnt[m]),
        }
        for m in modes
    }

    # 3. Session diffs by year (both market-level and symbol-session level across the 612 symbols)
    r244_sess_set = set(all_r244_sessions)
    all_years = sorted({d.year for d in r244_sess_set} | {d.year for d in ssi_all_vn_dates})

    market_sessions_by_year: dict[str, Any] = {}
    for yr in all_years:
        r_yr = {d for d in r244_sess_set if d.year == yr}
        s_yr = {d for d in ssi_all_vn_dates if d.year == yr}
        r_only = sorted(r_yr - s_yr)
        s_only = sorted(s_yr - r_yr)
        s_only_within_r244_span = [d for d in s_only if r244_min_date <= d <= r244_max_date]
        s_only_after_r244_end = [d for d in s_only if d > r244_max_date]
        market_sessions_by_year[str(yr)] = {
            "r244_sessions": len(r_yr),
            "ssi_dates": len(s_yr),
            "r244_only_count": len(r_only),
            "r244_only_dates_if_le15": [d.isoformat() for d in r_only] if len(r_only) <= 15 else None,
            "ssi_only_count": len(s_only),
            "ssi_only_within_r244_span": len(s_only_within_r244_span),
            "ssi_only_after_r244_end": len(s_only_after_r244_end),
            "ssi_only_dates_if_le15": [d.isoformat() for d in s_only] if len(s_only) <= 15 else None,
        }

    # Symbol-session level across the 612 symbols
    sym_sess_r244_only: dict[int, int] = defaultdict(int)
    sym_sess_ssi_only: dict[int, int] = defaultdict(int)
    sym_sess_ssi_only_in_span: dict[int, int] = defaultdict(int)
    sym_sess_ssi_only_after_span: dict[int, int] = defaultdict(int)
    sym_sess_both: dict[int, int] = defaultdict(int)

    for sym in sorted(ssi_bars_by_sym):
        r_dates = set(is_close_map.get(sym, {})) | set(v_close_map.get(sym, {}))
        s_dates = set(ssi_close_by_sym.get(sym, {}))
        for d in r_dates & s_dates:
            sym_sess_both[d.year] += 1
        for d in r_dates - s_dates:
            sym_sess_r244_only[d.year] += 1
        for d in s_dates - r_dates:
            sym_sess_ssi_only[d.year] += 1
            if d <= r244_max_date:
                sym_sess_ssi_only_in_span[d.year] += 1
            else:
                sym_sess_ssi_only_after_span[d.year] += 1

    sym_sessions_by_year = {
        str(yr): {
            "both": sym_sess_both[yr],
            "r244_only": sym_sess_r244_only[yr],
            "ssi_only": sym_sess_ssi_only[yr],
            "ssi_only_within_r244_span": sym_sess_ssi_only_in_span[yr],
            "ssi_only_after_r244_end": sym_sess_ssi_only_after_span[yr],
        }
        for yr in all_years
    }

    payload = {
        "meta": {
            "parquet_files_count": len(parquet_files),
            "total_ssi_rows_deduped": total_ssi_rows,
            "ssi_vn_date_min": min(ssi_all_vn_dates).isoformat(),
            "ssi_vn_date_max": max(ssi_all_vn_dates).isoformat(),
            "r244_date_min": r244_min_date.isoformat(),
            "r244_date_max": r244_max_date.isoformat(),
            "ratio_change_tol": RATIO_CHANGE_TOL,
            "return_match_tol": RET_MATCH_TOL,
        },
        "coverage_at_rebalance": {
            "IS": cov_is,
            "V": cov_v,
            "missing_union_1b": _summarize_missing_union(miss_is["1b"] | miss_v["1b"]),
            "missing_union_5b": _summarize_missing_union(miss_is["5b"] | miss_v["5b"]),
        },
        "date_alignment": {
            "non_event_consecutive_ssi_pairs": non_event_pairs_total,
            "results": alignment_summary,
        },
        "session_diff_by_year": {
            "market_level": market_sessions_by_year,
            "symbol_session_level_612_syms": sym_sessions_by_year,
        },
        "data_quality": {
            "symbols_with_null_close_price": len(null_syms),
            "symbols_with_close_price_le_0": len(le_zero_syms),
            "total_rows_close_price_le_0": total_le_zero_rows,
            "symbols_with_duplicate_vn_date": len(dup_date_syms),
        },
    }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "raw_price_check.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # Render Markdown report (aggregates + missing symbol names only, zero raw rows)
    md_lines = [
        "# Đợt 251 Bước 3 — Kiểm giá thô SSI marketFile",
        "",
        f"- **Số file parquet SSI:** `{len(parquet_files)}` (khoảng ngày VN: `{payload['meta']['ssi_vn_date_min']}` → `{payload['meta']['ssi_vn_date_max']}`; tổng `{total_ssi_rows}` dòng sau khử trùng ngày).",
        f"- **Khoảng ngày `research244` (IS + V):** `{r244_min_date}` → `{r244_max_date}`.",
        "",
        "## 1. Độ phủ `close_price > 0` tại các ngày xoay",
        "",
        "| Tập | Ngày xoay | Ngưỡng | Universe | Có giá thô | Tỷ lệ | Thiếu | Thiếu theo sàn | Mã thiếu |",
        "|:---|:---|:---|---:|---:|---:|---:|:---|:---|",
    ]
    for sp_name, sp_data in (("IS", cov_is), ("V", cov_v)):
        for rec in sp_data["by_rebalance_date"]:
            r_d = rec["rebalance_date"]
            for lbl in ("1b", "5b"):
                st = rec["by_threshold"][lbl]
                ex_str = ", ".join(f"{k}:{v}" for k, v in st["missing_by_exchange"].items()) or "—"
                ms_str = ", ".join(st["missing_symbols"]) if st["missing_symbols"] else "—"
                md_lines.append(
                    f"| {sp_name} | {r_d} | {lbl.upper()} | {st['universe']} | {st['covered_raw_gt0']} | {st['coverage_rate']*100:.2f}% | {st['missing_count']} | {ex_str} | {ms_str} |"
                )

    mu1 = payload["coverage_at_rebalance"]["missing_union_1b"]
    mu5 = payload["coverage_at_rebalance"]["missing_union_5b"]
    md_lines.extend(
        [
            "",
            f"- **Union mã thiếu ở ngưỡng 1 tỷ:** `{mu1['count']}` mã ({mu1['by_exchange']}): {', '.join(mu1['symbols']) or '—'}.",
            f"- **Union mã thiếu ở ngưỡng 5 tỷ:** `{mu5['count']}` mã ({mu5['by_exchange']}): {', '.join(mu5['symbols']) or '—'}.",
            "",
            "## 2. Đối chiếu khớp ngày (`|r_ssi_raw - r_244| < 1e-3` trên các phiên không sự kiện)",
            "",
            f"- Tổng cặp phiên SSI liên tiếp không đổi tỷ lệ `close_price / close_price_adjusted` (`<= {RATIO_CHANGE_TOL}`): `{non_event_pairs_total}`.",
            "",
            "| Cách ghép ngày | Số cặp so | Số cặp `|lệch| < 1e-3` | Tỷ lệ khớp |",
            "|:---|---:|---:|---:|",
        ]
    )
    mode_labels = {
        "exact_vn": "Đúng ngày VN `(trading_date + 7h).date()`",
        "sess_minus_1": "Lệch -1 phiên thị trường",
        "sess_plus_1": "Lệch +1 phiên thị trường",
        "cal_minus_1": "Lệch -1 ngày lịch",
        "cal_plus_1": "Lệch +1 ngày lịch",
        "raw_utc_no_shift": "Không cộng +7h (`trading_date.date()` UTC)",
    }
    for m in modes:
        a = alignment_summary[m]
        md_lines.append(
            f"| {mode_labels[m]} | {a['compared_pairs']} | {a['matched_pairs_lt_1e3']} | {a['match_rate']*100:.2f}% |"
        )

    md_lines.extend(
        [
            "",
            "## 3. Phiên lệch theo năm và chất lượng dữ liệu",
            "",
            f"- **Số mã có `close_price <= 0`:** `{len(le_zero_syms)}` mã (tổng `{total_le_zero_rows}` dòng). Null `close_price`: `{len(null_syms)}` mã. Trùng ngày VN: `{len(dup_date_syms)}` mã.",
            "",
            "### 3a. Mức ngày phiên thị trường theo năm",
            "",
            "| Năm | Phiên `244` | Ngày `SSI` | `244` có, `SSI` không | `SSI` có, `244` không (trong hạn `244` / sau `2026-11-13`) |",
            "|---:|---:|---:|---:|---:|",
        ]
    )
    for yr_s, ms in market_sessions_by_year.items():
        md_lines.append(
            f"| {yr_s} | {ms['r244_sessions']} | {ms['ssi_dates']} | {ms['r244_only_count']} | {ms['ssi_only_count']} ({ms['ssi_only_within_r244_span']} / {ms['ssi_only_after_r244_end']}) |"
        )

    md_lines.extend(
        [
            "",
            "### 3b. Mức `(mã, phiên)` trên 612 mã theo năm",
            "",
            "| Năm | Khớp cả hai | `244` có, `SSI` không | `SSI` có, `244` không (trong hạn `244` / sau `2026-11-13`) |",
            "|---:|---:|---:|---:|",
        ]
    )
    for yr_s, ss in sym_sessions_by_year.items():
        md_lines.append(
            f"| {yr_s} | {ss['both']} | {ss['r244_only']} | {ss['ssi_only']} ({ss['ssi_only_within_r244_span']} / {ss['ssi_only_after_r244_end']}) |"
        )

    md_lines.extend(
        [
            "",
            "## Lệnh chạy lại",
            "",
            "```bash",
            "uv run --no-project --with pyarrow --with pandas python docs/research/dot251_kiemke/raw_price_check.py",
            "```",
        ]
    )
    (args.out_dir / "raw_price_check.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
