"""Tests cho scripts/backup_orderbook.sh (Dot 253): backup tang dan khong xoa tar cu."""

from __future__ import annotations

import os
import subprocess
import tarfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "backup_orderbook.sh"

_GIT_BASH = Path("C:/Program Files/Git/bin/bash.exe")
BASH = str(_GIT_BASH) if _GIT_BASH.exists() else "bash"


def _posix_path(p: Path) -> str:
    s = p.as_posix()
    if len(s) >= 2 and s[1] == ":":
        return f"/{s[0].lower()}{s[2:]}"
    return s


def test_backup_orderbook_keeps_old_tar_and_packs_only_newer_session(tmp_path: Path):
    """Tar tang dan cu (>14 ngay) khong bi xoa; tar moi chi chua phien moi hon."""
    orderbook_dir = tmp_path / "data" / "orderbook"
    sym_dir = orderbook_dir / "X"
    sym_dir.mkdir(parents=True)

    backup_dir = tmp_path / "backups"
    backup_dir.mkdir(parents=True)

    now = time.time()
    thirty_five_days_ago = now - 35 * 86400
    thirty_days_ago = now - 30 * 86400

    # Phien cu hon moc backup cu -> da duoc sao luu truoc do, khong dong goi lai
    old_session = sym_dir / "2026-01-01.jsonl.gz"
    old_session.write_bytes(b"old-session-data")
    os.utime(old_session, (thirty_five_days_ago, thirty_five_days_ago))

    # Ban tar cu co mtime 30 ngay truoc (truoc day bi xoa boi -mtime +14)
    old_tar = backup_dir / "orderbook_20250101.tar.gz"
    with tarfile.open(old_tar, "w:gz") as tf:
        tf.add(old_session, arcname="data/orderbook/X/2026-01-01.jsonl.gz")
    os.utime(old_tar, (thirty_days_ago, thirty_days_ago))

    # Phien moi hon moc backup cu
    new_session = sym_dir / "2026-02-01.jsonl.gz"
    new_session.write_bytes(b"new-session-data")

    env = os.environ.copy()
    env["ORDERBOOK_DIR"] = _posix_path(orderbook_dir)

    res = subprocess.run(
        [BASH, _posix_path(SCRIPT_PATH), _posix_path(backup_dir)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert res.returncode == 0, f"Script thoat ma {res.returncode}, stderr={res.stderr}"
    assert old_tar.exists(), f"Tar cu {old_tar.name} da bi xoa: stdout={res.stdout}"

    new_tars = sorted(p for p in backup_dir.glob("orderbook_*.tar.gz") if p != old_tar)
    assert len(new_tars) == 1, f"Ky vong dung 1 tar moi, thuc te: {new_tars}"

    with tarfile.open(new_tars[0], "r:gz") as tf:
        members = tf.getnames()
    assert members == ["data/orderbook/X/2026-02-01.jsonl.gz"], (
        f"Tar moi phai chua dung phien moi, thuc te: {members}"
    )


def test_backup_prefix_dnse_trades_isolates_marker_and_output(tmp_path: Path):
    """BACKUP_PREFIX=dnse_trades tao dnse_trades_YYYYMMDD.tar.gz va chi doi chieu moc dnse_trades_*."""
    trades_dir = tmp_path / "data" / "dnse_trades"
    sym_dir = trades_dir / "41I1GC000"
    sym_dir.mkdir(parents=True)

    backup_dir = tmp_path / "backups"
    backup_dir.mkdir(parents=True)

    now = time.time()
    ten_days_ago = now - 10 * 86400
    five_days_ago = now - 5 * 86400
    two_days_ago = now - 2 * 86400

    # Moc cu cua dnse_trades (5 ngay truoc) va moc moi hon cua orderbook (2 ngay truoc).
    # Neu script chi nhin orderbook_* thi file 4 ngay truoc se bi bo sot.
    old_trade = sym_dir / "2026-11-25.jsonl.gz"
    old_trade.write_bytes(b"old-trade")
    os.utime(old_trade, (ten_days_ago, ten_days_ago))

    old_trades_tar = backup_dir / "dnse_trades_20261129.tar.gz"
    with tarfile.open(old_trades_tar, "w:gz") as tf:
        tf.add(old_trade, arcname="data/dnse_trades/41I1GC000/2026-11-25.jsonl.gz")
    os.utime(old_trades_tar, (five_days_ago, five_days_ago))

    orderbook_tar = backup_dir / "orderbook_20261202.tar.gz"
    with tarfile.open(orderbook_tar, "w:gz") as tf:
        tf.add(old_trade, arcname="data/orderbook/X/2026-12-02.jsonl.gz")
    os.utime(orderbook_tar, (two_days_ago, two_days_ago))

    # Phien 4 ngay truoc: moi hon dnse_trades_* (5d), nhung cu hon orderbook_* (2d)
    mid_trade = sym_dir / "2026-11-30.jsonl.gz"
    mid_trade.write_bytes(b"mid-trade")
    four_days_ago = now - 4 * 86400
    os.utime(mid_trade, (four_days_ago, four_days_ago))

    # Phien moi nhat (hien tai)
    new_trade = sym_dir / "2026-12-03.jsonl.gz"
    new_trade.write_bytes(b"new-trade")

    env = os.environ.copy()
    env["ORDERBOOK_DIR"] = _posix_path(trades_dir)
    env["BACKUP_PREFIX"] = "dnse_trades"

    res = subprocess.run(
        [BASH, _posix_path(SCRIPT_PATH), _posix_path(backup_dir)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert res.returncode == 0, f"Script thoat ma {res.returncode}, stderr={res.stderr}"
    assert old_trades_tar.exists()
    assert orderbook_tar.exists()

    # Khong tao them orderbook_*.tar.gz moi
    orderbook_tars = list(backup_dir.glob("orderbook_*.tar.gz"))
    assert orderbook_tars == [orderbook_tar]

    new_trades_tars = sorted(
        p for p in backup_dir.glob("dnse_trades_*.tar.gz") if p != old_trades_tar
    )
    assert len(new_trades_tars) == 1, f"Ky vong 1 tar dnse_trades moi, thuc te: {new_trades_tars}"

    with tarfile.open(new_trades_tars[0], "r:gz") as tf:
        members = tf.getnames()
    assert members == [
        "data/dnse_trades/41I1GC000/2026-11-30.jsonl.gz",
        "data/dnse_trades/41I1GC000/2026-12-03.jsonl.gz",
    ], f"Tar moi phai dung moc dnse_trades_*, thuc te: {members}"

