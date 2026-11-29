"""Exploration runner for Brief 251: High Cash Dividend Yield Annual Rotation (IS-only).

Modes:
- --selections-only: Run §2.2 universe + §2.3 select_dy across all 6 rebalance dates
  and 6 (N, M) configurations, writing docs/research/dot251/selections.json with
  ONLY rank + symbol (NO DY, NO prices, NO returns). Safe for Step 3 Researcher oracle.
- Full IS exploration (default): Run §2-§3 on IS data and write is_report.md,
  is_results.json, and selections.json under docs/research/dot251/. Guarded against
  running profit calculations on real IS data while IS_UNLOCK is None (or today < IS_UNLOCK).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from scripts.research192_core import load_sessions
from scripts.research251_core import (
    BENCH_15_85_CAGR,
    BENCH_15_85_MDD,
    BOOT_N_251,
    CAGR_FLOOR,
    DSR_THRESHOLD,
    ETF_IS_CAGR,
    ETF_IS_MDD,
    FINAL_YEAR,
    GRID_251,
    IDEA_ID,
    IS_END_DATE,
    IS_FIRST_MONTH,
    IS_LAST_MONTH,
    MDD_CAP,
    N_TRIALS_251,
    REBALANCE_YEARS,
    SEED_251,
    build_sessions,
    config_key,
    evaluate_is_251,
    get_annual_rebalance_dates,
    load_is_data,
    load_rebalance_inputs,
    select_dy,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

DEFAULT_DATA_DIR = Path("data/research244/is")
DEFAULT_INPUTS_PATH = Path("data/research251/is/rebalance_inputs.csv")
DEFAULT_OUT_DIR = Path("docs/research/dot251")
IS_UNLOCK: date | None = date(2026, 11, 29)  # Lead mo khoa sau tinh tay 2022 (EW 12/12 khop)


def _load_or_build_sessions(
    data_dir: Path,
    bars_by_symbol: dict[str, list[Any]],
) -> list[date]:
    if (data_dir / "sessions.csv").exists() or (data_dir / "sessions.csv.gz").exists():
        return load_sessions(data_dir, end=IS_END_DATE)
    return build_sessions(bars_by_symbol)


def build_selections_only(
    *,
    sessions: list[date],
    bars_by_symbol: dict[str, list[Any]],
    inputs_by_r: dict[date, dict[str, Any]],
    grid: dict[str, list[int]] = GRID_251,
    rebalance_years: tuple[int, ...] = REBALANCE_YEARS,
    final_year: int = FINAL_YEAR,
) -> dict[str, Any]:
    """Compute §2.3 selections (rank + symbol only) without calculating any returns."""
    annual_dates = get_annual_rebalance_dates(
        sessions, rebalance_years=rebalance_years, final_year=final_year
    )
    rebal_dates = annual_dates[:-1] if len(annual_dates) >= 2 else annual_dates

    configs_out: dict[str, dict[str, Any]] = {}
    for n_stocks in grid["N"]:
        for m_turn in grid["M"]:
            key = config_key(n_stocks, m_turn)
            sel_by_date: dict[str, list[dict[str, Any]]] = {}
            for r_d in rebal_dates:
                syms = select_dy(
                    r=r_d,
                    sessions=sessions,
                    bars_by_symbol=bars_by_symbol,
                    inputs_by_r=inputs_by_r,
                    n_stocks=n_stocks,
                    min_turnover=m_turn,
                )
                sel_by_date[r_d.isoformat()] = [
                    {"rank": i + 1, "symbol": s} for i, s in enumerate(syms)
                ]
            configs_out[key] = {
                "N": n_stocks,
                "M": m_turn,
                "selections": sel_by_date,
            }

    return {
        "rebalance_dates": [d.isoformat() for d in rebal_dates],
        "configs": configs_out,
    }


def summarize_selection_counts(selections_payload: dict[str, Any]) -> dict[str, dict[str, int]]:
    """Return {config_key: {r_iso: count}} summary table."""
    counts: dict[str, dict[str, int]] = {}
    for key, cfg_obj in selections_payload["configs"].items():
        counts[key] = {
            r_iso: len(items) for r_iso, items in cfg_obj["selections"].items()
        }
    return counts


def format_is_report(
    res: dict[str, Any],
    *,
    selections_sha: str,
) -> str:
    """Format §3 IS exploration report in Markdown."""
    configs = res["configs"]
    best_key = res["best_key"]
    best_cfg = next(c for c in configs if c["key"] == best_key)
    verdict = "ĐẠT IS" if res["is_pass"] else "KHÔNG ĐẠT IS"
    pbo_str = f"{res['pbo']:.4f}" if res["pbo"] is not None else "N/A (< 4 tháng)"

    lines: list[str] = [
        f"# Báo cáo IS đợt 251: danh mục cổ tức tiền mặt cao ({IDEA_ID})",
        "",
        "## 1. Cảnh báo dữ liệu & giả thuyết (§0–§1)",
        "- Thiên lệch sống sót: dữ liệu IS thiếu phần lớn mã đã huỷ niêm yết.",
        "- Rủi ro bẫy lợi suất (giá vừa sụt làm DY cao) và chỉ có 6 năm xoay vòng IS.",
        f"- Gần họ danh mục xoay vòng biến động thấp (đợt 193 đã đóng); cộng dồn `n_trials = {res['n_trials']}`.",
        "",
        "## 2. Kết quả 6 cấu hình (N ∈ {10, 20, 30} × M ∈ {1 tỷ, 5 tỷ}, 72 tháng)",
        "",
        "| Cấu hình | n | R_m TB | EW_m TB | mean_X | sharpe_X | p (khối 3T) | CAGR | MDD | Calmar | CAGR EW | Turnover TB | Phí/năm | Mã TB |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for cfg in configs:
        m = cfg["metrics"]
        s = cfg["sim"]
        label = f"**{cfg['key']} (đỉnh)**" if cfg["key"] == best_key else cfg["key"]
        lines.append(
            f"| {label} | {m['n']} | {m['mean_R']*100:.2f}% | {m['mean_EW']*100:.2f}% | "
            f"{m['mean_X']*100:.2f}% | {m['sharpe_X']:.4f} | {m['p']:.4f} | "
            f"{s['cagr']*100:.2f}% | {s['mdd']*100:.2f}% | {s['calmar']:.2f} | "
            f"{m['cagr_ew']*100:.2f}% | {s['mean_turnover']*100:.2f}% | "
            f"{s['annual_fee_pct']*100:.2f}% | {s['avg_syms_held']:.2f} |"
        )

    bm = best_cfg["metrics"]
    bs = best_cfg["sim"]
    lines.extend(
        [
            "",
            "## 3. Cổng IS (§3)",
            (
                f"- **Mốc đối chiếu ETF (`E1VFVN30`):** CAGR = `{ETF_IS_CAGR*100:.2f}%` "
                f"(ngưỡng ≥ `{CAGR_FLOOR*100:.2f}%`), MDD = `{ETF_IS_MDD*100:.2f}%` "
                f"(ngưỡng ≤ `{MDD_CAP*100:.2f}%`)."
            ),
            (
                f"- **Mốc tham chiếu 15% ETF + 85% tiền gửi 6% (đợt 165):** "
                f"CAGR = `{BENCH_15_85_CAGR*100:.2f}%`, MDD = `{BENCH_15_85_MDD*100:.2f}%`."
            ),
            (
                f"- **Cấu hình chọn (max sharpe_X):** `{best_key}` "
                f"(`sharpe_X={bm['sharpe_X']:.4f}`, `mean_X={bm['mean_X']*100:.2f}%`, "
                f"`p={bm['p']:.4f}`, `CAGR={bs['cagr']*100:.2f}%`, "
                f"`MDD={bs['mdd']*100:.2f}%`, `avg_syms={bs['avg_syms_held']:.2f}`)"
            ),
            f"- **Cao nguyên 2 chiều:** `{'ĐẠT' if res['plateau_pass'] else 'TRƯỢT'}`"
            + (
                ""
                if not res["plateau_reasons"]
                else f" ({'; '.join(res['plateau_reasons'])})"
            ),
            f"- **4 điều kiện cổng:** `{'ĐẠT' if res['gates_pass'] else 'TRƯỢT'}`"
            + (
                ""
                if not res["gate_reasons"]
                else f" ({'; '.join(res['gate_reasons'])})"
            ),
            (
                f"- **DSR (n_trials={res['n_trials']}):** `{res['dsr']:.4f}` "
                f"(ngưỡng ≥ `{DSR_THRESHOLD}` → `{'ĐẠT' if res['dsr_pass'] else 'TRƯỢT'}`)"
            ),
            f"- **PBO (CSCV, chỉ báo cáo):** `{pbo_str}`",
            f"- **SHA256 `selections.json`:** `{selections_sha}`",
            f"- **Kết luận:** **{verdict}**",
            "",
            f"## 4. Mô tả theo năm & bỏ năm 2022 ({best_key})",
            "",
            "| Năm | Tháng | Lãi năm R | Lãi năm EW | mean_X tháng | sharpe_X tháng |",
            "|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for yr, y_st in best_cfg["by_year"].items():
        lines.append(
            f"| {yr} | {y_st['n']} | {y_st['return_R']*100:.2f}% | "
            f"{y_st['return_EW']*100:.2f}% | {y_st['mean_X']*100:.2f}% | "
            f"{y_st['sharpe_X']:.4f} |"
        )
    ex22 = best_cfg["no_2022"]
    lines.extend(
        [
            "",
            "### IS bỏ năm 2022 (chỉ mô tả)",
            (
                f"- `n={ex22['n']}`, `R_comp={ex22['return_R']*100:.2f}%`, "
                f"`EW_comp={ex22['return_EW']*100:.2f}%`, "
                f"`mean_X={ex22['mean_X']*100:.2f}%`, "
                f"`sharpe_X={ex22['sharpe_X']:.4f}`"
            ),
        ]
    )
    return "\n".join(lines) + "\n"


def run_exploration(
    data_dir: Path = DEFAULT_DATA_DIR,
    inputs_path: Path = DEFAULT_INPUTS_PATH,
    out_dir: Path = DEFAULT_OUT_DIR,
    *,
    selections_only: bool = False,
    n_boot: int = BOOT_N_251,
    seed: int = SEED_251,
    n_trials: int = N_TRIALS_251,
    grid: dict[str, list[int]] = GRID_251,
    rebalance_years: tuple[int, ...] = REBALANCE_YEARS,
    final_year: int = FINAL_YEAR,
    first_ym: tuple[int, int] = IS_FIRST_MONTH,
    last_ym: tuple[int, int] = IS_LAST_MONTH,
    today: date | None = None,
) -> dict[str, Any]:
    """Run either --selections-only or full IS exploration."""
    cur_date = today or datetime.now(timezone(timedelta(hours=7))).date()
    is_real_is_dir = data_dir.resolve() == DEFAULT_DATA_DIR.resolve()
    if not selections_only and is_real_is_dir and (IS_UNLOCK is None or cur_date < IS_UNLOCK):
        raise RuntimeError(
            f"Refusing full IS profit run on {data_dir}: IS_UNLOCK={IS_UNLOCK}, "
            f"today={cur_date}. Use --selections-only for Step 3 oracle."
        )

    bars_by_symbol, exchanges = load_is_data(data_dir, end=IS_END_DATE)
    sessions = _load_or_build_sessions(data_dir, bars_by_symbol)
    inputs_by_r = load_rebalance_inputs(inputs_path, verify_manifest=True)

    out_dir.mkdir(parents=True, exist_ok=True)
    selections_path = out_dir / "selections.json"

    if selections_only:
        sel_payload = build_selections_only(
            sessions=sessions,
            bars_by_symbol=bars_by_symbol,
            inputs_by_r=inputs_by_r,
            grid=grid,
            rebalance_years=rebalance_years,
            final_year=final_year,
        )
        selections_path.write_text(
            json.dumps(sel_payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        sel_sha = hashlib.sha256(selections_path.read_bytes()).hexdigest()
        counts = summarize_selection_counts(sel_payload)
        return {
            "selections_only": True,
            "selections_sha256": sel_sha,
            "selection_counts": counts,
        }

    res = evaluate_is_251(
        bars_by_symbol=bars_by_symbol,
        exchanges=exchanges,
        sessions=sessions,
        inputs_by_r=inputs_by_r,
        n_boot=n_boot,
        seed=seed,
        n_trials=n_trials,
        grid=grid,
        rebalance_years=rebalance_years,
        final_year=final_year,
        first_ym=first_ym,
        last_ym=last_ym,
    )

    selections_path.write_text(
        json.dumps(res["selections"], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    sel_sha = hashlib.sha256(selections_path.read_bytes()).hexdigest()

    report_md = format_is_report(res, selections_sha=sel_sha)
    (out_dir / "is_report.md").write_text(report_md, encoding="utf-8")

    # Strip full selections & raw x_series copies cleanly into is_results.json
    results_payload = {
        "annual_rebalance_dates": res["annual_rebalance_dates"],
        "liquidation_date": res["liquidation_date"],
        "n_months": res["n_months"],
        "configs": res["configs"],
        "best_key": res["best_key"],
        "best_params": res["best_params"],
        "plateau_pass": res["plateau_pass"],
        "plateau_reasons": res["plateau_reasons"],
        "gates_pass": res["gates_pass"],
        "gate_reasons": res["gate_reasons"],
        "n_trials": res["n_trials"],
        "dsr": res["dsr"],
        "dsr_pass": res["dsr_pass"],
        "pbo": res["pbo"],
        "is_pass": res["is_pass"],
        "selections_sha256": sel_sha,
    }
    (out_dir / "is_results.json").write_text(
        json.dumps(results_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return results_payload


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Brief 251 IS Exploration: High Cash Dividend Yield Rotation"
    )
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--inputs-path", type=Path, default=DEFAULT_INPUTS_PATH)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument(
        "--selections-only",
        action="store_true",
        help="Output only selected symbol ranks per rebalance date & config (no returns).",
    )
    parser.add_argument("--n-boot", type=int, default=BOOT_N_251)
    parser.add_argument("--seed", type=int, default=SEED_251)
    parser.add_argument("--n-trials", type=int, default=N_TRIALS_251)
    args = parser.parse_args(argv)

    out = run_exploration(
        data_dir=args.data_dir,
        inputs_path=args.inputs_path,
        out_dir=args.out_dir,
        selections_only=args.selections_only,
        n_boot=args.n_boot,
        seed=args.seed,
        n_trials=args.n_trials,
    )
    if args.selections_only:
        print(json.dumps(out, indent=2, ensure_ascii=False))
    else:
        print(
            json.dumps(
                {
                    "best_key": out["best_key"],
                    "plateau_pass": out["plateau_pass"],
                    "gates_pass": out["gates_pass"],
                    "dsr": out["dsr"],
                    "dsr_pass": out["dsr_pass"],
                    "pbo": out["pbo"],
                    "is_pass": out["is_pass"],
                    "selections_sha256": out["selections_sha256"],
                },
                indent=2,
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
