"""Probe historical intraday data sources for VN30F futures and VN30 index (Dot 258).

Tests four candidates via real API/SDK calls using small date windows:
1. SSI v3 `/api/v3/data/file` + `/api/v3/data/download` (Parquet files)
2. SSI FastConnect `/api/v3/data/ohlc` via `ensure_authenticated`
3. DNSE OpenAPI `GET /price/ohlc` (type=DERIVATIVE) and Entrade chart-api
4. VN30 cash index intraday fallback across SSI and DNSE

Safety seal:
- No bulk downloads; only small sample windows / single sample files are fetched.
- Never views, prints, or computes price/return stats for dates >= 2026-09-25.
- Does not write market data to DB; outputs JSON summary to `data/research258/`.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import sys
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

for _stream_name in ("stdout", "stderr"):
    _stream = getattr(sys, _stream_name, None)
    if (
        _stream
        and getattr(_stream, "encoding", None)
        and _stream.encoding.lower() not in ("utf-8", "utf8")
    ):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

from scripts._db_common import load_dotenv, resolve_dsn
from trading.collector.ssi_auth import ensure_authenticated
from trading.config import load_config
from trading.storage.db import Storage

VN_TZ = timezone(timedelta(hours=7))
SEAL_DATE = date(2026, 9, 25)
OUT_DIR = REPO_ROOT / "data" / "research258"
SSI_BASE_URL = "https://api.ssi.com.vn"
ENTRADE_CHART_URL = "https://services.entrade.com.vn/chart-api/v2/ohlcs"


def _rate_headers(headers: httpx.Headers) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in headers.items():
        lk = k.lower()
        if "ratelimit" in lk or "retry-after" in lk:
            out[k] = v
    return out


def _epoch_range_vn(d: date) -> tuple[int, int]:
    dt_from = datetime.combine(d, time(0, 0, 0), tzinfo=VN_TZ)
    dt_to = datetime.combine(d, time(23, 59, 59), tzinfo=VN_TZ)
    return int(dt_from.timestamp()), int(dt_to.timestamp())


def _safe_ts_vn(ts_epoch: int) -> str:
    return datetime.fromtimestamp(ts_epoch, tz=VN_TZ).strftime("%Y-%m-%d %H:%M:%S%z")


def _parse_parquet_summary(raw_bytes: bytes) -> dict[str, Any]:
    """Inspect Parquet schema and safe pre-seal date span only (no >= 2026-09-25 prices)."""
    import pyarrow.parquet as pq

    table = pq.read_table(io.BytesIO(raw_bytes))
    cols = list(table.column_names)
    summary: dict[str, Any] = {"rows": table.num_rows, "columns": cols}
    if table.num_rows == 0:
        return summary

    ts_col = next(
        (c for c in ("tradingDate", "trading_date", "date", "time", "timestamp") if c in cols),
        None,
    )
    if ts_col is None:
        return summary

    vals = sorted(str(v)[:10] for v in table[ts_col].to_pylist() if v is not None)
    if vals:
        summary["ts_col"] = ts_col
        summary["min_date"] = vals[0]
        summary["max_date"] = vals[-1]
    return summary


async def probe_ssi_data_file(client: httpx.AsyncClient, token: str) -> dict[str, Any]:
    """Candidate 1 & 4a: Probe SSI `/api/v3/data/file` and `/api/v3/data/download`."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    url = f"{SSI_BASE_URL}/api/v3/data/file"
    results: dict[str, Any] = {"endpoint": url, "probes": [], "parquet_samples": []}

    test_cases: list[dict[str, Any]] = [
        # Futures continuous & explicit contracts (1d, 15m, 1m, plus unsupported 5m/1h)
        {"symbol": "VN30F1M", "timeFrame": "1d"},
        {"symbol": "VN30F1M", "timeFrame": "15m", "fromDate": "2017/08/10", "toDate": "2026/09/24"},
        {"symbol": "VN30F1M", "timeFrame": "15m", "fromDate": "2026/10/01", "toDate": "2026/11/30"},
        {"symbol": "VN30F1M", "timeFrame": "1m", "fromDate": "2026/05/01", "toDate": "2026/05/31"},
        {"symbol": "VN30F1M", "timeFrame": "1m", "fromDate": "2026/08/01", "toDate": "2026/09/24"},
        {"symbol": "VN30F1M", "timeFrame": "1m", "fromDate": "2026/10/01", "toDate": "2026/11/30"},
        {"symbol": "VN30F1M", "timeFrame": "5m", "fromDate": "2026/05/11", "toDate": "2026/05/18"},
        {"symbol": "VN30F1M", "timeFrame": "1h", "fromDate": "2026/05/11", "toDate": "2026/05/18"},
        {"symbol": "VN30F2006", "timeFrame": "15m", "fromDate": "2020/05/01", "toDate": "2020/05/31"},
        {"symbol": "VN30F2006", "timeFrame": "1d"},
        {"symbol": "VN30F2306", "timeFrame": "15m", "fromDate": "2023/05/01", "toDate": "2023/05/31"},
        {"symbol": "VN30F2312", "timeFrame": "1d"},
        {"symbol": "41I1G4000", "timeFrame": "15m", "fromDate": "2026/03/01", "toDate": "2026/04/20"},
        {"symbol": "41I1G4000", "timeFrame": "1d"},
        {"symbol": "41I1G5000", "timeFrame": "15m", "fromDate": "2026/05/01", "toDate": "2026/05/22"},
        {"symbol": "41I1G5000", "timeFrame": "1d"},
        {"symbol": "41I1GC000", "timeFrame": "15m", "fromDate": "2026/10/01", "toDate": "2026/11/30"},
        # VN30 index (Candidate 4)
        {"symbol": "VN30", "timeFrame": "15m", "fromDate": "2016/01/01", "toDate": "2026/09/24"},
        {"symbol": "VN30", "timeFrame": "15m", "fromDate": "2026/10/01", "toDate": "2026/11/30"},
        {"symbol": "VN30", "timeFrame": "1m", "fromDate": "2026/08/01", "toDate": "2026/09/24"},
        {"symbol": "VN30", "timeFrame": "1m", "fromDate": "2026/10/01", "toDate": "2026/11/30"},
        {"symbol": "VN30", "timeFrame": "1d"},
    ]

    sample_1d_links: list[tuple[str, str]] = []
    for params in test_cases:
        await asyncio.sleep(0.15)
        resp = await client.get(url, params=params, headers=headers)
        body: Any
        try:
            body = resp.json()
        except Exception:
            body = {"raw": resp.text[:300]}

        files = body.get("files", []) if isinstance(body, dict) else []
        dates = [f.get("date") for f in files] if isinstance(files, list) else []
        results["probes"].append(
            {
                "params": params,
                "status_code": resp.status_code,
                "rate_headers": _rate_headers(resp.headers),
                "file_count": len(files) if isinstance(files, list) else 0,
                "file_dates": dates,
                "error_msg": body.get("msg") if isinstance(body, dict) and resp.status_code != 200 else None,
            }
        )
        if resp.status_code == 200 and files and params["timeFrame"] == "1d":
            sample_1d_links.append((params["symbol"], files[0]["dataLink"]))

    # Download small 1d parquet samples to inspect schema & date range
    for sym, link in sample_1d_links:
        await asyncio.sleep(0.15)
        dl_url = link if link.startswith("http") else f"{SSI_BASE_URL}{link}"
        dl_resp = await client.get(dl_url, headers={"Authorization": f"Bearer {token}"})
        rec: dict[str, Any] = {
            "symbol": sym,
            "timeFrame": "1d",
            "status_code": dl_resp.status_code,
            "bytes": len(dl_resp.content),
        }
        if dl_resp.status_code == 200:
            rec["parquet"] = _parse_parquet_summary(dl_resp.content)
        results["parquet_samples"].append(rec)

    return results


async def probe_ssi_fastconnect_ohlc(token: str) -> dict[str, Any]:
    """Candidate 2 & 4b: Probe SSI `/api/v3/data/ohlc`."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    url = f"{SSI_BASE_URL}/api/v3/data/ohlc"
    results: dict[str, Any] = {"endpoint": url, "probes": [], "depth_scan": []}

    async with httpx.AsyncClient(timeout=30.0) as client:
        cases = [
            ("VN30F1M", "1m", "2026/05/15 00:00:00", "2026/05/15 23:59:59"),
            ("VN30F1M", "5m", "2026/05/15 00:00:00", "2026/05/15 23:59:59"),
            ("VN30F1M", "15m", "2026/05/15 00:00:00", "2026/05/15 23:59:59"),
            ("VN30F1M", "1h", "2026/05/15 00:00:00", "2026/05/15 23:59:59"),
            ("VN30F1M", "1d", "2020/05/01 00:00:00", "2026/05/20 23:59:59"),
            ("41I1G5000", "1m", "2026/05/15 00:00:00", "2026/05/15 23:59:59"),
            ("41I1G5000", "5m", "2026/05/15 00:00:00", "2026/05/15 23:59:59"),
            ("41I1G5000", "15m", "2026/05/15 00:00:00", "2026/05/15 23:59:59"),
            ("41I1G5000", "1h", "2026/05/15 00:00:00", "2026/05/15 23:59:59"),
            ("41I1G5000", "1d", "2026/04/01 00:00:00", "2026/05/22 23:59:59"),
            ("41I1G6000", "5m", "2026/05/15 00:00:00", "2026/05/15 23:59:59"),
            ("VN30F2306", "5m", "2023/05/15 00:00:00", "2023/05/15 23:59:59"),
            ("VN30F2306", "1d", "2023/05/01 00:00:00", "2023/06/20 23:59:59"),
            ("VN30F2006", "5m", "2020/05/15 00:00:00", "2020/05/15 23:59:59"),
            ("VN30F2006", "1d", "2020/05/01 00:00:00", "2020/06/20 23:59:59"),
            ("VN30", "1m", "2026/05/15 00:00:00", "2026/05/15 23:59:59"),
            ("VN30", "5m", "2026/05/15 00:00:00", "2026/05/15 23:59:59"),
            ("VN30", "1d", "2016/01/01 00:00:00", "2026/05/20 23:59:59"),
        ]
        for sym, tf, frm, to in cases:
            await asyncio.sleep(0.15)
            params = {
                "symbol": sym,
                "from": frm,
                "to": to,
                "timeFrame": tf,
                "pageIndex": 1,
                "pageSize": 1000,
            }
            resp = await client.get(url, params=params, headers=headers)
            body: Any = {}
            try:
                body = resp.json()
            except Exception:
                body = {"raw": resp.text[:200]}
            rows = body.get("data", []) if isinstance(body, dict) else []
            results["probes"].append(
                {
                    "symbol": sym,
                    "timeFrame": tf,
                    "from": frm,
                    "to": to,
                    "status_code": resp.status_code,
                    "rate_headers": _rate_headers(resp.headers),
                    "bars": len(rows),
                    "first_ts": rows[0].get("tradingDate") if rows else None,
                    "last_ts": rows[-1].get("tradingDate") if rows else None,
                    "has_nonzero_volume": any(float(r.get("volume") or 0) > 0 for r in rows),
                    "error_msg": body.get("msg") if resp.status_code != 200 else None,
                }
            )

        # Cutoff scan around 2026-03-25 .. 2026-04-09 (strictly pre-seal; bar count only)
        for d_str in (
            "2026/03/25",
            "2026/03/30",
            "2026/04/01",
            "2026/04/02",
            "2026/04/03",
            "2026/04/06",
            "2026/04/09",
            "2026/06/08",
            "2026/08/07",
            "2026/09/01",
            "2026/09/08",
        ):
            for sym in ("VN30F1M", "VN30"):
                await asyncio.sleep(0.15)
                resp = await client.get(
                    url,
                    params={
                        "symbol": sym,
                        "from": f"{d_str} 00:00:00",
                        "to": f"{d_str} 23:59:59",
                        "timeFrame": "5m",
                        "pageIndex": 1,
                        "pageSize": 200,
                    },
                    headers=headers,
                )
                rows = resp.json().get("data", []) if resp.status_code == 200 else []
                results["depth_scan"].append(
                    {
                        "symbol": sym,
                        "date": d_str,
                        "status_code": resp.status_code,
                        "bars": len(rows),
                    }
                )

    return results


def probe_dnse_sources() -> dict[str, Any]:
    """Candidate 3 & 4c: Probe DNSE OpenAPI `/price/ohlc`, `/trades`, and Entrade chart-api."""
    from dnse import DnseClient

    api_key = os.environ.get("PRODUCT_DNSE_API_Key", "")
    api_secret = os.environ.get("PRODUCT_DNSE_API_Secret", "")
    results: dict[str, Any] = {
        "dnse_openapi_ohlc": {"endpoint": "https://openapi.dnse.com.vn/price/ohlc", "probes": []},
        "dnse_openapi_yearly": [],
        "dnse_openapi_trades": {"endpoint": "https://openapi.dnse.com.vn/price/{symbol}/trades", "probes": []},
        "entrade_chart_api": {"endpoint": ENTRADE_CHART_URL, "probes": []},
    }

    with DnseClient(api_key=api_key, api_secret=api_secret, timeout=30.0) as client:
        ohlc_cases = [
            ("VN30F1M", "DERIVATIVE", "1", date(2020, 5, 15)),
            ("VN30F1M", "DERIVATIVE", "1", date(2023, 5, 15)),
            ("VN30F1M", "DERIVATIVE", "1", date(2026, 5, 15)),
            ("VN30F1M", "DERIVATIVE", "5", date(2020, 5, 15)),
            ("VN30F1M", "DERIVATIVE", "5", date(2023, 5, 15)),
            ("VN30F1M", "DERIVATIVE", "5", date(2026, 5, 15)),
            ("VN30F1M", "DERIVATIVE", "15", date(2020, 5, 15)),
            ("VN30F1M", "DERIVATIVE", "15", date(2023, 5, 15)),
            ("VN30F1M", "DERIVATIVE", "15", date(2026, 5, 15)),
            ("VN30F1M", "DERIVATIVE", "1H", date(2020, 5, 15)),
            ("VN30F1M", "DERIVATIVE", "1H", date(2023, 5, 15)),
            ("VN30F1M", "DERIVATIVE", "1H", date(2026, 5, 15)),
            ("VN30F1M", "DERIVATIVE", "1D", date(2026, 5, 15)),
            ("VN30F2M", "DERIVATIVE", "5", date(2026, 5, 15)),
            ("VN30F1Q", "DERIVATIVE", "5", date(2026, 5, 15)),
            ("VN30F2Q", "DERIVATIVE", "5", date(2026, 5, 15)),
            ("41I1G5000", "DERIVATIVE", "5", date(2026, 5, 15)),
            ("VN30F2306", "DERIVATIVE", "5", date(2023, 5, 15)),
            ("VN30F2006", "DERIVATIVE", "5", date(2020, 5, 15)),
            ("VN30", "INDEX", "1", date(2020, 5, 15)),
            ("VN30", "INDEX", "1", date(2023, 5, 15)),
            ("VN30", "INDEX", "1", date(2026, 5, 15)),
            ("VN30", "INDEX", "5", date(2020, 5, 15)),
            ("VN30", "INDEX", "5", date(2023, 5, 15)),
            ("VN30", "INDEX", "5", date(2026, 5, 15)),
            ("VN30", "INDEX", "15", date(2023, 5, 15)),
            ("VN30", "INDEX", "1H", date(2023, 5, 15)),
        ]
        for sym, mtype, res, d in ohlc_cases:
            t_from, t_to = _epoch_range_vn(d)
            path = "/price/ohlc"
            headers = client._request_headers("GET", path)
            resp = client._send(
                "GET",
                path,
                headers=headers,
                params={"symbol": sym, "type": mtype, "resolution": res, "from": t_from, "to": t_to},
            )
            body: Any = {}
            try:
                body = resp.json()
            except Exception:
                body = {"raw": resp.text[:200]}
            ts_list = body.get("t", []) if isinstance(body, dict) else []
            v_list = body.get("v", []) if isinstance(body, dict) else []
            results["dnse_openapi_ohlc"]["probes"].append(
                {
                    "symbol": sym,
                    "type": mtype,
                    "resolution": res,
                    "date": d.isoformat(),
                    "status_code": resp.status_code,
                    "rate_headers": _rate_headers(resp.headers),
                    "bars": len(ts_list) if isinstance(ts_list, list) else 0,
                    "first_ts_vn": _safe_ts_vn(ts_list[0]) if ts_list else None,
                    "last_ts_vn": _safe_ts_vn(ts_list[-1]) if ts_list else None,
                    "has_nonzero_volume": any(float(x or 0) > 0 for x in v_list) if v_list else False,
                    "error": body if resp.status_code != 200 else None,
                }
            )

        # Yearly coverage & earliest timestamp scan (pre-seal only, timestamps only)
        f_ep, _ = _epoch_range_vn(date(2012, 1, 1))
        _, t_ep = _epoch_range_vn(date(2026, 9, 24))
        for sym, mtype, res in [
            ("VN30F1M", "DERIVATIVE", "1"),
            ("VN30F1M", "DERIVATIVE", "5"),
            ("VN30F1M", "DERIVATIVE", "15"),
            ("VN30F1M", "DERIVATIVE", "1H"),
            ("VN30F1M", "DERIVATIVE", "1D"),
            ("VN30", "INDEX", "1"),
            ("VN30", "INDEX", "5"),
            ("VN30", "INDEX", "1D"),
        ]:
            headers = client._request_headers("GET", "/price/ohlc")
            resp = client._send(
                "GET",
                "/price/ohlc",
                headers=headers,
                params={"symbol": sym, "type": mtype, "resolution": res, "from": f_ep, "to": t_ep},
            )
            ts_list = resp.json().get("t", []) if resp.status_code == 200 else []
            by_yr_bars: Counter[int] = Counter()
            by_yr_days: dict[int, set[date]] = {}
            safe_epochs: list[int] = []
            for ep in ts_list:
                dt = datetime.fromtimestamp(ep, tz=VN_TZ)
                if dt.date() >= SEAL_DATE:
                    continue
                safe_epochs.append(ep)
                by_yr_bars[dt.year] += 1
                by_yr_days.setdefault(dt.year, set()).add(dt.date())
            results["dnse_openapi_yearly"].append(
                {
                    "symbol": sym,
                    "type": mtype,
                    "resolution": res,
                    "status_code": resp.status_code,
                    "total_bars_pre_seal": len(safe_epochs),
                    "earliest_ts_vn": _safe_ts_vn(safe_epochs[0]) if safe_epochs else None,
                    "latest_ts_vn": _safe_ts_vn(safe_epochs[-1]) if safe_epochs else None,
                    "by_year": {
                        str(yr): {"bars": by_yr_bars[yr], "days": len(by_yr_days[yr])}
                        for yr in sorted(by_yr_bars)
                    },
                }
            )

        # Compare DNSE /trades historical depth
        for sym, d in [("41I1G5000", date(2026, 5, 15)), ("VN30F2306", date(2023, 5, 15))]:
            t_from, t_to = _epoch_range_vn(d)
            path = f"/price/{sym}/trades"
            headers = client._request_headers("GET", path)
            resp = client._send(
                "GET",
                path,
                headers=headers,
                params={"boardId": "G1", "from": str(t_from), "to": str(t_to), "limit": 10},
            )
            trades = resp.json().get("trades", []) if resp.status_code == 200 else []
            results["dnse_openapi_trades"]["probes"].append(
                {
                    "symbol": sym,
                    "date": d.isoformat(),
                    "status_code": resp.status_code,
                    "trades_returned": len(trades),
                }
            )

    # Entrade public chart-api mirror check
    with httpx.Client(timeout=20.0, headers={"User-Agent": "Mozilla/5.0"}) as hclient:
        for kind, sym, res, d in [
            ("derivative", "VN30F1M", "5", date(2020, 5, 15)),
            ("derivative", "VN30F1M", "5", date(2023, 5, 15)),
            ("derivative", "VN30F1M", "5", date(2026, 5, 15)),
            ("derivative", "41I1G5000", "5", date(2026, 5, 15)),
            ("index", "VN30", "5", date(2023, 5, 15)),
        ]:
            t_from, t_to = _epoch_range_vn(d)
            resp = hclient.get(
                f"{ENTRADE_CHART_URL}/{kind}",
                params={"symbol": sym, "resolution": res, "from": t_from, "to": t_to},
            )
            ts_list = resp.json().get("t", []) if resp.status_code == 200 else []
            results["entrade_chart_api"]["probes"].append(
                {
                    "kind": kind,
                    "symbol": sym,
                    "resolution": res,
                    "date": d.isoformat(),
                    "status_code": resp.status_code,
                    "bars": len(ts_list) if isinstance(ts_list, list) else 0,
                }
            )

    return results


async def async_main() -> int:
    load_dotenv()
    cfg = load_config("config/config.yaml")
    storage = Storage(resolve_dsn(None))

    auth = await ensure_authenticated(cfg, storage)
    try:
        tok_obj = auth.token_manager.token
        token_str = getattr(tok_obj, "access_token", None) or getattr(tok_obj, "accessToken", None)
        if not token_str:
            raise RuntimeError("Failed to obtain SSI access token via ensure_authenticated")

        async with httpx.AsyncClient(timeout=30.0) as client:
            ssi_file_res = await probe_ssi_data_file(client, token_str)
        ssi_ohlc_res = await probe_ssi_fastconnect_ohlc(token_str)
    finally:
        await auth.close()

    dnse_res = probe_dnse_sources()

    payload = {
        "ssi_v3_data_file": ssi_file_res,
        "ssi_v3_ohlc": ssi_ohlc_res,
        "dnse": dnse_res,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_file = OUT_DIR / "probe_results.json"
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved probe results to {out_file}")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(async_main()))
