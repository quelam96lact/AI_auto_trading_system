# Brief đợt 251: danh mục cổ tức tiền mặt cao, xoay vòng năm (ĐĂNG KÝ TRƯỚC — chủ dự án duyệt 29/11)

- **Ngày:** 29/11/2026. **Giả thuyết #5 tháng 12.** Chủ dự án chọn hướng này ngày 29/11 ("Làm hướng 1"). Đây là giả thuyết đầu tiên dùng dữ liệu ngoài giá và khối lượng sau đợt 210.
- **Khuôn:** đợt 193/237 (danh mục xoay vòng, `research193_core.simulate_rotation` qua `select_fn`) và đợt 245 (một tập IS duy nhất, niêm phong mở một lần). Luật nào không nêu lại ở đây thì giữ như brief 237.
- **Vai trò:**
  - **Lead:** dựng đầu vào IS (§1.3); chạy niêm phong.
  - **Builder:** viết code + test, chạy IS **một lần**. Không commit/push.
  - **Researcher:** song song, không xem code Builder, tính độc lập danh sách mã được chọn và lợi suất cổ tức.
- **Niêm phong:** `data/research244/v/`, `data/corporate_actions/`, `data/ssi_marketfile/`. Builder **không đọc** ba thư mục này; chỉ đọc `data/research244/is/` và `data/research251/is/`.

## 0. Giả thuyết

- **Cơ chế:** mã trả cổ tức tiền cao so với giá thường có dòng tiền thật, ít bị đầu cơ và bị định giá thấp. Nhân tố này tương đối bền ở thị trường cận biên. Xoay năm nên phí thấp (≈ 0,8%/năm nếu thay hết danh mục).
- **Một ý tưởng `I1_DIVYIELD`, 6 cấu hình.** Chỉ mua, không học máy, không đòn bẩy, không thêm bộ lọc.
- **Ước lượng trước của Lead:** thấp–trung bình. Rủi ro đã biết:
  - gần họ "biến động thấp" (đợt 193, đã đóng);
  - "bẫy lợi suất": giá vừa sụt làm lợi suất trông cao;
  - thiên lệch sống sót (mã đã huỷ không có trong dữ liệu);
  - IS chỉ có 6 năm xoay.

  **0 ứng viên là kết quả hợp lệ.**

## 1. Dữ liệu

1. **Giá để tính lợi nhuận:** `data/research244/is/` (giá đã điều chỉnh ngược, gồm cả cổ tức tiền nên là tổng lợi suất), 2016-01-04 → 2022-12-30.
2. **Cổ tức tiền:** `data/corporate_actions/cash_dividends.csv`, Lead nạp từ SSI `corporateActions` ngày 29/11 (bộ nạp d1da7b3). Kiểm kê và độ phủ ở `docs/research/dot251_kiemke/`.
3. **Đầu vào IS (Lead dựng, Builder chỉ đọc file này):** `data/research251/is/rebalance_inputs.csv` gồm `r, r_minus, symbol, raw_close_r_minus, cash_div_12m_vnd, n_div_events`. Dựng như sau:
   - Với mỗi ngày xoay IS `r` (§2.1) và mọi mã không phải quỹ có nến ở `r⁻` trong research244:
     - `raw_close_r_minus` = `close_price` (giá thô) của SSI marketFile tại `r⁻`, với ngày VN = (`trading_date` + 7 giờ);
     - `cash_div_12m_vnd` = tổng `vnd_per_share` có `exright_date` ∈ (`r⁻` − 365 ngày, `r⁻`].
   - Không có giá thô hoặc giá thô ≤ 0 → không ghi dòng.
   - Ghi kèm `manifest.json` (sha256, số dòng mỗi `r`). Dữ liệu SSI chỉ dùng nội bộ: file nằm trong `data/` (gitignored), không chép dòng nào vào `docs/`.
4. **Đã kiểm trước** (`docs/research/dot251_kiemke/raw_price_check.md`):
   - giá thô phủ 100% universe ở mọi ngày xoay;
   - % thay đổi khớp research244 99,96% trên 1,26 triệu cặp phiên không sự kiện (lệch ±1 phiên chỉ khớp ~13%).

## 2. Luật (chốt)

### 2.1 Lịch

- **Ngày xoay IS** `r` = phiên cuối mỗi năm 2016…2021 trên `sessions.csv`: 30/12/2016, 29/12/2017, 28/12/2018, 31/12/2019, 31/12/2020, 31/12/2021.
- **Kết thúc:** 30/12/2022, bán hết. `r⁻` = phiên liền trước `r`. Điểm tính tại `r⁻`, giao dịch tại `r` theo `simulate_rotation` (bán trước, mua sau, xử lý trần/sàn khoá như 193).

### 2.2 Universe tại `r`

- không phải quỹ (`E1VFVN30`, `FU*`);
- có nến ở `r⁻`;
- `is_liquid(bars, t, min_turnover=M)` tại nến `r⁻`;
- ≥ 250 nến tới hết `r⁻`;
- có dòng trong `rebalance_inputs.csv` tại `r`.

### 2.3 Điểm và chọn mã

- `DY = cash_div_12m_vnd / raw_close_r_minus`. Chỉ xét mã có `DY > 0`.
- Giữ `N` mã có `DY` cao nhất, hoà điểm xếp A→Z, tỷ trọng đều. Ít hơn `N` mã đủ điều kiện → giữ hết, phần trống để tiền mặt (lãi 0%).
- **Lưới:** `N ∈ {10, 20, 30}` × `M ∈ {1 tỷ, 5 tỷ}` = 6 cấu hình. Láng giềng cao nguyên: `N` 10↔20↔30 cùng `M`; `M` 1↔5 tỷ cùng `N`.

### 2.4 Chuỗi tháng và đối chứng

- **Danh mục:** lợi suất tháng `R_m` lấy từ NAV ngày của `simulate_rotation` tại phiên cuối mỗi tháng (01/2017 … 12/2022 = 72 tháng). Đã gồm phí và thuế (`trading.paper_broker`).
- **Đối chứng EW:** trung bình đều lợi suất tháng (giá đã điều chỉnh, close cuối tháng → close cuối tháng) của mọi mã trong universe §2.2 tại `r` gần nhất trước tháng `m`. Không phí. Mã mất nến giữa năm thì bỏ khỏi trung bình tháng đó.
- `X_m = R_m − EW_m`.

## 3. Thống kê và cổng IS

1. Mỗi cấu hình in:
   - `mean_X`, `sharpe_X` tháng; p một phía bootstrap khối 3 tháng (10.000 lần, seed 251);
   - CAGR, MDD (NAV ngày), CAGR của EW;
   - số mã giữ TB; turnover và phí theo năm;
   - kết quả theo năm và bỏ năm 2022 (chỉ mô tả).
2. **Chọn:** `sharpe_X` lớn nhất. **Cao nguyên:** mọi láng giềng có `mean_X > 0` và `sharpe_X ≥ 50%` cấu hình chọn. Trượt thì dừng.
3. **Đạt IS** khi cấu hình chọn thoả cả bốn:
   1. `mean_X > 0` và p < 0,05;
   2. **MDD ≤ 31,78%** (= ⅔ × 47,67%, MDD mua-và-giữ `E1VFVN30` 30/12/2016 → 30/12/2022, Lead tính 29/11 trước khi có kết quả chiến lược);
   3. **CAGR ≥ 8,29%** (= 9,29% − 1 điểm). Mốc 15% ETF + 85% tiền gửi 6% cùng IS là 7,04%/MDD 4,79% (đợt 165), in để so;
   4. số mã giữ TB ≥ 0,8 × N.
4. **DSR** trên `X_m` của cấu hình chọn: `n_trials = 6 + 36 = 42` (`PRIOR_NEGATIVE_FAMILIES` = 36), ngưỡng ≥ 0,95. PBO (hàng = tháng, cột = 6 cấu hình) chỉ báo cáo.
5. Không đạt → phép đo âm thứ 37, không mở niêm phong.

## 4. Niêm phong (Lead, một lần, chỉ khi IS đạt)

- Ngày xoay 30/12/2022 … 31/12/2025, kết thúc 13/11/2026. Lead dựng `data/research251/v/` cùng cách §1.3. Ghi `docs/holdout-unlock-log.md` trước khi chạy.
- **Đạt khi:**
  - `mean_X > 0` (p < 0,05);
  - MDD ≤ ⅔ MDD ETF và CAGR ≥ CAGR ETF − 1 điểm cùng giai đoạn;
  - CAGR > mốc 15% ETF + tiền gửi cùng giai đoạn;
  - số mã giữ TB ≥ 0,8 × N.
- Qua → bước danh mục và paper forward (tiền mặt nhàn rỗi 4%, kèm phương án 0%, như 249 §4b).

## 5. Các bước

1. **Lead:** dựng `data/research251/is/` (§1.3) và manifest. Kiểm bằng cách đếm số dòng mỗi `r` so với universe ở `dot251_kiemke/counts_universe.json`.
2. **Builder:** `scripts/research251_core.py`, `scripts/research251_explore.py` (khoá `IS_UNLOCK = None`), `tests/test_research251_core.py` trên dữ liệu giả. Test bắt buộc, mỗi phép phá làm đỏ một test gọi đúng hàm sản phẩm:
   - DY tính tại `r⁻`, không phải `r`;
   - cổ tức có `exright = r⁻` được tính, `exright = r⁻ − 365` không;
   - dùng giá thô chứ không phải giá điều chỉnh (dữ liệu giả có hai giá khác nhau làm đổi thứ hạng);
   - giữ DY **cao** nhất; bỏ mã `DY = 0`;
   - thiếu mã → tiền mặt;
   - universe (quỹ, thanh khoản tới `r⁻`, 250 nến);
   - `X_m` và EW so với số tính tay;
   - cổng (đủ 4 điều kiện), cao nguyên hai chiều, DSR với `n_trials` 42;
   - khoá chặn chạy IS thật khi chưa mở;
   - test đầu–cuối `main()` trên dữ liệu giả.
3. **Researcher:** tính độc lập danh sách mã chọn tại 6 ngày xoay cho cả 6 cấu hình (chỉ đọc `data/research251/is/` + `research244/is`, không tính lợi nhuận). Lead so với Builder ở chế độ `--selections-only` (không tính lợi nhuận).
4. **Lead:** mở khoá; Researcher tính tay NAV một năm của một cấu hình (seed 251 chọn) trước khi ai xem tổng hợp; Builder chạy IS; Lead chạy lại độc lập, quyết cổng, cập nhật sổ.

## 6. Phạm vi file và điều cấm

- **Tạo:** `scripts/research251_core.py`, `scripts/research251_explore.py`, `tests/test_research251_core.py`, `docs/research/dot251/`.
- **Import, không sửa:**
  - `research193_core` (`simulate_rotation` qua `select_fn`, `calculate_rotation_metrics`, `is_ceiling_locked`);
  - `research191_exits` (`is_liquid`);
  - `research237_core.is_fund_symbol`;
  - `research245_core.load_is_data`;
  - `trial_ledger`;
  - `research188_core.deflated_sharpe`.

  Thiếu tham số → báo Lead, không sửa.
- **Builder KHÔNG:** commit/push; DB; API; docker; `sched.sh`; `npx`; đọc `data/research244/v/`, `data/corporate_actions/`, `data/ssi_marketfile/`; thêm cấu hình/bộ lọc; tính lợi nhuận trên dữ liệu thật trước khi mở khoá.
- GitNexus `impact` trước khi dùng mỗi hàm import; `detect_changes` sau khi sửa; `node .gitnexus/run.cjs`, không `npx`.
