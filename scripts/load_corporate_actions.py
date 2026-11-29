"""Loader & parser for SSI corporate actions (/api/v3/data/corporateActions).

Fetches 5-calendar-day windows [d, d+4] across the market, saves each window's
raw JSON atomically under data/corporate_actions/raw/<from>_<to>.json (resumable),
and parses cash dividends into cash_dividends.csv plus all raw events into
all_events.csv.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import inspect
import json
import os
import re
import sys
import time
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

API_URL = "https://api.ssi.com.vn/api/v3/data/corporateActions"
DEFAULT_START_DATE = "2016/01/01"
DEFAULT_MIN_INTERVAL = 60.0
DEFAULT_PAGE_SIZE = 100
VALID_PAGE_SIZES = (10, 20, 50, 100)
WINDOW_SPAN_DAYS = 5  # [d, d+4] inclusive
MAX_429_RETRIES = 5
PAR_VALUE_VND = 10_000.0
DEFAULT_OUT_DIR = Path("data/corporate_actions")
DEFAULT_CONFIG_PATH = Path("config/config.yaml")
VN_TZ = timezone(timedelta(hours=7))

_DIVIDEND_KEYWORD_RE = re.compile(r"(?:cổ\s*tức|cố\s*tức|lợi\s*tức)", re.IGNORECASE)
_ISSUE_FORBIDDEN_RE = re.compile(r"phát\s*hành", re.IGNORECASE)
_NON_CASH_RE = re.compile(
    r"(?:quyền\s*mua|chào\s*bán|bằng\s*cổ\s*phiếu|"
    r"cổ\s*phiếu\s*thưởng|thưởng\s*cổ\s*phiếu|trái\s*phiếu|"
    r"đại\s*hội|đhđcđ|lấy\s*ý\s*kiến|hoán\s*đổi|chuyển\s*đổi|"
    r"tách\s*cổ\s*phiếu|gộp\s*cổ\s*phiếu|giá\s*mua)",
    re.IGNORECASE,
)
_CASH_HINT_RE = re.compile(r"(?:bằng\s*tiền|tiền\s*mặt)", re.IGNORECASE)
_TIEN_RE = re.compile(r"tiền", re.IGNORECASE)
_VND_PER_SHARE_RE = re.compile(
    r"(\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)\s*"
    r"(?:vnđ|vnd|đồng|đ)\s*/\s*(?:cp|cổ\s*phiếu)\b",
    re.IGNORECASE,
)
_CASH_VND_NO_CP_RE = re.compile(
    r"(?:bằng\s*tiền(?:\s*mặt)?|tiền\s*mặt)\D{0,25}?"
    r"(\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)\s*(?:vnđ|vnd|đồng|đ)\b",
    re.IGNORECASE,
)
_CASH_NO_UNIT_CP_RE = re.compile(
    r"(?:bằng\s*tiền(?:\s*mặt)?|tiền\s*mặt)[^%]*?(?<![\d.,])"
    r"(\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)\s*/\s*(?:cp|cổ\s*phiếu)\b",
    re.IGNORECASE,
)
_CASH_PCT_RE = re.compile(
    r"(?:bằng\s*tiền(?:\s*mặt)?|tiền\s*mặt)[^%]*?(\d+(?:[.,]\d+)?)\s*%"
    r"|(\d+(?:[.,]\d+)?)\s*%\s*(?:bằng\s*tiền(?:\s*mặt)?|tiền\s*mặt)",
    re.IGNORECASE,
)
_TRANCHE_DOT_RE = re.compile(r"đợt\s*(\d+)", re.IGNORECASE)
_TRANCHE_FULL_YEAR_RE = re.compile(r"cả\s*năm", re.IGNORECASE)
_FISCAL_YEAR_RE = re.compile(r"(?<!\d)(20\d{2})(?!\d)")


class CorporateActionsFetchError(RuntimeError):
    """Raised when fetching a corporateActions window fails permanently."""


def default_end_date_vn(now: datetime | None = None) -> date:
    """Return yesterday in Vietnam timezone (UTC+7)."""
    cur = now.astimezone(VN_TZ) if now is not None else datetime.now(VN_TZ)
    return cur.date() - timedelta(days=1)


def parse_cli_date(raw: str) -> date:
    """Parse YYYY/MM/DD or YYYY-MM-DD into a date."""
    s = raw.strip()
    for fmt in ("%Y/%m/%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Invalid date {raw!r}; expected YYYY/MM/DD or YYYY-MM-DD")


def normalize_date_iso(raw: Any) -> str:
    """Normalize SSI date strings (DD/MM/YYYY, YYYY/MM/DD, YYYY-MM-DD) to ISO."""
    if raw is None:
        return ""
    s = str(raw).strip()
    if not s:
        return ""
    head10 = s[:10]
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(head10, fmt).date().isoformat()
        except ValueError:
            continue
    return s


def build_date_windows(start_date: date, end_date: date) -> list[tuple[date, date]]:
    """Split [start_date, end_date] into contiguous non-overlapping <=5-day windows."""
    if start_date > end_date:
        raise ValueError(f"start_date {start_date} > end_date {end_date}")
    windows: list[tuple[date, date]] = []
    cur = start_date
    while cur <= end_date:
        w_end = min(cur + timedelta(days=WINDOW_SPAN_DAYS - 1), end_date)
        windows.append((cur, w_end))
        cur = w_end + timedelta(days=1)
    return windows


def window_filename(w_start: date, w_end: date) -> str:
    """Return canonical filename <from>_<to>.json for a date window."""
    return f"{w_start:%Y%m%d}_{w_end:%Y%m%d}.json"


def _parse_vn_number(raw_num: str, *, allow_thousands_dot: bool = True) -> float | None:
    """Parse Vietnamese/English numeric strings per real SSI corporateActions rules.

    - Dots in 3-digit groups ('1.000', '1.000.000') are thousands separators.
    - Multiple comma groups ('1,000,000') are thousands separators.
    - A single comma 3-digit group ('\\d{1,3},\\d{3}') is thousands ONLY when its
      last two digits are '00' ('1,000' -> 1000, '4,500' -> 4500); otherwise it
      is decimal ('738,503' -> 738.503, '349,799' -> 349.799).
    """
    s = raw_num.strip()
    if not s:
        return None
    if allow_thousands_dot and re.fullmatch(r"\d{1,3}(?:\.\d{3})+", s):
        s = s.replace(".", "")
    elif allow_thousands_dot and re.fullmatch(r"\d{1,3}(?:,\d{3}){2,}", s):
        s = s.replace(",", "")
    elif allow_thousands_dot and re.fullmatch(r"\d{1,3},\d{3}", s):
        s = s.replace(",", "") if s.endswith("00") else s.replace(",", ".")
    else:
        s = s.replace(",", ".")
    try:
        val = float(s)
    except ValueError:
        return None
    return val if val > 0.0 else None


def extract_dividend_period(title: str | None) -> tuple[str, str]:
    """Extract (tranche, fiscal_year) from eventTitle for cash-dividend deduplication.

    - tranche: number after 'đợt' ('1', '2', ...), 'cả năm' if present, else ''.
    - fiscal_year: first 20xx year in title, else ''.
    """
    if not title:
        return ("", "")
    text = title.strip()
    m_dot = _TRANCHE_DOT_RE.search(text)
    if m_dot:
        tranche = str(int(m_dot.group(1)))
    elif _TRANCHE_FULL_YEAR_RE.search(text):
        tranche = "cả năm"
    else:
        tranche = ""

    m_yr = _FISCAL_YEAR_RE.search(text)
    fiscal_year = m_yr.group(1) if m_yr else ""
    return (tranche, fiscal_year)


def parse_cash_dividend_vnd(title: str | None) -> float | None:
    """Extract cash dividend amount in VND/share from SSI corporateAction eventTitle.

    Requires 'cổ tức' / 'cố tức' / 'lợi tức' and rejects any 'phát hành'.
    Supports:
    - "bằng tiền 1.000 VND/CP", "1500 VND/CP", "1.500 đồng/CP", "1.500đ/CP"
    - "bằng tiền 150/CP" (unitless /CP after "bằng tiền")
    - Percentage cash dividends: "bằng tiền, tỷ lệ 15%" -> 1500.0 (par value 10,000)

    Returns None for share issuances, stock dividends, bonus shares, rights issues, etc.
    """
    if not title:
        return None
    text = title.strip()
    if not text:
        return None

    if not _DIVIDEND_KEYWORD_RE.search(text):
        return None
    if _ISSUE_FORBIDDEN_RE.search(text):
        return None

    has_cash_hint = bool(_CASH_HINT_RE.search(text))
    if _NON_CASH_RE.search(text) and not has_cash_hint:
        return None

    m = _VND_PER_SHARE_RE.search(text)
    if m:
        return _parse_vn_number(m.group(1), allow_thousands_dot=True)

    m = _CASH_VND_NO_CP_RE.search(text)
    if m:
        return _parse_vn_number(m.group(1), allow_thousands_dot=True)

    m = _CASH_NO_UNIT_CP_RE.search(text)
    if m:
        return _parse_vn_number(m.group(1), allow_thousands_dot=True)

    m = _CASH_PCT_RE.search(text)
    if m:
        raw_pct = m.group(1) or m.group(2)
        pct = _parse_vn_number(raw_pct, allow_thousands_dot=False)
        if pct is not None:
            return pct * (PAR_VALUE_VND / 100.0)

    return None


def atomic_write_text(path: Path, content: str) -> None:
    """Write text atomically via a sibling temp file and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp")
    tmp_path.write_text(content, encoding="utf-8")
    os.replace(tmp_path, path)


async def _maybe_await(res: Any) -> Any:
    if inspect.isawaitable(res):
        return await res
    return res


class _RequestPacer:
    """Ensures at least min_interval seconds between consecutive HTTP requests."""

    def __init__(
        self,
        min_interval: float,
        sleep_fn: Callable[[float], Any],
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self._min_interval = max(0.0, float(min_interval))
        self._sleep_fn = sleep_fn
        self._clock_fn = clock_fn
        self._last_request_at: float | None = None

    async def wait_before_request(self, *, skip_wait: bool = False) -> None:
        if (
            not skip_wait
            and self._last_request_at is not None
            and self._min_interval > 0.0
        ):
            elapsed = self._clock_fn() - self._last_request_at
            rem = self._min_interval - elapsed
            if rem > 0.0:
                await _maybe_await(self._sleep_fn(rem))
        self._last_request_at = self._clock_fn()

    async def backoff_sleep(self, seconds: float) -> None:
        if seconds > 0.0:
            await _maybe_await(self._sleep_fn(seconds))
        self._last_request_at = self._clock_fn()


async def fetch_window(
    w_start: date,
    w_end: date,
    access_token: str,
    http_get: Callable[[str, dict[str, Any], dict[str, str]], Awaitable[Any] | Any],
    pacer: _RequestPacer,
    *,
    min_interval: float = DEFAULT_MIN_INTERVAL,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    """Fetch all pages for one [w_start, w_end] window, handling 204 and 429 retries."""
    if page_size not in VALID_PAGE_SIZES:
        raise ValueError(f"page_size must be in {VALID_PAGE_SIZES}, got {page_size}")

    from_str = w_start.strftime("%Y/%m/%d")
    to_str = w_end.strftime("%Y/%m/%d")
    headers = {"Authorization": f"Bearer {access_token}"}

    all_rows: list[dict[str, Any]] = []
    page_index = 1
    pages_count = 0
    items_count = 0
    last_status = 200

    while True:
        params = {
            "from": from_str,
            "to": to_str,
            "pageIndex": page_index,
            "pageSize": page_size,
        }

        resp = None
        after_backoff = False
        for retry in range(MAX_429_RETRIES + 1):
            await pacer.wait_before_request(skip_wait=after_backoff)
            after_backoff = False
            resp = await _maybe_await(http_get(API_URL, params, headers))
            status = int(resp.status_code)

            if status == 429:
                attempt_num = retry + 1
                if attempt_num > MAX_429_RETRIES:
                    raise CorporateActionsFetchError(
                        f"Window {from_str}..{to_str} page {page_index} "
                        f"exhausted {MAX_429_RETRIES} retries on HTTP 429"
                    )
                wait_sec = min_interval * attempt_num
                await pacer.backoff_sleep(wait_sec)
                after_backoff = True
                continue

            if status not in (200, 204):
                raise CorporateActionsFetchError(
                    f"Window {from_str}..{to_str} page {page_index} "
                    f"failed with HTTP {status}"
                )
            break

        assert resp is not None
        last_status = int(resp.status_code)
        if last_status == 204:
            break

        payload = resp.json()
        page_rows = payload.get("data") or payload.get("Data") or []
        if not isinstance(page_rows, list):
            raise CorporateActionsFetchError(
                f"Window {from_str}..{to_str} page {page_index} returned invalid data type"
            )

        all_rows.extend(page_rows)
        raw_pages = payload.get("pagesCount", payload.get("PagesCount"))
        raw_items = payload.get("itemsCount", payload.get("ItemsCount"))
        if raw_pages is not None:
            pages_count = int(raw_pages)
        if raw_items is not None:
            items_count = int(raw_items)

        if not page_rows:
            break
        if pages_count > 0:
            if page_index >= pages_count:
                break
        elif len(page_rows) < page_size:
            break

        page_index += 1

    return {
        "from": from_str,
        "to": to_str,
        "status_code": last_status if not all_rows else 200,
        "pageSize": page_size,
        "pagesCount": pages_count,
        "itemsCount": items_count or len(all_rows),
        "data": all_rows,
    }


async def download_corporate_actions(
    *,
    start_date: date,
    end_date: date,
    out_dir: Path = DEFAULT_OUT_DIR,
    min_interval: float = DEFAULT_MIN_INTERVAL,
    page_size: int = DEFAULT_PAGE_SIZE,
    access_token: str | None = None,
    http_get: (
        Callable[[str, dict[str, Any], dict[str, str]], Awaitable[Any] | Any] | None
    ) = None,
    sleep_fn: Callable[[float], Any] = asyncio.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
    config_path: Path = DEFAULT_CONFIG_PATH,
    dsn_override: str | None = None,
) -> dict[str, int]:
    """Download all missing 5-day windows into out_dir/raw/."""
    windows = build_date_windows(start_date, end_date)
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    pending = [
        (ws, we, raw_dir / window_filename(ws, we))
        for ws, we in windows
        if not (raw_dir / window_filename(ws, we)).exists()
    ]
    skipped = len(windows) - len(pending)
    if not pending:
        return {"total_windows": len(windows), "fetched": 0, "skipped": skipped}

    auth_to_close = None
    client_to_close: httpx.AsyncClient | None = None
    try:
        token_str = access_token
        if token_str is None:
            try:
                from scripts._db_common import load_dotenv, resolve_dsn
            except ModuleNotFoundError:
                from _db_common import load_dotenv, resolve_dsn
            from trading.collector.ssi_auth import ensure_authenticated
            from trading.config import load_config
            from trading.storage.db import Storage

            load_dotenv()
            cfg = load_config(str(config_path))
            storage = Storage(resolve_dsn(dsn_override))
            auth_to_close = await ensure_authenticated(cfg, storage)
            tok = auth_to_close.token_manager.token
            token_str = getattr(tok, "access_token", None) or getattr(
                tok, "accessToken", None
            )
            if not token_str:
                raise CorporateActionsFetchError(
                    "Unable to obtain SSI access token from ensure_authenticated"
                )

        if http_get is None:
            client_to_close = httpx.AsyncClient(timeout=30.0)

            async def _default_get(
                url: str,
                params: dict[str, Any],
                headers: dict[str, str],
            ) -> httpx.Response:
                return await client_to_close.get(url, params=params, headers=headers)

            getter: Callable[[str, dict[str, Any], dict[str, str]], Any] = _default_get
        else:
            getter = http_get

        pacer = _RequestPacer(
            min_interval=min_interval,
            sleep_fn=sleep_fn,
            clock_fn=clock_fn,
        )
        fetched = 0
        for ws, we, target_path in pending:
            window_payload = await fetch_window(
                ws,
                we,
                token_str,
                getter,
                pacer,
                min_interval=min_interval,
                page_size=page_size,
            )
            atomic_write_text(
                target_path,
                json.dumps(window_payload, ensure_ascii=False, indent=2),
            )
            fetched += 1
        return {"total_windows": len(windows), "fetched": fetched, "skipped": skipped}
    finally:
        if client_to_close is not None:
            await client_to_close.aclose()
        if auth_to_close is not None:
            await auth_to_close.close()


def _format_vnd(val: float) -> str:
    return f"{val:.4f}".rstrip("0").rstrip(".")


def parse_raw_directory(out_dir: Path = DEFAULT_OUT_DIR) -> dict[str, int]:
    """Parse all raw JSON files under out_dir/raw/ into cash_dividends.csv and all_events.csv."""
    raw_dir = out_dir / "raw"
    raw_files = sorted(raw_dir.glob("*.json")) if raw_dir.exists() else []

    all_rows: list[list[str]] = []
    cash_rows: list[list[str]] = []
    seen_cash: set[tuple[str, str, float, str, str]] = set()
    total_raw_events = 0
    duplicates_dropped = 0
    missing_exright_count = 0
    tien_unparsed_count = 0

    for fp in raw_files:
        payload = json.loads(fp.read_text(encoding="utf-8"))
        items = payload.get("data") or []
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            total_raw_events += 1
            sym = str(item.get("symbol") or "").strip().upper()
            title = str(item.get("eventTitle") or "").strip()
            ex_raw = str(item.get("exrightDate") or "").strip()
            rec_raw = str(item.get("recordDate") or "").strip()
            iss_raw = str(item.get("issueDate") or "").strip()
            exch = str(item.get("exchange") or "").strip().upper()
            ratio = "" if item.get("ratio") is None else str(item.get("ratio")).strip()

            all_rows.append([sym, title, ex_raw, rec_raw, iss_raw, exch, ratio])

            vnd = parse_cash_dividend_vnd(title)
            if vnd is None:
                if _TIEN_RE.search(title):
                    tien_unparsed_count += 1
                continue

            ex_iso = normalize_date_iso(ex_raw)
            if not ex_iso:
                missing_exright_count += 1
                continue

            tranche, fiscal_year = extract_dividend_period(title)
            dedup_key = (sym, ex_iso, round(vnd, 6), tranche, fiscal_year)
            if dedup_key in seen_cash:
                duplicates_dropped += 1
                continue
            seen_cash.add(dedup_key)

            cash_rows.append(
                [
                    sym,
                    ex_iso,
                    normalize_date_iso(rec_raw),
                    normalize_date_iso(iss_raw),
                    exch,
                    _format_vnd(vnd),
                    title,
                ]
            )

    cash_rows.sort(key=lambda r: (r[1], r[0], float(r[5]), r[6]))

    out_dir.mkdir(parents=True, exist_ok=True)
    _write_csv_atomic(
        out_dir / "cash_dividends.csv",
        [
            "symbol",
            "exright_date",
            "record_date",
            "issue_date",
            "exchange",
            "vnd_per_share",
            "event_title",
        ],
        cash_rows,
    )
    _write_csv_atomic(
        out_dir / "all_events.csv",
        [
            "symbol",
            "eventTitle",
            "exrightDate",
            "recordDate",
            "issueDate",
            "exchange",
            "ratio",
        ],
        all_rows,
    )

    print(
        f"Parsed {len(raw_files)} raw files: {total_raw_events} events -> "
        f"{len(cash_rows)} unique cash dividends "
        f"(dropped {duplicates_dropped} duplicates; "
        f"skipped {missing_exright_count} with empty exright_date; "
        f"lines containing 'tiền' parsed as None: {tien_unparsed_count})."
    )
    return {
        "raw_files": len(raw_files),
        "total_raw_events": total_raw_events,
        "cash_dividends": len(cash_rows),
        "duplicates_dropped": duplicates_dropped,
        "missing_exright_date": missing_exright_count,
        "tien_unparsed": tien_unparsed_count,
    }


def _write_csv_atomic(path: Path, header: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp")
    with open(tmp_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)
    os.replace(tmp_path, path)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Load and parse SSI corporateActions (cash dividends & all events)."
    )
    parser.add_argument(
        "--start",
        default=DEFAULT_START_DATE,
        help="Start date YYYY/MM/DD (default: 2016/01/01).",
    )
    parser.add_argument(
        "--end",
        default=None,
        help="End date YYYY/MM/DD (default: yesterday in Vietnam timezone UTC+7).",
    )
    parser.add_argument(
        "--min-interval",
        type=float,
        default=DEFAULT_MIN_INTERVAL,
        help="Minimum seconds between consecutive HTTP requests (default: 60).",
    )
    parser.add_argument(
        "--page-size",
        type=int,
        choices=list(VALID_PAGE_SIZES),
        default=DEFAULT_PAGE_SIZE,
        help="SSI corporateActions pageSize in {10, 20, 50, 100} (default: 100).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help="Output directory (default: data/corporate_actions).",
    )
    parser.add_argument(
        "--parse-only",
        action="store_true",
        help="Skip API calls; only parse existing raw/*.json files.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help="Path to config.yaml for SSI auth (default: config/config.yaml).",
    )
    parser.add_argument(
        "--dsn",
        default=None,
        help="Optional Postgres DSN override for loading SSI token.",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if not args.parse_only:
        start_d = parse_cli_date(args.start)
        end_d = parse_cli_date(args.end) if args.end else default_end_date_vn()
        try:
            fetch_summary = asyncio.run(
                download_corporate_actions(
                    start_date=start_d,
                    end_date=end_d,
                    out_dir=args.out_dir,
                    min_interval=args.min_interval,
                    page_size=args.page_size,
                    config_path=args.config,
                    dsn_override=args.dsn,
                )
            )
            print(
                f"Download complete: windows={fetch_summary['total_windows']}, "
                f"fetched={fetch_summary['fetched']}, skipped={fetch_summary['skipped']}."
            )
        except CorporateActionsFetchError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            raise SystemExit(1) from exc

    parse_raw_directory(args.out_dir)


if __name__ == "__main__":
    main()
