"""Unit tests for scripts/load_dnse_ohlc_vn30f.py (Dot 259a, offline mock client)."""

from __future__ import annotations

import csv
import gzip
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Self

import pytest

from scripts.load_dnse_ohlc_vn30f import (
    OhlcBar,
    build_sessions_summary,
    contract_last_trading_date,
    epoch_to_vn_dt,
    fetch_ohlc_range,
    main,
    resolve_vn30f_contract,
    verify_output_dir,
)
from trading.calendar_vn import TZ


@dataclass
class _FakeResponse:
    status_code: int
    payload: dict[str, Any]
    text: str = ""
    headers: dict[str, str] | None = None

    def __post_init__(self) -> None:
        if self.headers is None:
            self.headers = {}

    def json(self) -> dict[str, Any]:
        return self.payload


class _SpyClient:
    """Fake DnseClient recording calls and returning scripted responses."""

    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def _request_headers(self, method: str, path: str) -> dict[str, str]:
        return {"X-Test": f"{method}:{path}"}

    def _send(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str],
        params: dict[str, Any],
    ) -> _FakeResponse:
        self.calls.append({"method": method, "path": path, "params": dict(params)})
        return self._handler(params, len(self.calls))


def _ep(d: date, hh: int, mm: int) -> int:
    return int(datetime.combine(d, time(hh, mm), tzinfo=TZ).timestamp())


def _make_full_day_5m_epochs(d: date) -> list[int]:
    """Generate 48 continuous 5m start timestamps plus 14:45 ATC."""
    epochs: list[int] = []
    cur = datetime.combine(d, time(9, 0), tzinfo=TZ)
    end_m = datetime.combine(d, time(11, 25), tzinfo=TZ)
    while cur <= end_m:
        epochs.append(int(cur.timestamp()))
        cur += timedelta(minutes=5)
    cur = datetime.combine(d, time(13, 0), tzinfo=TZ)
    end_a = datetime.combine(d, time(14, 25), tzinfo=TZ)
    while cur <= end_a:
        epochs.append(int(cur.timestamp()))
        cur += timedelta(minutes=5)
    epochs.append(_ep(d, 14, 45))
    return epochs


def _make_bar(ep: int) -> OhlcBar:
    dt = epoch_to_vn_dt(ep)
    return OhlcBar(
        ts_epoch=ep,
        ts_iso=dt.isoformat(),
        session_date=dt.date().isoformat(),
        open=1000.0,
        high=1001.0,
        low=999.0,
        close=1000.5,
        volume=10,
    )


def test_next_time_pagination_merges_and_deduplicates() -> None:
    d = date(2020, 5, 15)
    t1 = _ep(d, 9, 0)
    t2 = _ep(d, 9, 5)
    t3 = _ep(d, 9, 10)

    def handler(params: dict[str, Any], call_num: int) -> _FakeResponse:
        if call_num == 1:
            return _FakeResponse(
                200,
                {
                    "t": [t1, t2],
                    "o": [100.0, 101.0],
                    "h": [101.0, 102.0],
                    "l": [99.0, 100.0],
                    "c": [100.5, 101.5],
                    "v": [10, 20],
                    "nextTime": t2,  # overlap at t2 to verify deduplication
                },
            )
        assert params["from"] == t2
        return _FakeResponse(
            200,
            {
                "t": [t2, t3],
                "o": [101.0, 102.0],
                "h": [102.0, 103.0],
                "l": [100.0, 101.0],
                "c": [101.5, 102.5],
                "v": [20, 30],
                "nextTime": 0,
            },
        )

    client = _SpyClient(handler)
    bars = fetch_ohlc_range(
        client,
        "VN30F1M",
        "5",
        d,
        d,
        sleep_fn=lambda _: None,
        request_sleep=0.0,
    )
    assert len(client.calls) == 2
    assert [b.ts_epoch for b in bars] == [t1, t2, t3]
    assert [b.volume for b in bars] == [10, 20, 30]


def test_rejects_date_after_seal_without_calling_client(tmp_path: Path) -> None:
    spy_calls: list[int] = []

    def fail_if_called(api_key: str, api_secret: str) -> _SpyClient:
        spy_calls.append(1)
        return _SpyClient(lambda p, c: _FakeResponse(200, {}))

    rc = main(
        ["--from", "2026-09-20", "--to", "2026-09-25", "--out", str(tmp_path)],
        client_factory=fail_if_called,
        sleep_fn=lambda _: None,
    )
    assert rc == 2
    assert spy_calls == []

    spy_client = _SpyClient(lambda p, c: _FakeResponse(200, {}))
    with pytest.raises(ValueError, match="2026-09-24"):
        fetch_ohlc_range(
            spy_client,
            "VN30F1M",
            "5",
            date(2026, 9, 25),
            date(2026, 9, 26),
            sleep_fn=lambda _: None,
        )
    assert spy_client.calls == []


def test_session_completeness_rules() -> None:
    d_full = date(2019, 3, 11)
    d_no_morning = date(2019, 3, 12)  # 20 bars starting 13:00 (18 continuous)
    d_no_1425 = date(2019, 3, 13)
    d_44_bars = date(2019, 3, 14)

    bars: list[OhlcBar] = []
    bars.extend(_make_bar(ep) for ep in _make_full_day_5m_epochs(d_full))

    # 2019-03-12: afternoon only (13:00..14:30 + 14:45 = 20 bars, 18 continuous)
    cur = datetime.combine(d_no_morning, time(13, 0), tzinfo=TZ)
    while cur <= datetime.combine(d_no_morning, time(14, 30), tzinfo=TZ):
        bars.append(_make_bar(int(cur.timestamp())))
        cur += timedelta(minutes=5)
    bars.append(_make_bar(_ep(d_no_morning, 14, 45)))

    # 2019-03-13: 47 continuous bars, missing 14:25
    eps_no_1425 = [ep for ep in _make_full_day_5m_epochs(d_no_1425) if ep != _ep(d_no_1425, 14, 25)]
    bars.extend(_make_bar(ep) for ep in eps_no_1425)

    # 2019-03-14: exactly 44 continuous bars including 09:00 and 14:25
    full_14 = _make_full_day_5m_epochs(d_44_bars)
    # Remove 4 middle morning bars (indices 5,6,7,8), keeping 09:00 and 14:25
    drop_set = {full_14[5], full_14[6], full_14[7], full_14[8]}
    bars.extend(_make_bar(ep) for ep in full_14 if ep not in drop_set)

    sessions = build_sessions_summary(bars, use_observed_trading_days=False)
    by_day = {s.session_date: s for s in sessions}

    assert by_day["2019-03-11"].n_5m == 48
    assert by_day["2019-03-11"].complete is True

    assert by_day["2019-03-12"].n_5m == 18
    assert by_day["2019-03-12"].first_5m == "13:00"
    assert by_day["2019-03-12"].last_5m == "14:45"
    assert by_day["2019-03-12"].complete is False

    assert by_day["2019-03-13"].n_5m == 47
    assert by_day["2019-03-13"].complete is False

    assert by_day["2019-03-14"].n_5m == 44
    assert by_day["2019-03-14"].complete is True


def test_roll_day_and_third_thursday_rule() -> None:
    # 2020-03-19 is the 3rd Thursday of March 2020
    assert contract_last_trading_date(2020, 3) == date(2020, 3, 19)
    assert resolve_vn30f_contract(date(2020, 3, 19)) == "VN30F2003"
    assert resolve_vn30f_contract(date(2020, 3, 20)) == "VN30F2004"

    # Holiday on 3rd Thursday: 2024-04-18 (Hung Kings Commemoration Day) -> prior trading day 2024-04-17
    holidays_2024 = frozenset({date(2024, 4, 18)})
    assert contract_last_trading_date(2024, 4, holidays=holidays_2024) == date(2024, 4, 17)
    assert resolve_vn30f_contract(date(2024, 4, 17), holidays=holidays_2024) == "VN30F2404"
    assert resolve_vn30f_contract(date(2024, 4, 19), holidays=holidays_2024) == "VN30F2405"

    # Roll day across 2020-03-19 -> 2020-03-20 (and skip incomplete 2020-03-20 to mark 2020-03-23)
    bars: list[OhlcBar] = []
    bars.extend(_make_bar(ep) for ep in _make_full_day_5m_epochs(date(2020, 3, 18)))
    bars.extend(_make_bar(ep) for ep in _make_full_day_5m_epochs(date(2020, 3, 19)))
    bars.append(_make_bar(_ep(date(2020, 3, 20), 13, 0)))  # incomplete roll day
    bars.extend(_make_bar(ep) for ep in _make_full_day_5m_epochs(date(2020, 3, 23)))

    sessions = build_sessions_summary(bars, use_observed_trading_days=False)
    by_day = {s.session_date: s for s in sessions}

    assert by_day["2020-03-18"].contract == "VN30F2003"
    assert by_day["2020-03-18"].is_roll_day is False
    assert by_day["2020-03-19"].contract == "VN30F2003"
    assert by_day["2020-03-19"].is_roll_day is False
    assert by_day["2020-03-20"].contract == "VN30F2004"
    assert by_day["2020-03-20"].complete is False
    assert by_day["2020-03-20"].is_roll_day is False
    assert by_day["2020-03-23"].contract == "VN30F2004"
    assert by_day["2020-03-23"].complete is True
    assert by_day["2020-03-23"].is_roll_day is True

    # KRX rename on 2025-05-05 (VN30F2505 -> 41I1F5000) is the same May 2025 contract, not a roll
    krx_bars = [
        _make_bar(ep)
        for d_krx in (date(2025, 5, 2), date(2025, 5, 5))
        for ep in _make_full_day_5m_epochs(d_krx)
    ]
    krx_sessions = {s.session_date: s for s in build_sessions_summary(krx_bars, use_observed_trading_days=False)}
    assert krx_sessions["2025-05-02"].contract == "VN30F2505"
    assert krx_sessions["2025-05-05"].contract == "41I1F5000"
    assert krx_sessions["2025-05-05"].is_roll_day is False


def test_epoch_to_vn_iso_candle_start() -> None:
    # 2020-05-15 09:00:00+07:00 == 2020-05-15 02:00:00 UTC == 1589508000
    dt = epoch_to_vn_dt(1589508000)
    assert dt.isoformat() == "2020-05-15T09:00:00+07:00"
    assert dt.date() == date(2020, 5, 15)


def test_retry_429_then_success_and_five_failures_raise() -> None:
    d = date(2023, 5, 15)
    t1 = _ep(d, 9, 0)
    sleeps: list[float] = []

    def retry_then_ok(params: dict[str, Any], call_num: int) -> _FakeResponse:
        if call_num <= 2:
            return _FakeResponse(429, {"error": "rate limit"}, text="Rate Limit")
        return _FakeResponse(
            200,
            {
                "t": [t1],
                "o": [1050.0],
                "h": [1052.0],
                "l": [1049.0],
                "c": [1051.0],
                "v": [500],
                "nextTime": 0,
            },
        )

    client_ok = _SpyClient(retry_then_ok)
    bars = fetch_ohlc_range(
        client_ok,
        "VN30F1M",
        "5",
        d,
        d,
        sleep_fn=sleeps.append,
        request_sleep=0.0,
        backoff_base=0.5,
    )
    assert len(client_ok.calls) == 3
    assert len(bars) == 1
    assert sleeps == [0.5, 1.0]

    def always_429(params: dict[str, Any], call_num: int) -> _FakeResponse:
        return _FakeResponse(429, {"error": "too many requests"}, text="Too Many Requests")

    client_fail = _SpyClient(always_429)
    with pytest.raises(RuntimeError, match="5 lần thử"):
        fetch_ohlc_range(
            client_fail,
            "VN30F1M",
            "5",
            d,
            d,
            sleep_fn=lambda _: None,
            request_sleep=0.0,
            max_attempts=5,
        )
    assert len(client_fail.calls) == 5


def test_end_to_end_cli_and_verify(tmp_path: Path) -> None:
    d1 = date(2020, 5, 14)
    d2 = date(2020, 5, 15)
    eps_5m = _make_full_day_5m_epochs(d1) + _make_full_day_5m_epochs(d2)

    def handler(params: dict[str, Any], call_num: int) -> _FakeResponse:
        res = params["resolution"]
        eps = eps_5m if res == "5" else [_ep(d1, 9, 0), _ep(d2, 9, 0)]
        n = len(eps)
        return _FakeResponse(
            200,
            {
                "t": eps,
                "o": [800.0] * n,
                "h": [801.0] * n,
                "l": [799.0] * n,
                "c": [800.5] * n,
                "v": [100] * n,
                "nextTime": 0,
            },
        )

    rc = main(
        ["--from", "2020-05-14", "--to", "2020-05-15", "--out", str(tmp_path)],
        client_factory=lambda k, s: _SpyClient(handler),
        sleep_fn=lambda _: None,
    )
    assert rc == 0

    with gzip.open(tmp_path / "VN30F1M_5m.csv.gz", "rt", encoding="utf-8", newline="") as f:
        rows_5m = list(csv.DictReader(f))
    assert len(rows_5m) == len(eps_5m)
    assert rows_5m[0]["ts"] == "2020-05-14T09:00:00+07:00"
    assert rows_5m[0]["session_date"] == "2020-05-14"

    assert verify_output_dir(tmp_path) == 0
    assert main(["--verify", "--out", str(tmp_path)]) == 0
