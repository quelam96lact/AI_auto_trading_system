# Báo cáo nghiên cứu đợt 254 — Mốc chuẩn ETF + tiền nhàn rỗi ở vốn 50 triệu

Ngày thực hiện: 04/12/2026.  
Brief: `docs/superpowers/plans/2026-12-04-brief-dot-254-moc-chuan-von-50-trieu.md`.  
Script đo lường: `scripts/measure_benchmark_capital.py`.  
Test kiểm chứng: `tests/test_measure_benchmark_capital.py`.

> **Lưu ý phạm vi:** Đây **không phải** giả thuyết chiến lược mới; đây là phép đo tính hiện thực của mốc chuẩn Đợt 165 (`15% E1VFVN30 + tiền gửi`, xoay năm) khi vốn thực là **50 triệu đồng**, làm tròn lô **100 ccq** (`LOT = 100`), và đối chiếu tiền gửi **6%/năm** với phương án **4%/năm**.

---

## 1. Ngữ cảnh GitNexus trước khi viết

Chạy `node .gitnexus/run.cjs context` (GitNexus `1.6.12`, index commit `2f51400`, repo `AI_auto_trading_system`):

- `EtfDepositStrategy.on_day` (`Method:trading/daily_engine/strategy.py:EtfDepositStrategy.on_day#1`, dòng 80–106):
  - `incoming.calls`: các test trong `tests/test_daily_engine_etf_deposit.py` (`test_mutation_f_target_uses_nav_not_cash_and_floors_to_lot_100`, `test_mutation_g_...`, `test_mutation_h_...`, `test_mutation_i_...`).
  - `outgoing.calls`: `Method:trading/daily_engine/strategy.py:DailyContext.bars#2`.
- Các hàm `per_side_rate`, `read_is_bars`, `cagr`, `max_drawdown`, `clean_bars`, `bar_date`: `node .gitnexus/run.cjs context --repo AI_auto_trading_system <symbol>` trả `Symbol not found` trong index hiện tại (index chậm 2 commit so với HEAD; `node .gitnexus/run.cjs query` vẫn thấy file `scripts/measure_etf_deposit_mix.py` và `tests/test_measure_etf_deposit_mix.py`). Vì vậy đã đọc trực tiếp mã nguồn các file gốc trước khi viết.

---

## 2. Bước 1: Tái lập số Đợt 165 (kiểm chứng bắt buộc)

Cấu hình chi phí nhập trực tiếp từ `trading/paper_broker.py` (qua `per_side_rate` của `scripts/measure_etf_deposit_mix.py`):
- `FEE_RATE = 0.0028` (`0,28%`), `SELL_TAX_RATE = 0.0010` (`0,10%`), `SLIPPAGE_BPS = 5` (`0,05%`).
- Dữ liệu `E1VFVN30` từ `bars_daily`:
  - `IS`: **1.498 phiên** (`2017-01-03 -> 2022-12-30`, `drop = 0`).
  - `2023 -> 2026-09-30` (mốc niêm phong Đợt 165): **930 phiên**.
  - `2023 -> 2026-12-03` (mới nhất trong `bars_daily`): **975 phiên** (`drop = 0`).

Kết quả đối chiếu hàng `(w = 15%, lot = 0, r = 6%, xoay năm)`:

| Giai đoạn | Vốn | CAGR đo được | MDD đo được | Kỳ vọng Đợt 165 | Sai lệch | Kết luận |
|---|---:|---:|---:|---:|---:|---|
| `IS (2017-01-03..2022-12-30)` | 50M | `7,0382%` | `4,7888%` | `7,04% / 4,79%` | `0,0018 / 0,0012 điểm %` | **KHỚP** ($\le 0,01\text{pp}$) |
| `IS (2017-01-03..2022-12-30)` | 100M | `7,0382%` | `4,7888%` | `7,04% / 4,79%` | `0,0018 / 0,0012 điểm %` | **KHỚP** (bất biến theo vốn) |
| `2023-01-03..2026-09-30` | 50M | `8,3042%` | `2,1990%` | `8,30% / 2,20%` | `0,0042 / 0,0010 điểm %` | **KHỚP** ($\le 0,01\text{pp}$) |
| `2023-01-03..2026-09-30` | 100M | `8,3042%` | `2,1990%` | `8,30% / 2,20%` | `0,0042 / 0,0010 điểm %` | **KHỚP** (bất biến theo vốn) |

---

## 3. Bảng kết quả đầy đủ 16 cấu hình (8 cấu hình × 2 giai đoạn)

Lệnh chạy: `uv run python scripts/measure_benchmark_capital.py` (`w = 15%` cố định, xoay năm tại `OPEN` phiên đầu năm mới; với `lot = 100`: mua đầu = `floor(w * NAV / open / 100) * 100`, xoay năm chỉ đặt lệnh khi `|target - pos| >= 100`).

| Giai đoạn | Vốn | Lô | $r$ | CAGR | MDD | Tỷ trọng ETF TB | Số lệnh | Tổng phí (đồng) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `IS 2017-2022` | 50M | 0 | 6% | 7,04% | 4,79% | 15,20% | 6 | 62.895 |
| `IS 2017-2022` | 50M | 0 | 4% | 5,33% | 5,10% | 15,33% | 6 | 62.681 |
| `IS 2017-2022` | 50M | 100 | 6% | 6,99% | 4,51% | 14,35% | 5 | 61.174 |
| `IS 2017-2022` | 50M | 100 | 4% | 5,27% | 5,10% | 14,60% | 5 | 61.326 |
| `IS 2017-2022` | 100M | 0 | 6% | 7,04% | 4,79% | 15,20% | 6 | 125.791 |
| `IS 2017-2022` | 100M | 0 | 4% | 5,33% | 5,10% | 15,33% | 6 | 125.361 |
| `IS 2017-2022` | 100M | 100 | 6% | 6,99% | 4,51% | 14,35% | 5 | 122.349 |
| `IS 2017-2022` | 100M | 100 | 4% | 5,27% | 5,10% | 14,81% | 6 | 122.501 |
| `2023->2026-12-03` | 50M | 0 | 6% | 7,86% | 2,20% | 15,87% | 4 | 45.734 |
| `2023->2026-12-03` | 50M | 0 | 4% | 6,15% | 2,43% | 16,00% | 4 | 46.944 |
| `2023->2026-12-03` | 50M | 100 | 6% | 7,69% | 1,99% | 13,84% | 3 | 48.587 |
| `2023->2026-12-03` | 50M | 100 | 4% | 5,98% | 2,22% | 14,25% | 3 | 48.587 |
| `2023->2026-12-03` | 100M | 0 | 6% | 7,86% | 2,20% | 15,87% | 4 | 91.468 |
| `2023->2026-12-03` | 100M | 0 | 4% | 6,15% | 2,43% | 16,00% | 4 | 93.888 |
| `2023->2026-12-03` | 100M | 100 | 6% | 7,80% | 2,00% | 15,01% | 3 | 87.029 |
| `2023->2026-12-03` | 100M | 100 | 4% | 6,12% | 2,22% | 15,47% | 3 | 87.029 |

---

## 4. Trả lời 2 câu hỏi chính

### Câu hỏi 1: Ở vốn 50 triệu, làm tròn lô 100 ccq làm tỷ trọng ETF thực tế còn bao nhiêu, lệch CAGR/MDD bao nhiêu so với mô phỏng cổ phần lẻ của Đợt 165?

- **Giai đoạn IS (`2017-2022`, giá E1VFVN30 ~10.190–20.000đ):**
  - Với `r = 6%`: tỷ trọng ETF trung bình giảm từ **15,20%** (`lot=0`) xuống **14,35%** (`lot=100`, lệch **-0,85 điểm %**); CAGR giảm nhẹ từ **7,04%** xuống **6,99%** (**-0,05 điểm %**); MDD giảm từ **4,79%** xuống **4,51%** (**-0,28 điểm %**); số lệnh từ 6 xuống 5.
  - Với `r = 4%`: tỷ trọng ETF trung bình giảm từ **15,33%** xuống **14,60%** (**-0,73 điểm %**); CAGR giảm từ **5,33%** xuống **5,27%** (**-0,06 điểm %**); MDD giữ nguyên **5,10%**.
- **Giai đoạn `2023 -> 2026-12-03` (giá E1VFVN30 cao hơn, ~17.000–35.000đ, mỗi lô 100 ccq tương đương ~3,5–7% tổng vốn 50 triệu):**
  - Với `r = 6%`: tỷ trọng ETF trung bình thực tế giảm xuống **13,84%** so với **15,87%** (`lot=0`, lệch **-2,03 điểm %**). CAGR giảm từ **7,86%** xuống **7,69%** (**-0,17 điểm %**); MDD giảm từ **2,20%** xuống **1,99%** (**-0,21 điểm %**); số lệnh giảm từ 4 xuống 3.
  - Với `r = 4%`: tỷ trọng ETF trung bình giảm từ **16,00%** xuống **14,25%** (**-1,75 điểm %**); CAGR giảm từ **6,15%** xuống **5,98%** (**-0,17 điểm %**); MDD giảm từ **2,43%** xuống **2,22%** (**-0,21 điểm %**).
  - *(Đối chiếu ở mức vốn 100M, `lot=100` ở `2023+`: tỷ trọng ETF giữ được **15,01%** (`r=6%`) / **15,47%** (`r=4%`), CAGR chỉ lệch **-0,06** / **-0,03 điểm %** so với `lot=0`.)*

### Câu hỏi 2: Tiền nhàn rỗi 6%/năm (kỳ hạn 12 tháng) so với "sinh lời tự động" SSI 4%/năm

- Chuyển phần tiền nhàn rỗi (~85–86% tổng vốn) từ **6%/năm** xuống **4%/năm** làm **CAGR toàn danh mục giảm ~1,68–1,72 điểm %** ở mọi cấu hình:
  - Ở **50M, lô 100**:
    - `IS 2017-2022`: **6,99% -> 5,27%** (**-1,72 điểm %**), MDD tăng từ **4,51% -> 5,10%** (**+0,59 điểm %**).
    - `2023 -> 2026-12-03`: **7,69% -> 5,98%** (**-1,71 điểm %**), MDD tăng từ **1,99% -> 2,22%** (**+0,23 điểm %**).
  - Ở **100M, lô 100**:
    - `IS 2017-2022`: **6,99% -> 5,27%** (**-1,72 điểm %**), MDD **4,51% -> 5,10%**.
    - `2023 -> 2026-12-03`: **7,80% -> 6,12%** (**-1,68 điểm %**), MDD **2,00% -> 2,22%**.
- Lý do MDD nhích lên khi giảm `r`: lãi tiền mặt tích lũy hàng ngày đóng vai trò vùng đệm trong các đợt ETF giảm; đệm thấp hơn từ `6%` xuống `4%` khiến MDD danh mục tăng thêm ~0,2–0,6 điểm %.

---

## 5. Các giá trị chưa xác minh & câu hỏi cho Lead

1. **Điều kiện gói "sinh lời tự động" 4%/năm của SSI (CHƯA XÁC MINH từ nguồn chính thức):**
   - Chưa kiểm chứng: hạn mức số dư tối thiểu/tối đa được hưởng 4%/năm, cơ sở tính ngày (`365` hay `360`), có khấu trừ thuế TNCN trên tiền lãi hay không, và thời điểm cut-off tự động rút/nộp khi đặt lệnh mua ETF ngày xoay năm. Mô phỏng hiện giả định lãi kép theo ngày lịch `(1 + r) ** (days / 365)`, không thuế lãi, rút không độ trễ — giống Đợt 165.
2. **Phí giao dịch tối thiểu mỗi lệnh nếu có (CHƯA XÁC MINH ngoài `trading/paper_broker.py`):**
   - `trading/paper_broker.py` dùng thuần tỷ lệ (`FEE_RATE = 0,0028`, `SELL_TAX_RATE = 0,0010`, `SLIPPAGE_BPS = 5`), **không** có phí tối thiểu mỗi lệnh (`min_fee`). Với vốn 50M và lô 100 ccq, các lệnh xoay năm có giá trị nhỏ (~2–3,5 triệu đồng cho 100 ccq), nên phí tỷ lệ 0,28% chỉ khoảng ~6.000–12.000đ/lệnh.
   - **Câu hỏi cho Lead:** nếu tài khoản SSI thực tế của chủ dự án có áp mức phí tối thiểu/lệnh (hoặc thuế lãi tiền gửi/chế độ rút gửi kỳ hạn 12 tháng ngày xoay năm), Lead có muốn kiểm tra biểu phí thực tế để đánh giá độ nhạy thêm hay giữ nguyên chuẩn `paper_broker.py` làm mốc tham chiếu?
3. **Khác biệt vận hành với `daily_engine`:** Mô phỏng này khớp tại `OPEN` phiên đầu năm mới như Đợt 165; `trading/daily_engine/strategy.py` (`EtfDepositStrategy`) tính `qty` theo `close` phiên cuối năm và gửi lệnh khớp ở `OPEN` phiên đầu năm sau (độ lệch nhỏ ở điểm làm tròn sát biên 100 ccq).

---

## 6. Kết quả kiểm chứng kỹ thuật

- `uv run pytest tests/test_measure_benchmark_capital.py -v`: **6 passed** trong 0,74s (`test_a`..`test_e` + `test_verify_dot_165_fails_on_mismatched_series`).
- `uv run ruff check scripts tests`: **All checks passed** (0 lỗi).
- Không sửa bất kỳ file có sẵn nào; chỉ tạo đúng 3 file mới (`scripts/measure_benchmark_capital.py`, `tests/test_measure_benchmark_capital.py`, `docs/research/2026-12-dot-254-moc-chuan-von-50-trieu.md`).
