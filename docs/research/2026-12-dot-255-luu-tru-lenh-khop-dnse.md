# Báo cáo Đợt 255 — Lưu trữ hàng ngày lệnh khớp VN30F DNSE

Ngày hoàn thành: 2026-12-04  
Brief nguồn: `docs/superpowers/plans/2026-12-04-brief-dot-255-luu-tru-lenh-khop-dnse.md`  
Vai trò: Builder  

---

## 1. Tóm tắt thay đổi

1. **`scripts/fetch_dnse_vn30f_trades.py`**:
   - Tách `build_parser()` với thêm cờ `--archive` (`action="store_true"`) và `--days` (`type=int`, mặc định `None`).
   - Chuẩn hoá chữ ký `main(argv=None, *, client_factory=None, sleep_fn=time.sleep, today_fn=None) -> int` với `parsed_args = build_parser().parse_args(argv)` ngay câu lệnh đầu tiên (tuân thủ AST guard của `tests/test_sched_args.py` đồng thời giữ tương thích ngược cho `tests/test_fetch_dnse_vn30f_trades.py`).
   - Giữ nguyên chốt mặc định (khi không có `--archive`): `--to >= IS_START_DATE (2026-09-25)` vẫn bị từ chối với mã thoát `2`.
   - Khi có `--archive`:
     - Chấp nhận mọi ngày `<= hôm qua` (theo múi giờ Việt Nam `trading.calendar_vn.TZ`, hoặc `today_fn()` trong test); từ chối `--to >= hôm nay` với mã thoát `2`.
     - In 1 dòng cảnh báo: `CANH BAO: luu tru, cam phan tich truoc khi 162/182 do xong`.
     - Hỗ trợ `--days N` (chỉ hợp lệ khi đi cùng `--archive`, `N >= 1`, không kết hợp với `--from`/`--to`): tính `d_end = hôm qua` và `d_start = hôm qua - (N - 1) ngày lịch`; vòng lặp giữ nguyên logic chỉ tải T2–T6 và bỏ qua file `.jsonl.gz` đã tồn tại.
     - Nếu truyền `--days` không có `--archive`: trả mã thoát `2` trước khi tạo client.
   - Không sửa `IS_START_DATE` (vẫn `2026-09-25` trong `scripts/screen_vn30f_orderbook.py`).

2. **`scripts/backup_orderbook.sh`**:
   - Thêm biến môi trường `BACKUP_PREFIX` (mặc định `orderbook`): `PREFIX="${BACKUP_PREFIX:-orderbook}"`.
   - Thay toàn bộ vị trí `orderbook_` sang `${PREFIX}_` (tìm mốc `LATEST_TAR`, tên file `OUT_FILE` theo ngày `YYYYMMDD` và fallback trùng ngày `YYYYMMDD_HHMMSS`).
   - Mặc định không truyền `BACKUP_PREFIX` vẫn giữ nguyên `orderbook_*`; không thêm logic xoá archive cũ.

3. **`scripts/sched.sh`, `scripts/heartbeat_check.py`, `tests/test_schedule_watch.py`**:
   - Thêm 2 nhánh vào `scripts/sched.sh` + cập nhật `usage`:
     - `dnse-trades`: `uv run python scripts/fetch_dnse_vn30f_trades.py --archive --days 7 "$@"` (log `dnse-trades.log`, nhãn `dnse-trades`).
     - `dnse-trades-backup`: `ORDERBOOK_DIR="$REPO/data/dnse_trades" BACKUP_PREFIX=dnse_trades exec "$RUN" dnse-trades-backup.log dnse-trades-backup bash scripts/backup_orderbook.sh "$@"` (log `dnse-trades-backup.log`, nhãn `dnse-trades-backup`).
   - Cập nhật `tests/test_schedule_watch.py`: đổi số nhánh kỳ vọng từ `20` lên `22` ở 2 hàm kiểm tra (`test_sched_branches_covered_in_watch_or_khong_canh` và `test_sched_branches_covered_in_exit_policies`).
   - Cập nhật `scripts/heartbeat_check.py`: khai báo `dnse-trades` và `dnse-trades-backup` vào `KHONG_CANH` (không gắn giờ cụ thể để đạt `test_khong_canh_reasons_contain_no_hardcoded_times`, dẫn chiếu `DEPLOYMENT.md §9`, tránh báo giả khi chưa đăng ký Task Scheduler) và `SCHEDULE_EXIT_POLICIES` để các test ràng buộc 1-1 với `sched.sh` đều đạt.

4. **`DEPLOYMENT.md`**:
   - Thêm 2 mục `# 16` (`30 16 * * 1-5 cd /opt/trading && scripts/sched.sh dnse-trades`) và `# 17` (`45 2 * * * cd /opt/trading && scripts/sched.sh dnse-trades-backup`) vào §9 crontab.
   - Thêm 2 dòng tương ứng vào bảng Windows Task Scheduler (ghi chú chờ đăng ký Task Scheduler).
   - Ghi rõ quy tắc: dữ liệu từ `IS_START_DATE` (`2026-09-25`) trở đi chỉ lưu trữ thô, **cấm phân tích/backtest/đo đạc** trước khi đợt 162/182 đo xong.

5. **Tests mới**:
   - `tests/test_fetch_dnse_vn30f_trades.py`: `test_8_archive_allows_post_is_date_and_prints_warning`, `test_9_archive_rejects_today_and_future`, `test_10_archive_days_computes_last_n_calendar_days_ending_yesterday`, `test_11_days_without_archive_rejected` (cùng `test_5_reject_is_start_date` có sẵn cho trường hợp (a)). Dùng `client_factory` + `sleep_fn` + `today_fn` giả, không gọi mạng DNSE thật.
   - `tests/test_backup_orderbook.py`: `test_backup_prefix_dnse_trades_isolates_marker_and_output` kiểm chứng `BACKUP_PREFIX=dnse_trades` chỉ nhìn mốc `dnse_trades_*.tar.gz`, bỏ qua `orderbook_*.tar.gz`, và đóng gói thành `dnse_trades_YYYYMMDD.tar.gz` trong `tmp_path`.

---

## 2. Tuân thủ phạm vi không đụng

- Không chạm `data/dnse_trades/`, `data/` thật, `_backups/` thật.
- Không chạm `IS_START_DATE`, `scripts/screen_vn30f_*`, `scripts/record_vn30f_orderbook.py`, `trading/`, `config/`, `.env*`.
- Không thao tác DB, Docker, Windows Task Scheduler; không chạy `scripts/sched.sh` vào dữ liệu thật; không gọi API DNSE thật; không `git commit` / `git push`.
- Ghi chú: trong working tree trước đó đã có sẵn 1 dòng Lead sửa tại `docs/superpowers/specs/2026-10-04-muc-tieu-va-nguong-danh-gia-chien-luoc.md` — Builder không đụng file này.

---

## 3. Bằng chứng kiểm chứng

### Bước 0: GitNexus trước khi sửa
- `node .gitnexus/run.cjs impact main --direction upstream -f scripts/fetch_dnse_vn30f_trades.py --repo AI_auto_trading_system`:
  - Trả về `Target 'main' not found` (`impactedCount: null`, `risk: UNKNOWN`). Đã đối chiếu thêm bằng `rg`: `main` của `scripts/fetch_dnse_vn30f_trades.py` chỉ được gọi trong chính file đó và `tests/test_fetch_dnse_vn30f_trades.py`; các file khác chỉ import `front_month_symbol` hoặc helper nội bộ (`screen_vn30f_orderflow_dnse.py`, `test_screen_vn30f_orderflow_dnse.py`, `test_screen_vn30f_orderflow_dnse_187.py`).
- `node .gitnexus/run.cjs context -r AI_auto_trading_system backup_orderbook.sh`:
  - Tìm thấy `File:scripts/backup_orderbook.sh` (`incoming: {}`, `outgoing: {}`, `processes: []`).
- `node .gitnexus/run.cjs query "backup_orderbook" --repo AI_auto_trading_system`:
  - Liệt kê `scripts/backup_orderbook.sh`, `scripts/backup_check.py`, `tests/test_backup_check.py`, v.v.

### Bước 1: TDD Đỏ (trên code cũ trước khi sửa) -> Xanh (sau khi sửa)

**FAIL trên code cũ** (`uv run pytest tests/test_fetch_dnse_vn30f_trades.py tests/test_backup_orderbook.py -v`):
```text
tests/test_fetch_dnse_vn30f_trades.py::test_8_archive_allows_post_is_date_and_prints_warning FAILED [ 64%]
tests/test_fetch_dnse_vn30f_trades.py::test_9_archive_rejects_today_and_future FAILED [ 71%]
tests/test_fetch_dnse_vn30f_trades.py::test_10_archive_days_computes_last_n_calendar_days_ending_yesterday FAILED [ 78%]
tests/test_fetch_dnse_vn30f_trades.py::test_11_days_without_archive_rejected FAILED [ 85%]
tests/test_backup_orderbook.py::test_backup_prefix_dnse_trades_isolates_marker_and_output FAILED [100%]
======================== 5 failed, 9 passed in 33.63s =========================
```
(4 test mới của `fetch_dnse_vn30f_trades.py` fail với `TypeError: main() got an unexpected keyword argument 'today_fn'`; test mới của `backup_orderbook.py` fail với `AssertionError` do script cũ vẫn tạo `orderbook_20261204.tar.gz` thay vì `dnse_trades_20261204.tar.gz`.)

**PASS sau khi sửa** (`uv run pytest tests/test_fetch_dnse_vn30f_trades.py tests/test_backup_orderbook.py -v`):
```text
tests/test_fetch_dnse_vn30f_trades.py::test_1_front_month_symbol PASSED  [  7%]
tests/test_fetch_dnse_vn30f_trades.py::test_2_pagination PASSED          [ 14%]
tests/test_fetch_dnse_vn30f_trades.py::test_3_stuck_second PASSED        [ 21%]
tests/test_fetch_dnse_vn30f_trades.py::test_4_volume_continuity PASSED   [ 28%]
tests/test_fetch_dnse_vn30f_trades.py::test_4b_volume_continuity_bien_9h_va_14h30 PASSED [ 35%]
tests/test_fetch_dnse_vn30f_trades.py::test_5_reject_is_start_date PASSED [ 42%]
tests/test_fetch_dnse_vn30f_trades.py::test_6_safe_file_writing PASSED   [ 50%]
tests/test_fetch_dnse_vn30f_trades.py::test_7_no_secret_leak PASSED      [ 57%]
tests/test_fetch_dnse_vn30f_trades.py::test_8_archive_allows_post_is_date_and_prints_warning PASSED [ 64%]
tests/test_fetch_dnse_vn30f_trades.py::test_9_archive_rejects_today_and_future PASSED [ 71%]
tests/test_fetch_dnse_vn30f_trades.py::test_10_archive_days_computes_last_n_calendar_days_ending_yesterday PASSED [ 78%]
tests/test_fetch_dnse_vn30f_trades.py::test_11_days_without_archive_rejected PASSED [ 85%]
tests/test_backup_orderbook.py::test_backup_orderbook_keeps_old_tar_and_packs_only_newer_session PASSED [ 92%]
tests/test_backup_orderbook.py::test_backup_prefix_dnse_trades_isolates_marker_and_output PASSED [100%]

============================= 14 passed in 21.75s =============================
```

Cùng bộ test hợp đồng CLI/lịch/tài liệu (`uv run pytest tests/test_fetch_dnse_vn30f_trades.py tests/test_backup_orderbook.py tests/test_sched_args.py tests/test_schedule_watch.py tests/test_deployment_doc.py tests/test_scripts_convention.py -v`):
- `118 passed in 10.39s` (và sau khi sửa bỏ giờ hardcode trong `KHONG_CANH`: `uv run pytest tests/test_heartbeat_check.py tests/test_schedule_watch.py -q` đạt `116 passed in 3.63s`).

### Bước 2: Ruff
- `uv run ruff check trading tests scripts` -> `All checks passed!` (exit code `0`).

### Bước 3: Toàn bộ non-integration suite (`uv run pytest -m "not integration" -q`)
- Số bài test trước khi thêm cho đợt 255: **2.513** tests (thu thập trong lượt chạy trước khi sửa `test_schedule_watch.py`: `2 failed, 2511 passed, 112 deselected`).
- Số bài test sau khi hoàn tất đợt 255: **2.521** tests (`+5` test viết thêm ở `test_fetch_dnse_vn30f_trades.py` & `test_backup_orderbook.py` + `3` test tự sinh theo tham số hoá cho `scripts.fetch_dnse_vn30f_trades` trong `tests/test_sched_args.py`).
- Kết quả chạy sạch sau lần sửa cuối cùng:
  ```text
  2521 passed, 112 deselected in 571.89s (0:09:31)
  ```

### Bước 4: GitNexus `detect-changes`
`node .gitnexus/run.cjs detect-changes --scope all --repo .`:
```text
Changes: 9 files, 7 symbols
Affected processes: 0
Risk level: low

Changed symbols:
  Section Job TẠO rồi XOÁ database nháp `trading_restore_drill` (không bao giờ đụng `trading`), cần trống >= 3x dump. → DEPLOYMENT.md
  Section Windows (máy dev / máy chạy thật nếu dùng Windows) → DEPLOYMENT.md
  Section Cổng Docker — `scripts/run_if_docker_up.sh` → DEPLOYMENT.md
  Section Mục tiêu và ngưỡng đánh giá chiến lược (đăng ký trước) → docs/superpowers/specs/2026-10-04-muc-tieu-va-nguong-danh-gia-chien-luoc.md
  Section H. Nhật ký thay đổi → docs/superpowers/specs/2026-10-04-muc-tieu-va-nguong-danh-gia-chien-luoc.md
  Class LastCalledTimestamp → scripts/heartbeat_check.py
  Method __new__ → scripts/heartbeat_check.py
```

### Bước 5: `git diff --stat`
```text
 DEPLOYMENT.md                                      |  14 +++
 ...10-04-muc-tieu-va-nguong-danh-gia-chien-luoc.md |   1 +
 scripts/backup_orderbook.sh                        |   9 +-
 scripts/fetch_dnse_vn30f_trades.py                 | 104 +++++++++++++++----
 scripts/heartbeat_check.py                         |  16 +++
 scripts/sched.sh                                   |  15 ++-
 tests/test_backup_orderbook.py                     |  74 ++++++++++++++
 tests/test_fetch_dnse_vn30f_trades.py              | 113 +++++++++++++++++++++
 tests/test_schedule_watch.py                       |   4 +-
 9 files changed, 323 insertions(+), 27 deletions(-)
```
