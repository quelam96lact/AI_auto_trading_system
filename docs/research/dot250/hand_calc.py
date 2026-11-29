"""Independent Step 3 hand-calculation oracle for Brief 250 (Opening Gap C_down & C_up).

INDEPENDENT of `scripts/research250_*`: never imports or runs `research250_core` or
`research250_explore`, nor any return function from `research245_core` / `research249_core`.
Reads ONLY `data/research244/is` (`date <= 2022-12-30`) and `docs/research/dot250_kiemke/events_is.csv`.
Imports ONLY `FEE_RATE`, `SELL_TAX_RATE`, `SLIPPAGE_BPS` from `trading.paper_broker`.

Excludes the 3 exact-boundary `(symbol, t)` pairs in `events_is.csv` per Lead's correction:
- GEX 2022-04-06, QCG 2020-07-29, CMS 2022-05-11

Samples 6 events per direction:
- C_down (`direction == "down"`): `random.Random(250).sample(down_events, 6)`
- C_up (`direction == "up"`):     `random.Random(251).sample(up_events, 6)`

Computes per-event, per-H (3, 5, 10) values strictly per Brief 250 §3 (36 rows).
Does NOT compute any aggregate statistics.
"""

from __future__ import annotations

import csv
import gzip
import json
import random
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.paper_broker import FEE_RATE, SELL_TAX_RATE, SLIPPAGE_BPS

IS_DIR = Path("data/research244/is")
EVENTS_CSV = Path("docs/research/dot250_kiemke/events_is.csv")
IS_END = date(2022, 12, 30)
MIN_TURNOVER = 1_000_000_000.0
HORIZONS = (3, 5, 10)
SEED_DOWN = 250
SEED_UP = 251
SAMPLE_K = 6

BOUNDARY_EXCLUSIONS: frozenset[tuple[str, date]] = frozenset(
    {
        ("GEX", date(2022, 4, 6)),
        ("QCG", date(2020, 7, 29)),
        ("CMS", date(2022, 5, 11)),
    }
)


@dataclass(slots=True, frozen=True)
class Bar:
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(slots=True, frozen=True)
class CsvEvent:
    symbol: str
    event_date: date
    exchange: str
    direction: str
    gap_t: float


def is_fund_symbol(symbol: str) -> bool:
    return symbol == "E1VFVN30" or symbol.startswith("FU")


def load_sessions_csv(data_dir: Path) -> list[date]:
    sessions: list[date] = []
    with open(data_dir / "sessions.csv", "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            d = date.fromisoformat(row["date"].strip())
            if d > IS_END:
                raise ValueError(f"IS sessions.csv contains date > {IS_END}: {d}")
            sessions.append(d)
    sessions.sort()
    return sessions


def load_stocks_is(data_dir: Path) -> dict[str, list[Bar]]:
    bars_by_sym: dict[str, list[Bar]] = defaultdict(list)
    with gzip.open(data_dir / "stocks_daily.csv.gz", "rt", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            d = date.fromisoformat(row["date"].strip())
            if d > IS_END:
                raise ValueError(f"IS stocks_daily contains date > {IS_END}: {d}")
            bars_by_sym[row["symbol"].strip()].append(
                Bar(
                    date=d,
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    volume=float(row["volume"]),
                )
            )
    for b_list in bars_by_sym.values():
        b_list.sort(key=lambda b: b.date)
    return dict(bars_by_sym)


def load_events_is(csv_path: Path) -> tuple[list[CsvEvent], list[CsvEvent], int]:
    all_rows: list[CsvEvent] = []
    removed_boundary = 0
    with open(csv_path, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            sym = row["symbol"].strip()
            ev_date = date.fromisoformat(row["t"].strip())
            if (sym, ev_date) in BOUNDARY_EXCLUSIONS:
                removed_boundary += 1
                continue
            all_rows.append(
                CsvEvent(
                    symbol=sym,
                    event_date=ev_date,
                    exchange=row["exchange"].strip(),
                    direction=row["direction"].strip(),
                    gap_t=float(row["gap_t"]),
                )
            )
    down = sorted((e for e in all_rows if e.direction == "down"), key=lambda e: (e.event_date, e.symbol))
    up = sorted((e for e in all_rows if e.direction == "up"), key=lambda e: (e.event_date, e.symbol))
    return down, up, removed_boundary


def resolve_exit_for_event(
    sym: str,
    s_idx: int,
    h: int,
    sessions: list[date],
    bars_by_sym: dict[str, list[Bar]],
    date_to_idx: dict[str, dict[date, int]],
) -> tuple[date | None, float | None, bool]:
    """Find exit date and close in [t+2, t+H] (preferring t+H, else nearest in [t+2, t+H])."""
    sym_bars = bars_by_sym[sym]
    sym_map = date_to_idx[sym]
    max_exit_idx = min(s_idx + h, len(sessions) - 1)
    target_exit_date = sessions[max_exit_idx]

    for k in range(max_exit_idx, s_idx + 1, -1):
        cand = sessions[k]
        b_idx = sym_map.get(cand)
        if b_idx is not None and sym_bars[b_idx].close > 0.0:
            fallback = (cand != target_exit_date) or (max_exit_idx != s_idx + h)
            return cand, sym_bars[b_idx].close, fallback
    return None, None, False


def calc_net_return(entry_close: float, exit_close: float) -> float:
    slip = SLIPPAGE_BPS / 10_000.0
    return (
        exit_close * (1.0 - FEE_RATE - SELL_TAX_RATE - slip)
        / (entry_close * (1.0 + FEE_RATE + slip))
        - 1.0
    )


def calc_ew_window(
    event_date: date,
    exit_date: date,
    bars_by_sym: dict[str, list[Bar]],
    date_to_idx: dict[str, dict[date, int]],
) -> tuple[float, int]:
    """Equal-weighted benchmark return from close_t to close_exit.

    Universe: non-fund symbols having bars at t and exit_date with close > 0,
    and GTGD20 (close * volume over 20 symbol bars ending at t-1) >= 1B VND.
    """
    rets: list[float] = []
    for sym, bars in bars_by_sym.items():
        if is_fund_symbol(sym):
            continue
        idx_map = date_to_idx[sym]
        idx_t = idx_map.get(event_date)
        idx_out = idx_map.get(exit_date)
        if idx_t is None or idx_out is None or idx_t < 20:
            continue
        gtgd20 = sum(b.close * b.volume for b in bars[idx_t - 20 : idx_t]) / 20.0
        if gtgd20 < MIN_TURNOVER:
            continue
        c_in = bars[idx_t].close
        c_out = bars[idx_out].close
        if c_in <= 0.0 or c_out <= 0.0:
            continue
        rets.append((c_out / c_in) - 1.0)
    if not rets:
        raise RuntimeError(f"Empty EW universe for {event_date} -> {exit_date}")
    return sum(rets) / len(rets), len(rets)


def simulate_holding_flags_for_symbol(
    sym_events_by_dir: list[CsvEvent],
    h: int,
    sessions: list[date],
    sess_idx: dict[date, int],
    bars_by_sym: dict[str, list[Bar]],
    date_to_idx: dict[str, dict[date, int]],
) -> dict[date, dict[str, Any]]:
    """Trace sequential holding state for one (symbol, direction) at horizon H.

    Returns a dict keyed by `event_date` indicating whether a prior kept event
    is still active at `t` (`t <= prev_exit_date`) and whether any prior event
    exists whose exit date >= `t`.
    """
    ordered = sorted(sym_events_by_dir, key=lambda e: e.event_date)
    active_exit_date: date | None = None
    active_entry_date: date | None = None
    raw_last_exit_date: date | None = None
    raw_last_entry_date: date | None = None
    out: dict[date, dict[str, Any]] = {}

    for ev in ordered:
        t_date = ev.event_date
        s_idx = sess_idx[t_date]
        skipped_seq = active_exit_date is not None and t_date <= active_exit_date
        overlap_raw = raw_last_exit_date is not None and t_date <= raw_last_exit_date

        out[t_date] = {
            "flag": skipped_seq or overlap_raw,
            "skipped_by_sequential_sim": skipped_seq,
            "active_prior_t": active_entry_date.isoformat() if skipped_seq and active_entry_date else None,
            "active_prior_exit": active_exit_date.isoformat() if skipped_seq and active_exit_date else None,
            "raw_prior_overlap": overlap_raw,
            "raw_prior_t": raw_last_entry_date.isoformat() if overlap_raw and raw_last_entry_date else None,
            "raw_prior_exit": raw_last_exit_date.isoformat() if overlap_raw and raw_last_exit_date else None,
        }

        ex_date, _, _ = resolve_exit_for_event(
            ev.symbol, s_idx, h, sessions, bars_by_sym, date_to_idx
        )
        if ex_date is not None:
            raw_last_entry_date = t_date
            raw_last_exit_date = ex_date
            if not skipped_seq:
                active_entry_date = t_date
                active_exit_date = ex_date

    return out


def main() -> None:
    sessions = load_sessions_csv(IS_DIR)
    sess_idx = {d: i for i, d in enumerate(sessions)}
    bars_by_sym = load_stocks_is(IS_DIR)
    date_to_idx = {
        sym: {b.date: idx for idx, b in enumerate(bars)}
        for sym, bars in bars_by_sym.items()
    }

    down_events, up_events, removed_boundary = load_events_is(EVENTS_CSV)
    sampled_down = random.Random(SEED_DOWN).sample(down_events, SAMPLE_K)
    sampled_up = random.Random(SEED_UP).sample(up_events, SAMPLE_K)

    # Index all events per (symbol, direction) to compute holding overlap flags
    events_by_sym_dir: dict[tuple[str, str], list[CsvEvent]] = defaultdict(list)
    for ev in down_events + up_events:
        events_by_sym_dir[(ev.symbol, ev.direction)].append(ev)

    slip = SLIPPAGE_BPS / 10_000.0
    rows_36: list[dict[str, Any]] = []

    sampled_pairs: list[tuple[int, CsvEvent]] = []
    for idx, ev in enumerate(sampled_down, start=1):
        sampled_pairs.append((idx, ev))
    for idx, ev in enumerate(sampled_up, start=1):
        sampled_pairs.append((idx, ev))

    flag_cache: dict[tuple[str, str, int], dict[date, dict[str, Any]]] = {}

    for sample_order, ev in sampled_pairs:
        sym = ev.symbol
        t_date = ev.event_date
        s_idx = sess_idx[t_date]
        entry_close = bars_by_sym[sym][date_to_idx[sym][t_date]].close

        for h in HORIZONS:
            cache_key = (sym, ev.direction, h)
            if cache_key not in flag_cache:
                flag_cache[cache_key] = simulate_holding_flags_for_symbol(
                    events_by_sym_dir[(sym, ev.direction)],
                    h,
                    sessions,
                    sess_idx,
                    bars_by_sym,
                    date_to_idx,
                )
            hold_info = flag_cache[cache_key][t_date]

            exit_date, exit_close, fallback_used = resolve_exit_for_event(
                sym, s_idx, h, sessions, bars_by_sym, date_to_idx
            )
            if exit_date is None or exit_close is None:
                rows_36.append(
                    {
                        "sample_order": sample_order,
                        "symbol": sym,
                        "exchange": ev.exchange,
                        "t": t_date.isoformat(),
                        "direction": ev.direction,
                        "H": h,
                        "entry": entry_close,
                        "exit_date": None,
                        "exit": None,
                        "r_net": None,
                        "r_ew": None,
                        "ew_universe_n": None,
                        "X": None,
                        "flag": hold_info["flag"],
                        "fallback_used": False,
                        "holding_detail": hold_info,
                    }
                )
                continue

            r_net = calc_net_return(entry_close, exit_close)
            r_ew, ew_n = calc_ew_window(t_date, exit_date, bars_by_sym, date_to_idx)
            x_val = r_net - r_ew

            rows_36.append(
                {
                    "sample_order": sample_order,
                    "symbol": sym,
                    "exchange": ev.exchange,
                    "t": t_date.isoformat(),
                    "direction": ev.direction,
                    "H": h,
                    "entry": entry_close,
                    "exit_date": exit_date.isoformat(),
                    "exit": exit_close,
                    "r_net": r_net,
                    "r_ew": r_ew,
                    "ew_universe_n": ew_n,
                    "X": x_val,
                    "flag": hold_info["flag"],
                    "fallback_used": fallback_used,
                    "holding_detail": hold_info,
                }
            )

    payload = {
        "meta": {
            "dataset": "data/research244/is",
            "events_source": str(EVENTS_CSV).replace("\\", "/"),
            "excluded_boundary_events_in_csv": removed_boundary,
            "pool_after_exclusion": {
                "down": len(down_events),
                "up": len(up_events),
            },
            "sampling": {
                "down_seed": SEED_DOWN,
                "up_seed": SEED_UP,
                "k_per_direction": SAMPLE_K,
            },
            "cost_constants": {
                "FEE_RATE": FEE_RATE,
                "SELL_TAX_RATE": SELL_TAX_RATE,
                "SLIPPAGE_BPS": SLIPPAGE_BPS,
                "slip": slip,
                "formula": "r_net = exit * (1 - FEE_RATE - SELL_TAX_RATE - slip) / (entry * (1 + FEE_RATE + slip)) - 1",
            },
            "note": "No aggregate statistics computed per Step 3 protocol.",
        },
        "sampled_events": {
            "down": [
                {"sample_order": i, "symbol": e.symbol, "exchange": e.exchange, "t": e.event_date.isoformat(), "gap_t": e.gap_t}
                for i, e in enumerate(sampled_down, start=1)
            ],
            "up": [
                {"sample_order": i, "symbol": e.symbol, "exchange": e.exchange, "t": e.event_date.isoformat(), "gap_t": e.gap_t}
                for i, e in enumerate(sampled_up, start=1)
            ],
        },
        "rows_36": rows_36,
    }

    out_dir = Path("docs/research/dot250")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "hand_calc.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    md_lines = [
        "# Tính tay độc lập Bước 3 — Đợt 250 (C↓ & C↑, 12 sự kiện × 3 H = 36 dòng)",
        "",
        "- **Nguồn dữ liệu:** `data/research244/is` (`date <= 2022-12-30`; không đọc `v`).",
        f"- **Nguồn sự kiện:** `docs/research/dot250_kiemke/events_is.csv` (đã loại `{removed_boundary}` dòng đúng biên trong CSV; pool còn `C↓ = {len(down_events)}`, `C↑ = {len(up_events)}`).",
        f"- **Lấy mẫu:** `C↓` bằng `random.Random({SEED_DOWN}).sample(..., {SAMPLE_K})`; `C↑` bằng `random.Random({SEED_UP}).sample(..., {SAMPLE_K})`.",
        f"- **Chi phí (`trading.paper_broker`):** `FEE_RATE = {FEE_RATE}`, `SELL_TAX_RATE = {SELL_TAX_RATE}`, `SLIPPAGE_BPS = {SLIPPAGE_BPS}` (`slip = {slip}`).",
        "- **Vào / Ra:** `entry = close_t`; `exit_date = t+H` trên `sessions.csv` (thiếu thì nến gần nhất trong `[t+2, t+H]`); `exit = close_{exit_date}`.",
        "- **Đối chứng EW:** trung bình `(close_exit / close_t - 1)` trên mọi mã không quỹ có nến tại `t` và `exit_date`, và `GTGD20` (20 nến của mã tới hết nến liền trước `t`) ≥ 1 tỷ VND.",
        "- **Cờ `flag`:** `True` nếu cùng mã có sự kiện cùng chiều trước đó còn đang giữ tại `t` (`t <= prev_exit_date`).",
        "- **Không tính bất kỳ thống kê tổng hợp nào.**",
        "",
        "## Bảng chi tiết 36 dòng (6 C↓ + 6 C↑ × 3 H)",
        "",
        "| Chiều | # | Mã | Sàn | `t` | H | `entry` | `exit_date` | `exit` | `r_net` | `r_ew` (`N_ew`) | `X = r_net - r_ew` | `flag` (ghi chú) |",
        "|:---|---:|:---|:---|:---|---:|---:|:---|---:|---:|---:|---:|:---|",
    ]
    for r in rows_36:
        dir_label = "C↓" if r["direction"] == "down" else "C↑"
        hd = r["holding_detail"]
        if r["flag"]:
            if hd["skipped_by_sequential_sim"]:
                flag_str = f"TRUE (giu {hd['active_prior_t']}..{hd['active_prior_exit']})"
            else:
                flag_str = f"TRUE (raw {hd['raw_prior_t']}..{hd['raw_prior_exit']})"
        else:
            flag_str = "False"
        if r["fallback_used"]:
            flag_str += "; dung du phong [t+2,t+H]"
        if r["exit_date"] is None:
            md_lines.append(
                f"| {dir_label} | {r['sample_order']} | {r['symbol']} | {r['exchange']} | {r['t']} | {r['H']} | {r['entry']:.3f} | — | — | — | — | — | {flag_str} |"
            )
        else:
            md_lines.append(
                f"| {dir_label} | {r['sample_order']} | {r['symbol']} | {r['exchange']} | {r['t']} | {r['H']} | {r['entry']:.3f} | {r['exit_date']} | {r['exit']:.3f} | {r['r_net']*100:+.4f}% | {r['r_ew']*100:+.4f}% ({r['ew_universe_n']}) | {r['X']*100:+.4f}% | {flag_str} |"
            )

    md_lines.extend(
        [
            "",
            "## Lệnh chạy lại",
            "",
            "```bash",
            "uv run python docs/research/dot250/hand_calc.py",
            "```",
        ]
    )
    (out_dir / "hand_calc.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print("\n".join(md_lines))


if __name__ == "__main__":
    main()
