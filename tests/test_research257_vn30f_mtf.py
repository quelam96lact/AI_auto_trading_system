"""Kiểm thử đơn vị và đầu-cuối cho Brief đợt 257 (`scripts/research257_vn30f_mtf.py`)."""

from __future__ import annotations

import builtins
import csv
import gzip
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, ClassVar

import pytest

from scripts import research257_vn30f_mtf as r257
from scripts.fetch_dnse_vn30f_trades import front_month_symbol
from scripts.screen_vn30f_orderflow import OrderFlowSession
from tests.test_sql_timezone_guard import find_timezone_violations_in_string
from trading.calendar_vn import TZ


def _dt(d: date, hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=TZ)


def _make_daily_series(
    end_before: date,
    count: int = 60,
    base_price: float = 1500.0,
    step: float = 1.0,
) -> list[tuple[date, float]]:
    """Tạo chuỗi giá ngày tăng/giảm đều kết thúc trước `end_before`."""
    dates: list[date] = []
    cur = end_before - timedelta(days=1)
    while len(dates) < count:
        if cur.weekday() < 5:
            dates.append(cur)
        cur -= timedelta(days=1)
    dates.reverse()
    return [(d, base_price + idx * step) for idx, d in enumerate(dates)]


def _make_session_from_slot_closes(
    d: date,
    contract: str,
    m15_prices: list[tuple[float, float, float, float]] | None = None,
    *,
    default_price: float = 1500.0,
    extra_trades: list[tuple[datetime, float]] | None = None,
    is_valid: bool = True,
) -> OrderFlowSession:
    """Dựng OrderFlowSession từ OHLC của 16 khung 15m (mỗi khung tạo 4 lệnh khớp)."""
    trades: list[tuple[datetime, float]] = []
    for idx, (s_t, _e_t) in enumerate(r257.M15_SLOTS):
        w_start = datetime.combine(d, s_t, tzinfo=TZ)
        if m15_prices is not None and idx < len(m15_prices):
            o, h, lo, c = m15_prices[idx]
        else:
            o = h = lo = c = default_price
        trades.append((w_start + timedelta(minutes=1), o))
        trades.append((w_start + timedelta(minutes=4), h))
        trades.append((w_start + timedelta(minutes=8), lo))
        trades.append((w_start + timedelta(minutes=12), c))

    if extra_trades:
        trades.extend(extra_trades)
    trades.sort(key=lambda x: x[0])

    return OrderFlowSession(
        session_date=d,
        contract=contract,
        file_path=Path(f"synthetic/{contract}/{d.isoformat()}.jsonl.gz"),
        bars=[],
        clean_trades=trades,
        price_lookup=lambda _x: default_price,
        is_valid=is_valid,
        invalid_reason=None if is_valid else "synthetic",
        active_bars=48 if is_valid else 5,
        stats={},
    )


def _full_slot_ohlc(price: float) -> tuple[float, float, float, float]:
    return (price, price + 0.2, price - 0.2, price)


def _warmup_sessions(
    start_date: date,
    n_sessions: int = 4,
    contract: str = "41I1G4000",
    *,
    trend: str = "down_to_low",
) -> tuple[list[OrderFlowSession], date]:
    """Tạo chuỗi phiên khởi động (>= 15 nến 1h) với RSI ổn định ~32 (<40) hoặc ~68 (>60)."""
    sessions: list[OrderFlowSession] = []
    d = start_date
    created = 0
    # Mỗi khung 1h gồm các bước 15m; giữ giá cuối quanh 1495 (down_to_low) hoặc 1505 (up_to_high)
    # với dao động lên/xuống xen kẽ để avg_gain và avg_loss đều dương (RSI ~32 hoặc ~68).
    hourly_steps = (-1.6, 0.8, -1.6, 0.8, -1.4) if trend == "down_to_low" else (1.6, -0.8, 1.6, -0.8, 1.4)
    # Đặt giá khởi điểm sao cho kết thúc chuỗi khởi động gần 1495.0
    total_net = sum(hourly_steps) * n_sessions
    price = 1495.0 - total_net

    slot_slices = [(0, 4), (4, 8), (8, 10), (10, 14), (14, 16)]
    while created < n_sessions:
        if d.weekday() < 5:
            slots: list[tuple[float, float, float, float]] = [(1495.0, 1495.2, 1494.8, 1495.0)] * 16
            for h_idx, (s_lo, s_hi) in enumerate(slot_slices):
                step = hourly_steps[h_idx]
                sub = step / float(s_hi - s_lo)
                for k in range(s_lo, s_hi):
                    price += sub
                    slots[k] = _full_slot_ohlc(round(price, 4))
            sessions.append(_make_session_from_slot_closes(d, contract, slots))
            created += 1
        d += timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return sessions, d


def _write_dnse_gz(
    root: Path,
    d: date,
    n_bars: int = 48,
    *,
    base_price: float = 1500.0,
) -> Path:
    """Ghi file .jsonl.gz giả lập đúng định dạng DNSE theo số nến 5m hoạt động."""
    sym = front_month_symbol(d)
    fpath = root / sym / f"{d.isoformat()}.jsonl.gz"
    fpath.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    cum_vol = 0
    cur = datetime.combine(d, time(9, 0), tzinfo=TZ)
    end_m = datetime.combine(d, time(11, 30), tzinfo=TZ)
    bar_starts: list[datetime] = []
    while cur < end_m:
        bar_starts.append(cur)
        cur += timedelta(minutes=5)
    cur = datetime.combine(d, time(13, 0), tzinfo=TZ)
    end_a = datetime.combine(d, time(14, 30), tzinfo=TZ)
    while cur < end_a:
        bar_starts.append(cur)
        cur += timedelta(minutes=5)

    for idx, b_start in enumerate(bar_starts[:n_bars]):
        cum_vol += 10
        ts_str = (b_start + timedelta(seconds=10)).strftime("%Y-%m-%d %H:%M:%S")
        rows.append(
            {
                "time": ts_str,
                "match_price": base_price + idx * 0.05,
                "match_qtty": 10,
                "total_vol": cum_vol,
                "side": "BUY" if idx % 2 == 0 else "SELL",
            }
        )
    with gzip.open(fpath, "wt", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    return fpath


def test_daily_direction_uses_only_prior_closes():
    target_d = date(2026, 4, 20)
    prior = _make_daily_series(target_d, count=25, base_price=1500.0, step=2.0)

    with_crash = [*prior, (target_d, 100.0), (target_d + timedelta(days=1), 50.0)]
    with_spike = [*prior, (target_d, 9999.0), (target_d + timedelta(days=1), 9999.0)]

    assert r257.compute_daily_direction(with_crash, target_d, 20) == "up"
    assert r257.compute_daily_direction(with_spike, target_d, 20) == "up"

    flat = _make_daily_series(target_d, count=20, base_price=1500.0, step=0.0)
    assert r257.compute_daily_direction(flat, target_d, 20) is None
    assert r257.compute_daily_direction(flat[:19], target_d, 20) is None


def test_rsi_cross_up_40_triggers_only_on_cross():
    sessions, test_d = _warmup_sessions(date(2026, 4, 1), n_sessions=4, trend="down_to_low")
    daily = _make_daily_series(test_d + timedelta(days=5), count=60, base_price=1400.0, step=2.0)

    # Trong phiên test_d: nến 1h đầu [09:00,10:00) tăng mạnh đẩy RSI cắt lên >= 40
    # Sau đó trong 4 nến 15m tiếp theo (10:00..11:00), nến [10:00,10:15) đóng > high [09:45,10:00)
    m15 = [_full_slot_ohlc(1495.0) for _ in range(16)]
    m15[3] = (1502.0, 1504.0, 1501.0, 1503.0)  # [09:45,10:00): đóng 1h đầu tăng mạnh -> RSI cắt lên >= 40
    m15[4] = (1503.5, 1506.0, 1503.0, 1505.5)  # [10:00,10:15): close 1505.5 > high[3] 1504.0 -> vào lệnh!
    sess_cross = _make_session_from_slot_closes(test_d, "41I1G4000", m15)

    spec = r257.ConfigSpec(n_sma=20, k_atr=1.5)
    trades_cross, _ = r257.simulate_config([*sessions, sess_cross], daily, spec)
    assert len(trades_cross) == 1
    assert trades_cross[0].side == 1

    # Kịch bản đối chứng: dùng chuỗi khởi động TĂNG (RSI đã >> 40 trước test_d),
    # giữ nguyên hành vi giá trong test_d -> không có giao cắt lên 40 => 0 lệnh.
    sessions_high, test_d_high = _warmup_sessions(date(2026, 4, 1), n_sessions=4, trend="up_to_high")
    sess_no_cross = _make_session_from_slot_closes(test_d_high, "41I1G4000", m15)
    trades_no_cross, _ = r257.simulate_config([*sessions_high, sess_no_cross], daily, spec)
    assert len(trades_no_cross) == 0


def test_setup_window_expires_after_4_15m_bars():
    sessions, test_d = _warmup_sessions(date(2026, 4, 1), n_sessions=4, trend="down_to_low")
    daily = _make_daily_series(test_d + timedelta(days=5), count=60, base_price=1400.0, step=2.0)
    spec = r257.ConfigSpec(n_sma=20, k_atr=1.5)

    # Nến 1h [09:00,10:00) cắt lên 40 tại 10:00 -> cửa sổ gồm slots 4, 5, 6, 7 (10:15..11:00).
    base_m15 = [_full_slot_ohlc(1495.0) for _ in range(16)]
    base_m15[3] = (1502.0, 1504.0, 1501.0, 1503.0)
    for idx in range(4, 16):
        base_m15[idx] = (1503.0, 1505.0, 1502.0, 1503.0)  # flat, không phá high trước (1505.0)

    # Trường hợp 1: phá vỡ ở nến thứ 4 (slot 7: [10:45,11:00)) -> vào lệnh
    m15_bar4 = list(base_m15)
    m15_bar4[7] = (1503.5, 1506.0, 1503.0, 1505.5)  # close 1505.5 > high[6] 1505.0
    trades_bar4, _ = r257.simulate_config(
        [*sessions, _make_session_from_slot_closes(test_d, "41I1G4000", m15_bar4)],
        daily,
        spec,
    )
    assert len(trades_bar4) == 1

    # Trường hợp 2: phá vỡ chỉ xảy ra ở nến thứ 5 (slot 8: [11:00,11:15)) -> hết cửa sổ => 0 lệnh
    m15_bar5 = list(base_m15)
    m15_bar5[8] = (1503.5, 1506.0, 1503.0, 1505.5)  # close 1505.5 > high[7] 1505.0
    trades_bar5, _ = r257.simulate_config(
        [*sessions, _make_session_from_slot_closes(test_d, "41I1G4000", m15_bar5)],
        daily,
        spec,
    )
    assert len(trades_bar5) == 0


def test_entry_fill_uses_first_trade_at_or_after_signal_close():
    sessions, test_d = _warmup_sessions(date(2026, 4, 1), n_sessions=4, trend="down_to_low")
    daily = _make_daily_series(test_d + timedelta(days=5), count=60, base_price=1400.0, step=2.0)

    m15 = [_full_slot_ohlc(1495.0) for _ in range(16)]
    m15[3] = (1502.0, 1504.0, 1501.0, 1503.0)
    # Tín hiệu ở [10:00, 10:15) (close = 1505.5), khác hẳn giá lệnh đầu tiên >= 10:15
    m15[4] = (1503.5, 1506.0, 1503.0, 1505.5)
    # Slot 5 ([10:15, 10:30)): lệnh đầu tiên ở 10:15:01 có giá 1507.25
    m15[5] = (1507.25, 1508.0, 1506.0, 1507.0)

    sess = _make_session_from_slot_closes(test_d, "41I1G4000", m15)
    trades, _ = r257.simulate_config([*sessions, sess], daily, r257.ConfigSpec(20, 1.5))

    assert len(trades) == 1
    assert trades[0].entry_ts == _dt(test_d, 10, 16, 0)
    assert trades[0].entry_price == pytest.approx(1507.25)
    assert trades[0].entry_price != pytest.approx(1505.5)


def test_stop_loss_fills_at_gap_trade_and_caps_at_8_points():
    # Phần A: SL khớp ở giá lệnh nhảy qua mức (gap)
    sessions_a, test_da = _warmup_sessions(date(2026, 4, 1), n_sessions=4, trend="down_to_low")
    daily = _make_daily_series(test_da + timedelta(days=10), count=60, base_price=1400.0, step=2.0)
    m15_a = [_full_slot_ohlc(1495.0) for _ in range(16)]
    m15_a[3] = (1502.0, 1504.0, 1501.0, 1503.0)
    m15_a[4] = (1503.5, 1506.0, 1503.0, 1505.5)
    # Khớp vào ở 10:16 = 1505.0; ngay sau đó nhảy thẳng xuống 1495.0 (xuyên qua mức SL ~ 1503.x)
    m15_a[5] = (1505.0, 1505.0, 1495.0, 1495.0)
    sess_a = _make_session_from_slot_closes(test_da, "41I1G4000", m15_a)
    trades_a, _ = r257.simulate_config([*sessions_a, sess_a], daily, r257.ConfigSpec(20, 1.5))

    assert len(trades_a) == 1
    assert trades_a[0].exit_reason == "sl"
    assert trades_a[0].exit_price == pytest.approx(1495.0)
    assert trades_a[0].exit_price < trades_a[0].stop_price

    # Phần B: Trần 8.0 điểm áp dụng khi k * ATR14 > 8.0
    sessions_b, test_db = _warmup_sessions(date(2026, 4, 1), n_sessions=4, trend="down_to_low")
    # Làm cho các nến 15m ở test_db trước tín hiệu có biên độ lớn (H-L = 12) để ATR14 > 4.0 -> 2.5*ATR14 > 8.0
    m15_b = [(1495.0, 1505.0, 1485.0, 1495.0) for _ in range(16)]
    m15_b[3] = (1502.0, 1505.0, 1492.0, 1503.0)
    m15_b[4] = (1503.5, 1506.0, 1496.0, 1505.5)
    # Vào tại 10:16 = 1506.0; SL bị chặn tối đa 8 điểm => stop_price = 1498.0 (dù 2.5*ATR > 8)
    m15_b[5] = (1506.0, 1506.5, 1497.5, 1497.5)
    sess_b = _make_session_from_slot_closes(test_db, "41I1G4000", m15_b)
    trades_b, _ = r257.simulate_config([*sessions_b, sess_b], daily, r257.ConfigSpec(20, 2.5))

    assert len(trades_b) == 1
    assert trades_b[0].atr_15m * 2.5 > r257.MAX_STOP_PTS
    assert trades_b[0].entry_price - trades_b[0].stop_price == pytest.approx(8.0)
    assert trades_b[0].exit_reason == "sl"
    assert trades_b[0].exit_price == pytest.approx(1497.5)


def test_timeout_exit_at_first_trade_at_or_after_1425():
    sessions, test_d = _warmup_sessions(date(2026, 4, 1), n_sessions=4, trend="down_to_low")
    daily = _make_daily_series(test_d + timedelta(days=5), count=60, base_price=1400.0, step=2.0)

    m15 = [_full_slot_ohlc(1495.0) for _ in range(16)]
    m15[3] = (1502.0, 1504.0, 1501.0, 1503.0)
    m15[4] = (1503.5, 1506.0, 1503.0, 1505.5)
    for idx in range(5, 16):
        m15[idx] = _full_slot_ohlc(1506.0)

    # Thêm các lệnh quanh 14:25:00
    extra = [
        (_dt(test_d, 14, 24, 59), 1506.3),
        (_dt(test_d, 14, 25, 0), 1507.75),
        (_dt(test_d, 14, 26, 15), 1508.5),
    ]
    sess = _make_session_from_slot_closes(test_d, "41I1G4000", m15, extra_trades=extra)
    trades, _ = r257.simulate_config([*sessions, sess], daily, r257.ConfigSpec(20, 1.5))

    assert len(trades) == 1
    assert trades[0].exit_reason == "timeout"
    assert trades[0].exit_ts == _dt(test_d, 14, 25, 0)
    assert trades[0].exit_price == pytest.approx(1507.75)


def test_daily_loss_limit_stops_new_entries_after_10_pts():
    sessions, test_d = _warmup_sessions(date(2026, 4, 1), n_sessions=4, trend="down_to_low")
    daily = _make_daily_series(test_d + timedelta(days=5), count=60, base_price=1400.0, step=2.0)

    # Buổi sáng: cắt lên 40 lúc 10:00 -> vào tại [10:00,10:15) khớp ở 10:16 (1506.0), SL ở [10:15,10:30)
    # Buổi chiều: đánh tụt RSI < 40 ở [11:00,11:30), rồi kéo cắt lên >= 40 ở [13:00,14:00) (đóng 14:00)
    # để tạo thiết lập thứ 2 tại [14:00,14:15).
    def _build_two_setup_m15(morning_sl_fill: float) -> list[tuple[float, float, float, float]]:
        m15 = [_full_slot_ohlc(1495.0) for _ in range(16)]
        m15[3] = (1502.0, 1504.0, 1501.0, 1503.0)  # 10:00 1h cross >= 40
        m15[4] = (1503.5, 1506.0, 1503.0, 1505.5)  # [10:00,10:15) breakout -> vào ở 10:16
        m15[5] = (1506.0, 1506.0, morning_sl_fill, morning_sl_fill)  # SL hit ngay
        # Rút RSI về < 40 ở 11:00 và 11:30
        m15[6] = _full_slot_ohlc(1490.0)
        m15[7] = _full_slot_ohlc(1488.0)
        m15[8] = _full_slot_ohlc(1485.0)
        m15[9] = _full_slot_ohlc(1482.0)
        # Chiều [13:00,14:00) kéo lên mạnh cắt >= 40 tại 14:00 (slot 13)
        m15[10] = _full_slot_ohlc(1484.0)
        m15[11] = _full_slot_ohlc(1488.0)
        m15[12] = _full_slot_ohlc(1493.0)
        m15[13] = (1495.0, 1502.0, 1495.0, 1501.0)
        # Slot 14 [14:00,14:15): breakout vượt high[13] (1502.0)
        m15[14] = (1501.5, 1504.0, 1501.0, 1503.5)
        m15[15] = _full_slot_ohlc(1504.0)
        return m15

    spec = r257.ConfigSpec(20, 1.5)
    # Lỗ sáng > 10 điểm (vào 1506.0 -> thoát 1494.0 => lỗ > 12 điểm) -> ngừng ngày, chiều KHÔNG vào
    trades_stopped, _ = r257.simulate_config(
        [*sessions, _make_session_from_slot_closes(test_d, "41I1G4000", _build_two_setup_m15(1494.0))],
        daily,
        spec,
    )
    assert len(trades_stopped) == 1

    # Lỗ sáng < 10 điểm (vào 1506.0 -> thoát 1502.0 => lỗ ~ 4.4 điểm) -> chiều VẪN vào
    trades_allowed, _ = r257.simulate_config(
        [*sessions, _make_session_from_slot_closes(test_d, "41I1G4000", _build_two_setup_m15(1502.0))],
        daily,
        spec,
    )
    assert len(trades_allowed) == 2


def test_roll_day_blocks_entries():
    sessions, test_d = _warmup_sessions(date(2026, 4, 1), n_sessions=4, trend="down_to_low")
    daily = _make_daily_series(test_d + timedelta(days=10), count=60, base_price=1400.0, step=2.0)

    m15_signal = [_full_slot_ohlc(1495.0) for _ in range(16)]
    m15_signal[3] = (1502.0, 1504.0, 1501.0, 1503.0)
    m15_signal[4] = (1503.5, 1506.0, 1503.0, 1505.5)

    # Ngày đầu tiên đổi sang hợp đồng 41I1G5000 -> ngày roll, bị cấm vào lệnh
    sess_roll = _make_session_from_slot_closes(test_d, "41I1G5000", m15_signal)
    spec = r257.ConfigSpec(20, 1.5)
    trades_roll, _ = r257.simulate_config([*sessions, sess_roll], daily, spec)
    assert len(trades_roll) == 0

    # Ngày kế tiếp giữ hợp đồng 41I1G5000 -> hết ngày roll, cho phép vào lệnh bình thường
    next_d = test_d + timedelta(days=1)
    while next_d.weekday() >= 5:
        next_d += timedelta(days=1)
    m15_drop = [_full_slot_ohlc(1490.0) for _ in range(16)]
    sess_mid = _make_session_from_slot_closes(test_d, "41I1G5000", m15_drop)
    sess_after_roll = _make_session_from_slot_closes(next_d, "41I1G5000", m15_signal)
    trades_after, _ = r257.simulate_config([*sessions, sess_mid, sess_after_roll], daily, spec)
    assert len(trades_after) == 1
    assert trades_after[0].entry_date == next_d


def test_main_count_e2e_sealing_and_no_pnl_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    data_dir = tmp_path / "dnse"
    out_dir = tmp_path / "out"

    # Tạo 5 phiên hợp lệ, 1 file bị cắt cụt, 1 phiên thưa, và 1 file ngày >= 2026-09-25
    valid_dates = [
        date(2026, 4, 6),
        date(2026, 4, 7),
        date(2026, 4, 8),
        date(2026, 4, 9),
        date(2026, 4, 10),
    ]
    for d in valid_dates:
        _write_dnse_gz(data_dir, d, n_bars=48)

    # File bị cắt cụt (hỏng gzip)
    trunc_d = date(2026, 4, 13)
    trunc_path = data_dir / front_month_symbol(trunc_d) / f"{trunc_d.isoformat()}.jsonl.gz"
    trunc_path.parent.mkdir(parents=True, exist_ok=True)
    trunc_path.write_bytes(b"\x1f\x8b\x08\x00corrupt-truncated")

    # Phiên thưa (chỉ 5 nến 5m < 44)
    _write_dnse_gz(data_dir, date(2026, 4, 14), n_bars=5)

    # File ngày niêm phong >= 2026-09-25 (tuyệt đối không bao giờ được mở)
    sealed_path = _write_dnse_gz(data_dir, date(2026, 9, 25), n_bars=48)

    opened_paths: list[str] = []
    real_gzip_open = gzip.open
    real_builtin_open = builtins.open

    def spy_gzip_open(filename, *args, **kwargs):
        opened_paths.append(str(filename))
        return real_gzip_open(filename, *args, **kwargs)

    def spy_builtin_open(file, *args, **kwargs):
        if isinstance(file, (str, Path)):
            opened_paths.append(str(file))
        return real_builtin_open(file, *args, **kwargs)

    monkeypatch.setattr(gzip, "open", spy_gzip_open)
    monkeypatch.setattr(builtins, "open", spy_builtin_open)

    daily = _make_daily_series(date(2026, 9, 25), count=60, base_price=1400.0, step=1.5)
    rc = r257.main(
        ["--count", "--data-dir", str(data_dir), "--out-dir", str(out_dir)],
        daily_loader=lambda: daily,
    )
    assert rc == 0

    sealed_norm = str(sealed_path)
    assert all(sealed_norm not in p and "2026-09-25" not in p for p in opened_paths)

    count_json_text = (out_dir / "count.json").read_text(encoding="utf-8")
    count_md_text = (out_dir / "count.md").read_text(encoding="utf-8")
    stdout_text = capsys.readouterr().out

    count_obj = json.loads(count_json_text)
    assert count_obj["n_total_sessions"] == 7
    assert count_obj["n_valid_sessions"] == 5
    assert count_obj["n_invalid_sessions"] == 2
    assert len(count_obj["configs"]) == 4

    forbidden_terms = (
        "pnl",
        "net_pts",
        "gross_pts",
        "profit",
        "win_rate",
        "sharpe",
        "mdd",
        "dsr",
        "p_boot",
        "p_holm",
        "exit_price",
        "entry_price",
        "mean_net",
        "median_net",
        "worst_day",
    )
    combined = (count_json_text + "\n" + count_md_text + "\n" + stdout_text).lower()
    for term in forbidden_terms:
        assert term not in combined, f"Output --count bị rò rỉ khoá lãi/lỗ: {term}"


def test_main_measure_requires_count_and_writes_4_ledger_rows(tmp_path: Path):
    data_dir = tmp_path / "dnse"
    out_dir = tmp_path / "out"

    # 1. Thiếu count.json -> return 2
    rc_missing = r257.main(
        ["--measure", "--data-dir", str(data_dir), "--out-dir", str(out_dir)],
        session_loader=lambda **_kw: [],
        daily_loader=list,
    )
    assert rc_missing == 2

    # 2. Có count.json nhưng tất cả eligible=false -> return 2
    out_dir.mkdir(parents=True, exist_ok=True)
    ineligible_count = {
        "configs": [
            {"config_id": spec.config_id, "eligible": False, "total_trades": 10}
            for spec in r257.grid_configs()
        ]
    }
    (out_dir / "count.json").write_text(json.dumps(ineligible_count), encoding="utf-8")
    rc_inelig = r257.main(
        ["--measure", "--data-dir", str(data_dir), "--out-dir", str(out_dir)],
        session_loader=lambda **_kw: [],
        daily_loader=list,
    )
    assert rc_inelig == 2

    # 3. Có ít nhất 1 cấu hình eligible=true -> chạy và ghi 4 dòng trial_ledger.csv + result.md
    eligible_count = {
        "configs": [
            {
                "config_id": spec.config_id,
                "eligible": (spec.config_id == "n20_k1.5"),
                "total_trades": 120 if spec.config_id == "n20_k1.5" else 20,
            }
            for spec in r257.grid_configs()
        ]
    }
    (out_dir / "count.json").write_text(json.dumps(eligible_count), encoding="utf-8")

    sessions, test_d = _warmup_sessions(date(2026, 4, 1), n_sessions=4, trend="down_to_low")
    m15 = [_full_slot_ohlc(1495.0) for _ in range(16)]
    m15[3] = (1502.0, 1504.0, 1501.0, 1503.0)
    m15[4] = (1503.5, 1506.0, 1503.0, 1505.5)
    for idx in range(5, 16):
        m15[idx] = _full_slot_ohlc(1507.0)
    all_sessions = [*sessions, _make_session_from_slot_closes(test_d, "41I1G4000", m15)]
    daily = _make_daily_series(date(2026, 9, 25), count=60, base_price=1400.0, step=2.0)

    rc_ok = r257.main(
        ["--measure", "--data-dir", str(data_dir), "--out-dir", str(out_dir)],
        session_loader=lambda **_kw: all_sessions,
        daily_loader=lambda: daily,
    )
    assert rc_ok == 0
    assert (out_dir / "result.md").is_file()

    ledger_path = out_dir / "trial_ledger.csv"
    assert ledger_path.is_file()
    with open(ledger_path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 4
    assert [r["config_id"] for r in rows] == ["n20_k1.5", "n20_k2.5", "n50_k1.5", "n50_k2.5"]
    assert rows[0]["eligible"] == "True"
    assert rows[1]["eligible"] == "False"


def test_daily_sql_query_filters_before_2026_09_25():
    assert find_timezone_violations_in_string(r257.DAILY_BARS_SQL) == []

    captured: list[tuple[str, tuple[Any, ...]]] = []

    class _FakeCursor:
        def __init__(self, rows: list[tuple[datetime, float]]):
            self._rows = rows

        def fetchall(self) -> list[tuple[datetime, float]]:
            return self._rows

    class _FakeConn:
        def __init__(self, rows: list[tuple[datetime, float]]):
            self._rows = rows

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql: str, params: tuple[Any, ...]):
            captured.append((sql, params))
            return _FakeCursor(self._rows)

    class _FakeStorage:
        rows_to_return: ClassVar[list[tuple[datetime, float]]] = [
            (datetime(2026, 9, 24, 0, 0, tzinfo=TZ), 25000.0)
        ]

        def __init__(self, dsn: str):
            self.dsn = dsn

        def conn(self):
            return _FakeConn(self.rows_to_return)

    res = r257.load_daily_closes(dsn="postgresql://fake/db", storage_cls=_FakeStorage)  # type: ignore[arg-type]
    assert res == [(date(2026, 9, 24), 25000.0)]
    assert len(captured) == 1
    sql_str, params = captured[0]
    assert "bars_daily" in sql_str
    assert "2026-09-25" in sql_str
    assert "ts <" in sql_str
    assert params[0] == "E1VFVN30"
    assert isinstance(params[1], datetime)
    assert params[1].astimezone(TZ).date() == date(2026, 9, 25)

    # Tầng Python cũng phải chặn nếu DB giả trả về ngày >= 2026-09-25
    _FakeStorage.rows_to_return = [(datetime(2026, 9, 25, 0, 0, tzinfo=TZ), 25100.0)]
    with pytest.raises(ValueError, match="niêm phong"):
        r257.load_daily_closes(dsn="postgresql://fake/db", storage_cls=_FakeStorage)  # type: ignore[arg-type]
