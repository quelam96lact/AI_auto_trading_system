"""Load VN30F1M historical OHLC bars (5m, 15m, 1H) from DNSE OpenAPI (Dot 259a).

Fetches GET /price/ohlc for VN30F1M (type=DERIVATIVE) over 2018-08-13..2026-09-24
(strictly capped at 2026-09-24), writes atomic gzipped CSVs under data/dnse_ohlc/,
builds sessions.csv with completeness & contract roll flags, and supports --verify.

Note on contract rule:
`scripts.fetch_dnse_vn30f_trades.front_month_symbol` only supports 2026-2028
(year_codes = {2026: 'G', 2027: 'H', 2028: 'I'}). Therefore `resolve_vn30f_contract`
computes expiry = 3rd Thursday of each contract month (via `get_third_thursday`),
shifted to the preceding trading day when the 3rd Thursday is a holiday/non-trading
day, using HNX symbol format `VN30F{YY}{MM}` before KRX (2025-05-05) and
`41I1{Y_CODE}{M_CODE}000` from 2025-05-05 onwards.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import os
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from pathlib import Path
from typing import Any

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

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts._db_common import load_dotenv
from scripts.fetch_dnse_vn30f_trades import create_dnse_client
from scripts.record_vn30f_orderbook import get_third_thursday
from trading.calendar_vn import TZ, is_trading_day

SYMBOL = "VN30F1M"
MARKET_TYPE = "DERIVATIVE"
DEFAULT_FROM_DATE = date(2018, 8, 13)
MAX_ALLOWED_DATE = date(2026, 9, 24)
DEFAULT_OUT_DIR = Path("data/dnse_ohlc")
DEFAULT_BLOCK_DAYS = 180
DEFAULT_REQUEST_SLEEP = 0.2
DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_BACKOFF_BASE = 1.0
KRX_GO_LIVE_DATE = date(2025, 5, 5)

MIN_COMPLETE_5M_BARS = 44
EXPECTED_CONTINUOUS_5M_BARS = 48
MIN_YEARLY_COMPLETE_PCT = 90.0

RESOLUTIONS: tuple[tuple[str, str], ...] = (
    ("5", "5m"),
    ("15", "15m"),
    ("1H", "1h"),
)

_MONTH_CODES: dict[int, str] = {
    1: "1",
    2: "2",
    3: "3",
    4: "4",
    5: "5",
    6: "6",
    7: "7",
    8: "8",
    9: "9",
    10: "A",
    11: "B",
    12: "C",
}
_YEAR_CODES: dict[int, str] = {
    2025: "F",
    2026: "G",
    2027: "H",
    2028: "I",
}


@dataclass(frozen=True)
class OhlcBar:
    """Single OHLCV bar aligned to VN timezone (+07:00) candle start."""

    ts_epoch: int
    ts_iso: str
    session_date: str
    open: float
    high: float
    low: float
    close: float
    volume: int


@dataclass(frozen=True)
class SessionSummary:
    """Per-session completeness and contract-roll metadata."""

    session_date: str
    n_5m: int
    first_5m: str
    last_5m: str
    complete: bool
    contract: str
    is_roll_day: bool


def epoch_to_vn_dt(ts_epoch: int) -> datetime:
    """Convert Unix epoch seconds to VN timezone (+07:00) datetime."""
    return datetime.fromtimestamp(int(ts_epoch), tz=TZ)


def is_continuous_5m_time(t: dt_time) -> bool:
    """Return True if a 5m bar start time belongs to continuous session (09:00-11:30, 13:00-14:30)."""
    return (dt_time(9, 0) <= t < dt_time(11, 30)) or (
        dt_time(13, 0) <= t < dt_time(14, 30)
    )


def validate_date_range(from_date: date, to_date: date) -> None:
    """Reject invalid ranges or any date > MAX_ALLOWED_DATE (2026-09-24)."""
    if from_date > MAX_ALLOWED_DATE or to_date > MAX_ALLOWED_DATE:
        raise ValueError(
            f"Từ chối nạp dữ liệu sau mốc niêm phong {MAX_ALLOWED_DATE.isoformat()}: "
            f"from={from_date.isoformat()}, to={to_date.isoformat()}"
        )
    if from_date > to_date:
        raise ValueError(
            f"--from ({from_date.isoformat()}) lớn hơn --to ({to_date.isoformat()})"
        )


def _format_contract_code(year: int, month: int, as_of: date) -> str:
    if as_of < KRX_GO_LIVE_DATE:
        return f"VN30F{year % 100:02d}{month:02d}"
    y_code = _YEAR_CODES.get(year)
    if y_code is None:
        raise ValueError(f"Không có mã năm KRX cho năm {year}")
    return f"41I1{y_code}{_MONTH_CODES[month]}000"


def contract_last_trading_date(
    year: int,
    month: int,
    *,
    trading_days: set[date] | None = None,
    holidays: set[date] | frozenset[date] = frozenset(),
) -> date:
    """Return expiry date (3rd Thursday of month, shifted to prior trading day if holiday)."""
    nominal = get_third_thursday(year, month)
    if trading_days is not None:
        candidates = [d for d in trading_days if d <= nominal]
        if candidates:
            return max(candidates)
    cur = nominal
    while not is_trading_day(cur, holidays):
        cur -= timedelta(days=1)
    return cur


def resolve_vn30f_contract_ym(
    d: date,
    *,
    trading_days: set[date] | None = None,
    holidays: set[date] | frozenset[date] = frozenset(),
) -> tuple[int, int, str]:
    """Resolve (expiry_year, expiry_month, contract_code) at date d via 3rd-Thursday rule."""
    year = d.year
    month = d.month
    for _ in range(3):
        expiry = contract_last_trading_date(
            year,
            month,
            trading_days=trading_days,
            holidays=holidays,
        )
        if d <= expiry:
            return year, month, _format_contract_code(year, month, d)
        if month == 12:
            year += 1
            month = 1
        else:
            month += 1
    raise ValueError(f"Không xác định được hợp đồng VN30F cho ngày {d.isoformat()}")


def resolve_vn30f_contract(
    d: date,
    *,
    trading_days: set[date] | None = None,
    holidays: set[date] | frozenset[date] = frozenset(),
) -> str:
    """Resolve active VN30F front-month contract at date d using 3rd-Thursday expiry rule."""
    _, _, code = resolve_vn30f_contract_ym(
        d,
        trading_days=trading_days,
        holidays=holidays,
    )
    return code


def _request_ohlc_with_retry(
    client: Any,
    params: dict[str, Any],
    *,
    sleep_fn: Callable[[float], Any] = time.sleep,
    request_sleep: float = DEFAULT_REQUEST_SLEEP,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    backoff_base: float = DEFAULT_BACKOFF_BASE,
) -> dict[str, Any]:
    """Call GET /price/ohlc with pacing and exponential backoff retry on 429/5xx."""
    path = "/price/ohlc"
    last_error = ""
    for attempt in range(1, max_attempts + 1):
        if request_sleep > 0:
            sleep_fn(request_sleep)
        headers = client._request_headers("GET", path)
        resp = client._send("GET", path, headers=headers, params=params)
        status = int(resp.status_code)
        if 200 <= status < 300:
            payload = resp.json()
            if not isinstance(payload, dict):
                raise RuntimeError(f"DNSE /price/ohlc trả về kiểu không hợp lệ: {type(payload)}")
            return payload

        last_error = f"HTTP {status}: {str(getattr(resp, 'text', ''))[:200]}"
        if status == 429 or status >= 500:
            if attempt < max_attempts:
                delay = backoff_base * (2 ** (attempt - 1))
                retry_after = getattr(resp, "headers", {}).get("retry-after")
                if retry_after is not None:
                    try:
                        delay = max(delay, float(retry_after))
                    except (TypeError, ValueError):
                        pass
                sleep_fn(delay)
                continue
            raise RuntimeError(
                f"DNSE /price/ohlc thất bại sau {max_attempts} lần thử "
                f"(params={params}): {last_error}"
            )
        raise RuntimeError(f"DNSE /price/ohlc lỗi không thể retry (params={params}): {last_error}")

    raise RuntimeError(f"DNSE /price/ohlc thất bại (params={params}): {last_error}")


def _extract_bars_from_payload(payload: dict[str, Any]) -> list[OhlcBar]:
    t_arr = payload.get("t") or []
    o_arr = payload.get("o") or []
    h_arr = payload.get("h") or []
    l_arr = payload.get("l") or []
    c_arr = payload.get("c") or []
    v_arr = payload.get("v") or []
    n = len(t_arr)
    if not (len(o_arr) == len(h_arr) == len(l_arr) == len(c_arr) == len(v_arr) == n):
        raise ValueError("Độ dài mảng t/o/h/l/c/v từ DNSE /price/ohlc không khớp nhau")

    bars: list[OhlcBar] = []
    for idx in range(n):
        ep = int(t_arr[idx])
        dt = epoch_to_vn_dt(ep)
        if dt.date() > MAX_ALLOWED_DATE:
            continue
        bars.append(
            OhlcBar(
                ts_epoch=ep,
                ts_iso=dt.isoformat(),
                session_date=dt.date().isoformat(),
                open=float(o_arr[idx]),
                high=float(h_arr[idx]),
                low=float(l_arr[idx]),
                close=float(c_arr[idx]),
                volume=int(float(v_arr[idx] or 0)),
            )
        )
    return bars


def fetch_ohlc_range(
    client: Any,
    symbol: str,
    resolution: str,
    from_date: date,
    to_date: date,
    *,
    block_days: int = DEFAULT_BLOCK_DAYS,
    sleep_fn: Callable[[float], Any] = time.sleep,
    request_sleep: float = DEFAULT_REQUEST_SLEEP,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    backoff_base: float = DEFAULT_BACKOFF_BASE,
) -> list[OhlcBar]:
    """Fetch OHLC bars across [from_date, to_date] in date blocks with nextTime pagination."""
    validate_date_range(from_date, to_date)
    if block_days <= 0:
        raise ValueError(f"block_days phải > 0, nhận {block_days}")

    bars_by_ts: dict[int, OhlcBar] = {}
    cur_block_start = from_date
    while cur_block_start <= to_date:
        cur_block_end = min(cur_block_start + timedelta(days=block_days - 1), to_date)
        cur_from = int(datetime.combine(cur_block_start, dt_time(0, 0, 0), tzinfo=TZ).timestamp())
        block_to = int(datetime.combine(cur_block_end, dt_time(23, 59, 59), tzinfo=TZ).timestamp())

        while cur_from <= block_to:
            params = {
                "symbol": symbol,
                "type": MARKET_TYPE,
                "resolution": resolution,
                "from": cur_from,
                "to": block_to,
            }
            payload = _request_ohlc_with_retry(
                client,
                params,
                sleep_fn=sleep_fn,
                request_sleep=request_sleep,
                max_attempts=max_attempts,
                backoff_base=backoff_base,
            )
            for bar in _extract_bars_from_payload(payload):
                bars_by_ts[bar.ts_epoch] = bar

            next_time = int(payload.get("nextTime") or 0)
            if next_time <= 0 or next_time > block_to or next_time <= cur_from:
                break
            cur_from = next_time

        cur_block_start = cur_block_end + timedelta(days=1)

    return [bars_by_ts[ep] for ep in sorted(bars_by_ts)]


def build_sessions_summary(
    bars_5m: Sequence[OhlcBar],
    *,
    holidays: set[date] | frozenset[date] = frozenset(),
    use_observed_trading_days: bool = True,
) -> list[SessionSummary]:
    """Compute per-session completeness and contract-roll metadata from 5m bars."""
    by_day: dict[str, list[datetime]] = defaultdict(list)
    for bar in bars_5m:
        by_day[bar.session_date].append(epoch_to_vn_dt(bar.ts_epoch))

    observed_days = (
        {date.fromisoformat(ds) for ds in by_day} if use_observed_trading_days else None
    )

    summaries: list[SessionSummary] = []
    prev_valid_ym: tuple[int, int] | None = None

    for ds in sorted(by_day):
        dts = sorted(by_day[ds])
        times = [dt.time() for dt in dts]
        time_set = set(times)
        n_cont = sum(1 for t in times if is_continuous_5m_time(t))
        has_open = dt_time(9, 0) in time_set
        has_close_cont = dt_time(14, 25) in time_set
        complete = has_open and has_close_cont and n_cont >= MIN_COMPLETE_5M_BARS

        d_obj = date.fromisoformat(ds)
        exp_year, exp_month, contract = resolve_vn30f_contract_ym(
            d_obj,
            trading_days=observed_days,
            holidays=holidays,
        )
        contract_ym = (exp_year, exp_month)

        is_roll_day = False
        if complete:
            if prev_valid_ym is not None and contract_ym != prev_valid_ym:
                is_roll_day = True
            prev_valid_ym = contract_ym

        summaries.append(
            SessionSummary(
                session_date=ds,
                n_5m=n_cont,
                first_5m=times[0].strftime("%H:%M"),
                last_5m=times[-1].strftime("%H:%M"),
                complete=complete,
                contract=contract,
                is_roll_day=is_roll_day,
            )
        )

    return summaries


def write_bars_csv_gz(path: Path, bars: Sequence[OhlcBar]) -> None:
    """Atomically write deduplicated OHLC bars to a .csv.gz file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp")
    try:
        with gzip.open(tmp_path, "wt", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["ts", "open", "high", "low", "close", "volume", "session_date"])
            for b in bars:
                writer.writerow(
                    [b.ts_iso, b.open, b.high, b.low, b.close, b.volume, b.session_date]
                )
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def write_sessions_csv(path: Path, sessions: Sequence[SessionSummary]) -> None:
    """Atomically write per-session completeness and roll table to sessions.csv."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp")
    try:
        with tmp_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                ["session_date", "n_5m", "first_5m", "last_5m", "complete", "contract", "is_roll_day"]
            )
            for s in sessions:
                writer.writerow(
                    [
                        s.session_date,
                        s.n_5m,
                        s.first_5m,
                        s.last_5m,
                        str(s.complete).lower(),
                        s.contract,
                        str(s.is_roll_day).lower(),
                    ]
                )
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def verify_output_dir(out_dir: Path | str) -> int:
    """Verify saved DNSE OHLC files and print yearly completeness table (no prices)."""
    base = Path(out_dir)
    sessions_path = base / "sessions.csv"
    if not sessions_path.is_file():
        print(f"[VERIFY] Không tìm thấy {sessions_path}", file=sys.stderr)
        return 1

    for _, suffix in RESOLUTIONS:
        fpath = base / f"{SYMBOL}_{suffix}.csv.gz"
        if not fpath.is_file():
            print(f"[VERIFY] Thiếu file dữ liệu {fpath}", file=sys.stderr)
            return 1
        with gzip.open(fpath, "rt", encoding="utf-8", newline="") as f:
            row_count = sum(1 for _ in f) - 1
        print(f"[VERIFY] {fpath.name}: {row_count} nến")

    rows: list[SessionSummary] = []
    with sessions_path.open("r", encoding="utf-8", newline="") as f:
        for raw in csv.DictReader(f):
            rows.append(
                SessionSummary(
                    session_date=raw["session_date"],
                    n_5m=int(raw["n_5m"]),
                    first_5m=raw["first_5m"],
                    last_5m=raw["last_5m"],
                    complete=raw["complete"].strip().lower() == "true",
                    contract=raw["contract"],
                    is_roll_day=raw["is_roll_day"].strip().lower() == "true",
                )
            )

    if not rows:
        print("[VERIFY] sessions.csv rỗng", file=sys.stderr)
        return 1

    by_year: dict[str, list[SessionSummary]] = defaultdict(list)
    for r in rows:
        by_year[r.session_date[:4]].append(r)

    print("\n=== BẢNG KIỂM ĐỘ ĐẦY ĐỦ VN30F1M 5m THEO NĂM ===")
    print(f"{'Năm':<6} | {'Số phiên':>9} | {'Complete':>9} | {'Tỉ lệ':>8} | {'Ngày roll':>9}")
    print("-" * 53)

    has_low_year = False
    tot_sessions = 0
    tot_complete = 0
    tot_rolls = 0
    for yr in sorted(by_year):
        yr_rows = by_year[yr]
        n_sess = len(yr_rows)
        n_comp = sum(1 for r in yr_rows if r.complete)
        n_roll = sum(1 for r in yr_rows if r.is_roll_day)
        pct = (n_comp / n_sess * 100.0) if n_sess else 0.0
        if pct < MIN_YEARLY_COMPLETE_PCT:
            has_low_year = True
        tot_sessions += n_sess
        tot_complete += n_comp
        tot_rolls += n_roll
        print(f"{yr:<6} | {n_sess:>9} | {n_comp:>9} | {pct:>7.2f}% | {n_roll:>9}")

    tot_pct = (tot_complete / tot_sessions * 100.0) if tot_sessions else 0.0
    print("-" * 53)
    print(f"{'Tổng':<6} | {tot_sessions:>9} | {tot_complete:>9} | {tot_pct:>7.2f}% | {tot_rolls:>9}")

    worst = sorted(rows, key=lambda r: (r.n_5m, r.session_date))[:5]
    print("\n=== 5 PHIÊN THIẾU NHIỀU NẾN 5m NHẤT ===")
    print(f"{'Ngày':<12} | {'n_5m':>4} | {'first':>5} | {'last':>5} | {'complete':<8} | {'contract':<10}")
    print("-" * 58)
    for w in worst:
        print(
            f"{w.session_date:<12} | {w.n_5m:>4} | {w.first_5m:>5} | {w.last_5m:>5} | "
            f"{str(w.complete).lower():<8} | {w.contract:<10}"
        )

    return 1 if has_low_year else 0


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Nạp nến VN30F1M (5m, 15m, 1H) từ DNSE OpenAPI GET /price/ohlc (Đợt 259a)"
    )
    parser.add_argument(
        "--from",
        dest="from_date",
        default=DEFAULT_FROM_DATE.isoformat(),
        help=f"Ngày bắt đầu YYYY-MM-DD (mặc định: {DEFAULT_FROM_DATE.isoformat()})",
    )
    parser.add_argument(
        "--to",
        dest="to_date",
        default=MAX_ALLOWED_DATE.isoformat(),
        help=f"Ngày kết thúc YYYY-MM-DD (tối đa cứng: {MAX_ALLOWED_DATE.isoformat()})",
    )
    parser.add_argument(
        "--out",
        default=str(DEFAULT_OUT_DIR),
        help=f"Thư mục đầu ra (mặc định: {DEFAULT_OUT_DIR.as_posix()})",
    )
    parser.add_argument(
        "--block-days",
        type=int,
        default=DEFAULT_BLOCK_DAYS,
        help=f"Số ngày mỗi khối truy vấn (mặc định: {DEFAULT_BLOCK_DAYS})",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Chỉ kiểm tra các file đã nạp trong --out (không gọi mạng)",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    client_factory: Callable[[str, str], Any] | None = None,
    sleep_fn: Callable[[float], Any] = time.sleep,
) -> int:
    """CLI entrypoint for loading and verifying VN30F1M DNSE OHLC bars."""
    args = build_parser().parse_args(argv)
    out_dir = Path(args.out)

    if args.verify:
        return verify_output_dir(out_dir)

    from_date = date.fromisoformat(args.from_date)
    to_date = date.fromisoformat(args.to_date)
    try:
        validate_date_range(from_date, to_date)
    except ValueError as exc:
        print(f"[LỖI NIÊM PHONG] {exc}", file=sys.stderr)
        return 2

    load_dotenv()
    api_key = os.environ.get("PRODUCT_DNSE_API_Key", "")
    api_secret = os.environ.get("PRODUCT_DNSE_API_Secret", "")
    factory = client_factory or create_dnse_client

    bars_5m: list[OhlcBar] = []
    with factory(api_key, api_secret) as client:
        for res_api, res_suffix in RESOLUTIONS:
            bars = fetch_ohlc_range(
                client,
                SYMBOL,
                res_api,
                from_date,
                to_date,
                block_days=args.block_days,
                sleep_fn=sleep_fn,
            )
            out_file = out_dir / f"{SYMBOL}_{res_suffix}.csv.gz"
            write_bars_csv_gz(out_file, bars)
            print(f"[{res_suffix}] Đã ghi {len(bars)} nến -> {out_file}")
            if res_suffix == "5m":
                bars_5m = bars

    sessions = build_sessions_summary(bars_5m)
    sessions_file = out_dir / "sessions.csv"
    write_sessions_csv(sessions_file, sessions)
    print(f"[sessions] Đã ghi {len(sessions)} phiên -> {sessions_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
