"""Event-counting script for December Hypothesis #2 pre-check (Dot 249).

STRICTLY COUNTS EVENTS ONLY.
Never reads or computes any price, return, or trade outcome after event date `t`.
Uses only `data/research244/is` (t: 2017-01-01..2022-12-30) and
`data/research244/v` (t: 2023-01-01..2026-11-13), using earlier bars in each
dataset solely as lookback up to `t-1` (and `t-20..t-1` for GTGD20).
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

LIMIT_BY_EXCHANGE: dict[str, float] = {
    "HOSE": 0.07,
    "HNX": 0.10,
    "UPCOM": 0.15,
}
DEFAULT_LIMIT_RATE = 0.07
MIN_TURNOVER = 1_000_000_000.0  # 1 billion VND (GTGD20 up to t-1)
EXCHANGES = ("HOSE", "HNX", "UPCOM")


@dataclass(slots=True, frozen=True)
class Bar:
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: float


def is_fund_symbol(symbol: str) -> bool:
    """Exclude fund certificates (E1VFVN30, FU*) per research237_core."""
    return symbol == "E1VFVN30" or symbol.startswith("FU")


def limit_rate(exchange: str | None) -> float:
    return LIMIT_BY_EXCHANGE.get((exchange or "").upper(), DEFAULT_LIMIT_RATE)


def load_dataset(
    data_dir: Path,
) -> tuple[list[date], dict[str, str], dict[str, list[Bar]]]:
    """Load sessions, exchanges, and daily bars sorted by date."""
    sessions: list[date] = []
    with open(data_dir / "sessions.csv", "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            sessions.append(date.fromisoformat(row["date"]))
    sessions.sort()

    exchanges: dict[str, str] = {}
    with open(data_dir / "exchanges.csv", "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            exchanges[row["symbol"]] = (row["exchange"] or "HOSE").upper()

    bars_by_sym: dict[str, list[Bar]] = defaultdict(list)
    with gzip.open(data_dir / "stocks_daily.csv.gz", "rt", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            bars_by_sym[row["symbol"]].append(
                Bar(
                    date=date.fromisoformat(row["date"]),
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    volume=float(row["volume"]),
                )
            )
    for b_list in bars_by_sym.values():
        b_list.sort(key=lambda b: b.date)

    return sessions, exchanges, dict(bars_by_sym)


def is_floor_return(ret: float, band: float) -> bool:
    return (-band - 0.02) <= ret <= (-band + 0.005)


def is_san_khoa_bar(b: Bar, prev_b: Bar, band: float) -> bool:
    ret = b.close / prev_b.close - 1.0
    return is_floor_return(ret, band) and abs(b.close - b.low) <= 1e-9


def precompute_gtgd20_prev(bars: list[Bar]) -> list[float | None]:
    """Return GTGD20 = mean(close * volume over [i-20 : i]) at each index i."""
    n = len(bars)
    out: list[float | None] = [None] * n
    pref = [0.0] * (n + 1)
    for i, b in enumerate(bars):
        pref[i + 1] = pref[i] + b.close * b.volume
    for i in range(20, n):
        out[i] = (pref[i] - pref[i - 20]) / 20.0
    return out


def _empty_bucket() -> dict[str, object]:
    return {
        "total": 0,
        "by_year": defaultdict(int),
        "by_exchange": defaultdict(int),
    }


def _bump(bucket: dict[str, object], yr: int, exch: str) -> None:
    bucket["total"] = int(bucket["total"]) + 1
    by_y = bucket["by_year"]
    by_e = bucket["by_exchange"]
    assert isinstance(by_y, defaultdict) and isinstance(by_e, defaultdict)
    by_y[yr] += 1
    by_e[exch] += 1


def _finalize_bucket(bucket: dict[str, object]) -> dict[str, object]:
    by_y = bucket["by_year"]
    by_e = bucket["by_exchange"]
    assert isinstance(by_y, defaultdict) and isinstance(by_e, defaultdict)
    return {
        "total": bucket["total"],
        "by_year": {str(k): by_y[k] for k in sorted(by_y)},
        "by_exchange": {k: by_e[k] for k in EXCHANGES if by_e[k] > 0}
        | {k: by_e[k] for k in sorted(by_e) if k not in EXCHANGES},
    }


def analyze_dataset(
    name: str,
    data_dir: Path,
    start_date: date,
    end_date: date,
    compute_dot240_overlap: bool = False,
) -> dict[str, object]:
    sessions, exchanges, bars_by_sym = load_dataset(data_dir)
    sess_idx = {d: idx for idx, d in enumerate(sessions)}

    # --- Candidate A buckets ---
    a_stages = [
        "1_raw",
        "2_no_fund",
        "3_liquid_gtgd20_1b",
        "4_chain_start_prev_close_not_floor",
        "4b_chain_start_prev_low_not_floor",
        "4c_chain_start_prev_not_sankhoa",
        "5_chain_start_and_consec_session",
        "5_sub_full_lock_high_eq_low",
        "5_sub_intraday_range_high_gt_low",
    ]
    a_counts = {s: _empty_bucket() for s in a_stages}

    # --- Candidate C buckets ---
    c_stages = [
        "1_raw_gap_ge_band_scaled",
        "2_no_fund",
        "3_liquid_gtgd20_1b",
        "4_not_limit_at_open_005",
        "4_alt_not_limit_at_open_001",
        "5_consec_session",
        "6_chain_start",
        "6_sub_gap_up",
        "6_sub_gap_down",
        "4_alt_flat4pct_all_exch_not_limit_consec",
    ]
    c_counts = {s: _empty_bucket() for s in c_stages}

    # --- Candidate D (proposed 4th candidates) ---
    d_stages = [
        "D1_floor_touch_reversal_close_ge_prev",
        "D1b_floor_touch_reversal_close_gt_open_upper70",
        "D2_floor_lock_release_streak2",
        "D3_gap_down_absorption_close_gt_prev",
    ]
    d_counts = {s: _empty_bucket() for s in d_stages}

    # --- Candidate B per-day accumulators ---
    # Keyed by day -> exchange/all -> stage -> [floor_count, total_count]
    # Stages: raw, no_fund, liquid
    # Floor definitions: close_floor (r <= -band+0.005 & >= -band-0.02),
    #   close_eq_low_floor (same + close==low), intrabar_floor (low/prev_close - 1 <= -band+0.005 & >= -band-0.02)
    b_daily: dict[date, dict[str, dict[str, int]]] = {}
    target_days = [d for d in sessions if start_date <= d <= end_date]
    for d in target_days:
        b_daily[d] = {
            scope: {
                "raw_tot": 0,
                "raw_close_fl": 0,
                "raw_intra_fl": 0,
                "nofund_tot": 0,
                "nofund_close_fl": 0,
                "nofund_intra_fl": 0,
                "liq_tot": 0,
                "liq_close_fl": 0,
                "liq_sankhoa_fl": 0,
                "liq_intra_fl": 0,
            }
            for scope in ("ALL", "HOSE", "HNX", "UPCOM")
        }

    # For Dot 240 overlap (only read prices <= t)
    # Track per-date cross-sectional RET_S for liquid non-fund universe, and event dates
    a_events_for_overlap: list[tuple[str, date, int]] = []
    liquid_rets_by_date: dict[date, dict[str, tuple[float, float, float, float]]] = defaultdict(dict)
    rebalance_dates_set: set[date] = set()
    if compute_dot240_overlap:
        by_ym: dict[tuple[int, int], list[date]] = defaultdict(list)
        for d in sessions:
            if start_date <= d <= end_date:
                by_ym[(d.year, d.month)].append(d)
        for ym in sorted(by_ym):
            ds = by_ym[ym]
            if len(ds) >= 2:
                rebalance_dates_set.add(ds[-2])  # r^- (session before last session of month)

    for sym, bars in bars_by_sym.items():
        n = len(bars)
        if n < 2:
            continue
        exch = exchanges.get(sym, "HOSE")
        band = limit_rate(exch)
        fund = is_fund_symbol(sym)
        gt20_arr = precompute_gtgd20_prev(bars)
        gap_thr = band * (0.04 / 0.07)  # 4% on HOSE, ~5.714% HNX, ~8.571% UPCOM
        gap_dn_thr = band * (0.03 / 0.07)  # 3% on HOSE

        for i in range(1, n):
            b = bars[i]
            d = b.date
            if d < start_date or d > end_date:
                continue
            prev_b = bars[i - 1]
            if prev_b.close <= 0:
                continue

            yr = d.year
            gt20 = gt20_arr[i]
            is_liq = (not fund) and (gt20 is not None) and (gt20 >= MIN_TURNOVER)
            consec = sess_idx.get(d, -999) == sess_idx.get(prev_b.date, -999) + 1

            r_t = b.close / prev_b.close - 1.0
            r_low = b.low / prev_b.close - 1.0
            gap_t = b.open / prev_b.close - 1.0

            close_fl = is_floor_return(r_t, band)
            intra_fl = is_floor_return(r_low, band)
            sankhoa = close_fl and abs(b.close - b.low) <= 1e-9

            # --- B daily tallies ---
            for scope in ("ALL", exch):
                if scope not in b_daily[d]:
                    continue
                rec = b_daily[d][scope]
                rec["raw_tot"] += 1
                if close_fl:
                    rec["raw_close_fl"] += 1
                if intra_fl:
                    rec["raw_intra_fl"] += 1
                if not fund:
                    rec["nofund_tot"] += 1
                    if close_fl:
                        rec["nofund_close_fl"] += 1
                    if intra_fl:
                        rec["nofund_intra_fl"] += 1
                if is_liq:
                    rec["liq_tot"] += 1
                    if close_fl:
                        rec["liq_close_fl"] += 1
                    if sankhoa:
                        rec["liq_sankhoa_fl"] += 1
                    if intra_fl:
                        rec["liq_intra_fl"] += 1

            # --- Dot 240 overlap cache (ONLY <= t) ---
            if compute_dot240_overlap and is_liq and i >= 20:
                ret1 = r_t
                ret5 = b.close / bars[i - 5].close - 1.0
                ret10 = b.close / bars[i - 10].close - 1.0
                ret20 = b.close / bars[i - 20].close - 1.0
                liquid_rets_by_date[d][sym] = (ret1, ret5, ret10, ret20)

            # --- Candidate A ---
            if sankhoa:
                _bump(a_counts["1_raw"], yr, exch)
                if not fund:
                    _bump(a_counts["2_no_fund"], yr, exch)
                    if is_liq:
                        _bump(a_counts["3_liquid_gtgd20_1b"], yr, exch)
                        # Check t-1 not floor (note i >= 20 guaranteed since is_liq)
                        prev2_b = bars[i - 2]
                        r_prev = prev_b.close / prev2_b.close - 1.0
                        r_prev_low = prev_b.low / prev2_b.close - 1.0
                        prev_close_fl = is_floor_return(r_prev, band)
                        prev_intra_fl = is_floor_return(r_prev_low, band)
                        prev_sankhoa = is_san_khoa_bar(prev_b, prev2_b, band)

                        if not prev_close_fl:
                            _bump(a_counts["4_chain_start_prev_close_not_floor"], yr, exch)
                            if consec:
                                _bump(a_counts["5_chain_start_and_consec_session"], yr, exch)
                                if abs(b.high - b.low) <= 1e-9:
                                    _bump(a_counts["5_sub_full_lock_high_eq_low"], yr, exch)
                                else:
                                    _bump(a_counts["5_sub_intraday_range_high_gt_low"], yr, exch)
                                if compute_dot240_overlap:
                                    a_events_for_overlap.append((sym, d, i))
                        if not prev_intra_fl:
                            _bump(a_counts["4b_chain_start_prev_low_not_floor"], yr, exch)
                        if not prev_sankhoa:
                            _bump(a_counts["4c_chain_start_prev_not_sankhoa"], yr, exch)

            # --- Candidate C ---
            if abs(gap_t) >= gap_thr:
                _bump(c_counts["1_raw_gap_ge_band_scaled"], yr, exch)
                if not fund:
                    _bump(c_counts["2_no_fund"], yr, exch)
                    if is_liq:
                        _bump(c_counts["3_liquid_gtgd20_1b"], yr, exch)
                        not_lim_005 = (-band + 0.005) < gap_t < (band - 0.005)
                        not_lim_001 = (-band + 0.001) < gap_t < (band - 0.001)
                        if not_lim_001:
                            _bump(c_counts["4_alt_not_limit_at_open_001"], yr, exch)
                        if not_lim_005:
                            _bump(c_counts["4_not_limit_at_open_005"], yr, exch)
                            if consec:
                                _bump(c_counts["5_consec_session"], yr, exch)
                                prev2_b = bars[i - 2]
                                prev_gap = prev_b.open / prev2_b.close - 1.0
                                if abs(prev_gap) < gap_thr:
                                    _bump(c_counts["6_chain_start"], yr, exch)
                                    if gap_t > 0:
                                        _bump(c_counts["6_sub_gap_up"], yr, exch)
                                    else:
                                        _bump(c_counts["6_sub_gap_down"], yr, exch)
            if is_liq and consec and abs(gap_t) >= 0.04 and ((-band + 0.005) < gap_t < (band - 0.005)):
                _bump(c_counts["4_alt_flat4pct_all_exch_not_limit_consec"], yr, exch)

            # --- Candidate D (Proposed 4th candidates, strictly non-indicator, <= t) ---
            if is_liq and consec:
                prev2_b = bars[i - 2]
                # D1: touched floor intrabar, recovered to close >= prev_close
                prev_intra_fl = is_floor_return(prev_b.low / prev2_b.close - 1.0, band)
                if intra_fl and b.close >= prev_b.close and not (prev_intra_fl and prev_b.close >= prev2_b.close):
                    _bump(d_counts["D1_floor_touch_reversal_close_ge_prev"], yr, exch)
                # D1b: touched floor intrabar, closed > open and in upper 30% of day range
                rng = b.high - b.low
                if intra_fl and rng > 0 and b.close > b.open and (b.close - b.low) / rng >= 0.70:
                    _bump(d_counts["D1b_floor_touch_reversal_close_gt_open_upper70"], yr, exch)
                # D2: release after >= 2 consecutive floor-close sessions
                if i >= 3:
                    prev3_b = bars[i - 3]
                    c1 = is_san_khoa_bar(prev_b, prev2_b, band)
                    c2 = is_san_khoa_bar(prev2_b, prev3_b, band)
                    if c1 and c2 and (not close_fl) and b.close > b.low:
                        _bump(d_counts["D2_floor_lock_release_streak2"], yr, exch)
                # D3: large gap-down (not floor-locked at open) that closes > prev_close
                if gap_t <= -gap_dn_thr and gap_t > (-band + 0.005) and b.close > prev_b.close:
                    _bump(d_counts["D3_gap_down_absorption_close_gt_prev"], yr, exch)

    # --- Summarize Candidate B ---
    b_summary: dict[str, object] = {}
    for scope in ("ALL", "HOSE", "HNX", "UPCOM"):
        scope_res: dict[str, object] = {}
        for x_pct in (0.10, 0.20):
            x_label = f"X_{int(x_pct * 100)}pct"
            stages_b = {}
            for st_key, num_k, den_k in [
                ("1_raw_close_floor", "raw_close_fl", "raw_tot"),
                ("1_raw_intrabar_floor", "raw_intra_fl", "raw_tot"),
                ("2_nofund_close_floor", "nofund_close_fl", "nofund_tot"),
                ("2_nofund_intrabar_floor", "nofund_intra_fl", "nofund_tot"),
                ("3_liquid_close_floor", "liq_close_fl", "liq_tot"),
                ("3_liquid_sankhoa_floor", "liq_sankhoa_fl", "liq_tot"),
                ("3_liquid_intrabar_floor", "liq_intra_fl", "liq_tot"),
            ]:
                by_y: dict[str, int] = defaultdict(int)
                tot_days = 0
                streak_start_days = 0
                streak_start_by_y: dict[str, int] = defaultdict(int)
                cooldown5_days = 0
                cooldown5_by_y: dict[str, int] = defaultdict(int)
                prev_hit = False
                last_hit_idx = -999
                for d_idx, d in enumerate(target_days):
                    rec = b_daily[d][scope]
                    den = rec[den_k]
                    num = rec[num_k]
                    hit = den > 0 and (num / den) >= x_pct
                    if hit:
                        tot_days += 1
                        by_y[str(d.year)] += 1
                        if not prev_hit:
                            streak_start_days += 1
                            streak_start_by_y[str(d.year)] += 1
                        if d_idx - last_hit_idx > 5:
                            cooldown5_days += 1
                            cooldown5_by_y[str(d.year)] += 1
                        last_hit_idx = d_idx
                    prev_hit = hit
                stages_b[st_key] = {
                    "days_total": tot_days,
                    "by_year": dict(sorted(by_y.items())),
                    "days_chain_start": streak_start_days,
                    "chain_start_by_year": dict(sorted(streak_start_by_y.items())),
                    "days_cooldown5": cooldown5_days,
                    "cooldown5_by_year": dict(sorted(cooldown5_by_y.items())),
                }
            scope_res[x_label] = stages_b
        # Liquid stock count stats per day
        liq_counts = [b_daily[d][scope]["liq_tot"] for d in target_days]
        liq_counts_sorted = sorted(liq_counts)
        scope_res["daily_liquid_stocks_min_med_max"] = (
            liq_counts_sorted[0],
            liq_counts_sorted[len(liq_counts_sorted) // 2],
            liq_counts_sorted[-1],
        )
        b_summary[scope] = scope_res

    # --- Overlap A vs Dot 240 ---
    overlap_info: dict[str, object] = {}
    if compute_dot240_overlap and a_events_for_overlap:
        # 1) Rank percentile & bottom-20 on event day t
        n_a = len(a_events_for_overlap)
        bot20_counts = {"ret1": 0, "ret5": 0, "ret10": 0, "ret20": 0}
        bot10pct_counts = {"ret1": 0, "ret5": 0, "ret10": 0, "ret20": 0}
        pct_sums = {"ret1": 0.0, "ret5": 0.0, "ret10": 0.0, "ret20": 0.0}
        valid_overlap_n = 0
        on_rebal_total = 0
        on_rebal_in_240_s5_n20 = 0
        on_rebal_in_240_s10_n20 = 0
        on_rebal_in_240_s20_n20 = 0

        # Pre-rank per date only for dates having A events
        event_dates = {d for _, d, _ in a_events_for_overlap}
        date_ranks: dict[date, dict[str, dict[str, tuple[int, int]]]] = {}
        for d in event_dates:
            univ = liquid_rets_by_date.get(d, {})
            if not univ:
                continue
            r_map: dict[str, dict[str, tuple[int, int]]] = {}
            m = len(univ)
            for k_idx, k_name in enumerate(("ret1", "ret5", "ret10", "ret20")):
                ordered = sorted(univ.items(), key=lambda kv: (kv[1][k_idx], kv[0]))
                r_map[k_name] = {sym_: (rank + 1, m) for rank, (sym_, _) in enumerate(ordered)}
            date_ranks[d] = r_map

        for sym, d, _ in a_events_for_overlap:
            if d not in date_ranks or sym not in date_ranks[d]["ret1"]:
                continue
            valid_overlap_n += 1
            for k_name in ("ret1", "ret5", "ret10", "ret20"):
                rk, tot = date_ranks[d][k_name][sym]
                pct_sums[k_name] += rk / tot
                if rk <= 20:
                    bot20_counts[k_name] += 1
                if rk / tot <= 0.10:
                    bot10pct_counts[k_name] += 1
            if d in rebalance_dates_set:
                on_rebal_total += 1
                if date_ranks[d]["ret5"][sym][0] <= 20:
                    on_rebal_in_240_s5_n20 += 1
                if date_ranks[d]["ret10"][sym][0] <= 20:
                    on_rebal_in_240_s10_n20 += 1
                if date_ranks[d]["ret20"][sym][0] <= 20:
                    on_rebal_in_240_s20_n20 += 1

        # Also check how many Dot 240 monthly picks (S5_N15, S10_N15, S20_N15) had an A event within [r^- - 4, r^-]
        a_by_sym_dates: dict[str, set[date]] = defaultdict(set)
        for sym, d, _ in a_events_for_overlap:
            a_by_sym_dates[sym].add(d)
        rebal_sorted = sorted(rebalance_dates_set)
        picks_with_recent_a = {"ret5_N20": [0, 0], "ret10_N20": [0, 0], "ret20_N20": [0, 0]}
        for rd in rebal_sorted:
            univ = liquid_rets_by_date.get(rd, {})
            if not univ:
                continue
            rd_sidx = sess_idx[rd]
            recent_dates = {sessions[j] for j in range(max(0, rd_sidx - 4), rd_sidx + 1)}
            for k_idx, key in ((1, "ret5_N20"), (2, "ret10_N20"), (3, "ret20_N20")):
                ordered = sorted(univ.items(), key=lambda kv: (kv[1][k_idx], kv[0]))[:20]
                for sym_, _ in ordered:
                    picks_with_recent_a[key][1] += 1
                    if a_by_sym_dates[sym_] & recent_dates:
                        picks_with_recent_a[key][0] += 1

        overlap_info = {
            "a_events_checked": valid_overlap_n,
            "pct_in_bottom_20_cross_section": {
                k: round(100.0 * bot20_counts[k] / valid_overlap_n, 2) if valid_overlap_n else 0.0
                for k in bot20_counts
            },
            "pct_in_bottom_10pct_cross_section": {
                k: round(100.0 * bot10pct_counts[k] / valid_overlap_n, 2) if valid_overlap_n else 0.0
                for k in bot10pct_counts
            },
            "mean_rank_percentile_0_to_1": {
                k: round(pct_sums[k] / valid_overlap_n, 4) if valid_overlap_n else 0.0
                for k in pct_sums
            },
            "a_events_on_rebal_r_minus": on_rebal_total,
            "a_on_rebal_picked_by_240_N20": {
                "S5_N20": on_rebal_in_240_s5_n20,
                "S10_N20": on_rebal_in_240_s10_n20,
                "S20_N20": on_rebal_in_240_s20_n20,
            },
            "dot240_N20_picks_having_A_in_last_5_sessions": picks_with_recent_a,
        }

    return {
        "dataset": name,
        "date_range": [start_date.isoformat(), end_date.isoformat()],
        "total_target_sessions": len(target_days),
        "candidate_A": {s: _finalize_bucket(a_counts[s]) for s in a_stages},
        "candidate_B": b_summary,
        "candidate_C": {s: _finalize_bucket(c_counts[s]) for s in c_stages},
        "candidate_D_proposed": {s: _finalize_bucket(d_counts[s]) for s in d_stages},
        "overlap_A_vs_240": overlap_info,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Count events for Hypothesis #2 (IS and V, no returns)")
    parser.add_argument("--is-dir", type=Path, default=Path("data/research244/is"))
    parser.add_argument("--v-dir", type=Path, default=Path("data/research244/v"))
    parser.add_argument("--out-json", type=Path, default=Path("docs/research/dot249_kiemke/counts_summary.json"))
    args = parser.parse_args()

    res_is = analyze_dataset(
        name="IS",
        data_dir=args.is_dir,
        start_date=date(2017, 1, 1),
        end_date=date(2022, 12, 30),
        compute_dot240_overlap=True,
    )
    res_v = analyze_dataset(
        name="V",
        data_dir=args.v_dir,
        start_date=date(2023, 1, 1),
        end_date=date(2026, 11, 13),
        compute_dot240_overlap=False,
    )
    payload = {"IS": res_is, "V": res_v}
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
