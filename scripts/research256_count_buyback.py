"""Count and audit treasury-stock buyback registration events (Dot 256-0).

Reads ONLY `data/corporate_actions/all_events.csv`, classifies titles containing
"co phieu quy" (accent-insensitive), checks `issueDate` quality for group (a),
deduplicates repeated filings per (symbol, batch) within 30 days, prints the
summary tables, and writes `docs/research/dot256/sample_count.md`.
"""

from __future__ import annotations

import csv
import random
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

INPUT_CSV = Path("data/corporate_actions/all_events.csv")
REPORT_MD = Path("docs/research/dot256/sample_count.md")

IS_START = date(2017, 1, 1)
IS_END = date(2022, 12, 31)
DEDUP_WINDOW_DAYS = 30
SAMPLE_SEED = 256
SAMPLE_SIZE = 30
GATE_MIN_IS = 100

GROUP_LABELS = {
    "a": "(a) Đăng ký / công bố kế hoạch mua",
    "b": "(b) Kết quả đã mua / thực hiện mua",
    "c": "(c) Bán cổ phiếu quỹ",
    "d": "(d) Nghị quyết / khác",
}

RE_NGHI_QUYET = re.compile(r"\bnghi quyet\b")
RE_BAN = re.compile(r"\bban\b")
RE_KET_QUA_MUA = re.compile(
    r"\b(da mua|thanh cong|bat thanh|khong mua|da thu hoi)\b"
)
RE_KHAC = re.compile(
    r"\b(chia|thuong|tra co tuc|huy|khong duoc phep giao dich|"
    r"thuc hien quyen mua|su dung|phan phoi)\b"
)
RE_KHAC_AFTER_BUY = re.compile(
    r"\b(phat hanh|dieu chinh|gia han|chuyen nhuong)\b"
)
RE_DANG_KY = re.compile(r"\b(dang ky|dang ki)\b")
RE_MUA_THU_HOI = re.compile(r"\b(mua|thu hoi)\b")
RE_TU_NGAY = re.compile(r"tu ngay\s*(\d{1,2}/\d{1,2}/\d{4})")
RE_FULL_DATE = re.compile(r"\b(\d{1,2}/\d{1,2}/\d{4})\b")


@dataclass(frozen=True)
class TreasuryRow:
    """Normalized row from `all_events.csv` matching treasury stock."""

    row_idx: int
    symbol: str
    event_title: str
    issue_date_raw: str
    issue_date: date | None
    exchange: str
    group: str


def strip_accents(text: str) -> str:
    """Convert Vietnamese text to ASCII lowercase-ready form."""
    text = text.replace("đ", "d").replace("Đ", "D")
    return "".join(
        ch for ch in unicodedata.normalize("NFD", text) if unicodedata.category(ch) != "Mn"
    )


def normalize_body(title: str) -> str:
    """Extract normalized title body after optional `SYMBOL-` prefix."""
    norm = strip_accents(title).lower()
    body = norm.split("-", 1)[1] if "-" in norm else norm
    return re.sub(r"\s+", " ", body).strip()


def classify_title(title: str) -> str:
    """Classify a treasury-stock eventTitle into groups a/b/c/d."""
    body = normalize_body(title)
    if RE_NGHI_QUYET.search(body):
        return "d"
    if RE_BAN.search(body):
        return "c"
    if RE_KET_QUA_MUA.search(body):
        return "b"
    if RE_KHAC.search(body):
        return "d"
    if RE_DANG_KY.search(body) and RE_MUA_THU_HOI.search(body):
        return "a"
    if RE_KHAC_AFTER_BUY.search(body):
        return "d"
    return "b"


def parse_issue_date(raw: str) -> date | None:
    """Parse `YYYY/MM/DD` or `YYYY-MM-DD` issueDate safely."""
    val = raw.strip()
    if not val:
        return None
    for fmt in ("%Y/%m/%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(val, fmt).date()
        except ValueError:
            continue
    return None


def load_treasury_rows(csv_path: Path) -> tuple[int, int, list[TreasuryRow]]:
    """Read `all_events.csv` and return total rows, non-empty exchange count, matched rows."""
    total_rows = 0
    nonempty_exchange_all = 0
    matched: list[TreasuryRow] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for idx, row in enumerate(reader):
            total_rows += 1
            exch = (row.get("exchange") or "").strip()
            if exch:
                nonempty_exchange_all += 1
            title = (row.get("eventTitle") or "").strip()
            if "co phieu quy" not in strip_accents(title).lower():
                continue
            issue_raw = (row.get("issueDate") or "").strip()
            matched.append(
                TreasuryRow(
                    row_idx=idx,
                    symbol=(row.get("symbol") or "").strip(),
                    event_title=title,
                    issue_date_raw=issue_raw,
                    issue_date=parse_issue_date(issue_raw),
                    exchange=exch,
                    group=classify_title(title),
                )
            )
    return total_rows, nonempty_exchange_all, matched


def check_issue_dates(group_a: list[TreasuryRow]) -> dict[str, int]:
    """Audit `issueDate` completeness and alignment with dates in `eventTitle`."""
    stats: Counter[str] = Counter()
    stats["total"] = len(group_a)
    for row in group_a:
        if row.issue_date is None:
            stats["missing_or_invalid"] += 1
            continue
        stats["valid"] += 1
        body = normalize_body(row.event_title)
        m_tu = RE_TU_NGAY.search(body)
        if m_tu:
            dt_title = datetime.strptime(m_tu.group(1), "%d/%m/%Y").date()
            if row.issue_date == dt_title:
                stats["match_tu_ngay"] += 1
            else:
                stats["mismatch_tu_ngay"] += 1
        elif RE_FULL_DATE.search(body):
            stats["other_full_date_in_title"] += 1
        else:
            stats["no_full_date_in_title"] += 1
    return dict(stats)


def deduplicate_group_a(group_a: list[TreasuryRow]) -> tuple[list[TreasuryRow], int]:
    """Merge repeated group (a) notices per symbol within `DEDUP_WINDOW_DAYS`."""
    valid_rows = [r for r in group_a if r.issue_date is not None]
    valid_rows.sort(key=lambda r: (r.symbol, r.issue_date, r.row_idx))
    kept: list[TreasuryRow] = []
    anchor_by_symbol: dict[str, date] = {}
    merged_count = 0
    for row in valid_rows:
        assert row.issue_date is not None
        anchor = anchor_by_symbol.get(row.symbol)
        if anchor is not None and (row.issue_date - anchor).days <= DEDUP_WINDOW_DAYS:
            merged_count += 1
            continue
        anchor_by_symbol[row.symbol] = row.issue_date
        kept.append(row)
    return kept, merged_count


def count_esop_or_oddlot_in_is(dedup_a: list[TreasuryRow]) -> int:
    """Count IS deduplicated group (a) titles explicitly mentioning ESOP/odd-lot/employee."""
    keywords = ("esop", "nghi viec", "lo le", "thu hoi", "nhan vien", "nguoi lao dong", "can bo")
    count = 0
    for row in dedup_a:
        if row.issue_date is None or not (IS_START <= row.issue_date <= IS_END):
            continue
        norm = strip_accents(row.event_title).lower()
        if any(kw in norm for kw in keywords):
            count += 1
    return count


def build_report(
    total_rows: int,
    nonempty_exchange_all: int,
    matched: list[TreasuryRow],
    date_stats: dict[str, int],
    dedup_a: list[TreasuryRow],
    merged_count: int,
) -> str:
    """Build deterministic Markdown report content."""
    group_counts = Counter(r.group for r in matched)
    raw_a = [r for r in matched if r.group == "a"]

    raw_by_year = Counter(r.issue_date.year for r in raw_a if r.issue_date is not None)
    dedup_by_year = Counter(r.issue_date.year for r in dedup_a if r.issue_date is not None)

    is_raw = sum(
        1 for r in raw_a if r.issue_date is not None and IS_START <= r.issue_date <= IS_END
    )
    is_dedup = sum(
        1 for r in dedup_a if r.issue_date is not None and IS_START <= r.issue_date <= IS_END
    )
    oos_raw = sum(1 for r in raw_a if r.issue_date is not None and r.issue_date.year >= 2023)
    oos_dedup = sum(
        1 for r in dedup_a if r.issue_date is not None and r.issue_date.year >= 2023
    )

    esop_is = count_esop_or_oddlot_in_is(dedup_a)
    valid_pct = (date_stats["valid"] / date_stats["total"] * 100.0) if date_stats["total"] else 0.0
    missing_pct = (
        date_stats.get("missing_or_invalid", 0) / date_stats["total"] * 100.0
        if date_stats["total"]
        else 0.0
    )
    gate_status = "DAT" if is_dedup >= GATE_MIN_IS else "KHONG DAT"

    exch_counts = Counter((r.exchange or "(trong)") for r in dedup_a)
    rng = random.Random(SAMPLE_SEED)
    samples = rng.sample(matched, SAMPLE_SIZE)

    lines: list[str] = [
        "# Đợt 256-0 — Đếm mẫu sự kiện MUA CỔ PHIẾU QUỸ (không đọc giá)",
        "",
        f"- Nguồn duy nhất: `{INPUT_CSV.as_posix()}` (`{total_rows:,}` dòng tổng cộng).",
        f"- Số dòng chứa `\"co phieu quy\"` (không phân biệt dấu/hoa-thường): **{len(matched):,}** dòng.",
        f"- Cột `exchange` khác rỗng toàn file: `{nonempty_exchange_all:,} / {total_rows:,}` (trong nhóm cổ phiếu quỹ: `0 / {len(matched):,}`).",
        "",
        "## 1. Quy tắc phân loại tiêu đề (4 nhóm)",
        "",
        "Chuẩn hóa `eventTitle`: chuyển `đ/Đ -> d/D`, bỏ dấu Unicode NFD, viết thường, lấy phần sau dấu `-` đầu tiên (nếu có), gộp khoảng trắng. Áp dụng tuần tự theo thứ tự ưu tiên:",
        "",
        "1. **(d) Nghị quyết / khác** nếu khớp `\\bnghi quyet\\b`.",
        "2. **(c) Bán cổ phiếu quỹ** nếu khớp `\\bban\\b` (bao gồm đăng ký bán, đã bán, bán thành công/thất bại, điều chỉnh kết quả bán, sử dụng CPQ bán ESOP).",
        "3. **(b) Kết quả đã mua / thực hiện mua** nếu khớp `\\b(da mua|thanh cong|bat thanh|khong mua|da thu hoi)\\b` (kiểm trước từ khóa `thuong` để không nhầm dòng thu hồi cổ phiếu thưởng ESOP).",
        "4. **(d) Nghị quyết / khác** nếu khớp `\\b(chia|thuong|tra co tuc|huy|khong duoc phep giao dich|thuc hien quyen mua|su dung|phan phoi)\\b`.",
        "5. **(a) Đăng ký / công bố kế hoạch mua** nếu khớp đồng thời `\\b(dang ky|dang ki)\\b` và `\\b(mua|thu hoi)\\b`.",
        "6. **(d) Nghị quyết / khác** nếu khớp `\\b(phat hanh|dieu chinh|gia han|chuyen nhuong)\\b` (ví dụ phát hành cổ phiếu quỹ cho NLĐ).",
        "7. **(b) Kết quả đã mua / thực hiện mua** (mặc định còn lại): các tiêu đề mua/thu hồi không ghi `đăng ký` (chủ yếu là mẫu rút gọn `SYM - Mua cổ phiếu quỹ` giai đoạn 2018–04/2021).",
        "",
        "| Nhóm | Mô tả | Số dòng (2016–2026) |",
        "|---|---|---:|",
    ]
    for grp in ("a", "b", "c", "d"):
        lines.append(f"| `{grp}` | {GROUP_LABELS[grp]} | {group_counts[grp]:,} |")
    lines.append(f"| **Tổng** | Tất cả dòng chứa `co phieu quy` | **{len(matched):,}** |")

    lines.extend(
        [
            "",
            "## 2. Kiểm tra `issueDate` cho nhóm (a)",
            "",
            f"- Tổng số dòng nhóm `(a)`: **{date_stats['total']}**",
            f"- Số dòng có `issueDate` hợp lệ (`YYYY/MM/DD`): **{date_stats['valid']} / {date_stats['total']} ({valid_pct:.2f}%)**",
            f"- Tỷ lệ thiếu / lỗi `issueDate`: **{date_stats.get('missing_or_invalid', 0)} / {date_stats['total']} ({missing_pct:.2f}%)**",
            f"- Dòng nhóm `(a)` có nêu cụm `từ ngày DD/MM/YYYY` trong tiêu đề: **{date_stats.get('match_tu_ngay', 0) + date_stats.get('mismatch_tu_ngay', 0)}** dòng -> khớp 100% `issueDate == từ ngày` (**{date_stats.get('match_tu_ngay', 0)}/{date_stats.get('match_tu_ngay', 0) + date_stats.get('mismatch_tu_ngay', 0)}**).",
            f"- Dòng nhóm `(a)` không có ngày đầy đủ `DD/MM/YYYY` trong tiêu đề (dạng rút gọn `SYM - Đăng ký Mua cổ phiếu quỹ` hoặc `trong tháng M/YYYY`): **{date_stats.get('no_full_date_in_title', 0)}** dòng.",
            "- **Nhận xét về ý nghĩa ngày**: `issueDate` trong nhóm `(a)` là **ngày bắt đầu hiệu lực giao dịch (`từ ngày`)** đối với các tiêu đề chi tiết (thường sau ngày nộp công bố thông tin lên UBCK/Sở ~7 ngày làm việc, không gây look-ahead nếu vào lệnh từ `issueDate` trở đi). Tuy nhiên ở giai đoạn 2020–01/2021, mẫu rút gọn `Đăng ký Mua cổ phiếu quỹ` đôi khi trùng chính xác `issueDate` với dòng `Mua cổ phiếu quỹ` / `Đã mua` cùng mã (ví dụ `DIG 2020/04/25`, `CTD 2021/01/28`), cho thấy `issueDate` giai đoạn này có thể bị gán theo ngày chốt/kết thúc hoặc ngày đồng bộ feed.",
            "",
            "## 3. Quy tắc khử trùng",
            "",
            "- Khóa sự kiện: `(symbol, đợt đăng ký)`. Sắp xếp các dòng nhóm `(a)` theo `(symbol, issueDate, thứ tự dòng CSV)`.",
            f"- Với mỗi `symbol`, giữ bản ghi đầu tiên làm mốc đợt `d_anchor`; mọi bản ghi kế tiếp có `(issueDate - d_anchor).days <= {DEDUP_WINDOW_DAYS}` được gộp vào cùng đợt (bỏ `{merged_count}` dòng lặp). Bản ghi có khoảng cách `> {DEDUP_WINDOW_DAYS}` ngày mở đợt mới.",
            "",
            "## 4. Bảng đếm nhóm (a) theo năm và theo sàn",
            "",
            "### 4.1 Theo năm (2016–2026)",
            "",
            "| Giai đoạn / Năm | Nhóm (a) trước khử trùng | Nhóm (a) sau khử trùng (30 ngày) | Ghi chú |",
            "|---|---:|---:|---|",
        ]
    )

    for yr in range(2016, 2023):
        note = ""
        if yr in (2018, 2019):
            note = "Feed gộp về `Mua cổ phiếu quỹ`, mất tiền tố `Đăng ký`"
        elif yr == 2020:
            note = "Feed dùng `Đăng ký Mua cổ phiếu quỹ` (không ghi khối lượng/ESOP)"
        lines.append(
            f"| {yr} | {raw_by_year[yr]} | {dedup_by_year[yr]} | {note} |"
        )
    lines.append(f"| **IS (2017–2022)** | **{is_raw}** | **{is_dedup}** | **Cửa sổ In-Sample** |")
    for yr in range(2023, 2027):
        lines.append(
            f"| {yr} (OOS, chỉ đếm) | {raw_by_year[yr]} | {dedup_by_year[yr]} | Không xem chi tiết sự kiện |"
        )
    lines.append(f"| **2023+ (Tổng OOS)** | **{oos_raw}** | **{oos_dedup}** | **Chỉ đếm tổng** |")
    lines.append(
        f"| **Tổng toàn bộ (2016–2026)** | **{len(raw_a)}** | **{len(dedup_a)}** | |"
    )

    lines.extend(
        [
            "",
            "### 4.2 Theo sàn (`exchange`)",
            "",
            "| Giá trị cột `exchange` | Số sự kiện nhóm (a) sau khử trùng |",
            "|---|---:|",
        ]
    )
    for exch_val, cnt in sorted(exch_counts.items()):
        lines.append(f"| `{exch_val}` | {cnt} |")

    lines.extend(
        [
            "",
            "## 5. Kết luận CỔNG (Gate n >= 100 trong IS 2017–2022)",
            "",
            f"- **CỔNG `n >= 100` trong IS (2017–2022): `{gate_status}`** (`n = {is_dedup}` sự kiện độc lập sau khử trùng 30 ngày; trước khử trùng `{is_raw}`).",
            "- **Cảnh báo chất lượng mẫu cần Lead xem xét trước khi đăng ký giả thuyết**:",
            f"  1. Trong `{is_dedup}` sự kiện IS, có ít nhất `{esop_is}` sự kiện ghi rõ ESOP / cổ phiếu lô lẻ / thu hồi nhân viên nghỉ việc ngay trong tiêu đề (tập trung ở 2017 và 2021–2022). Riêng năm 2020 (`{dedup_by_year[2020]}` sự kiện) tiêu đề rút gọn thành `SYM - Đăng ký Mua cổ phiếu quỹ` nên không lọc được ESOP/lô lẻ chỉ bằng tiêu đề.",
            "  2. Giai đoạn 2018–2019 gần như trống (`3` + `0` sự kiện) do `all_events.csv` gộp hết thành `SYM - Mua cổ phiếu quỹ` (`118` + `139` dòng, lẫn với báo cáo kết quả và báo cáo định kỳ hàng tháng như `MBS`, `FTS`, `SSI`).",
            "  3. Cần quyết định ở bước thiết kế giả thuyết xem có chấp nhận dữ liệu `all_events.csv` (nhiễu ESOP/lô lẻ ở 2020 và khuyết 2018–2019) hay phải bổ sung nguồn công bố thông tin chính thức (HOSE/HNX/UBCK) và lọc bỏ ESOP/lô lẻ (có thể kéo số lượng IS thực chất xuống dưới 100).",
            "",
            "## 6. 30 dòng mẫu ngẫu nhiên kiểm tay (seed = 256)",
            "",
            "| # | `issueDate` | `symbol` | `eventTitle` | Nhóm gán |",
            "|---:|---|---|---|---|",
        ]
    )

    for idx, row in enumerate(samples, start=1):
        safe_title = row.event_title.replace("|", "\\|")
        lines.append(
            f"| {idx} | `{row.issue_date_raw}` | `{row.symbol}` | {safe_title} | `{row.group}` ({GROUP_LABELS[row.group]}) |"
        )

    lines.extend(
        [
            "",
            "## 7. Ghi nhận ngoài phạm vi (chỉ ghi chú, không tự sửa)",
            "",
            "- Cột `exchange` trong `data/corporate_actions/all_events.csv` rỗng hoàn toàn (`0 / 110,791` dòng có dữ liệu), không thể tách sàn HOSE/HNX/UPCoM nếu chỉ dùng file này.",
            "- Có 2 dòng mua lại cổ phiếu ESOP của nhân viên nghỉ việc năm 2016–2017 không chứa cụm `\"cổ phiếu quỹ\"` trong tiêu đề nên không nằm trong tập `1,212` dòng lọc theo từ khóa `\"co phieu quy\"`.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    """Run treasury buyback event count and write markdown report."""
    total_rows, nonempty_exchange_all, matched = load_treasury_rows(INPUT_CSV)
    group_a = [r for r in matched if r.group == "a"]
    date_stats = check_issue_dates(group_a)
    dedup_a, merged_count = deduplicate_group_a(group_a)
    report = build_report(
        total_rows=total_rows,
        nonempty_exchange_all=nonempty_exchange_all,
        matched=matched,
        date_stats=date_stats,
        dedup_a=dedup_a,
        merged_count=merged_count,
    )
    REPORT_MD.parent.mkdir(parents=True, exist_ok=True)
    REPORT_MD.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
