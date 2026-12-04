"""Đo mốc chuẩn ETF + tiền nhàn rỗi ở vốn 50 triệu và 100 triệu (Brief đợt 254).

Tái sử dụng hàm và cấu hình chi phí chuẩn từ:
- `scripts/measure_etf_deposit_mix.py` (`per_side_rate`, `read_is_bars`, `cagr`, ...)
- `trading/paper_broker.py` (`FEE_RATE`, `SELL_TAX_RATE`, `SLIPPAGE_BPS`)
- `trading/daily_engine/core.py` (`LOT`)

Mục đích: đo tính hiện thực của mốc chuẩn 15% E1VFVN30 + tiền gửi xoay năm khi vốn thật
là 50 triệu đồng và làm tròn lô 100 ccq, so sánh tiền gửi 6%/năm và 4%/năm.
"""

from __future__ import annotations

import argparse
import io
import math
import statistics
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
if sys.stderr.encoding and sys.stderr.encoding.lower() not in ("utf-8", "utf8"):
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts._db_common import resolve_dsn
from scripts.measure_etf_deposit_mix import (
    HOLDOUT_END as DOT165_HOLDOUT_END,
)
from scripts.measure_etf_deposit_mix import (
    HOLDOUT_START as DOT165_HOLDOUT_START,
)
from scripts.measure_etf_deposit_mix import (
    IS_END,
    IS_START,
    MAIN_WEIGHT,
    SYMBOL,
    cagr,
    per_side_rate,
    read_is_bars,
)
from trading.calendar_vn import TZ
from trading.daily_engine.core import LOT
from trading.metrics import max_drawdown
from trading.models import Bar
from trading.paper_broker import FEE_RATE, SELL_TAX_RATE, SLIPPAGE_BPS
from trading.stock_study import bar_date, clean_bars
from trading.storage.db import Storage

CAPITALS: tuple[float, ...] = (50_000_000.0, 100_000_000.0)
LOTS: tuple[int, ...] = (0, LOT)
RATES: tuple[float, ...] = (0.06, 0.04)

# Mốc đối chứng tái lập Đợt 165 (w = 15%, lot = 0, r = 6%, xoay năm)
DOT165_IS_CAGR = 0.0704
DOT165_IS_MDD = 0.0479
DOT165_HOLDOUT_CAGR = 0.0830
DOT165_HOLDOUT_MDD = 0.0220
DOT165_TOL = 0.0001  # 0.01 điểm phần trăm


@dataclass(slots=True)
class BenchmarkTrade:
    """Thông tin một lệnh giao dịch trong mô phỏng mốc chuẩn theo vốn và lô."""

    bar_index: int
    day: date
    side: str
    qty: float
    price: float
    notional: float
    weight_after: float
    cost: float


@dataclass(slots=True)
class BenchmarkResult:
    """Kết quả mô phỏng mốc chuẩn w% ETF + tiền gửi theo vốn và cỡ lô."""

    capital: float
    lot: int
    w: float
    r: float
    rebalance_mode: str = "annual"
    dates: list[date] = field(default_factory=list)
    equity_curve: list[float] = field(default_factory=list)
    etf_weights: list[float] = field(default_factory=list)
    trades: list[BenchmarkTrade] = field(default_factory=list)

    @property
    def total_cost(self) -> float:
        return sum(t.cost for t in self.trades)

    @property
    def n_trades(self) -> int:
        return len(self.trades)

    @property
    def avg_etf_weight(self) -> float:
        return statistics.fmean(self.etf_weights) if self.etf_weights else 0.0


def _floor_to_lot(raw_units: float, lot: int) -> int:
    """Làm tròn xuống bội số `lot` (cùng quy ước với `trading/daily_engine/strategy.py`)."""
    if raw_units <= 0.0 or lot <= 0:
        return 0
    return math.floor(raw_units / lot) * lot


def simulate_benchmark(
    bars: Sequence[Bar],
    capital: float,
    lot: int = 0,
    r: float = 0.06,
    w: float = MAIN_WEIGHT,
    rebalance_mode: str = "annual",
) -> BenchmarkResult:
    """Mô phỏng mốc chuẩn w% ETF + (1-w)% tiền nhàn rỗi theo vốn ban đầu và lô giao dịch.

    - `lot = 0`: cổ phần lẻ (khớp nguyên bản `simulate_mix` của Đợt 165).
    - `lot > 0` (ví dụ `LOT = 100`):
      * Mua lần đầu tại OPEN phiên đầu: `qty = floor(w * capital / px_0 / lot) * lot`.
      * Xoay năm tại OPEN phiên đầu năm mới: tính `target = floor(w * gross_open / px_open / lot) * lot`,
        chỉ đặt lệnh khi `|target - units| >= lot`.
    - Chi phí lấy từ `per_side_rate` (dựa trên `FEE_RATE`, `SELL_TAX_RATE`, `SLIPPAGE_BPS` của `trading.paper_broker`).
    - Cuối kỳ trừ phí bán giả định của phần ETF đang nắm để quy về giá trị tiền mặt.
    """
    if capital <= 0.0:
        raise ValueError(f"capital phải > 0, nhận {capital}")
    if lot < 0:
        raise ValueError(f"lot phải >= 0, nhận {lot}")
    if not 0.0 <= w <= 1.0:
        raise ValueError(f"w phải thuộc [0, 1], nhận {w}")

    res = BenchmarkResult(
        capital=capital,
        lot=lot,
        w=w,
        r=r,
        rebalance_mode=rebalance_mode,
    )
    if not bars:
        return res

    n_bars = len(bars)
    d_0 = bar_date(bars[0])
    px_0 = bars[0].open

    if w > 0.0 and px_0 > 0.0:
        if lot == 0:
            units = (w * capital) / px_0
            etf_alloc = w * capital
        else:
            qty_0 = _floor_to_lot((w * capital) / px_0, lot)
            units = float(qty_0)
            etf_alloc = units * px_0
    else:
        units = 0.0
        etf_alloc = 0.0

    cash = capital - etf_alloc
    cost_paid = 0.0

    if units > 0.0 and etf_alloc > 0.0:
        buy_cost = etf_alloc * per_side_rate("BUY")
        cost_paid += buy_cost
        res.trades.append(
            BenchmarkTrade(
                bar_index=0,
                day=d_0,
                side="BUY",
                qty=units,
                price=px_0,
                notional=etf_alloc,
                weight_after=etf_alloc / capital,
                cost=buy_cost,
            )
        )

    close_0 = bars[0].close
    gross_0 = cash + units * close_0
    if n_bars == 1 and units > 0.0:
        exit_cost = units * close_0 * per_side_rate("SELL")
        eq_0 = gross_0 - cost_paid - exit_cost
    else:
        eq_0 = gross_0 - cost_paid

    res.dates.append(d_0)
    res.equity_curve.append(eq_0)
    res.etf_weights.append((units * close_0) / gross_0 if gross_0 > 0.0 else 0.0)

    for i in range(1, n_bars):
        d_prev = bar_date(bars[i - 1])
        d_curr = bar_date(bars[i])
        days = (d_curr - d_prev).days

        if days > 0 and r != 0.0:
            cash = cash * ((1.0 + r) ** (days / 365.0))

        if rebalance_mode == "annual" and d_curr.year > d_prev.year:
            px_open = bars[i].open
            if px_open > 0.0:
                gross_open = cash + units * px_open
                if lot == 0:
                    target_val = w * gross_open
                    curr_val = units * px_open
                    delta_val = target_val - curr_val
                    if abs(delta_val) > 1e-12:
                        delta_units = delta_val / px_open
                        side = "BUY" if delta_val > 0.0 else "SELL"
                        cost = abs(delta_val) * per_side_rate(side)
                        cost_paid += cost
                        units += delta_units
                        cash -= delta_val
                        res.trades.append(
                            BenchmarkTrade(
                                bar_index=i,
                                day=d_curr,
                                side=side,
                                qty=abs(delta_units),
                                price=px_open,
                                notional=abs(delta_val),
                                weight_after=(units * px_open) / gross_open
                                if gross_open > 0.0
                                else 0.0,
                                cost=cost,
                            )
                        )
                else:
                    target_qty = _floor_to_lot((w * gross_open) / px_open, lot)
                    curr_qty = round(units)
                    diff_qty = target_qty - curr_qty
                    if abs(diff_qty) >= lot:
                        delta_val = diff_qty * px_open
                        side = "BUY" if diff_qty > 0 else "SELL"
                        cost = abs(delta_val) * per_side_rate(side)
                        cost_paid += cost
                        units = float(curr_qty + diff_qty)
                        cash -= delta_val
                        res.trades.append(
                            BenchmarkTrade(
                                bar_index=i,
                                day=d_curr,
                                side=side,
                                qty=float(abs(diff_qty)),
                                price=px_open,
                                notional=abs(delta_val),
                                weight_after=(units * px_open) / gross_open
                                if gross_open > 0.0
                                else 0.0,
                                cost=cost,
                            )
                        )

        close_px = bars[i].close
        gross_close = cash + units * close_px
        if i == n_bars - 1 and units > 0.0:
            exit_cost = units * close_px * per_side_rate("SELL")
            eq = gross_close - cost_paid - exit_cost
        else:
            eq = gross_close - cost_paid

        res.dates.append(d_curr)
        res.equity_curve.append(eq)
        res.etf_weights.append(
            (units * close_px) / gross_close if gross_close > 0.0 else 0.0
        )

    return res


def summarize_benchmark(res: BenchmarkResult) -> dict[str, Any]:
    """Tính các chỉ số tóm tắt theo yêu cầu Brief 254."""
    if not res.equity_curve:
        return {}
    res_cagr = cagr(res.equity_curve, res.dates, initial=res.capital)
    res_mdd = max_drawdown(res.equity_curve)
    return {
        "capital": res.capital,
        "lot": res.lot,
        "w": res.w,
        "r": res.r,
        "cagr": res_cagr,
        "mdd": res_mdd,
        "avg_etf_weight": res.avg_etf_weight,
        "n_trades": res.n_trades,
        "total_cost": res.total_cost,
        "final_equity": res.equity_curve[-1],
    }


def read_2023_plus_bars(
    storage: Any,
    symbol: str = SYMBOL,
    end_date: date | None = None,
) -> tuple[list[Bar], int]:
    """Đọc nến ngày từ 2023-01-03 tới `end_date` (mặc định: mới nhất trong bars_daily)."""
    end_dt = (
        datetime(end_date.year, end_date.month, end_date.day, tzinfo=TZ) + timedelta(days=1)
        if end_date is not None
        else datetime.now(TZ) + timedelta(days=2)
    )
    bars = storage.read_daily_bars(
        symbol,
        datetime(DOT165_HOLDOUT_START.year, DOT165_HOLDOUT_START.month, DOT165_HOLDOUT_START.day, tzinfo=TZ),
        end_dt,
    )
    clean, dropped = clean_bars(bars)
    if end_date is not None:
        clean = [b for b in clean if bar_date(b) <= end_date]
    return clean, dropped


def verify_dot_165(
    is_bars: Sequence[Bar],
    holdout_165_bars: Sequence[Bar],
) -> tuple[bool, list[str]]:
    """Kiểm tra bước 1 bắt buộc: tái lập số Đợt 165 (lot=0, r=0.06) sai lệch <= 0.01 điểm %."""
    messages: list[str] = []
    ok = True

    checks = [
        ("IS (2017-01-03..2022-12-30)", is_bars, DOT165_IS_CAGR, DOT165_IS_MDD),
        ("2023-01-03..2026-09-30", holdout_165_bars, DOT165_HOLDOUT_CAGR, DOT165_HOLDOUT_MDD),
    ]

    for label, bars, exp_cagr, exp_mdd in checks:
        summaries = {
            cap: summarize_benchmark(simulate_benchmark(bars, capital=cap, lot=0, r=0.06))
            for cap in CAPITALS
        }
        s50 = summaries[50_000_000.0]
        s100 = summaries[100_000_000.0]

        diff_cagr_50 = abs(s50["cagr"] - exp_cagr)
        diff_mdd_50 = abs(s50["mdd"] - exp_mdd)
        inv_cagr = abs(s50["cagr"] - s100["cagr"])
        inv_mdd = abs(s50["mdd"] - s100["mdd"])

        passed = (
            diff_cagr_50 <= DOT165_TOL
            and diff_mdd_50 <= DOT165_TOL
            and inv_cagr <= 1e-12
            and inv_mdd <= 1e-12
        )
        if not passed:
            ok = False

        messages.append(
            f"[TAI LAP 165] {label}: "
            f"50M=(CAGR={s50['cagr']*100:.4f}%, MDD={s50['mdd']*100:.4f}%) | "
            f"100M=(CAGR={s100['cagr']*100:.4f}%, MDD={s100['mdd']*100:.4f}%) | "
            f"Ky vong=({exp_cagr*100:.2f}%, {exp_mdd*100:.2f}%) | "
            f"Lech=(dCAGR={diff_cagr_50*100:.4f}pp, dMDD={diff_mdd_50*100:.4f}pp) -> "
            f"{'KHOP' if passed else 'KHONG KHOP'}"
        )

    return ok, messages


def format_grid_table(rows: Sequence[tuple[str, dict[str, Any]]]) -> str:
    """Định dạng bảng 16 dòng cho báo cáo chuẩn."""
    lines = [
        f"{'Giai doan':<26} {'Von':>7} {'Lo':>5} {'r':>5} {'CAGR':>8} {'MDD':>8} {'Ty trong ETF':>13} {'Lenh':>5} {'Tong phi (d)':>14}",
        "-" * 100,
    ]
    for period_lbl, s in rows:
        cap_m = f"{s['capital']/1e6:.0f}M"
        r_pct = f"{s['r']*100:.0f}%"
        lines.append(
            f"{period_lbl:<26} {cap_m:>7} {s['lot']:>5} {r_pct:>5} "
            f"{s['cagr']*100:>7.2f}% {s['mdd']*100:>7.2f}% "
            f"{s['avg_etf_weight']*100:>12.2f}% {s['n_trades']:>5} {s['total_cost']:>14,.0f}"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Đo mốc chuẩn 15% E1VFVN30 + tiền gửi ở vốn 50M và 100M (Brief 254)"
    )
    p.add_argument("--dsn", default=None, help="Postgres DSN (mặc định từ env)")
    p.add_argument("--symbol", default=SYMBOL, help="Mã ETF (mặc định E1VFVN30)")
    p.add_argument(
        "--verify-only",
        action="store_true",
        help="Chỉ chạy bước 1 tái lập Đợt 165 rồi thoát",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    storage = Storage(resolve_dsn(args.dsn))

    is_bars, is_dropped = read_is_bars(storage, args.symbol)
    bars_2023_latest, latest_dropped = read_2023_plus_bars(storage, args.symbol)
    bars_2023_165 = [b for b in bars_2023_latest if bar_date(b) <= DOT165_HOLDOUT_END]

    if not is_bars or not bars_2023_165 or not bars_2023_latest:
        print(f"LỖI: Thiếu dữ liệu bars_daily cho {args.symbol}.", file=sys.stderr)
        return 2

    print(
        f"# Chi phí chuẩn (trading.paper_broker): FEE_RATE={FEE_RATE:.4f}, "
        f"SELL_TAX_RATE={SELL_TAX_RATE:.4f}, SLIPPAGE_BPS={SLIPPAGE_BPS}"
    )
    print(
        f"# Dữ liệu {args.symbol}: IS={len(is_bars)} phiên ({bar_date(is_bars[0])}->{bar_date(is_bars[-1])}, drop={is_dropped}); "
        f"2023+={len(bars_2023_latest)} phiên ({bar_date(bars_2023_latest[0])}->{bar_date(bars_2023_latest[-1])}, drop={latest_dropped})"
    )
    print()

    ok_165, verify_msgs = verify_dot_165(is_bars, bars_2023_165)
    for m in verify_msgs:
        print(m)
    if not ok_165:
        print(
            "\n[DỪNG] Tái lập Đợt 165 không khớp sai số <= 0.01 điểm %. Dừng theo tiêu chí kiểm chung.",
            file=sys.stderr,
        )
        return 2

    if args.verify_only:
        return 0

    print()
    periods = [
        (f"IS {IS_START.year}-{IS_END.year}", is_bars),
        (f"2023->{bar_date(bars_2023_latest[-1]).isoformat()}", bars_2023_latest),
    ]

    grid_rows: list[tuple[str, dict[str, Any]]] = []
    for period_lbl, bars in periods:
        for cap in CAPITALS:
            for lot in LOTS:
                for rate in RATES:
                    res = simulate_benchmark(
                        bars=bars,
                        capital=cap,
                        lot=lot,
                        r=rate,
                        w=MAIN_WEIGHT,
                    )
                    grid_rows.append((period_lbl, summarize_benchmark(res)))

    print(format_grid_table(grid_rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
