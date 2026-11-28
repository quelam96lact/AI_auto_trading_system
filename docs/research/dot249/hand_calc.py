"""Independent Step 3 hand-calculation oracle for Brief 249 (D1 Intraday Floor-Touch Reversal).

Reads IS data ONLY (`data/research244/is`, end <= 2022-12-30).
NEVER reads `data/research244/v`.
NEVER imports or calls `simulate_horizon`, `compute_ew_return`,
`compute_trade_net_return`, or any return function from `research245_core` / `research249_core`.
Only uses `detect_d1_events` (already oracle-verified 1,886/1,886),
samples 6 events with `random.Random(249).sample` on `(event_date, symbol)` order,
and computes individual per-event, per-H (3, 5, 10) values strictly from Brief 249 §2-§3.

Does NOT compute or output any aggregate statistics (mean, median, win_rate, p, etc.).
"""

from __future__ import annotations

import csv
import json
import random
import sys
from datetime import date
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.research191_data import StockDailyBar, load_exchanges, load_stocks
from scripts.research191_exits import is_liquid
from scripts.research237_core import is_fund_symbol
from scripts.research249_core import detect_d1_events
from trading.paper_broker import FEE_RATE, SELL_TAX_RATE, SLIPPAGE_BPS

IS_DIR = Path("data/research244/is")
IS_START = date(2017, 1, 1)
IS_END = date(2022, 12, 30)
MIN_TURNOVER = 1_000_000_000.0
HORIZONS = (3, 5, 10)
SAMPLE_SEED = 249
SAMPLE_K = 6


def load_sessions_csv(data_dir: Path) -> list[date]:
    sessions: list[date] = []
    with open(data_dir / "sessions.csv", "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            sessions.append(date.fromisoformat(row["date"].strip()))
    sessions.sort()
    return sessions


def calc_net_return(entry_open: float, exit_close: float) -> float:
    """Brief 249 §3 cost formula using trading.paper_broker constants."""
    s_bps = SLIPPAGE_BPS / 10_000.0
    buy_cost_factor = 1.0 + FEE_RATE + s_bps
    sell_return_factor = 1.0 - FEE_RATE - SELL_TAX_RATE - s_bps
    return (exit_close * sell_return_factor) / (entry_open * buy_cost_factor) - 1.0


def calc_ew_window(
    event_date: date,
    entry_date: date,
    exit_date: date,
    bars_by_sym: dict[str, list[StockDailyBar]],
    date_to_idx: dict[str, dict[date, int]],
) -> tuple[float, int]:
    """Equal-weighted benchmark return from entry_date open to exit_date close.

    Universe per Brief 249 §3: non-fund, has bars at t+1 and exit session,
    GTGD20 up to t (inclusive) >= 1B VND. No transaction costs on EW.
    """
    rets: list[float] = []
    for sym, bars in bars_by_sym.items():
        if is_fund_symbol(sym):
            continue
        idx_map = date_to_idx[sym]
        idx_t = idx_map.get(event_date)
        idx_in = idx_map.get(entry_date)
        idx_out = idx_map.get(exit_date)
        if idx_t is None or idx_in is None or idx_out is None:
            continue
        if not is_liquid(bars, idx_t, min_turnover=MIN_TURNOVER):
            continue
        op = bars[idx_in].open
        cl = bars[idx_out].close
        if op <= 0.0 or cl <= 0.0:
            continue
        rets.append((cl / op) - 1.0)
    if not rets:
        raise RuntimeError(f"Empty EW universe for {event_date} -> {exit_date}")
    return sum(rets) / len(rets), len(rets)


def find_prior_same_symbol_events(
    sym: str,
    s_idx: int,
    all_events_sorted: list[Any],
    sess_idx: dict[date, int],
    max_lookback_sessions: int = 10,
) -> list[dict[str, Any]]:
    """Identify earlier D1 events of the same symbol within 10 sessions (for overlap note only)."""
    priors: list[dict[str, Any]] = []
    for ev in all_events_sorted:
        if ev.symbol != sym:
            continue
        p_idx = sess_idx.get(ev.event_date)
        if p_idx is None:
            continue
        diff = s_idx - p_idx
        if 1 <= diff <= max_lookback_sessions:
            priors.append({"prior_event_date": ev.event_date.isoformat(), "sessions_ago": diff})
    return priors


def main() -> None:
    sessions = load_sessions_csv(IS_DIR)
    sess_idx = {d: i for i, d in enumerate(sessions)}
    exchanges = load_exchanges(IS_DIR)
    bars_by_sym = load_stocks(IS_DIR, end=IS_END)
    date_to_idx = {
        sym: {b.date: idx for idx, b in enumerate(bars)}
        for sym, bars in bars_by_sym.items()
    }

    events = detect_d1_events(
        bars_by_symbol=bars_by_sym,
        exchanges=exchanges,
        sessions=sessions,
        min_turnover=MIN_TURNOVER,
        start_date=IS_START,
    )
    events_sorted = sorted(events, key=lambda e: (e.event_date, e.symbol))
    sampled = random.Random(SAMPLE_SEED).sample(events_sorted, SAMPLE_K)

    s_bps = SLIPPAGE_BPS / 10_000.0
    buy_cost_factor = 1.0 + FEE_RATE + s_bps
    sell_return_factor = 1.0 - FEE_RATE - SELL_TAX_RATE - s_bps

    rows: list[dict[str, Any]] = []
    event_summaries: list[dict[str, Any]] = []

    for sample_pos, ev in enumerate(sampled, start=1):
        sym = ev.symbol
        t_date = ev.event_date
        s_idx = sess_idx[t_date]
        entry_idx = s_idx + 1
        entry_date = sessions[entry_idx] if entry_idx < len(sessions) else None

        sym_bars = bars_by_sym[sym]
        sym_map = date_to_idx[sym]

        entry_open: float | None = None
        if entry_date is not None and entry_date in sym_map:
            entry_open = sym_bars[sym_map[entry_date]].open

        priors = find_prior_same_symbol_events(
            sym, s_idx, events_sorted, sess_idx, max_lookback_sessions=10
        )
        holding_notes = {
            h: [p for p in priors if p["sessions_ago"] <= (h - 1)]
            for h in HORIZONS
        }

        ev_record: dict[str, Any] = {
            "sample_order": sample_pos,
            "symbol": sym,
            "exchange": ev.exchange,
            "t": t_date.isoformat(),
            "t_plus_1": entry_date.isoformat() if entry_date else None,
            "open_t_plus_1": entry_open,
            "prior_same_symbol_d1_within_10_sessions": priors,
            "horizons": {},
        }

        for h in HORIZONS:
            if entry_date is None or entry_open is None or entry_open <= 0.0:
                h_rec = {
                    "H": h,
                    "status": "skipped_missing_entry",
                    "exit_date": None,
                    "fallback_used": False,
                    "close_exit": None,
                    "r_net": None,
                    "r_ew": None,
                    "ew_universe_n": None,
                    "X": None,
                    "could_be_skipped_by_holding_rule": bool(holding_notes[h]),
                }
                ev_record["horizons"][str(h)] = h_rec
                rows.append(
                    {
                        "sample_order": sample_pos,
                        "symbol": sym,
                        "exchange": ev.exchange,
                        "t": t_date.isoformat(),
                        "t_plus_1": entry_date.isoformat() if entry_date else None,
                        "open_t_plus_1": entry_open,
                        **h_rec,
                    }
                )
                continue

            max_exit_idx = min(s_idx + h, len(sessions) - 1)
            target_exit_date = sessions[max_exit_idx]
            exit_date: date | None = None
            exit_close: float | None = None
            for k in range(max_exit_idx, s_idx + 2, -1):
                cand = sessions[k]
                b_idx = sym_map.get(cand)
                if b_idx is not None and sym_bars[b_idx].close > 0.0:
                    exit_date = cand
                    exit_close = sym_bars[b_idx].close
                    break

            if exit_date is None or exit_close is None:
                h_rec = {
                    "H": h,
                    "status": "skipped_missing_exit",
                    "exit_date": None,
                    "fallback_used": False,
                    "close_exit": None,
                    "r_net": None,
                    "r_ew": None,
                    "ew_universe_n": None,
                    "X": None,
                    "could_be_skipped_by_holding_rule": bool(holding_notes[h]),
                }
            else:
                r_net = calc_net_return(entry_open, exit_close)
                r_ew, ew_n = calc_ew_window(t_date, entry_date, exit_date, bars_by_sym, date_to_idx)
                x_val = r_net - r_ew
                h_rec = {
                    "H": h,
                    "status": "ok",
                    "exit_date": exit_date.isoformat(),
                    "fallback_used": exit_date != target_exit_date or max_exit_idx != s_idx + h,
                    "close_exit": exit_close,
                    "r_net": r_net,
                    "r_ew": r_ew,
                    "ew_universe_n": ew_n,
                    "X": x_val,
                    "could_be_skipped_by_holding_rule": bool(holding_notes[h]),
                }

            ev_record["horizons"][str(h)] = h_rec
            rows.append(
                {
                    "sample_order": sample_pos,
                    "symbol": sym,
                    "exchange": ev.exchange,
                    "t": t_date.isoformat(),
                    "t_plus_1": entry_date.isoformat(),
                    "open_t_plus_1": entry_open,
                    **h_rec,
                }
            )

        event_summaries.append(ev_record)

    payload = {
        "meta": {
            "dataset": "data/research244/is",
            "total_d1_events": len(events_sorted),
            "sort_order_before_sample": "(event_date, symbol)",
            "random_seed": SAMPLE_SEED,
            "sample_size": SAMPLE_K,
            "cost_constants": {
                "FEE_RATE": FEE_RATE,
                "SELL_TAX_RATE": SELL_TAX_RATE,
                "SLIPPAGE_BPS": SLIPPAGE_BPS,
                "buy_cost_factor": buy_cost_factor,
                "sell_return_factor": sell_return_factor,
                "formula": "r_net = (close_exit * (1 - FEE_RATE - SELL_TAX_RATE - SLIPPAGE_BPS/10000)) / (open_t1 * (1 + FEE_RATE + SLIPPAGE_BPS/10000)) - 1",
            },
            "note": "No aggregate statistics computed per Step 3 protocol.",
        },
        "events": event_summaries,
        "rows_6x3": rows,
    }

    out_dir = Path("docs/research/dot249")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "hand_calc.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    md_lines = [
        "# Tính tay độc lập Bước 3 — Đợt 249 (D1, 6 sự kiện × 3 H)",
        "",
        "- **Nguồn dữ liệu:** `data/research244/is` (`t` trong `2017-01-01` → `2022-12-30`; không đọc `v`).",
        f"- **Tổng sự kiện D1 IS (sau loại trùng 245):** `{len(events_sorted)}`",
        "- **Thứ tự sắp xếp trước khi lấy mẫu:** `(event_date, symbol)` tăng dần.",
        f"- **Lấy mẫu:** `random.Random({SAMPLE_SEED}).sample(events_sorted, {SAMPLE_K})`.",
        "- **Công thức `r_net` (import từ `trading.paper_broker`):**",
        f"  - `FEE_RATE = {FEE_RATE}`, `SELL_TAX_RATE = {SELL_TAX_RATE}`, `SLIPPAGE_BPS = {SLIPPAGE_BPS}` (`s = {s_bps}`)",
        f"  - `buy_cost_factor = 1 + FEE_RATE + s = {buy_cost_factor}`",
        f"  - `sell_return_factor = 1 - FEE_RATE - SELL_TAX_RATE - s = {sell_return_factor}`",
        "  - `r_net = (close_exit * sell_return_factor) / (open_t1 * buy_cost_factor) - 1`",
        "- **Đối chứng `r_ew`:** trung bình cộng `(close_exit / open_t1 - 1)` không trừ phí của mọi mã không phải chứng chỉ quỹ, có nến tại `t+1` và phiên bán, đạt `GTGD20` tới `t` (bao gồm `t`) ≥ 1 tỷ VND.",
        "- **Quy tắc đang giữ:** không tự động loại lệnh khi tính riêng từng dòng mẫu bên dưới; cột ghi chú báo nếu mã có sự kiện D1 trước đó trong cửa sổ giữ (`sessions_ago <= H - 1`).",
        "- **Không tính bất kỳ thống kê tổng hợp nào (mean, median, tỷ lệ thắng, p...).**",
        "",
        "## Bảng chi tiết 6 sự kiện × 3 chân trời",
        "",
        "| # | Mã | Sàn | `t` | `t+1` | H | Phiên bán | `open_{t+1}` | `close_{ra}` | `r_net` | `r_ew` (`N_ew`) | `X = r_net - r_ew` | Ghi chú đang giữ |",
        "|---:|:---|:---|:---|:---|---:|:---|---:|---:|---:|---:|---:|:---|",
    ]
    for r in rows:
        hold_note = (
            "Co the bi bo (co D1 truoc)"
            if r["could_be_skipped_by_holding_rule"]
            else "Khong"
        )
        if r["fallback_used"]:
            hold_note += "; dung du phong [t+3,t+H]"
        if r["status"] != "ok":
            open_str = f"{r['open_t_plus_1']:.3f}" if isinstance(r.get("open_t_plus_1"), (int, float)) else "—"
            md_lines.append(
                f"| {r['sample_order']} | {r['symbol']} | {r.get('exchange', '')} | {r['t']} | {r['t_plus_1'] or '—'} | {r['H']} | {r['status']} | {open_str} | — | — | — | — | {hold_note} |"
            )
        else:
            md_lines.append(
                f"| {r['sample_order']} | {r['symbol']} | {r['exchange']} | {r['t']} | {r['t_plus_1']} | {r['H']} | {r['exit_date']} | {r['open_t_plus_1']:.3f} | {r['close_exit']:.3f} | {r['r_net']*100:+.4f}% | {r['r_ew']*100:+.4f}% ({r['ew_universe_n']}) | {r['X']*100:+.4f}% | {hold_note} |"
            )

    md_lines.extend(
        [
            "",
            "## Lệnh chạy lại",
            "",
            "```bash",
            "uv run python docs/research/dot249/hand_calc.py",
            "```",
        ]
    )
    (out_dir / "hand_calc.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print("\n".join(md_lines))


if __name__ == "__main__":
    main()
