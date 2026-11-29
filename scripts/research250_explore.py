"""Exploration runner for Brief 250: Opening Gap C_down / C_up (IS-only).

Modes:
- --events-only: Run §2 gap event detection (including 245 E3 + 249 D1 overlap
  exclusion and r_t >= band - 0.005 exclusion) and report counts by year,
  exchange, and exclusion reason (no post-event prices or returns; safe for
  Step 2b Researcher oracle).
- Full IS exploration (default): Run §2-§4 on IS data and write outputs to
  docs/research/dot250/<direction>/. Guarded against running on real IS data
  while IS_UNLOCK is None (or today < IS_UNLOCK).
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np

from scripts.research250_core import (
    BOOT_N,
    DSR_THRESHOLD,
    HOLDING_HORIZONS,
    HOLM_ALPHA,
    IS_END_DATE,
    MIN_IS_TRADES,
    N_TRIALS_250,
    SEED_250,
    VALID_DIRECTIONS,
    GapEvent,
    SimulationResult245,
    build_sessions,
    detect_gap_events_with_stats,
    evaluate_is_gates_250,
    load_is_data,
    simulate_horizon_atc,
    validate_direction,
)

DEFAULT_DATA_DIR = Path("data/research244/is")
DEFAULT_OUT_ROOT = Path("docs/research/dot250")
IS_UNLOCK: date | None = date(2026, 11, 29)  # Lead mo khoa sau buoc 2b (exrights_check.md)


def summarize_events(
    events: list[GapEvent],
    direction: str,
    exclusion_counts: dict[str, int],
) -> dict[str, Any]:
    """Summarize detected events by year, exchange, and §2 exclusion counters."""
    by_year: dict[int, int] = {}
    by_exchange: dict[str, int] = {}
    unique_days: set[date] = set()
    for ev in events:
        yr = ev.event_date.year
        by_year[yr] = by_year.get(yr, 0) + 1
        by_exchange[ev.exchange] = by_exchange.get(ev.exchange, 0) + 1
        unique_days.add(ev.event_date)
    return {
        "direction": direction,
        "total_events": len(events),
        "unique_days": len(unique_days),
        "by_year": dict(sorted(by_year.items())),
        "by_exchange": dict(sorted(by_exchange.items())),
        "exclusion_counts": dict(exclusion_counts),
    }


def _summarize_without_2022(sim: SimulationResult245) -> dict[str, Any]:
    """Descriptive summary of trades excluding year 2022 (not a gate)."""
    vals = [t.excess_x for t in sim.trades if t.entry_date.year != 2022]
    n = len(vals)
    if n == 0:
        return {"n": 0, "mean_x": 0.0, "win_rate_x": 0.0, "sharpe_x": 0.0}
    arr = np.asarray(vals, dtype=float)
    mean_x = float(np.mean(arr))
    std_x = float(np.std(arr, ddof=1)) if n > 1 else 0.0
    sharpe_x = (mean_x / std_x) if std_x > 0.0 else 0.0
    return {
        "n": n,
        "mean_x": mean_x,
        "win_rate_x": float(np.mean(arr > 0.0)),
        "sharpe_x": sharpe_x,
    }


def format_is_report(
    events_summary: dict[str, Any],
    gate_result: dict[str, Any],
    no_2022_summary: dict[str, Any] | None = None,
) -> str:
    """Format §4 IS exploration report in Markdown."""
    direction = events_summary["direction"]
    dir_label = "C↓ (gap giảm)" if direction == "down" else "C↑ (gap tăng)"
    ex_counts = events_summary.get("exclusion_counts", {})
    stats_by_h = gate_result["stats_by_h"]

    lines: list[str] = [
        f"# Báo cáo IS đợt 250: gap mở cửa — {dir_label}",
        "",
        "## 1. Cảnh báo dữ liệu & bộ đếm sự kiện (§1–§2)",
        "- Thiên lệch sống sót và chuỗi giá điều chỉnh chưa hoàn toàn.",
        "- Rủi ro riêng của họ C: ngày giao dịch không hưởng quyền chưa điều chỉnh tạo gap giảm giả.",
        (
            f"- Tổng sự kiện {dir_label} hợp lệ sau loại trùng & trần ATC: "
            f"**{events_summary['total_events']}** trên **{events_summary['unique_days']}** ngày."
        ),
        (
            f"- Bộ đếm loại trừ §2: đầu chuỗi `{ex_counts.get('candidates_chain_start', 0)}`, "
            f"trùng 245 E3 `{ex_counts.get('excluded_245_e3', 0)}`, "
            f"trùng 249 D1 `{ex_counts.get('excluded_249_d1', 0)}`, "
            f"đóng cửa trần (`r_t ≥ band − 0.005`) `{ex_counts.get('excluded_close_ceiling', 0)}`, "
            f"còn lại `{ex_counts.get('final_events', events_summary['total_events'])}`."
        ),
        (
            f"- Bộ đếm lọc trước đầu chuỗi: quỹ `{ex_counts.get('excluded_fund', 0)}`, "
            f"không liền phiên `{ex_counts.get('excluded_non_consec', 0)}`, "
            f"kịch biên mở `{ex_counts.get('excluded_open_limit', 0)}`, "
            f"thanh khoản `< 1 tỷ` `{ex_counts.get('excluded_illiquid', 0)}`, "
            f"không đầu chuỗi `{ex_counts.get('excluded_not_chain_start', 0)}`."
        ),
        "",
        "## 2. Kết quả theo cấu hình (H ∈ {3, 5, 10}, vào ATC phiên t)",
        "",
        "| H | n | mean_X | median_X | X > 0 | sharpe_X | p_boot (tuần t) | p_holm | Bỏ (thiếu vào / thiếu ra / đang giữ) |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|:---|",
    ]
    for h in HOLDING_HORIZONS:
        st = stats_by_h[h]
        skipped = (
            f"{st['skipped_missing_entry']} / "
            f"{st['skipped_missing_exit']} / "
            f"{st['skipped_holding']}"
        )
        lines.append(
            f"| {h} | {st['n']} | {st['mean_x']*100:.3f}% | "
            f"{st['median_x']*100:.3f}% | {st['win_rate_x']*100:.1f}% | "
            f"{st['sharpe_x']:.4f} | {st['p_boot']:.4f} | {st['p_holm']:.4f} | {skipped} |"
        )

    pbo_str = (
        f"{gate_result['pbo']:.4f}"
        if gate_result["pbo"] is not None
        else "N/A (< 4 tháng)"
    )
    best_h = gate_result["best_h"]
    best_st = stats_by_h[best_h]
    verdict = "ĐẠT IS" if gate_result["is_pass"] else "KHÔNG ĐẠT IS"

    lines.extend(
        [
            "",
            "## 3. Cổng IS (§4)",
            f"- **PBO (tháng của t, chỉ báo cáo):** `{pbo_str}` ({gate_result['pbo_months']} tháng)",
            f"- **Cấu hình chọn (max sharpe_X):** `H={best_h}` (`sharpe_X={best_st['sharpe_x']:.4f}`)",
            f"- **Cao nguyên (láng giềng 3↔5↔10 có mean_X > 0):** `{gate_result['plateau_pass']}`",
            f"- **DSR (n_trials={gate_result['n_trials']}):** `{gate_result['dsr']:.4f}` (ngưỡng ≥ {DSR_THRESHOLD})",
            (
                f"- **Cổng n ≥ {MIN_IS_TRADES}:** `{best_st['n'] >= MIN_IS_TRADES}`; "
                f"**mean_X > 0:** `{best_st['mean_x'] > 0}`; "
                f"**p_holm < {HOLM_ALPHA}:** `{best_st['p_holm'] < HOLM_ALPHA}`"
            ),
            f"- **Kết luận:** **{verdict}**",
            "",
            f"## 4. Mô tả theo năm & sàn (H={best_h})",
            "",
            "### Theo năm (t)",
            "| Năm | n | mean_X | X > 0 | sharpe_X |",
            "|---:|---:|---:|---:|---:|",
        ]
    )
    for yr, y_st in best_st["by_year"].items():
        lines.append(
            f"| {yr} | {y_st['n']} | {y_st['mean_x']*100:.3f}% | "
            f"{y_st['win_rate_x']*100:.1f}% | {y_st['sharpe_x']:.4f} |"
        )

    if no_2022_summary is not None:
        lines.extend(
            [
                "",
                "### IS bỏ năm 2022 (chỉ mô tả)",
                (
                    f"- `n={no_2022_summary['n']}`, "
                    f"`mean_X={no_2022_summary['mean_x']*100:.3f}%`, "
                    f"`X > 0={no_2022_summary['win_rate_x']*100:.1f}%`, "
                    f"`sharpe_X={no_2022_summary['sharpe_x']:.4f}`"
                ),
            ]
        )

    lines.extend(
        [
            "",
            "### Theo sàn",
            "| Sàn | n | mean_X | X > 0 | sharpe_X |",
            "|:---|---:|---:|---:|---:|",
        ]
    )
    for exch, e_st in best_st["by_exchange"].items():
        lines.append(
            f"| {exch} | {e_st['n']} | {e_st['mean_x']*100:.3f}% | "
            f"{e_st['win_rate_x']*100:.1f}% | {e_st['sharpe_x']:.4f} |"
        )

    return "\n".join(lines) + "\n"


def write_events_csv(events: list[GapEvent], csv_path: Path) -> None:
    """Write detected events (symbol, t, exchange, direction, gap_t) without post-t prices."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["symbol", "t", "exchange", "direction", "gap_t"])
        for ev in events:
            writer.writerow(
                [
                    ev.symbol,
                    ev.event_date.isoformat(),
                    ev.exchange,
                    ev.direction,
                    f"{ev.gap_t:.10f}",
                ]
            )


def run_exploration(
    data_dir: Path,
    out_dir: Path | None,
    *,
    direction: str,
    events_only: bool = False,
    events_csv: Path | None = None,
    n_boot: int = BOOT_N,
    seed: int | None = None,
    n_trials: int | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Run either --events-only or full IS exploration for one direction."""
    validate_direction(direction)
    eff_out = out_dir if out_dir is not None else (DEFAULT_OUT_ROOT / direction)
    eff_seed = SEED_250[direction] if seed is None else seed
    eff_trials = N_TRIALS_250[direction] if n_trials is None else n_trials

    cur_date = today or datetime.now(timezone(timedelta(hours=7))).date()
    is_real_is_dir = data_dir.resolve() == DEFAULT_DATA_DIR.resolve()
    if not events_only and is_real_is_dir and (IS_UNLOCK is None or cur_date < IS_UNLOCK):
        raise RuntimeError(
            f"Refusing full IS profit run on {data_dir} (direction={direction}): "
            f"IS_UNLOCK={IS_UNLOCK}, today={cur_date}. Use --events-only for Step 2b oracle."
        )

    bars_by_symbol, exchanges = load_is_data(data_dir, end=IS_END_DATE)
    sessions = build_sessions(bars_by_symbol)
    events, exclusion_counts = detect_gap_events_with_stats(
        bars_by_symbol,
        exchanges,
        direction=direction,
        sessions=sessions,
    )
    events_summary = summarize_events(events, direction, exclusion_counts)

    eff_out.mkdir(parents=True, exist_ok=True)
    if events_only:
        (eff_out / "events_summary.json").write_text(
            json.dumps(events_summary, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        if events_csv is not None:
            write_events_csv(events, events_csv)
        return {"events_summary": events_summary}

    sims_by_h: dict[int, SimulationResult245] = {
        h: simulate_horizon_atc(events, bars_by_symbol, sessions, horizon=h)
        for h in HOLDING_HORIZONS
    }
    gate_result = evaluate_is_gates_250(
        sims_by_h,
        direction=direction,
        n_boot=n_boot,
        seed=eff_seed,
        n_trials=eff_trials,
    )

    best_sim = sims_by_h[gate_result["best_h"]]
    no_2022_summary = _summarize_without_2022(best_sim)

    rng = random.Random(eff_seed)
    best_trades = best_sim.trades
    sample_trades = (
        rng.sample(best_trades, min(5, len(best_trades))) if best_trades else []
    )
    sample_dicts = [
        {
            "symbol": t.symbol,
            "horizon": t.horizon,
            "event_date": t.event_date.isoformat(),
            "entry_date": t.entry_date.isoformat(),
            "exit_date": t.exit_date.isoformat(),
            "entry_open": t.entry_open,  # close_t (ATC entry)
            "exit_close": t.exit_close,
            "r_net": t.r_net,
            "r_ew": t.r_ew,
            "excess_x": t.excess_x,
        }
        for t in sample_trades
    ]

    report_md = format_is_report(
        events_summary,
        gate_result,
        no_2022_summary=no_2022_summary,
    )
    (eff_out / "is_report.md").write_text(report_md, encoding="utf-8")

    payload = {
        "direction": direction,
        "events_summary": events_summary,
        "gate_result": gate_result,
        "no_2022_summary": no_2022_summary,
        "sample_trades": sample_dicts,
    }
    (eff_out / "is_results.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Brief 250 IS Exploration (Gap C_down / C_up)")
    parser.add_argument(
        "--direction",
        choices=list(VALID_DIRECTIONS),
        required=True,
        help="Gap direction: down (C_down) or up (C_up).",
    )
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument(
        "--events-only",
        action="store_true",
        help="Only detect gap events and output counts (no post-t returns).",
    )
    parser.add_argument(
        "--events-csv",
        type=Path,
        default=None,
        help="Optional CSV path to write (symbol, t, exchange, direction, gap_t) in --events-only mode.",
    )
    parser.add_argument("--n-boot", type=int, default=BOOT_N)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--n-trials", type=int, default=None)
    args = parser.parse_args()

    res = run_exploration(
        data_dir=args.data_dir,
        out_dir=args.out_dir,
        direction=args.direction,
        events_only=args.events_only,
        events_csv=args.events_csv,
        n_boot=args.n_boot,
        seed=args.seed,
        n_trials=args.n_trials,
    )
    print(json.dumps(res["events_summary"], indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
