# Brief dot 253 — Backup so lenh khong xoa ban tang dan

Ngay: 04/12/2026. Nguoi giao: Lead. Nguoi lam: Builder. Chu du an da duyet 04/12.

## Van de (Lead da do)

`scripts/backup_orderbook.sh` goi **tang dan**: moi dem chi goi file `*.jsonl.gz` moi hon
`orderbook_*.tar.gz` gan nhat. Nhung dong 80 lai xoa tar cu hon `BACKUP_RETENTION_DAYS` (14).
Moi tar chi chua phien cua no, nen xoa tar = mat ban sao cua phien do vinh vien.
Do 04/12: 23 phien VN30F trong `data/orderbook/`, chi 19/11 va 02/12 con ban sao.
(Lead da tao tay `_backups/db/orderbook-full-20261204.tar.gz` gom du 23 phien — ten dung gach ngang
de KHONG khop `orderbook_*`, khong duoc dung toi file nay.)

## Thay doi

1. `scripts/backup_orderbook.sh`: bo buoc xoa theo han (dong 80-82). Sua chu thich dau file (dong 2-17)
   cho dung: khong con han giu, ly do (tar tang dan, xoa = mat phien), dung luong ~8,5 MB/phien.
   KHONG doi logic chon file, ten file, buoc kiem tar rong, cach doc tham so.
2. Test moi (vd `tests/test_backup_orderbook.py`, theo cach `tests/test_sched_args.py` goi script shell):
   tao thu muc tam co `data/orderbook/X/2026-01-01.jsonl.gz` + mot tar `orderbook_20250101.tar.gz` dat
   mtime 30 ngay truoc va mot file phien moi hon; chay script voi `ORDERBOOK_DIR` + thu muc backup tam →
   (a) tar cu VAN CON, (b) tar moi chua dung file phien moi, (c) thoat 0. Test phai FAIL tren code cu
   (chay truoc khi sua, dan output) va PASS sau khi sua. Khong dung `_backups/` that, khong dung `data/` that.
3. `DEPLOYMENT.md` dong 221-222 va 318: bo nhac han giu 14 ngay cho so lenh, ghi ~8,5 MB/phien.

## KHONG duoc dung

`scripts/backup_db.sh` (van dung `BACKUP_RETENTION_DAYS`), `scripts/backup_check.py`, `sched.sh`,
`.env*`, dong 167 DEPLOYMENT.md, moi file khac. Thay gi can sua thi ghi vao bao cao.
Khong chay `sched.sh`, khong chay script vao `_backups/` that, khong docker, khong commit, khong push.

## Kiem chung

0. GitNexus truoc khi sua (`node .gitnexus/run.cjs`, KHONG npx): `impact` / `context` cho
   `backup_orderbook.sh` va `evaluate_orderbook_backup` → ghi caller + risk.
1. Test muc 2: dan output FAIL (code cu) va PASS (code moi).
2. `uv run ruff check trading tests scripts` → 0 loi.
3. `uv run pytest -m "not integration" -q` → pass; bao so test truoc/sau (tang dung so test moi).
4. `node .gitnexus/run.cjs detect-changes --scope all --repo .` → dan ket qua.
5. Bao cao: `git diff --stat` + output buoc 0-4.
