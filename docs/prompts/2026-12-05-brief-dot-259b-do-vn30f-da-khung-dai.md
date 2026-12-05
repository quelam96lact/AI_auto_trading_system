# Brief đợt 259b — Công cụ đo VN30F đa khung trên nến DNSE 2018–2026 (đăng ký trước)

Người giao: Lead. Người làm: Builder. Spec: mục H dòng 05/12/2026 (giả thuyết #7 tháng 12).
**Không commit, không push.** Ưu tiên cao: chủ dự án muốn chạy paper tuần sau.

## 0. Trước khi viết code
- `node .gitnexus/run.cjs context <symbol> --repo .` cho mọi hàm định dùng lại. Không `npx`.
- Được tham khảo/import (không sửa): `scripts/research257_vn30f_mtf.py` (`compute_wilder_rsi`, `compute_wilder_atr`, `compute_daily_direction`, `load_daily_closes`, `session_cluster_bootstrap_p`, `holm_adjusted_pvalues`, `compute_equity_mdd_and_worst_day`, …), `scripts/overfit_core.py` (DSR), `trading/derivative_position.py` (`derivative_side_cost`, `DERIVATIVE_CONTRACT_MULTIPLIER`).

## 1. Dữ liệu
- `data/dnse_ohlc/VN30F1M_{5m,15m,1h}.csv.gz` + `sessions.csv` (đợt 259a). `ts` = mốc BẮT ĐẦU nến, +07:00.
- Chỉ dùng phiên `complete == true`. Bỏ nến bắt đầu ≥ 14:30 (ATC) ở 5m/15m; nến 1h DNSE bắt đầu 09,10,11,13,14 — giờ đóng: 10:00, 11:00, 11:30, 14:00, 14:30.
- Ngày: `E1VFVN30` trong `bars_daily` (như 257, lọc ngày trong SQL).
- **IS = 2018-08-13..2023-12-31. HOLDOUT = 2024-01-01..2026-09-24.** Hàm nạp nhận `end` và cắt dữ liệu **trước** khi tính bất cứ gì; chế độ IS không được giữ dòng nào > 2023-12-31 trong bộ nhớ sau khi lọc (test). Chỉ báo (RSI/ATR) tính trên chuỗi nối các phiên complete theo thứ tự (qua roll).

## 2. Quy tắc (CHỐT)
1. Chiều ngày: close E1VFVN30 phiên < d so với SMA_n (n ∈ {20, 50}) — `up` / `down` / không giao dịch.
2. Lọc 1h: RSI14 Wilder của **nến 1h đã đóng gần nhất** (giờ đóng ≤ giờ đóng nến 15m tín hiệu) > 50 cho long, < 50 cho short.
3. Tín hiệu 15m: tại đóng nến 15m, RSI14 Wilder 15m ≥ 40 trong khi nến trước < 40 (long, cần `up` + lọc 1h long); ≤ 60 trong khi nến trước > 60 (short, cần `down` + lọc 1h short). Giờ đóng nến tín hiệu ≤ 14:15.
4. Vào lệnh: open của nến 5m bắt đầu đúng giờ đóng nến tín hiệu (không có → nến 5m kế tiếp trong cùng phiên; không có → bỏ), cộng trượt giá 0,2 điểm bất lợi.
5. Cắt lỗ: khoảng cách = min(k × ATR14 Wilder 15m tại nến tín hiệu, 8,0); mức tính từ giá vào thực. Kiểm trên từng nến 5m **kể cả nến vào lệnh**: open đã vượt mức → khớp ở open; low/high chạm mức → khớp ở mức; cộng trượt giá 0,2 điểm bất lợi.
6. Hết giờ: open nến 5m bắt đầu 14:25 (thiếu → close nến 5m cuối trước 14:30), trượt 0,2.
7. Tối đa 1 vị thế; tín hiệu khi đang có vị thế bị bỏ. Lỗ ròng thực trong ngày ≤ −10 điểm → không vào thêm. Không vào lệnh ở `is_roll_day`.
8. Phí như 257 (`derivative_side_cost` mỗi chiều, đổi ra điểm).
9. Lưới n ∈ {20, 50} × k ∈ {1,5; 2,5} = 4 cấu hình; n_trials = 41.

## 3. CLI `scripts/research259_vn30f_mtf_long.py`
- `--count`: chỉ số lệnh mỗi cấu hình trên IS (tổng, nửa 1 < 2021-04-01, nửa 2), số phiên — **không in/ghi lãi lỗ**. Ghi `docs/research/dot259/count.json|md`. Eligible = tổng IS ≥ 100.
- `--measure-is`: từ chối (2) nếu thiếu count.json / không cấu hình eligible. Cho mỗi cấu hình eligible: điểm ròng/lệnh (TB, trung vị, tỉ lệ thắng, theo hai nửa), p một phía bootstrap theo phiên (10.000, seed 259), Holm, DSR (chuỗi P&L ngày, ngày không lệnh = 0, n_trials 41), MDD điểm, ngày lỗ lớn nhất. ĐẠT IS = Holm p < 0,05 VÀ TB > 0 cả hai nửa VÀ DSR > 0,95 VÀ MDD ≤ 35. Ghi `result_is.md`, `trial_ledger.csv` (4 dòng), `is_pass.json` (cấu hình đạt + t-stat).
- `--measure-holdout`: từ chối (2) nếu thiếu `is_pass.json` hoặc không cấu hình đạt IS, hoặc `holdout_done.json` đã tồn tại (chạy **một lần**). Chọn cấu hình đạt IS có t-stat IS cao nhất; chạy trên HOLDOUT (chỉ báo khởi động bằng dữ liệu IS liền trước là được). ĐẠT = TB > 0, p một phía < 0,05, MDD ≤ 35. Ghi `result_holdout.md` và `holdout_done.json`.
- **Builder chỉ chạy `--count` trên dữ liệu thật.** `--measure-is` và `--measure-holdout` do Lead chạy.

## 4. Test `tests/test_research259_vn30f_mtf_long.py` (dữ liệu tổng hợp, không DB/mạng)
Mỗi test phải đỏ nếu logic bị phá:
1. Lọc 1h dùng nến 1h đã đóng (nến 1h đang chạy không được dùng).
2. RSI 15m cắt 40 sinh tín hiệu; không cắt thì không.
3. Vào ở open nến 5m đúng giờ + 0,2.
4. Cắt lỗ: gap qua mức → khớp open; chạm → khớp mức; nến vào lệnh cũng kiểm; trần 8 điểm.
5. Hết giờ 14:25.
6. Ngừng ngày −10; không vào lệnh ngày roll; tối đa 1 vị thế.
7. Chế độ IS không chứa dòng > 2023-12-31 sau khi nạp (kiểm dữ liệu trả về của hàm nạp).
8. `main(['--count'])` đầu-cuối: output không có khoá lãi lỗ.
9. `--measure-is` từ chối khi thiếu count; `--measure-holdout` từ chối khi thiếu is_pass, và từ chối lần thứ hai khi đã có `holdout_done.json`.
10. Đối chứng với 257: trên một phiên tổng hợp, RSI/ATR Wilder cho cùng giá trị với hàm của 257.

## 5. Tiêu chí xong (dán output)
pytest file mới + `tests/test_scripts_convention.py` xanh (dán `def test_`), ruff sạch, `--count` thật (bảng 4 cấu hình, không lãi lỗ), `node .gitnexus/run.cjs detect-changes --scope all --repo .`.

## 6. Phạm vi
Chỉ tạo mới `scripts/research259_vn30f_mtf_long.py`, `tests/test_research259_vn30f_mtf_long.py`, `docs/research/dot259/count.*`. Không sửa file có sẵn. Mơ hồ → chọn bảo thủ, ghi rõ trong báo cáo.
