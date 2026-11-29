# Kết quả đợt 251: danh mục cổ tức tiền mặt cao, xoay vòng năm — KHÔNG ĐẠT IS (phép đo âm thứ 37)

- **Ngày đo:** 29/11/2026. Đây là giả thuyết #5 tháng 12 (vượt ngân sách mục F; chủ dự án duyệt).
- **Brief:** `docs/superpowers/plans/2026-11-29-brief-dot-251-co-tuc-tien-cao.md` (1745db1). Hạ tầng và mở khoá ở 0aa7135.
- **Báo cáo máy:** `docs/research/dot251/is_report.md`, `is_results.json`.

## Dữ liệu và kiểm chứng trước khi đọc tổng hợp

- **Cổ tức tiền:** nạp từ SSI `corporateActions`, 10.758 khoản 2016–2026 (bộ nạp d1da7b3).
  - Trước khi dùng đã sửa 5 lỗi bộ tách. Lỗi nặng nhất: 371 đợt phát hành quyền mua bị tính nhầm là cổ tức.
  - Đối chiếu với DNSE: NTC và PHR khớp.
- **Giá thô:** lấy từ SSI marketFile (612 + 5 mã).
  - Phủ 100% universe ở mọi ngày xoay.
  - % thay đổi khớp research244 99,96% trên 1,26 triệu cặp phiên. Ngày phải đổi từ UTC sang giờ VN (+7 giờ).
  - Kiểm kê ở `docs/research/dot251_kiemke/`.
- **Đầu vào IS:** Lead dựng `data/research251/is/rebalance_inputs.csv` (sha256 732d1583…5b0c). Lần đầu thiếu 5 mã sát ngưỡng thanh khoản, đã bổ sung trước khi giao việc.
- **Đối chiếu danh sách mã:** Researcher tính độc lập (oracle) danh sách mã chọn, khớp Builder **36/36** (6 ngày × 6 cấu hình, đúng cả thứ hạng).
- **Tính tay một năm:** Researcher tính tay năm 2022 của N10_M5B (rút bằng seed 251).
  - EW khớp hàm sản phẩm 12/12 tháng tới 1e-9.
  - Lợi suất tháng danh mục lệch ≤ 0,04 điểm % (làm tròn lô).
  - Cả năm: −33,97% (code) so với −34,06% (tính tay).
- **Chạy lại:** Builder chạy một lệnh mặc định; Lead chạy lại vào thư mục tạm, `is_results.json` trùng hoàn toàn.

## Kết quả (72 tháng, 01/2017–12/2022)

| Cấu hình | mean_X/tháng | sharpe_X | p (khối 3 tháng) | CAGR | MDD | CAGR EW | Phí/năm |
|---|---:|---:|---:|---:|---:|---:|---:|
| **N10, 1 tỷ (chọn)** | +0,54% | 0,125 | 0,166 | 15,73% | 45,21% | 7,83% | 1,30% |
| N20, 1 tỷ | +0,25% | 0,065 | 0,310 | 12,41% | 47,58% | 7,83% | 1,20% |
| N30, 1 tỷ | +0,35% | 0,098 | 0,224 | 13,33% | 45,28% | 7,83% | 1,09% |
| N10, 5 tỷ | +0,35% | 0,071 | 0,342 | 8,37% | 57,33% | 4,16% | 0,97% |
| N20, 5 tỷ | +0,25% | 0,073 | 0,289 | 7,65% | 55,38% | 4,16% | 0,97% |
| N30, 5 tỷ | +0,01% | 0,002 | 0,529 | 4,78% | 54,44% | 4,16% | 0,76% |

**Mốc so sánh:** ETF mua-và-giữ IS 9,29% / MDD 47,67%. 15% ETF + tiền gửi 6%: 7,04% / MDD 4,79%.

**Cổng (cấu hình chọn N10, 1 tỷ):**

| Điều kiện | Kết quả |
|---|---|
| Cao nguyên | Đạt |
| `mean_X > 0` và p < 0,05 | **Trượt** (p = 0,166) |
| MDD ≤ 31,78% | **Trượt** (45,21%) |
| CAGR ≥ 8,29% | Đạt (15,73%) |
| Số mã giữ ≥ 0,8 N | Đạt (10) |
| DSR ≥ 0,95 (`n_trials` 42) | **Trượt** (0,62) |

PBO = 0,83. **Không mở niêm phong.**

**Theo năm (N10, 1 tỷ; danh mục / EW):**

| Năm | Danh mục | EW |
|---|---:|---:|
| 2017 | +10,7% | +31,5% |
| 2018 | +3,9% | −13,3% |
| 2019 | +12,5% | −0,4% |
| 2020 | +91,9% | +41,1% |
| 2021 | +44,5% | +103,8% |
| 2022 | −32,8% | −51,9% |

Bỏ năm 2022 (chỉ mô tả): `mean_X` +0,20%/tháng.

## Đọc kết quả

- **Khác 36 họ trước:** cả 6 cấu hình đều có `mean_X > 0` và đều thắng rổ EW cùng universe về CAGR. Tuy vậy không cấu hình nào có ý nghĩa thống kê (p 0,17–0,53).
  - Lợi thế, nếu có, nằm ở chỗ **giảm lỗ năm xấu**: 2018 +3,9% so với −13,3%; 2022 −32,8% so với −51,9%.
  - Đổi lại, **thua năm bùng nổ**: 2017, 2021.
  - Đây là hồ sơ của nhân tố phòng thủ, gần họ biến động thấp (đợt 193).
- **MDD 45% gần bằng ETF (47,67%):** danh mục 100% cổ phiếu không đạt được ngưỡng ⅔ MDD ETF. Cổng này đúng thiết kế (spec mục B), không nới.
- **PBO 0,83 và DSR 0,62:** chọn đỉnh trong 6 cấu hình không đáng tin. Phần chênh giữa N10 và các cấu hình khác phần lớn là nhiễu.
- **Quan sát sau khi xem kết quả, không phải bằng chứng:**
  - kết hợp danh mục cổ tức với tiền gửi (như mốc 15% ETF + tiền gửi) có thể giảm MDD;
  - ngưỡng 1 tỷ tốt hơn 5 tỷ ở cả 3 mức N.

  Muốn đo phải đăng ký giả thuyết mới, trả thêm vào số lần thử, và IS 2017–2022 nay đã nhiễm cho họ này.
- **Lệch nhỏ so với brief:** báo cáo chỉ có turnover và phí trung bình cả kỳ, không tách theo năm, vì `research193_core.simulate_rotation` chỉ trả tổng. Không ảnh hưởng cổng nào.

## Hệ quả

- Số họ đã thử: 36 → **37** (`trial_ledger.PRIOR_NEGATIVE_FAMILIES`). `N_TRIALS_251` ghim 42 nên chạy lại vẫn ra đúng kết quả này; 245 suy ra từ sổ (chạy lại in 40).
- **Hạ tầng còn dùng được cho các giả thuyết sau:**
  - lịch sự kiện doanh nghiệp SSI 2016–2026 (`data/corporate_actions/`, gồm cả mua cổ phiếu quỹ);
  - giá thô SSI marketFile (`data/ssi_marketfile/1d/`).

  Cả hai chỉ dùng nội bộ, không lên git.
