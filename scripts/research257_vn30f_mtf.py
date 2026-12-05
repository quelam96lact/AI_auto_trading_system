"""Nghiên cứu chiến lược VN30F đa khung (ngày + 1 giờ + 15 phút) — Brief đợt 257.

Đăng ký trước (mọi tham số cố định, không đổi sau khi thấy dữ liệu):
- Khung ngày: close của E1VFVN30 trong bars_daily (chỉ lấy phiên < d) so với SMA_n (n in {20, 50}).
- Khung 1 giờ: nến đồng hồ [09:00,10:00), [10:00,11:00), [11:00,11:30), [13:00,14:00), [14:00,14:30),
  RSI(14) Wilder trên chuỗi nối các phiên hợp lệ (qua cả ngày roll).
  Long khi up + RSI cắt lên >= 40; Short khi down + RSI cắt xuống <= 60.
- Khung 15 phút: cửa sổ 4 nến 15m kế tiếp đóng sau nến 1h (không vượt sang phiên khác).
  Long khi close 15m > high 15m liền trước; Short khi close 15m < low 15m liền trước.
- Khớp vào: lệnh khớp DNSE đầu tiên >= thời điểm đóng nến tín hiệu (trước 14:25:00).
- Thoát: SL = min(k * ATR14_15m, 8.0) điểm (k in {1.5, 2.5}, ATR14 Wilder tại nến tín hiệu),
  khớp ở lệnh khớp đầu tiên chạm/vượt mức SL; hết giờ ở lệnh khớp đầu tiên >= 14:25:00.
- Quản lý: tối đa 1 vị thế mở; lỗ thực trong ngày >= 10 điểm -> ngừng vào lệnh trong ngày;
  không vào lệnh ở phiên đầu hợp đồng mới (ngày roll) và 14 nến 1h đầu toàn chuỗi.
- Hai chế độ CLI:
  - `--count`: chỉ đếm số lệnh (tổng, CHÍNH, LẶP LẠI) -> count.json + count.md (cấm in lãi/lỗ).
  - `--measure`: chỉ chạy khi có count.json và >= 1 cấu hình eligible (>= 100 lệnh) -> result.md + trial_ledger.csv.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import json
import math
import sys
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import numpy as np
from scipy.stats import kurtosis, skew

# Ép mã hoá UTF-8 trên Windows để tránh lỗi UnicodeEncodeError
for _stream_name in ("stdout", "stderr"):
    _stream = getattr(sys, _stream_name, None)
    if _stream and getattr(_stream, "encoding", None) and _stream.encoding.lower() not in ("utf-8", "utf8"):
        try:
            _stream.reconfigure(encoding="utf-8")
        except Exception:
            pass

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts._db_common import resolve_dsn
from scripts.overfit_core import deflated_sharpe
from scripts.screen_vn30f_orderbook import IS_START_DATE
from scripts.screen_vn30f_orderflow import OrderFlowSession
from scripts.screen_vn30f_orderflow_dnse import load_dnse_sessions
from trading.calendar_vn import TZ
from trading.derivative_position import (
    DERIVATIVE_CONTRACT_MULTIPLIER,
    derivative_side_cost,
)
from trading.metrics import holm_adjust
from trading.storage.db import Storage

# --- Hằng số đăng ký trước (Brief 257) -----------------------------------------
MAIN_START: date = date(2026, 3, 25)
MAIN_END: date = date(2026, 6, 30)
REPEAT_START: date = date(2026, 7, 1)
REPEAT_END: date = date(2026, 9, 24)

DAILY_SYMBOL: str = "E1VFVN30"
SMA_NS: tuple[int, ...] = (20, 50)
ATR_KS: tuple[float, ...] = (1.5, 2.5)

RSI_PERIOD: int = 14
RSI_LONG_CROSS: float = 40.0
RSI_SHORT_CROSS: float = 60.0
SETUP_WINDOW_15M: int = 4
ATR_PERIOD: int = 14
MAX_STOP_PTS: float = 8.0
DAILY_MAX_LOSS_PTS: float = 10.0
TIMEOUT_TIME: time = time(14, 25, 0)

MIN_ELIGIBLE_TRADES: int = 100
N_TRIALS_DSR: int = 41  # 37 họ âm trước đó + 4 cấu hình
BOOT_N: int = 10_000
BOOT_SEED: int = 257
HOLM_ALPHA: float = 0.05
DSR_THRESHOLD: float = 0.95
MDD_CAP_PTS: float = 35.0

DEFAULT_DATA_DIR = Path("data/dnse_trades")
DEFAULT_OUT_DIR = Path("docs/research/dot257")

HOURLY_SLOTS: tuple[tuple[time, time], ...] = (
    (time(9, 0), time(10, 0)),
    (time(10, 0), time(11, 0)),
    (time(11, 0), time(11, 30)),
    (time(13, 0), time(14, 0)),
    (time(14, 0), time(14, 30)),
)

M15_SLOTS: tuple[tuple[time, time], ...] = (
    (time(9, 0), time(9, 15)),
    (time(9, 15), time(9, 30)),
    (time(9, 30), time(9, 45)),
    (time(9, 45), time(10, 0)),
    (time(10, 0), time(10, 15)),
    (time(10, 15), time(10, 30)),
    (time(10, 30), time(10, 45)),
    (time(10, 45), time(11, 0)),
    (time(11, 0), time(11, 15)),
    (time(11, 15), time(11, 30)),
    (time(13, 0), time(13, 15)),
    (time(13, 15), time(13, 30)),
    (time(13, 30), time(13, 45)),
    (time(13, 45), time(14, 0)),
    (time(14, 0), time(14, 15)),
    (time(14, 15), time(14, 30)),
)

# Điều kiện niêm phong trong SQL: chỉ đọc nến ngày < 2026-09-25 theo giờ VN.
DAILY_BARS_SQL: str = (
    "SELECT ts, close "
    "FROM bars_daily "
    "WHERE symbol = %s "
    "  AND ts < %s "
    "  AND (ts AT TIME ZONE 'Asia/Ho_Chi_Minh')::date < DATE '2026-09-25' "
    "ORDER BY ts ASC"
)

LEDGER_COLUMNS: list[str] = [
    "config_id",
    "n_sma",
    "k_atr",
    "eligible",
    "total_trades",
    "main_trades",
    "repeat_trades",
    "mean_net_pts",
    "median_net_pts",
    "win_rate",
    "main_mean_pts",
    "main_median_pts",
    "main_win_rate",
    "repeat_mean_pts",
    "repeat_median_pts",
    "repeat_win_rate",
    "p_boot",
    "p_holm",
    "daily_sharpe",
    "dsr",
    "mdd_pts",
    "worst_day",
    "worst_day_pts",
    "passed",
]


@dataclass(frozen=True, slots=True)
class TimeframeBar:
    """Nến tổng hợp theo khung thời gian (1h hoặc 15m) trong một phiên."""

    session_date: date
    t_start: datetime
    t_end: datetime
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True, slots=True)
class Trade257:
    """Một giao dịch khớp đầy đủ (vào/ra theo lệnh khớp DNSE)."""

    config_id: str
    entry_date: date
    contract: str
    side: int  # +1 long, -1 short
    entry_ts: datetime
    entry_price: float
    exit_ts: datetime
    exit_price: float
    exit_reason: str  # "sl" | "timeout" | "eod_fallback"
    stop_price: float
    atr_15m: float
    gross_pts: float
    cost_pts: float
    net_pts: float


@dataclass(frozen=True, slots=True)
class ConfigSpec:
    """Cấu hình lưới tham số (n_sma, k_atr)."""

    n_sma: int
    k_atr: float

    @property
    def config_id(self) -> str:
        return f"n{self.n_sma}_k{self.k_atr:.1f}"


def grid_configs() -> list[ConfigSpec]:
    """Trả về đúng 4 cấu hình đăng ký trước (2 x 2)."""
    return [ConfigSpec(n_sma=n, k_atr=k) for n in SMA_NS for k in ATR_KS]


def load_daily_closes(
    dsn: str | None = None,
    storage_cls: type[Storage] = Storage,
) -> list[tuple[date, float]]:
    """Đọc chuỗi close ngày của E1VFVN30 từ bảng bars_daily với bộ lọc ts < 2026-09-25."""
    resolved = resolve_dsn(dsn)
    cutoff_ts = datetime(
        IS_START_DATE.year,
        IS_START_DATE.month,
        IS_START_DATE.day,
        0,
        0,
        0,
        tzinfo=TZ,
    )
    storage = storage_cls(resolved)
    with storage.conn() as c:
        rows = c.execute(DAILY_BARS_SQL, (DAILY_SYMBOL, cutoff_ts)).fetchall()

    by_date: dict[date, float] = {}
    for ts_val, close_val in rows:
        if isinstance(ts_val, datetime):
            d = ts_val.astimezone(TZ).date() if ts_val.tzinfo else ts_val.date()
        elif isinstance(ts_val, date):
            d = ts_val
        else:
            d = date.fromisoformat(str(ts_val)[:10])

        # Bảo vệ niêm phong bổ sung ở tầng Python
        if d >= IS_START_DATE:
            raise ValueError(f"Vi phạm niêm phong: phát hiện dòng bars_daily ngày {d} >= {IS_START_DATE}")
        by_date[d] = float(close_val)

    return sorted(by_date.items(), key=lambda x: x[0])


def compute_daily_direction(
    daily_closes: Sequence[tuple[date, float]],
    session_date: date,
    n_sma: int,
) -> str | None:
    """Tính chiều cho phép cho phiên `session_date`: chỉ dùng các phiên < session_date.

    Trả về 'up' nếu close(d-1) > SMA_n(close đến d-1), 'down' nếu <, None nếu = hoặc thiếu n phiên.
    """
    prior = [close for d, close in daily_closes if d < session_date]
    if len(prior) < n_sma:
        return None
    last_close = prior[-1]
    sma_val = sum(prior[-n_sma:]) / float(n_sma)
    if last_close > sma_val:
        return "up"
    if last_close < sma_val:
        return "down"
    return None


def _build_bars_from_slots(
    session_date: date,
    clean_trades: Sequence[tuple[datetime, float]],
    slots: Sequence[tuple[time, time]],
) -> dict[tuple[datetime, datetime], TimeframeBar]:
    """Gom clean_trades đã sắp xếp tăng dần thành các TimeframeBar theo lưới giờ đồng hồ."""
    if not clean_trades:
        return {}
    times = [t[0] for t in clean_trades]
    bars: dict[tuple[datetime, datetime], TimeframeBar] = {}
    for s_t, e_t in slots:
        w_start = datetime.combine(session_date, s_t, tzinfo=TZ)
        w_end = datetime.combine(session_date, e_t, tzinfo=TZ)
        lo = bisect.bisect_left(times, w_start)
        hi = bisect.bisect_left(times, w_end)
        if lo >= hi:
            continue
        prices = [clean_trades[idx][1] for idx in range(lo, hi)]
        bars[(w_start, w_end)] = TimeframeBar(
            session_date=session_date,
            t_start=w_start,
            t_end=w_end,
            open=prices[0],
            high=max(prices),
            low=min(prices),
            close=prices[-1],
        )
    return bars


def compute_wilder_rsi(closes: Sequence[float], period: int = RSI_PERIOD) -> list[float | None]:
    """Tính RSI(period) kiểu Wilder; chỉ số < period trả về None."""
    n = len(closes)
    out: list[float | None] = [None] * n
    if n <= period:
        return out

    gains: list[float] = []
    losses: list[float] = []
    avg_gain = 0.0
    avg_loss = 0.0

    for i in range(1, n):
        diff = closes[i] - closes[i - 1]
        gain = max(0.0, diff)
        loss = max(0.0, -diff)
        gains.append(gain)
        losses.append(loss)

        if i == period:
            avg_gain = sum(gains[:period]) / float(period)
            avg_loss = sum(losses[:period]) / float(period)
        elif i > period:
            avg_gain = (avg_gain * (period - 1) + gain) / float(period)
            avg_loss = (avg_loss * (period - 1) + loss) / float(period)
        else:
            continue

        if avg_gain == 0.0 and avg_loss == 0.0:
            out[i] = 50.0
        elif avg_loss == 0.0:
            out[i] = 100.0
        else:
            rs = avg_gain / avg_loss
            out[i] = 100.0 - (100.0 / (1.0 + rs))

    return out


def compute_wilder_atr(bars: Sequence[TimeframeBar], period: int = ATR_PERIOD) -> list[float | None]:
    """Tính ATR(period) kiểu Wilder trên chuỗi nến nối liên tục."""
    n = len(bars)
    out: list[float | None] = [None] * n
    if n < period:
        return out

    trs: list[float] = []
    for i, bar in enumerate(bars):
        if i == 0:
            tr = bar.high - bar.low
        else:
            prev_c = bars[i - 1].close
            tr = max(
                bar.high - bar.low,
                abs(bar.high - prev_c),
                abs(bar.low - prev_c),
            )
        trs.append(tr)

    atr = sum(trs[:period]) / float(period)
    out[period - 1] = atr
    for i in range(period, n):
        atr = (atr * (period - 1) + trs[i]) / float(period)
        out[i] = atr

    return out


def _round_trip_cost_pts(entry_price: float, exit_price: float) -> float:
    """Chi phí hai chiều quy về điểm chỉ số theo biểu phí thực tế."""
    open_cost = derivative_side_cost(entry_price, 1, opening=True)
    close_cost = derivative_side_cost(exit_price, 1, opening=False)
    return float((open_cost + close_cost) / DERIVATIVE_CONTRACT_MULTIPLIER)


def _simulate_trade_exit(
    clean_trades: Sequence[tuple[datetime, float]],
    entry_idx: int,
    entry_price: float,
    side: int,
    atr_val: float,
    k_atr: float,
    timeout_ts: datetime,
) -> tuple[int, datetime, float, str, float]:
    """Mô phỏng thoát lệnh trên chuỗi clean_trades từ sau entry_idx."""
    stop_dist = min(k_atr * atr_val, MAX_STOP_PTS)
    stop_price = entry_price - stop_dist if side == 1 else entry_price + stop_dist

    for idx in range(entry_idx + 1, len(clean_trades)):
        ts, price = clean_trades[idx]
        if ts >= timeout_ts:
            return idx, ts, price, "timeout", stop_price
        if (side == 1 and price <= stop_price) or (side == -1 and price >= stop_price):
            return idx, ts, price, "sl", stop_price

    # Dự phòng bảo thủ nếu phiên hợp lệ không có lệnh >= 14:25
    last_idx = len(clean_trades) - 1
    last_ts, last_price = clean_trades[last_idx]
    return last_idx, last_ts, last_price, "eod_fallback", stop_price


def simulate_config(
    sessions: Sequence[OrderFlowSession],
    daily_closes: Sequence[tuple[date, float]],
    spec: ConfigSpec,
) -> tuple[list[Trade257], list[date]]:
    """Chạy mô phỏng đầy đủ cho một cấu hình trên tập phiên hợp lệ (< IS_START_DATE).

    Trả về (danh_sách_lệnh, danh_sách_ngày_phiên_hợp_lệ).
    """
    valid_sessions = sorted(
        (s for s in sessions if s.is_valid and s.session_date < IS_START_DATE),
        key=lambda s: s.session_date,
    )
    if not valid_sessions:
        return [], []

    # 1. Tạo lưới 1h và 15m theo từng phiên, giữ chỉ số toàn cục để nối RSI/ATR liên tục
    all_1h_bars: list[TimeframeBar] = []
    all_15m_bars: list[TimeframeBar] = []
    session_1h_map: dict[date, list[tuple[int, TimeframeBar]]] = {}
    session_15m_map: dict[date, dict[tuple[datetime, datetime], tuple[int, TimeframeBar]]] = {}

    for sess in valid_sessions:
        d = sess.session_date
        sorted_trades = sorted(sess.clean_trades, key=lambda x: x[0])

        bars_1h_dict = _build_bars_from_slots(d, sorted_trades, HOURLY_SLOTS)
        sess_1h_list: list[tuple[int, TimeframeBar]] = []
        for s_t, e_t in HOURLY_SLOTS:
            key = (datetime.combine(d, s_t, tzinfo=TZ), datetime.combine(d, e_t, tzinfo=TZ))
            bar = bars_1h_dict.get(key)
            if bar is not None:
                g_idx = len(all_1h_bars)
                all_1h_bars.append(bar)
                sess_1h_list.append((g_idx, bar))
        session_1h_map[d] = sess_1h_list

        bars_15m_dict = _build_bars_from_slots(d, sorted_trades, M15_SLOTS)
        sess_15m_dict: dict[tuple[datetime, datetime], tuple[int, TimeframeBar]] = {}
        for s_t, e_t in M15_SLOTS:
            key = (datetime.combine(d, s_t, tzinfo=TZ), datetime.combine(d, e_t, tzinfo=TZ))
            bar = bars_15m_dict.get(key)
            if bar is not None:
                g_idx = len(all_15m_bars)
                all_15m_bars.append(bar)
                sess_15m_dict[key] = (g_idx, bar)
        session_15m_map[d] = sess_15m_dict

    rsi_1h = compute_wilder_rsi([b.close for b in all_1h_bars], period=RSI_PERIOD)
    atr_15m = compute_wilder_atr(all_15m_bars, period=ATR_PERIOD)

    # Xác định ngày roll: phiên đầu tiên có mã hợp đồng khác phiên hợp lệ trước đó
    roll_dates: set[date] = set()
    for idx in range(1, len(valid_sessions)):
        if valid_sessions[idx].contract != valid_sessions[idx - 1].contract:
            roll_dates.add(valid_sessions[idx].session_date)

    trades_out: list[Trade257] = []

    for sess in valid_sessions:
        d = sess.session_date
        sorted_trades = sorted(sess.clean_trades, key=lambda x: x[0])
        if not sorted_trades:
            continue
        trade_times = [t[0] for t in sorted_trades]
        timeout_ts = datetime.combine(d, TIMEOUT_TIME, tzinfo=TZ)

        daily_dir = compute_daily_direction(daily_closes, d, spec.n_sma)
        is_roll_day = d in roll_dates

        # Lịch sự kiện trong phiên: kind=0 là nến 15m, kind=1 là nến 1h.
        # Khi cùng thời điểm đóng (vd 10:00), xử lý 15m TRƯỚC 1h để thiết lập 1h
        # chỉ có hiệu lực cho 4 nến 15m đóng SAU thời điểm đóng nến 1h.
        events: list[tuple[datetime, int, Any]] = []
        sess_15m_dict = session_15m_map[d]
        for s_t, e_t in M15_SLOTS:
            w_start = datetime.combine(d, s_t, tzinfo=TZ)
            w_end = datetime.combine(d, e_t, tzinfo=TZ)
            item = sess_15m_dict.get((w_start, w_end))
            events.append((w_end, 0, item))

        for g_idx, bar1h in session_1h_map[d]:
            events.append((bar1h.t_end, 1, (g_idx, bar1h)))

        events.sort(key=lambda ev: (ev[0], ev[1]))

        active_setup_side: int | None = None
        setup_slots_left: int = 0
        prev_15m_bar: TimeframeBar | None = None

        open_exit_ts: datetime | None = None
        open_exit_idx: int = -1
        open_net_pts: float = 0.0
        daily_realized_net: float = 0.0
        daily_stopped: bool = False

        for ev_end, kind, payload in events:
            if kind == 1:
                g_idx, _bar1h = payload
                # Bỏ qua 14 nến 1h đầu toàn chuỗi (0..13); cắt cần cả g_idx-1 lẫn g_idx hợp lệ
                if g_idx < RSI_PERIOD or g_idx == 0:
                    continue
                r_prev = rsi_1h[g_idx - 1]
                r_cur = rsi_1h[g_idx]
                if r_prev is None or r_cur is None or daily_dir is None:
                    continue
                if daily_dir == "up" and r_prev < RSI_LONG_CROSS and r_cur >= RSI_LONG_CROSS:
                    active_setup_side = 1
                    setup_slots_left = SETUP_WINDOW_15M
                elif daily_dir == "down" and r_prev > RSI_SHORT_CROSS and r_cur <= RSI_SHORT_CROSS:
                    active_setup_side = -1
                    setup_slots_left = SETUP_WINDOW_15M
                continue

            # kind == 0: nến 15m tại ev_end
            if open_exit_ts is not None and ev_end >= open_exit_ts:
                daily_realized_net += open_net_pts
                if daily_realized_net <= -DAILY_MAX_LOSS_PTS + 1e-12:
                    daily_stopped = True
                open_exit_ts = None

            slot_setup_side = active_setup_side if setup_slots_left > 0 else None
            if setup_slots_left > 0:
                setup_slots_left -= 1
                if setup_slots_left == 0:
                    active_setup_side = None

            if payload is None:
                continue

            g15_idx, bar15 = payload
            atr_val = atr_15m[g15_idx]

            can_check_entry = (
                not is_roll_day
                and not daily_stopped
                and open_exit_ts is None
                and slot_setup_side is not None
                and prev_15m_bar is not None
                and atr_val is not None
            )

            if can_check_entry and prev_15m_bar is not None and atr_val is not None and slot_setup_side is not None:
                triggered = (
                    (slot_setup_side == 1 and bar15.close > prev_15m_bar.high)
                    or (slot_setup_side == -1 and bar15.close < prev_15m_bar.low)
                )
                if triggered:
                    entry_pos = bisect.bisect_left(trade_times, bar15.t_end)
                    if entry_pos <= open_exit_idx:
                        entry_pos = open_exit_idx + 1
                    if entry_pos < len(sorted_trades):
                        entry_ts, entry_price = sorted_trades[entry_pos]
                        if entry_ts < timeout_ts:
                            # Tiêu thụ thiết lập sau khi đã vào lệnh (bảo thủ: mỗi thiết lập tối đa 1 lệnh)
                            active_setup_side = None
                            setup_slots_left = 0

                            exit_idx, exit_ts, exit_price, exit_reason, stop_price = _simulate_trade_exit(
                                clean_trades=sorted_trades,
                                entry_idx=entry_pos,
                                entry_price=entry_price,
                                side=slot_setup_side,
                                atr_val=atr_val,
                                k_atr=spec.k_atr,
                                timeout_ts=timeout_ts,
                            )
                            gross_pts = (
                                (exit_price - entry_price)
                                if slot_setup_side == 1
                                else (entry_price - exit_price)
                            )
                            cost_pts = _round_trip_cost_pts(entry_price, exit_price)
                            net_pts = gross_pts - cost_pts

                            trades_out.append(
                                Trade257(
                                    config_id=spec.config_id,
                                    entry_date=d,
                                    contract=sess.contract,
                                    side=slot_setup_side,
                                    entry_ts=entry_ts,
                                    entry_price=entry_price,
                                    exit_ts=exit_ts,
                                    exit_price=exit_price,
                                    exit_reason=exit_reason,
                                    stop_price=stop_price,
                                    atr_15m=atr_val,
                                    gross_pts=gross_pts,
                                    cost_pts=cost_pts,
                                    net_pts=net_pts,
                                )
                            )
                            open_exit_ts = exit_ts
                            open_exit_idx = exit_idx
                            open_net_pts = net_pts

            prev_15m_bar = bar15

    return trades_out, [s.session_date for s in valid_sessions]


def _split_counts(trades: Sequence[Trade257]) -> tuple[int, int, int]:
    total = len(trades)
    main_cnt = sum(1 for t in trades if MAIN_START <= t.entry_date <= MAIN_END)
    repeat_cnt = sum(1 for t in trades if REPEAT_START <= t.entry_date <= REPEAT_END)
    return total, main_cnt, repeat_cnt


def run_count(
    *,
    data_dir: Path | str = DEFAULT_DATA_DIR,
    out_dir: Path | str = DEFAULT_OUT_DIR,
    dsn: str | None = None,
    session_loader: Callable[..., list[OrderFlowSession]] = load_dnse_sessions,
    daily_loader: Callable[[], list[tuple[date, float]]] | None = None,
) -> dict[str, Any]:
    """Chạy chế độ `--count`: chỉ đếm số lệnh, tuyệt đối không xuất hay lưu bất kỳ chỉ số lãi/lỗ nào."""
    sessions = session_loader(data_dir=data_dir, start=MAIN_START, end=REPEAT_END)
    if any(s.session_date >= IS_START_DATE for s in sessions):
        raise ValueError(f"Vi phạm niêm phong: phát hiện phiên >= {IS_START_DATE}")

    daily_closes = daily_loader() if daily_loader is not None else load_daily_closes(dsn=dsn)
    if any(d >= IS_START_DATE for d, _ in daily_closes):
        raise ValueError(f"Vi phạm niêm phong: phát hiện dữ liệu ngày >= {IS_START_DATE}")

    valid_sessions = [s for s in sessions if s.is_valid]
    valid_main = sum(1 for s in valid_sessions if MAIN_START <= s.session_date <= MAIN_END)
    valid_repeat = sum(1 for s in valid_sessions if REPEAT_START <= s.session_date <= REPEAT_END)

    configs_summary: list[dict[str, Any]] = []
    for spec in grid_configs():
        trades, _ = simulate_config(sessions, daily_closes, spec)
        total, main_cnt, repeat_cnt = _split_counts(trades)
        configs_summary.append(
            {
                "config_id": spec.config_id,
                "n_sma": spec.n_sma,
                "k_atr": spec.k_atr,
                "total_trades": total,
                "main_trades": main_cnt,
                "repeat_trades": repeat_cnt,
                "eligible": total >= MIN_ELIGIBLE_TRADES,
            }
        )

    payload: dict[str, Any] = {
        "dot": 257,
        "period": {
            "main_start": MAIN_START.isoformat(),
            "main_end": MAIN_END.isoformat(),
            "repeat_start": REPEAT_START.isoformat(),
            "repeat_end": REPEAT_END.isoformat(),
        },
        "n_total_sessions": len(sessions),
        "n_valid_sessions": len(valid_sessions),
        "n_invalid_sessions": len(sessions) - len(valid_sessions),
        "n_valid_main_sessions": valid_main,
        "n_valid_repeat_sessions": valid_repeat,
        "min_eligible_trades": MIN_ELIGIBLE_TRADES,
        "configs": configs_summary,
    }

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    (out_path / "count.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (out_path / "count.md").write_text(_format_count_md(payload), encoding="utf-8")
    return payload


def _format_count_md(payload: dict[str, Any]) -> str:
    lines = [
        "# Đếm số lệnh đợt 257 — VN30F đa khung (ngày + 1h + 15m)",
        "",
        (
            f"- Tổng phiên đọc được: **{payload['n_total_sessions']}** | "
            f"Phiên hợp lệ: **{payload['n_valid_sessions']}** "
            f"(CHÍNH: {payload['n_valid_main_sessions']}, LẶP LẠI: {payload['n_valid_repeat_sessions']}) | "
            f"Không hợp lệ: {payload['n_invalid_sessions']}"
        ),
        f"- Ngưỡng đủ điều kiện đo (`eligible`): tổng lệnh ≥ {payload['min_eligible_trades']}",
        (
            "- Quy ước bảo thủ cho điểm mơ hồ: mỗi thiết lập 1h chỉ vào tối đa 1 lệnh trong cửa sổ 4 nến 15m; "
            "không vào lệnh nếu thời điểm khớp >= 14:25:00; ngày roll là phiên hợp lệ đầu tiên có mã hợp đồng mới."
        ),
        "",
        "| Cấu hình | n (SMA ngày) | k (ATR 15m) | Tổng lệnh | CHÍNH | LẶP LẠI | Eligible |",
        "|:---|---:|---:|---:|---:|---:|:---:|",
    ]
    for cfg in payload["configs"]:
        elig = "true" if cfg["eligible"] else "false"
        lines.append(
            f"| {cfg['config_id']} | {cfg['n_sma']} | {cfg['k_atr']:.1f} | "
            f"{cfg['total_trades']} | {cfg['main_trades']} | {cfg['repeat_trades']} | {elig} |"
        )
    lines.append("")
    return "\n".join(lines)


def _summarize_trade_points(vals: Sequence[float]) -> dict[str, float]:
    if not vals:
        return {"mean": 0.0, "median": 0.0, "win_rate": 0.0}
    arr = np.asarray(vals, dtype=float)
    return {
        "mean": float(np.mean(arr)),
        "median": float(np.median(arr)),
        "win_rate": float(np.mean(arr > 0.0)),
    }


def session_cluster_bootstrap_p(
    trades: Sequence[Trade257],
    n_boot: int = BOOT_N,
    seed: int = BOOT_SEED,
) -> float:
    """Kiểm định bootstrap một phía (H0: trung bình <= 0) gom lệnh theo ngày phiên."""
    if not trades:
        return 1.0
    by_day: dict[date, list[float]] = defaultdict(list)
    for t in trades:
        by_day[t.entry_date].append(t.net_pts)

    all_vals = [t.net_pts for t in trades]
    obs_mean = float(np.mean(all_vals))
    day_keys = sorted(by_day.keys())
    m = len(day_keys)
    centered_days = [np.asarray(by_day[d], dtype=float) - obs_mean for d in day_keys]
    day_sums = np.asarray([float(np.sum(arr)) for arr in centered_days], dtype=float)
    day_counts = np.asarray([len(arr) for arr in centered_days], dtype=float)

    rng = np.random.default_rng(seed)
    idx_mat = rng.integers(0, m, size=(n_boot, m))
    boot_sums = day_sums[idx_mat].sum(axis=1)
    boot_counts = day_counts[idx_mat].sum(axis=1)
    boot_means = np.where(boot_counts > 0, boot_sums / boot_counts, 0.0)
    return float(np.mean(boot_means >= obs_mean))


def holm_adjusted_pvalues(p_by_name: dict[str, float]) -> dict[str, float]:
    """Tính p-value đã hiệu chỉnh step-down Holm-Bonferroni."""
    if not p_by_name:
        return {}
    items = sorted(p_by_name.items(), key=lambda kv: kv[1])
    m = len(items)
    adj: dict[str, float] = {}
    running_max = 0.0
    for i, (name, p_val) in enumerate(items):
        scaled = min(1.0, (m - i) * p_val)
        running_max = max(running_max, scaled)
        adj[name] = running_max
    return adj


def compute_equity_mdd_and_worst_day(
    trades: Sequence[Trade257],
    valid_dates: Sequence[date],
) -> tuple[float, date | None, float]:
    """Tính MDD theo equity đóng lệnh (điểm) và ngày lỗ lớn nhất."""
    ordered = sorted(trades, key=lambda t: (t.exit_ts, t.entry_ts))
    eq = 0.0
    peak = 0.0
    mdd = 0.0
    for t in ordered:
        eq += t.net_pts
        peak = max(peak, eq)
        dd = peak - eq
        mdd = max(mdd, dd)

    daily_pnl: dict[date, float] = {d: 0.0 for d in valid_dates}
    for t in trades:
        daily_pnl[t.entry_date] = daily_pnl.get(t.entry_date, 0.0) + t.net_pts

    if not daily_pnl:
        return mdd, None, 0.0
    worst_day, worst_pts = min(daily_pnl.items(), key=lambda kv: (kv[1], kv[0]))
    return mdd, worst_day, worst_pts


def compute_daily_pnl_series(
    trades: Sequence[Trade257],
    valid_dates: Sequence[date],
) -> np.ndarray:
    """Chuỗi P&L theo ngày trên toàn bộ phiên hợp lệ (ngày không lệnh = 0)."""
    by_day: dict[date, float] = {d: 0.0 for d in valid_dates}
    for t in trades:
        by_day[t.entry_date] = by_day.get(t.entry_date, 0.0) + t.net_pts
    return np.asarray([by_day[d] for d in sorted(by_day.keys())], dtype=float)


def _daily_sharpe_moments(daily_pnl: np.ndarray) -> tuple[float, float, float]:
    n_obs = len(daily_pnl)
    if n_obs < 2:
        return 0.0, 0.0, 3.0
    std_v = float(np.std(daily_pnl, ddof=1))
    if std_v <= 0.0 or not math.isfinite(std_v):
        return 0.0, 0.0, 3.0
    mean_v = float(np.mean(daily_pnl))
    sr = mean_v / std_v
    sk = float(skew(daily_pnl, bias=False)) if n_obs > 2 else 0.0
    ku = float(kurtosis(daily_pnl, fisher=False, bias=False)) if n_obs > 3 else 3.0
    if not math.isfinite(sk):
        sk = 0.0
    if not math.isfinite(ku):
        ku = 3.0
    return sr, sk, ku


def run_measure(
    *,
    data_dir: Path | str = DEFAULT_DATA_DIR,
    out_dir: Path | str = DEFAULT_OUT_DIR,
    dsn: str | None = None,
    n_boot: int = BOOT_N,
    seed: int = BOOT_SEED,
    session_loader: Callable[..., list[OrderFlowSession]] = load_dnse_sessions,
    daily_loader: Callable[[], list[tuple[date, float]]] | None = None,
) -> tuple[int, dict[str, Any] | None]:
    """Chạy chế độ `--measure`: trả về (exit_code, payload). Return 2 nếu thiếu count.json hoặc không có eligible."""
    out_path = Path(out_dir)
    count_file = out_path / "count.json"
    if not count_file.is_file():
        print(f"[TỪ CHỐI] Thiếu file {count_file}. Hãy chạy --count trước.", file=sys.stderr)
        return 2, None

    count_data = json.loads(count_file.read_text(encoding="utf-8"))
    eligible_ids = {
        cfg["config_id"]
        for cfg in count_data.get("configs", [])
        if bool(cfg.get("eligible"))
    }
    if not eligible_ids:
        print("[TỪ CHỐI] Không có cấu hình nào đủ >= 100 lệnh (eligible=true) trong count.json.", file=sys.stderr)
        return 2, None

    sessions = session_loader(data_dir=data_dir, start=MAIN_START, end=REPEAT_END)
    if any(s.session_date >= IS_START_DATE for s in sessions):
        raise ValueError(f"Vi phạm niêm phong: phát hiện phiên >= {IS_START_DATE}")

    daily_closes = daily_loader() if daily_loader is not None else load_daily_closes(dsn=dsn)
    if any(d >= IS_START_DATE for d, _ in daily_closes):
        raise ValueError(f"Vi phạm niêm phong: phát hiện dữ liệu ngày >= {IS_START_DATE}")

    per_config: dict[str, dict[str, Any]] = {}
    p_boot_eligible: dict[str, float] = {}
    daily_stats_eligible: dict[str, tuple[float, int, float, float]] = {}

    for spec in grid_configs():
        cid = spec.config_id
        trades, valid_dates = simulate_config(sessions, daily_closes, spec)
        total, main_cnt, repeat_cnt = _split_counts(trades)
        is_eligible = cid in eligible_ids

        if not is_eligible:
            per_config[cid] = {
                "config_id": cid,
                "n_sma": spec.n_sma,
                "k_atr": spec.k_atr,
                "eligible": False,
                "total_trades": total,
                "main_trades": main_cnt,
                "repeat_trades": repeat_cnt,
                "passed": False,
            }
            continue

        all_stats = _summarize_trade_points([t.net_pts for t in trades])
        main_stats = _summarize_trade_points(
            [t.net_pts for t in trades if MAIN_START <= t.entry_date <= MAIN_END]
        )
        repeat_stats = _summarize_trade_points(
            [t.net_pts for t in trades if REPEAT_START <= t.entry_date <= REPEAT_END]
        )
        p_boot = session_cluster_bootstrap_p(trades, n_boot=n_boot, seed=seed)
        mdd_pts, worst_day, worst_day_pts = compute_equity_mdd_and_worst_day(trades, valid_dates)
        daily_pnl = compute_daily_pnl_series(trades, valid_dates)
        sr, sk, ku = _daily_sharpe_moments(daily_pnl)

        p_boot_eligible[cid] = p_boot
        daily_stats_eligible[cid] = (sr, len(daily_pnl), sk, ku)

        per_config[cid] = {
            "config_id": cid,
            "n_sma": spec.n_sma,
            "k_atr": spec.k_atr,
            "eligible": True,
            "total_trades": total,
            "main_trades": main_cnt,
            "repeat_trades": repeat_cnt,
            "mean_net_pts": all_stats["mean"],
            "median_net_pts": all_stats["median"],
            "win_rate": all_stats["win_rate"],
            "main_mean_pts": main_stats["mean"],
            "main_median_pts": main_stats["median"],
            "main_win_rate": main_stats["win_rate"],
            "repeat_mean_pts": repeat_stats["mean"],
            "repeat_median_pts": repeat_stats["median"],
            "repeat_win_rate": repeat_stats["win_rate"],
            "p_boot": p_boot,
            "daily_sharpe": sr,
            "n_obs_daily": len(daily_pnl),
            "mdd_pts": mdd_pts,
            "worst_day": worst_day.isoformat() if worst_day is not None else "",
            "worst_day_pts": worst_day_pts,
        }

    p_holm_map = holm_adjusted_pvalues(p_boot_eligible)
    holm_flags = holm_adjust(p_boot_eligible, alpha=HOLM_ALPHA)
    eligible_srs = [daily_stats_eligible[cid][0] for cid in p_boot_eligible]
    sr_trials_var = float(np.var(eligible_srs, ddof=1)) if len(eligible_srs) > 1 else 0.0

    for cid in p_boot_eligible:
        row = per_config[cid]
        sr, n_obs, sk, ku = daily_stats_eligible[cid]
        dsr_val = deflated_sharpe(
            sr=sr,
            n_obs=n_obs,
            skew=sk,
            kurt=ku,
            n_trials=N_TRIALS_DSR,
            sr_trials_var=sr_trials_var,
        )
        p_holm = p_holm_map[cid]
        row["p_holm"] = p_holm
        row["holm_pass"] = bool(holm_flags[cid] and p_holm < HOLM_ALPHA)
        row["dsr"] = dsr_val
        row["passed"] = bool(
            row["holm_pass"]
            and row["main_mean_pts"] > 0.0
            and row["repeat_mean_pts"] > 0.0
            and dsr_val > DSR_THRESHOLD
            and row["mdd_pts"] <= MDD_CAP_PTS
        )

    ordered_rows = [per_config[spec.config_id] for spec in grid_configs()]
    out_path.mkdir(parents=True, exist_ok=True)
    _write_trial_ledger(out_path / "trial_ledger.csv", ordered_rows)
    (out_path / "result.md").write_text(_format_result_md(ordered_rows, sr_trials_var), encoding="utf-8")

    return 0, {"configs": ordered_rows, "sr_trials_var": sr_trials_var, "n_trials": N_TRIALS_DSR}


def _write_trial_ledger(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=LEDGER_COLUMNS)
        writer.writeheader()
        for row in rows:
            out_row = {col: row.get(col, "") for col in LEDGER_COLUMNS}
            writer.writerow(out_row)


def _format_result_md(rows: Sequence[dict[str, Any]], sr_trials_var: float) -> str:
    lines = [
        "# Kết quả đo đợt 257 — VN30F đa khung (ngày + 1h + 15m)",
        "",
        f"- `n_trials` (DSR) = **{N_TRIALS_DSR}** | `sr_trials_var` (eligible) = {sr_trials_var:.6f}",
        (
            f"- Tiêu chuẩn **ĐẠT**: Holm p < {HOLM_ALPHA}, mean > 0 ở cả CHÍNH & LẶP LẠI, "
            f"DSR > {DSR_THRESHOLD}, MDD ≤ {MDD_CAP_PTS:.0f} điểm."
        ),
        "",
        "| Cấu hình | Eligible | N (CHÍNH/LẶP) | Mean ròng | Median | Win% | CHÍNH mean | LẶP mean | p_boot | p_holm | DSR | MDD | Ngày lỗ lớn nhất | Kết luận |",
        "|:---|:---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---|:---:|",
    ]
    for r in rows:
        if not r["eligible"]:
            lines.append(
                f"| {r['config_id']} | false | {r['total_trades']} ({r['main_trades']}/{r['repeat_trades']}) | "
                "— | — | — | — | — | — | — | — | — | — | KHÔNG ĐỦ LỆNH |"
            )
            continue
        verdict = "ĐẠT" if r["passed"] else "TRƯỢT"
        worst_str = f"{r['worst_day']} ({r['worst_day_pts']:.2f})" if r["worst_day"] else "—"
        lines.append(
            f"| {r['config_id']} | true | {r['total_trades']} ({r['main_trades']}/{r['repeat_trades']}) | "
            f"{r['mean_net_pts']:.3f} | {r['median_net_pts']:.3f} | {r['win_rate']*100:.1f}% | "
            f"{r['main_mean_pts']:.3f} | {r['repeat_mean_pts']:.3f} | "
            f"{r['p_boot']:.4f} | {r['p_holm']:.4f} | {r['dsr']:.4f} | "
            f"{r['mdd_pts']:.2f} | {worst_str} | {verdict} |"
        )
    lines.append("")
    return "\n".join(lines)


def _print_count_table(payload: dict[str, Any]) -> None:
    print("=" * 84)
    print("  ĐỢT 257 (--count) — ĐẾM SỐ LỆNH VN30F ĐA KHUNG (KHÔNG ĐO LÃI/LỖ)")
    print(
        f"  Phiên đọc: {payload['n_total_sessions']} | Hợp lệ: {payload['n_valid_sessions']} "
        f"(CHÍNH: {payload['n_valid_main_sessions']}, LẶP LẠI: {payload['n_valid_repeat_sessions']})"
    )
    print("=" * 84)
    print(f"{'Cấu hình':<14} {'n':>4} {'k':>5} {'Tổng':>8} {'CHÍNH':>8} {'LẶP LẠI':>8} {'Eligible':>10}")
    print("-" * 84)
    for cfg in payload["configs"]:
        print(
            f"{cfg['config_id']:<14} {cfg['n_sma']:>4} {cfg['k_atr']:>5.1f} "
            f"{cfg['total_trades']:>8} {cfg['main_trades']:>8} {cfg['repeat_trades']:>8} "
            f"{str(cfg['eligible']).lower():>10}"
        )
    print("=" * 84)


def main(
    args: Sequence[str] | None = None,
    *,
    session_loader: Callable[..., list[OrderFlowSession]] = load_dnse_sessions,
    daily_loader: Callable[[], list[tuple[date, float]]] | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        description="Nghiên cứu VN30F đa khung (ngày + 1h + 15m) — Brief đợt 257"
    )
    mode_group = parser.add_mutually_exclusive_group(required=True)
    mode_group.add_argument("--count", action="store_true", help="Chỉ đếm số lệnh (không in/ghi lãi lỗ)")
    mode_group.add_argument("--measure", action="store_true", help="Đo hiệu năng sau khi đã có count.json")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--dsn", type=str, default=None)

    effective_args = sys.argv[1:] if args is None else list(args)
    parsed = parser.parse_args(effective_args)

    if parsed.count:
        payload = run_count(
            data_dir=parsed.data_dir,
            out_dir=parsed.out_dir,
            dsn=parsed.dsn,
            session_loader=session_loader,
            daily_loader=daily_loader,
        )
        _print_count_table(payload)
        return 0

    code, res = run_measure(
        data_dir=parsed.data_dir,
        out_dir=parsed.out_dir,
        dsn=parsed.dsn,
        session_loader=session_loader,
        daily_loader=daily_loader,
    )
    if code == 0 and res is not None:
        print(_format_result_md(res["configs"], res["sr_trials_var"]))
    return code


if __name__ == "__main__":
    sys.exit(main())
