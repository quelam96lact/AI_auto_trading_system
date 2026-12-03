# Brief dot 252c — Go engine 5m cu (code + test + tai lieu)

Ngay: 04/12/2026. Nguoi giao: Lead. Nguoi lam: Builder.
Dau vao: kiem ke dot 252a (`dot252a_inventory.md`, muc 1-4, Lead da chap nhan 04/12).

## Boi canh

Engine 5m cu (`trading/engine/`) da STOP tu 15/11 (a7322d5), container Exited 2 tuan,
paper trading chuyen sang `trading/daily_engine` (dot 233). Dot nay go phan code/test/tai
lieu chi phuc vu engine cu. Moi viec runtime (container, image, NATS consumer, Windows task,
log) do **Lead** lam sau khi audit — Builder KHONG dung toi.

## Quyet dinh da chot (KHONG tu doi)

- **GIU** bang DB `engine_state`, `positions`, `pnl_daily`, `orders`, `real_risk_state` va moi
  doan code/test/tai lieu doc chung: `trading/storage/orders.py`, `tests/test_storage_engine.py`,
  `scripts/heartbeat_check.py` 2C (dong ~2024-2065), `scripts/verify_backup_restore.py`,
  Grafana `trading.json`, `DEPLOYMENT.md:1028,1121`, `README.md:66`, `ci.yml:46` (`test_storage_engine`).
- **GIU** `trading/real_orders.py` nguyen ven (go-live gate + readiness import hang so; tach se lam dot sau).
- **GIU** `scripts/measure_bar_latency.py`, `check_orders_hygiene.py`, `compare_timeframe_mismatch.py`.
- **GIU** `GO_LIVE_AUDIT.md` (ho so lich su, khong sua), `scripts/README.md`, `tests/test_logging_setup.py`,
  khoa `indices` trong config.
- **GIU** dong `service='engine'` trong bang `heartbeat` (khong dung DB).

## Pham vi DUOC sua / xoa

1. Xoa: `trading/engine/` (ca package), `trading/strategies/null_strategy.py`,
   `scripts/check_silent_engine.py`, `scripts/engine_consumer_check.py`.
2. Xoa 7 file test: `tests/test_engine_main.py`, `test_engine_logic.py`, `test_engine_gap1.py`,
   `test_null_strategy.py`, `test_silent_engine_guard.py`, `test_engine_consumer_check.py`,
   `test_real_trading_guard.py`.
3. Go **case cu the** (giu file): `tests/test_strategy_conformance.py` (`test_default_strategy_la_octopus`),
   `test_heartbeat_check.py:1417-1426`, `test_entry_exit_code_3.py:21-22`,
   `test_schedule_watch.py:1180-1213`, `test_morning_summary.py:63,88` — chi phan nhac engine-cam/engine-consumer/trading.engine.
4. `tests/test_compare_timeframe_mismatch.py:21`: thay `from trading.engine.main import _default_strategy`
   bang so sanh voi `OctopusPullbackStrategy()` tham so mac dinh — GIU y nghia test (tham so cong cu
   do khop octopus mac dinh). Sua docstring `scripts/compare_timeframe_mismatch.py:89,124,263` bo
   chu `_default_strategy()` (chi chu, khong doi logic).
5. `scripts/sched.sh`: go nhanh `engine-cam`, `engine-consumer` (dong 13-14, 106-114) va hai ten trong dong usage 212.
6. `scripts/heartbeat_check.py`: go `engine-cam`/`engine-consumer` o dong 194-195 va 266-278. KHONG dong phan khac.
7. `scripts/deploy_drift_check.py:111-112`: lenh goi y bo `engine` (`build collector scheduler`,
   `up -d --no-deps collector scheduler`) — lenh cu se loi sau khi go service. Cap nhat test neu co ghim chuoi.
8. `docker-compose.yml`: go service `engine` (dong ~71-100, ke ca `ENGINE_STRATEGY_DISABLED`).
9. Tai lieu: `CLAUDE.md` (lenh start/logs engine + dong kien truc nhac engine 5m — viet lai 1-2 dong cho
   dung: paper hien tai la `trading/daily_engine` chay trong scheduler), `README.md:11,14,17,43`,
   `DEPLOYMENT.md` cac dong Builder liet ke o 4.2 (TRU 1028,1121), `.github/workflows/ci.yml:45` (bo ten `test_engine_main`).

## KHONG duoc dung

Moi thu trong muc "Quyet dinh da chot"; `trading/daily_engine/`, `trading/scheduler/`, `trading/collector/`,
`paper_broker.py`, `risk.py`, `trailing_stop.py`, `strategy.py`, `strategies/*` khac, `config/config.yaml`,
docstring/text khac trong script chung (vd `check_golive_gate.py:38,150,438,448`, `container_health_check.py:4`,
`docker_down_alert.py:176`) — liet ke vao bao cao neu thay can sua, khong tu sua.
Khong chay `sched.sh`, khong docker, khong DB, khong commit, khong push.

## Quy trinh va kiem chung

0. GitNexus truoc khi sua (dung `node .gitnexus/run.cjs`, KHONG npx): `impact` upstream cho moi file/ham
   se sua o muc 4-7 → ghi so caller + risk vao bao cao.
1. Xoa/sua theo muc 1-9 → kiem: `git grep -n -E "trading\.engine|null_strategy|NullStrategy|check_silent_engine|engine_consumer_check|engine-cam|engine-consumer|ENGINE_STRATEGY_DISABLED" -- trading scripts tests docker-compose.yml CLAUDE.md README.md DEPLOYMENT.md .github`
   chi con dong thuoc danh sach GIU (dan nguyen van output, giai thich tung dong con lai).
2. `uv run ruff check trading tests scripts` → 0 loi.
3. `uv run pytest -m "not integration" -q` → pass. Bao so test truoc va sau; so giam phai bang dung
   so test trong 7 file + cac case muc 3 (liet ke ten tung test bi go). Khong duoc mat test nao khac.
4. `docker compose config --services` (chi doc, khong up) → khong con `engine`.
5. `node .gitnexus/run.cjs detect-changes --scope all --repo .` → dan ket qua, khong `partial/truncated`.
6. Bao cao: danh sach file da xoa/sua, `git diff --stat`, output cac buoc 1-5.
