"""Unit tests for scripts/load_corporate_actions.py (no network, no DB, tmp_path only)."""

from __future__ import annotations

import asyncio
import csv
import json
import os
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from scripts import load_corporate_actions as lca
from scripts.load_corporate_actions import (
    CorporateActionsFetchError,
    build_date_windows,
    default_end_date_vn,
    download_corporate_actions,
    extract_dividend_period,
    main,
    normalize_date_iso,
    parse_cash_dividend_vnd,
    parse_raw_directory,
    window_filename,
)


@dataclass
class _FakeResponse:
    status_code: int
    _payload: dict[str, Any] | None = None

    def json(self) -> dict[str, Any]:
        assert self._payload is not None
        return self._payload


def test_parse_cash_dividend_vnd_all_variants_and_none() -> None:
    assert (
        parse_cash_dividend_vnd(
            "AAA-Tạm ứng cổ tức đợt 1 năm 2016 bằng tiền 1.000 VND/CP"
        )
        == 1000.0
    )
    assert (
        parse_cash_dividend_vnd(
            "VNM - Trả cổ tức Đợt 3, 2018 bằng tiền 1500 VND/CP"
        )
        == 1500.0
    )
    assert parse_cash_dividend_vnd("ABC - Trả cổ tức 1.500 đồng/CP") == 1500.0
    assert parse_cash_dividend_vnd("ABC - Trả cổ tức 1.500đ/CP") == 1500.0
    assert parse_cash_dividend_vnd("ABC - Trả cổ tức 1500 VND/CP") == 1500.0
    assert parse_cash_dividend_vnd("ABC - Trả cổ tức bằng tiền, tỷ lệ 15%") == 1500.0
    assert parse_cash_dividend_vnd("ABC - Cổ tức bằng tiền mặt tỷ lệ 12,5%") == 1250.0
    assert parse_cash_dividend_vnd("ABC - Trả cổ tức 7.5% bằng tiền") == 750.0

    # Non-cash events must return None
    assert (
        parse_cash_dividend_vnd("ABC - Trả cổ tức bằng cổ phiếu, tỷ lệ 15%") is None
    )
    assert (
        parse_cash_dividend_vnd("ABC - Phát hành cổ phiếu thưởng tỷ lệ 20%") is None
    )
    assert (
        parse_cash_dividend_vnd(
            "ABC - Thực hiện quyền mua cổ phiếu phát hành thêm tỷ lệ 2:1 giá 10.000 đồng/CP"
        )
        is None
    )
    assert (
        parse_cash_dividend_vnd("ABC - Tổ chức Đại hội đồng cổ đông thường niên 2020")
        is None
    )
    assert parse_cash_dividend_vnd("") is None
    assert parse_cash_dividend_vnd(None) is None


def test_build_date_windows_contiguous_no_overlap_and_tail_span() -> None:
    windows = build_date_windows(date(2016, 1, 1), date(2016, 1, 12))
    assert windows == [
        (date(2016, 1, 1), date(2016, 1, 5)),
        (date(2016, 1, 6), date(2016, 1, 10)),
        (date(2016, 1, 11), date(2016, 1, 12)),
    ]
    for i, (ws, we) in enumerate(windows):
        span = (we - ws).days + 1
        assert 1 <= span <= 5
        if i > 0:
            assert ws == windows[i - 1][1] + timedelta(days=1)

    with pytest.raises(ValueError):
        build_date_windows(date(2016, 1, 10), date(2016, 1, 5))

    # 2026-11-28 20:00 UTC == 2026-11-29 03:00 VN -> yesterday in VN is 2026-11-28
    utc_dt = datetime(2026, 11, 28, 20, 0, tzinfo=UTC)
    assert default_end_date_vn(utc_dt) == date(2026, 11, 28)


def test_download_pagination_204_atomic_rename_and_resume(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out_dir = tmp_path / "ca"
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True)

    # Pre-create first window [2016/01/01..2016/01/05] to test resume skip
    pre_existing = raw_dir / window_filename(date(2016, 1, 1), date(2016, 1, 5))
    pre_existing.write_text('{"data": []}', encoding="utf-8")

    replace_calls: list[tuple[Path, Path]] = []
    real_replace = os.replace

    def spy_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        replace_calls.append((Path(src), Path(dst)))
        real_replace(src, dst)

    monkeypatch.setattr(lca.os, "replace", spy_replace)

    calls: list[dict[str, Any]] = []
    sleeps: list[float] = []
    now_t = [100.0]

    def fake_clock() -> float:
        return now_t[0]

    def fake_sleep(sec: float) -> None:
        sleeps.append(sec)
        now_t[0] += sec

    def fake_http_get(
        url: str,
        params: dict[str, Any],
        headers: dict[str, str],
    ) -> _FakeResponse:
        assert url == lca.API_URL
        assert headers == {"Authorization": "Bearer FAKE_TOK"}
        calls.append(dict(params))
        frm = params["from"]
        pg = params["pageIndex"]
        if frm == "2016/01/06":
            if pg == 1:
                return _FakeResponse(
                    200,
                    {
                        "pageSize": 100,
                        "pageIndex": 1,
                        "pagesCount": 2,
                        "itemsCount": 2,
                        "data": [{"symbol": "AAA", "eventTitle": "bằng tiền 1.000 VND/CP"}],
                    },
                )
            return _FakeResponse(
                200,
                {
                    "pageSize": 100,
                    "pageIndex": 2,
                    "pagesCount": 2,
                    "itemsCount": 2,
                    "data": [{"symbol": "BBB", "eventTitle": "1500 VND/CP"}],
                },
            )
        if frm == "2016/01/11":
            return _FakeResponse(204, None)
        raise AssertionError(f"Unexpected window {frm}")

    summary = asyncio.run(
        download_corporate_actions(
            start_date=date(2016, 1, 1),
            end_date=date(2016, 1, 12),
            out_dir=out_dir,
            min_interval=10.0,
            access_token="FAKE_TOK",
            http_get=fake_http_get,
            sleep_fn=fake_sleep,
            clock_fn=fake_clock,
        )
    )
    assert summary == {"total_windows": 3, "fetched": 2, "skipped": 1}
    assert [(c["from"], c["pageIndex"], c["pageSize"]) for c in calls] == [
        ("2016/01/06", 1, 100),
        ("2016/01/06", 2, 100),
        ("2016/01/11", 1, 100),
    ]
    assert sleeps == [10.0, 10.0]

    w2 = json.loads(
        (raw_dir / window_filename(date(2016, 1, 6), date(2016, 1, 10))).read_text(
            encoding="utf-8"
        )
    )
    assert len(w2["data"]) == 2
    assert [r["symbol"] for r in w2["data"]] == ["AAA", "BBB"]

    w3 = json.loads(
        (raw_dir / window_filename(date(2016, 1, 11), date(2016, 1, 12))).read_text(
            encoding="utf-8"
        )
    )
    assert w3["status_code"] == 204
    assert w3["data"] == []

    # Verify atomic tmp -> final rename with no leftover .tmp files
    assert len(replace_calls) == 2
    for src, dst in replace_calls:
        assert src.name.startswith(".") and src.name.endswith(".tmp")
        assert not src.exists()
        assert dst.exists()


def test_download_429_backoff_success_and_error_stops(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "SUPER_SECRET_BEARER_TOKEN_123"
    sleeps: list[float] = []
    now_t = [0.0]

    def fake_clock() -> float:
        return now_t[0]

    def fake_sleep(sec: float) -> None:
        sleeps.append(sec)
        now_t[0] += sec

    # 1) Two 429s followed by 200 -> backoff 60*1, 60*2 then succeeds
    attempts = [0]

    def http_429_then_ok(
        url: str, params: dict[str, Any], headers: dict[str, str]
    ) -> _FakeResponse:
        attempts[0] += 1
        if attempts[0] <= 2:
            return _FakeResponse(429, None)
        return _FakeResponse(200, {"pagesCount": 1, "itemsCount": 0, "data": []})

    out1 = tmp_path / "ok_after_429"
    res = asyncio.run(
        download_corporate_actions(
            start_date=date(2016, 1, 1),
            end_date=date(2016, 1, 5),
            out_dir=out1,
            min_interval=60.0,
            access_token=secret,
            http_get=http_429_then_ok,
            sleep_fn=fake_sleep,
            clock_fn=fake_clock,
        )
    )
    assert res["fetched"] == 1
    assert sleeps == [60.0, 120.0]

    # 2) Exhausted 429 retries -> raises CorporateActionsFetchError without leaking secret
    sleeps.clear()

    def http_always_429(
        url: str, params: dict[str, Any], headers: dict[str, str]
    ) -> _FakeResponse:
        return _FakeResponse(429, None)

    out2 = tmp_path / "exhausted_429"
    with pytest.raises(CorporateActionsFetchError, match="2016/01/01..2016/01/05") as exc_429:
        asyncio.run(
            download_corporate_actions(
                start_date=date(2016, 1, 1),
                end_date=date(2016, 1, 5),
                out_dir=out2,
                min_interval=5.0,
                access_token=secret,
                http_get=http_always_429,
                sleep_fn=fake_sleep,
                clock_fn=fake_clock,
            )
        )
    assert secret not in str(exc_429.value)
    assert sleeps == [5.0, 10.0, 15.0, 20.0, 25.0]
    assert not (out2 / "raw" / "20160101_20160105.json").exists()

    # 3) Non-200/204/429 (e.g. 500) stops immediately and main exits non-zero
    def http_500(
        url: str, params: dict[str, Any], headers: dict[str, str]
    ) -> _FakeResponse:
        return _FakeResponse(500, None)

    async def fake_download_fail(**kwargs: Any) -> dict[str, int]:
        return await download_corporate_actions(
            **{**kwargs, "access_token": secret, "http_get": http_500}
        )

    monkeypatch.setattr(lca, "download_corporate_actions", fake_download_fail)
    out3 = tmp_path / "err_500"
    with pytest.raises(SystemExit) as sysexit:
        main(["--start", "2016/01/01", "--end", "2016/01/05", "--out-dir", str(out3)])
    assert sysexit.value.code != 0
    captured = capsys.readouterr()
    assert "2016/01/01..2016/01/05" in captured.err
    assert "HTTP 500" in captured.err
    assert secret not in captured.err and secret not in captured.out


def test_parse_only_dedup_all_events_and_tien_unparsed(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out_dir = tmp_path / "ca_parse"
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True)

    # Guard: --parse-only must never call download_corporate_actions
    def fail_if_called(**kwargs: Any) -> Any:
        raise AssertionError("API download must not be called in --parse-only mode")

    monkeypatch.setattr(lca, "download_corporate_actions", fail_if_called)

    (raw_dir / "20160328_20160401.json").write_text(
        json.dumps(
            {
                "data": [
                    {
                        "symbol": "AAA",
                        "eventTitle": "AAA-Tạm ứng cổ tức đợt 1 năm 2016 bằng tiền 1.000 VND/CP",
                        "exrightDate": "31/03/2016",
                        "recordDate": "01/04/2016",
                        "issueDate": "15/04/2016",
                        "exchange": "HOSE",
                        "ratio": "",
                    },
                    {
                        "symbol": "BBB",
                        "eventTitle": "BBB - Trả cổ tức bằng cổ phiếu tỷ lệ 10%",
                        "exrightDate": "31/03/2016",
                        "recordDate": "01/04/2016",
                        "issueDate": "",
                        "exchange": "HNX",
                        "ratio": "10%",
                    },
                    {
                        "symbol": "CCC",
                        "eventTitle": "CCC - Thông báo chi trả tiền mặt chưa rõ mức",
                        "exrightDate": "30/03/2016",
                        "recordDate": "",
                        "issueDate": "",
                        "exchange": "UPCOM",
                        "ratio": "",
                    },
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (raw_dir / "20160402_20160406.json").write_text(
        json.dumps(
            {
                "data": [
                    # Duplicate (AAA, 2016-03-31, 1000, "1", "2016") with ISO date format -> dropped
                    {
                        "symbol": "aaa",
                        "eventTitle": "AAA - Cổ tức đợt 1 năm 2016 bằng tiền, tỷ lệ 10%",
                        "exrightDate": "2016-03-31",
                        "recordDate": "2016-04-01",
                        "issueDate": "2016-04-15",
                        "exchange": "hose",
                        "ratio": "",
                    },
                    # Different amount on same day -> kept
                    {
                        "symbol": "AAA",
                        "eventTitle": "AAA - Cổ tức bổ sung 500đ/CP",
                        "exrightDate": "31/03/2016",
                        "recordDate": "01/04/2016",
                        "issueDate": "20/04/2016",
                        "exchange": "HOSE",
                        "ratio": "",
                    },
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    assert normalize_date_iso("31/03/2016") == "2016-03-31"
    assert normalize_date_iso("2016/03/31") == "2016-03-31"

    main(["--parse-only", "--out-dir", str(out_dir)])
    out_text = capsys.readouterr().out
    assert "lines containing 'tiền' parsed as None: 1" in out_text

    with open(out_dir / "cash_dividends.csv", encoding="utf-8", newline="") as f:
        cash = list(csv.DictReader(f))
    assert len(cash) == 2
    assert [(r["symbol"], r["exright_date"], r["vnd_per_share"]) for r in cash] == [
        ("AAA", "2016-03-31", "500"),
        ("AAA", "2016-03-31", "1000"),
    ]

    with open(out_dir / "all_events.csv", encoding="utf-8", newline="") as f:
        all_evs = list(csv.DictReader(f))
    assert len(all_evs) == 5
    assert list(all_evs[0].keys()) == [
        "symbol",
        "eventTitle",
        "exrightDate",
        "recordDate",
        "issueDate",
        "exchange",
        "ratio",
    ]

    # Verify direct call summary matches
    summary = parse_raw_directory(out_dir)
    assert summary == {
        "raw_files": 2,
        "total_raw_events": 5,
        "cash_dividends": 2,
        "duplicates_dropped": 1,
        "missing_exright_date": 0,
        "tien_unparsed": 1,
    }


def test_real_ssi_comma_unitless_period_dedup_and_empty_exright_date(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # 1) Ambiguous 3-digit comma rule + unitless /CP + dots (with dividend keyword)
    assert parse_cash_dividend_vnd("ABC - Trả cổ tức bằng tiền 1,000VND/cổ phiếu") == 1000.0
    assert parse_cash_dividend_vnd("ABC - Trả cổ tức bằng tiền 4,500VND/CP") == 4500.0
    assert parse_cash_dividend_vnd("ABC - Trả cổ tức bằng tiền 1,200 VND/CP") == 1200.0
    assert parse_cash_dividend_vnd("ABC - Trả cổ tức bằng tiền 2,200 VND/CP") == 2200.0
    assert parse_cash_dividend_vnd("MLC - Trả cổ tức bằng tiền 738,503 VND/CP") == pytest.approx(738.503)
    assert parse_cash_dividend_vnd("ABC - Trả cổ tức bằng tiền 349,799 VND/CP") == pytest.approx(349.799)
    assert parse_cash_dividend_vnd("ABC - Trả cổ tức bằng tiền 1073,437 VND/CP") == pytest.approx(1073.437)
    assert parse_cash_dividend_vnd("ABC - Trả cổ tức bằng tiền 277,933 VND/CP") == pytest.approx(277.933)
    assert parse_cash_dividend_vnd("ABC - Trả cổ tức bằng tiền 1,000,000 VND/CP") == 1_000_000.0
    assert parse_cash_dividend_vnd("ST8 - Trả cổ tức bằng tiền 1.000 VND/CP") == 1000.0
    assert parse_cash_dividend_vnd("ABC - Trả cổ tức bằng tiền 2958.8 VND/CP") == pytest.approx(2958.8)

    # 3) Unitless <number>/CP after "bằng tiền"
    assert parse_cash_dividend_vnd("TTG-Trả cổ tức năm 2015 bằng tiền 150/CP") == 150.0

    # 5) Require cổ tức / cố tức / lợi tức AND forbid phát hành
    assert (
        parse_cash_dividend_vnd(
            "BWAC (BWS)- Trả cố tức năm 2015 bằng tiền 800VND/cổ phiếu"
        )
        == 800.0
    )
    assert (
        parse_cash_dividend_vnd("ABC - Chi trả lợi tức năm 2018 bằng tiền 1.200 VND/CP")
        == 1200.0
    )
    assert (
        parse_cash_dividend_vnd(
            "Phát hành cổ phiếu cho cổ đông hiện hữu tỷ lệ 1:1 giá 20.000 đồng/cp"
        )
        is None
    )
    assert (
        parse_cash_dividend_vnd("ABC - Phát hành cho CĐHH tỷ lệ 2:1 giá 12.000 đồng/cp")
        is None
    )
    assert (
        parse_cash_dividend_vnd("Phát hành cho cổ đông hiện hữu giá 10.000 đồng/cp")
        is None
    )
    assert (
        parse_cash_dividend_vnd(
            "PDV-Phát hành cổ phiếu ưu đãi cổ tức cho CBNV giá 10.000 đồng/cp"
        )
        is None
    )
    assert (
        parse_cash_dividend_vnd("NRC- Phát hành cổ phiếu trả cổ tức 500 đồng/cp")
        is None
    )
    assert parse_cash_dividend_vnd("cho CĐHH mua cổ phiếu giá 12.000 đồng/cp") is None

    # 2) Period extraction (đợt, năm tài chính)
    assert extract_dividend_period("PVI-Trả cổ tức Đợt 2 năm 2017 bằng tiền 1400 đồng/cp") == ("2", "2017")
    assert extract_dividend_period("PVI - Trả cổ tức Đợt 1, 2017 bằng tiền 1400 VND/CP") == ("1", "2017")
    assert extract_dividend_period("ABC - Trả cổ tức cả năm 2020 bằng tiền 1500 VND/CP") == ("cả năm", "2020")
    assert extract_dividend_period("XYZ - Trả cổ tức bằng tiền 500 VND/CP") == ("", "")

    # 2 & 4) End-to-end parse_raw_directory in tmp_path: PVI 2 tranches kept, SJS 3->2, empty exright_date skipped
    out_dir = tmp_path / "real_cases"
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True)
    (raw_dir / "20180611_20180615.json").write_text(
        json.dumps(
            {
                "data": [
                    {
                        "symbol": "PVI",
                        "eventTitle": "PVI-Trả cổ tức Đợt 2 năm 2017 bằng tiền 1400 đồng/cp",
                        "exrightDate": "2018/06/14",
                        "recordDate": "2018/06/15",
                        "issueDate": "2018/06/29",
                        "exchange": "HNX",
                        "ratio": "",
                    },
                    {
                        "symbol": "PVI",
                        "eventTitle": "PVI - Trả cổ tức Đợt 1, 2017 bằng tiền 1400 VND/CP",
                        "exrightDate": "2018/06/14",
                        "recordDate": "2018/06/15",
                        "issueDate": "2018/06/29",
                        "exchange": "HNX",
                        "ratio": "",
                    },
                    {
                        "symbol": "SJS",
                        "eventTitle": "SJS - Trả cổ tức Đợt 1, 2017 bằng tiền 1.000 VND/CP",
                        "exrightDate": "2018/06/14",
                        "recordDate": "",
                        "issueDate": "",
                        "exchange": "HOSE",
                        "ratio": "",
                    },
                    {
                        "symbol": "SJS",
                        "eventTitle": "SJS - Trả cổ tức Đợt 1, 2017 bằng tiền 1.000 VND/CP",
                        "exrightDate": "14/06/2018",
                        "recordDate": "",
                        "issueDate": "",
                        "exchange": "HOSE",
                        "ratio": "",
                    },
                    {
                        "symbol": "SJS",
                        "eventTitle": "SJS - Trả cổ tức Đợt 2 năm 2017 bằng tiền 1.000 VND/CP",
                        "exrightDate": "2018/06/14",
                        "recordDate": "",
                        "issueDate": "",
                        "exchange": "HOSE",
                        "ratio": "",
                    },
                    {
                        "symbol": "TTG",
                        "eventTitle": "TTG-Trả cổ tức năm 2015 bằng tiền 150/CP",
                        "exrightDate": "2018/06/14",
                        "recordDate": "",
                        "issueDate": "",
                        "exchange": "UPCOM",
                        "ratio": "",
                    },
                    {
                        "symbol": "NODATE",
                        "eventTitle": "NODATE - Trả cổ tức bằng tiền 738,503 VND/CP",
                        "exrightDate": "",
                        "recordDate": "",
                        "issueDate": "",
                        "exchange": "HOSE",
                        "ratio": "",
                    },
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    summary = parse_raw_directory(out_dir)
    out_text = capsys.readouterr().out
    assert "skipped 1 with empty exright_date" in out_text
    assert summary == {
        "raw_files": 1,
        "total_raw_events": 7,
        "cash_dividends": 5,
        "duplicates_dropped": 1,
        "missing_exright_date": 1,
        "tien_unparsed": 0,
    }

    with open(out_dir / "cash_dividends.csv", encoding="utf-8", newline="") as f:
        cash = list(csv.DictReader(f))
    assert len(cash) == 5
    assert [r["symbol"] for r in cash] == ["PVI", "PVI", "SJS", "SJS", "TTG"]
    assert all(r["exright_date"] == "2018-06-14" for r in cash)

    with open(out_dir / "all_events.csv", encoding="utf-8", newline="") as f:
        all_evs = list(csv.DictReader(f))
    assert len(all_evs) == 7
