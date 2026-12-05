# Brief đợt 257 — VN30F đa khung (ngày + 1 giờ + 15 phút), đăng ký trước

Người giao: Lead (Claude). Người làm: Builder. Spec: mục H dòng 05/12/2026.
Builder **không commit, không push**. Báo lại qua link khi xong.

## 0. Bắt buộc trước khi viết code

- Chạy `node .gitnexus/run.cjs context <symbol> --repo .` cho mọi hàm có sẵn định dùng lại (mục 2); chạy `impact` nếu định sửa bất cứ thứ gì có sẵn — nhưng brief này **cấm sửa** file có sẵn (mục 6).
- Dùng `gitnexus` / `node .gitnexus/run.cjs`, không dùng `npx`.

## 1. Giả thuyết và tham số (CHỐT — không đổi sau khi thấy dữ liệu)

Chiến lược trong phiên trên hợp đồng VN30F front-month, 1 hợp đồng, được đánh cả hai chiều.

1. **Khung ngày — chiều cho phép.** Với phiên ngày d: lấy close của `E1VFVN30` trong `bars_daily` ở các phiên **< d** (không dùng close ngày d). `up` nếu close(d−1) > SMA_n(close đến d−1), `down` nếu <, bằng nhau thì không giao dịch. n ∈ {20, 50}.
2. **Khung 1 giờ — thiết lập.** Nến 1 giờ theo giờ đồng hồ trong phiên liên tục: [09:00,10:00), [10:00,11:00), [11:00,11:30), [13:00,14:00), [14:00,14:30) (nến lẻ chấp nhận). RSI(14) kiểu Wilder trên close nến 1 giờ, tính trên chuỗi nối các phiên hợp lệ theo thứ tự ngày (qua cả ngày roll hợp đồng).
   - Long: chiều `up` VÀ nến 1 giờ vừa đóng có RSI ≥ 40 trong khi nến 1 giờ trước đó RSI < 40.
   - Short: chiều `down` VÀ RSI ≤ 60 trong khi nến trước đó RSI > 60.
   - Thiết lập có hiệu lực cho **4 nến 15 phút** kế tiếp đóng sau thời điểm đóng nến 1 giờ đó (không vượt sang phiên khác).
3. **Khung 15 phút — điểm vào.** Nến 15 phút trong phiên liên tục ([09:00,09:15) … [14:15,14:30)). Trong cửa sổ thiết lập: long khi close nến 15m > high nến 15m liền trước; short khi close < low nến liền trước. Khớp vào = **giá lệnh khớp DNSE đầu tiên có thời điểm ≥ thời điểm đóng nến tín hiệu**.
4. **Thoát.**
   - Cắt lỗ: khoảng cách = min(k × ATR14_15m, 8,0 điểm), k ∈ {1,5; 2,5}; ATR14 Wilder trên nến 15m tại nến tín hiệu (chuỗi nối như RSI). Khớp cắt lỗ = giá của **lệnh khớp đầu tiên chạm hoặc vượt** mức cắt lỗ (giá đó, không phải mức cắt lỗ — trượt giá tính sẵn).
   - Hết giờ: lệnh khớp đầu tiên có thời điểm ≥ 14:25:00.
   - Không chốt lời.
5. **Quản lý.** Tối đa 1 vị thế mở. Lỗ thực trong ngày (điểm ròng, sau phí) ≥ 10 → không vào thêm lệnh nào trong ngày đó. Không vào lệnh ở **phiên đầu tiên của hợp đồng mới** (ngày roll) và trong 14 nến 1 giờ đầu của toàn chuỗi (khởi động RSI).
6. **Phí.** Mỗi chiều: `derivative_side_cost(P, 1, ...)` / `DERIVATIVE_CONTRACT_MULTIPLIER` (điểm), P = giá khớp chiều đó. Đọc chữ ký hàm trong `trading/derivative_position.py` và dùng đúng cách như `scripts/screen_vn30f_smc.py`.
7. **Lưới:** 2 (n) × 2 (k) = **4 cấu hình**. n_trials cho DSR = **41**.

## 2. Dữ liệu và niêm phong

- Lệnh khớp: `load_dnse_sessions` (`scripts/screen_vn30f_orderflow_dnse.py`) với start 2026-03-25, end **2026-09-24**; chỉ dùng phiên `is_valid` (luật hợp lệ của hàm đó, sẽ tự loại 28/08, 03/09, 04/09). Dùng `clean_trades` [(datetime, price)].
- Ngày: `bars_daily`, symbol `E1VFVN30`, truy vấn có điều kiện `ts < '2026-09-25'` **trong SQL**.
- **Cấm** mở bất kỳ file/dòng nào ngày ≥ 2026-09-25, cấm đọc `data/orderbook/`, `bars_derivative*`, `bars_tf`.
- Chia đôi: CHÍNH = 2026-03-25..2026-06-30, LẶP LẠI = 2026-07-01..2026-09-24 (theo ngày vào lệnh).

## 3. Hai chế độ CLI — `scripts/research257_vn30f_mtf.py`

- `--count`: sinh tín hiệu + mô phỏng vào/ra **chỉ để đếm số lệnh** từng cấu hình (tổng, CHÍNH, LẶP LẠI, số phiên hợp lệ). **Không in, không ghi bất kỳ giá trị lãi/lỗ, giá thoát, hay thống kê lợi nhuận nào.** Ghi `docs/research/dot257/count.json` + `count.md`. Cấu hình có tổng < 100 lệnh → `eligible=false`.
- `--measure`: từ chối (return 2) nếu `count.json` không tồn tại hoặc không có cấu hình eligible. Với cấu hình eligible:
  - điểm ròng/lệnh; trung bình, trung vị, tỉ lệ thắng; riêng CHÍNH và LẶP LẠI;
  - p một phía (H0: trung bình ≤ 0) bằng bootstrap theo **phiên** (gom lệnh theo ngày), 10.000 lần, seed 257; Holm trên các cấu hình eligible;
  - chuỗi P&L theo ngày (ngày không lệnh = 0) → DSR qua hàm có sẵn trong `scripts/overfit_core.py` (đọc chữ ký, n_trials=41);
  - MDD (điểm, theo equity đóng lệnh) và ngày lỗ lớn nhất;
  - **ĐẠT** khi đồng thời: Holm p < 0,05; trung bình > 0 ở cả CHÍNH và LẶP LẠI; DSR > 0,95; MDD ≤ 35 điểm.
  - Ghi `docs/research/dot257/result.md` + `trial_ledger.csv` (4 dòng, cả cấu hình không eligible).
- **Builder chỉ chạy `--count` trên dữ liệu thật.** `--measure` do Lead chạy một lần sau audit.

## 4. Test — `tests/test_research257_vn30f_mtf.py` (dữ liệu tổng hợp trong `tmp_path`)

Bắt buộc có, mỗi cái phải đỏ nếu logic tương ứng bị phá (không viết test tự đúng):
1. Chiều ngày chỉ dùng close < d: đổi close ngày d không làm đổi chiều của ngày d.
2. RSI cắt lên 40 tạo thiết lập; RSI đã ≥ 40 ở nến trước thì không.
3. Cửa sổ thiết lập hết sau đúng 4 nến 15m; tín hiệu ở nến thứ 5 bị bỏ.
4. Khớp vào = lệnh khớp đầu tiên sau đóng nến tín hiệu (không phải close nến).
5. Cắt lỗ khớp ở giá lệnh khớp chạm/vượt, kể cả khi nhảy qua mức (gap); trần 8 điểm áp dụng khi k×ATR > 8.
6. Thoát hết giờ ở lệnh khớp đầu tiên ≥ 14:25.
7. Ngừng ngày sau lỗ thực ≥ 10 điểm.
8. Không vào lệnh ở phiên đầu hợp đồng mới.
9. **Đầu-cuối `main(['--count'])`** trên thư mục tổng hợp gồm: một file bị cắt cụt, một phiên thưa, và một file ngày ≥ 2026-09-25 — spy hàm mở file để chứng minh file đó **không bao giờ được mở**; output count không chứa khoá lãi/lỗ nào.
10. Đầu-cuối `main(['--measure'])`: return 2 khi thiếu count.json; chạy được và ra đúng 4 dòng ledger khi có.
11. Truy vấn `bars_daily` mang điều kiện ngày < 2026-09-25 (kiểm chuỗi SQL hoặc tham số).
Không dùng DB thật trong test; tiêm hàm nạp dữ liệu.

## 5. Tiêu chí xong (Builder tự kiểm, dán output vào báo cáo)

- `uv run pytest tests/test_research257_vn30f_mtf.py -v` xanh; dán danh sách `def test_`.
- `uv run ruff check scripts/research257_vn30f_mtf.py tests/test_research257_vn30f_mtf.py` sạch.
- `PYTHONIOENCODING=utf-8 uv run python scripts/research257_vn30f_mtf.py --count` chạy trên dữ liệu thật; dán bảng số lệnh 4 cấu hình (không có lãi lỗ).
- `node .gitnexus/run.cjs detect-changes --scope all --repo .` — chỉ file mới.

## 6. Phạm vi

- Chỉ tạo mới: `scripts/research257_vn30f_mtf.py`, `tests/test_research257_vn30f_mtf.py`, `docs/research/dot257/*`.
- Được import (không sửa): `load_dnse_sessions`, `derivative_side_cost`, `DERIVATIVE_CONTRACT_MULTIPLIER`, hàm DSR trong `scripts/overfit_core.py`, lớp `Storage` nếu cần đọc DB.
- Không sửa file có sẵn nào, không dọn code xung quanh. Thấy vấn đề ngoài phạm vi → ghi cuối báo cáo.
- Chỗ nào brief mơ hồ: chọn cách bảo thủ (ít lệnh hơn / ít nhìn dữ liệu hơn) và ghi rõ trong báo cáo, không hỏi lại giữa chừng trừ khi bị chặn hoàn toàn.
