# Brief dot 255 — Luu tru hang ngay lenh khop VN30F tu DNSE

Ngay: 04/12/2026. Nguoi giao: Lead. Nguoi lam: Builder.
Chu du an (04/12): von phai sinh 50 trieu, giu nguong 7%/2%, "nap du lieu lich su giao dich, thong ke phat trien sau nay".

## Boi canh

DNSE chi cho tai lenh khop (co ben chu dong BUY/SELL) trong **cua so truot ~200 ngay**: moi ngay mat mot phien cu.
`data/dnse_trades/` da bi xoa 14/11. Lead dang tai tay 20/04 -> 24/09/2026 bang `scripts/fetch_dnse_vn30f_trades.py`.
Script hien **tu choi** moi `--to >= IS_START_DATE (2026-09-25)` (chan nhin truoc cho dot 186). Tu 25/09 tro di la tap IS
cua dot 162/182 (do tren so lenh tu ghi, chua do) -> du lieu DNSE tu 25/09 DUOC LUU nhung KHONG ai duoc phan tich
cho toi khi 162/182 do xong.

## Thay doi

1. `scripts/fetch_dnse_vn30f_trades.py`: them co `--archive`. Khong co co -> hanh vi cu nguyen ven (van tu choi
   `--to >= IS_START_DATE`). Co `--archive` -> cho phep moi ngay `<= hom qua` (gio VN, `trading.calendar_vn.TZ`),
   in mot dong canh bao "luu tru, cam phan tich truoc khi 162/182 do xong". Them `--days N` (chi dung voi `--archive`):
   tai N ngay lich gan nhat ket thuc hom qua — de job hang ngay khong can tinh ngay. Bo qua file da co (giu logic hien co).
2. `scripts/backup_orderbook.sh`: them env `BACKUP_PREFIX` (mac dinh `orderbook`) dung o MOI cho dang `orderbook_*`
   (tim moc, ten file ra). Mac dinh -> hanh vi y nguyen (test dot 253 phai van pass). Khong them xoa theo han.
3. `scripts/sched.sh`: hai nhanh moi
   - `dnse-trades`: `uv run python scripts/fetch_dnse_vn30f_trades.py --archive --days 7` (log `dnse-trades.log`)
   - `dnse-trades-backup`: `ORDERBOOK_DIR=<repo>/data/dnse_trades BACKUP_PREFIX=dnse_trades bash scripts/backup_orderbook.sh "$@"`
   Them vao dong usage. Cap nhat test dem nhanh sched.sh neu co ghim so (vd `tests/test_schedule_watch.py`) — ghi ro.
4. Tests:
   - fetch: (a) khong `--archive`, `--to` = 2026-09-25 -> exit 2 (giu); (b) `--archive` voi ngay >= 25/09 va <= hom qua -> goi
     client gia (dung `client_factory`, KHONG goi mang that); (c) `--archive` voi ngay >= hom nay -> exit 2; (d) `--days 7` ra dung
     khoang ngay (dong ho gia, khong dung ngay that); (e) `--days` thieu `--archive` -> exit 2.
   - backup: `BACKUP_PREFIX=dnse_trades` -> ten file `dnse_trades_YYYYMMDD.tar.gz`, moc tim theo prefix do, khong dung tar `orderbook_*`.
   Moi test FAIL tren code cu, PASS sau sua (dan output).
5. `DEPLOYMENT.md`: mot doan ngan cho hai job moi (gio de xuat: `dnse-trades` 16:30 T2-T6, `dnse-trades-backup` 02:45), ghi
   quy tac cam phan tich du lieu >= 25/09 truoc 162/182.

## KHONG duoc dung

`IS_START_DATE`, cac script `screen_vn30f_*`, `record_vn30f_orderbook.py`, `trading/`, `config/`, `.env*`, DB, docker,
Windows Task Scheduler (Lead dang ky), `data/` that, `_backups/` that. Khong chay `sched.sh`, khong goi DNSE that,
khong commit, khong push.

## Kiem chung

0. GitNexus truoc khi sua (`node .gitnexus/run.cjs`, KHONG npx): `impact main --direction upstream` cho fetch script,
   `context` cho `backup_orderbook.sh` -> caller + risk.
1. Test muc 4: output FAIL truoc / PASS sau.
2. `uv run ruff check trading tests scripts` -> 0 loi.
3. `uv run pytest -m "not integration" -q` -> pass; so test truoc/sau.
4. `node .gitnexus/run.cjs detect-changes --scope all --repo .` -> dan ket qua.
5. Bao cao: `git diff --stat` + output buoc 0-4.
