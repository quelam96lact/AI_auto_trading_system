# Brief đợt 249: chạm sàn trong phiên rồi hồi (D1) — ĐĂNG KÝ TRƯỚC

- **Ngày đăng ký:** 28/11/2026. **Giả thuyết #2 tháng 12.** Phép đo IS chỉ chạy **sau khi đợt 245 đã có kết luận IS** và không sớm hơn 01/12/2026. Trước đó chỉ làm hạ tầng (§5 bước 1–2), **không ai tính lợi nhuận sau sự kiện**.
- **Nguồn:** chủ dự án muốn nghiên cứu giao dịch **không dùng chỉ báo** (28/11), chọn mục tiêu "thắng ETF" và duyệt D1 (28/11). Kiểm kê 4 họ ở `docs/research/dot249_kiemke/` (Researcher, chỉ đếm): B "ngày hoảng loạn" đóng vì n (IS 50 ngày); A "sàn khoá" loại vì trùng đợt 240 cao; C "gap mở cửa" để sau (hai chiều = hai giả thuyết).
- **Cơ chế:** lệnh bán giải chấp/cắt lỗ đẩy giá chạm sàn trong phiên, bên mua lớn hấp thụ hết và kéo giá đóng cửa về ≥ tham chiếu → bên bán đã cạn, cầu kiểm soát cuối phiên; có thể tiếp diễn vài phiên. Khác đợt 240 ở chỗ mã **không** ở trạng thái giảm khi đóng cửa (`r_t ≥ 0`); khác 245 (chạm trần khoá).
- **Ước lượng trước của Lead:** thấp. Mẫu nến "rút chân" là kiến thức phổ thông; giá mở cửa `t+1` có thể đã phản ánh; chi phí khứ hồi ~0,76%. **0 ứng viên là kết quả hợp lệ.**
- **Cỡ mẫu đã đếm trước** (Researcher, định nghĩa §2, `count_d1_v2.py`): IS 1.886 / niêm phong 643 sự kiện sau loại trùng 245 — đạt n ≥ 100; chi tiết §7.

## 1. Dữ liệu

- IS: `data/research244/is/` (2016-01-04 → 2022-12-30; sha256 trong `manifest.json`).
- Niêm phong: `data/research244/v/` (2022-10-03 → 2026-11-13); **Builder không được đọc**; chỉ mở ở bước 6, ghi `docs/holdout-unlock-log.md` trước.
- Cảnh báo thiên lệch sống sót (spec H 10/10) và chuỗi giá điều chỉnh chưa hoàn toàn (245 mã bị loại) ghi vào báo cáo. **Lưu ý riêng cho D1:** ngày giao dịch không hưởng quyền chưa điều chỉnh có thể tạo "chạm sàn" giả; biên `−band − 0,02` chặn phần lớn, phần còn lại ghi vào báo cáo dưới dạng số sự kiện có `l_t < −band − 0,005` theo năm.

## 2. Sự kiện D1 (chốt trước)

Tại phiên `t` của mã `m` (không phải chứng chỉ quỹ theo `research237_core.is_fund_symbol`):
- **`t−1` = nến liền trước của chính mã** (như đợt 245), không bắt buộc phiên liền kề trên `sessions.csv`. Bỏ nến đầu tiên của mã.
- `band` theo sàn trong `exchanges.csv`: HOSE 0,07; HNX 0,10; UPCOM 0,15.
- **Chạm sàn trong phiên:** `l_t = low_t / close_{t−1} − 1` thoả `−band − 0,02 ≤ l_t ≤ −band + 0,005`.
- **Hồi:** `close_t ≥ close_{t−1}` và `r_t = close_t / close_{t−1} − 1 ≤ band + 0,02`.
- **Đầu chuỗi:** nến `t−1` của mã không thoả D1.
- **Thanh khoản:** GTGD trung bình 20 nến tới `t−1` (`close × volume`) ≥ 1 tỷ.
- **Cửa sổ sự kiện IS:** `t` từ 2017-01-01 tới 2022-12-30; dữ liệu 2016 chỉ làm nền thanh khoản/đầu chuỗi.
- **Loại trùng 245 (chốt 28/11, trước khi đo):** bỏ `(m, t)` đồng thời là sự kiện E3 của đợt 245 (dùng `research245_core.detect_ceiling_events` trên IS). Lý do: 14,5% sự kiện D1 IS là phiên "quét sàn rồi kéo trần khoá"; giữ lại thì D1 đo lại một phần 245 và hai họ không độc lập. Áp dụng sau bước đầu chuỗi (đầu chuỗi xét trên D1 chưa loại).

## 3. Giao dịch (3 cấu hình) — giống hệt đợt 245 §3

- **Vào:** giá mở cửa phiên `t+1` (theo `sessions.csv`). Không có nến `t+1` → bỏ, đếm.
- **Ra:** giá đóng cửa phiên `t+H`, `H ∈ {3, 5, 10}`. Thiếu nến ở `t+H` → bán ở nến gần nhất trong **`[t+3, t+H]`** (T+2); không có → bỏ, đếm.
- Một mã đang giữ không vào lệnh mới (bỏ, đếm).
- **Chi phí:** `FEE_RATE`, `SELL_TAX_RATE`, `SLIPPAGE_BPS` import từ `trading.paper_broker`. Không gõ lại hằng số.
- **Đối chứng:** EW cùng cửa sổ của universe (không quỹ, có nến ở `t+1` và phiên bán, GTGD20 tới `t` ≥ 1 tỷ). `X_i = r_net,i − r_ew,i`.
- **Dùng lại bằng import** `simulate_horizon`, `evaluate_is_gates` và các hàm thống kê của `scripts/research245_core.py`; **không sao chép, không sửa** file đó. Bộ dò D1 trả về đối tượng có `symbol`, `event_date`, `exchange` để đưa vào `simulate_horizon`.

## 4. Thống kê và cổng — giống 245 §4, chỉ khác `n_trials` và seed

- Mỗi cấu hình: `n`, `mean_X`, trung vị, tỷ lệ `X > 0`, `sharpe_X` theo lệnh, p một phía bootstrap **cụm theo tuần lịch của `t+1`** (10.000 lần, **seed 249**), Holm trên 3 cấu hình. Báo theo năm, theo sàn (chỉ mô tả).
- **PBO** (`trial_ledger.pbo_for_exploration`, hàng = tháng của `t+1`, cột = H3/H5/H10): chỉ báo cáo.
- **Chọn:** `sharpe_X` lớn nhất. **Cao nguyên:** láng giềng (3↔5↔10) cùng dấu `mean_X > 0`; trượt → dừng.
- **Đạt IS:** `n ≥ 100`, `mean_X > 0`, p Holm < 0,05, cao nguyên đạt, **DSR ≥ 0,95** với `n_trials = 3 + số họ đã đo trước đó`. Số họ đã đo = `PRIOR_NEGATIVE_FAMILIES` **sau khi Lead cập nhật kết quả 245** (245 âm → 33; 245 không âm vẫn +1 họ đã thử → truyền `n_trials` tường minh = 3 + 33 = 36). Không đạt → phép đo âm tiếp theo, không mở niêm phong.
- **Niêm phong (một lần):** cấu hình đã chọn, `mean_X > 0` và p < 0,05 một phía. Đạt → bước danh mục (§4b) trước paper forward.

### 4b. Bước danh mục (chỉ khi niêm phong đạt; brief riêng)

- Thống kê theo lệnh chưa phải danh mục: phải đo MDD danh mục ≤ 4,7% và lợi suất năm so với mốc ETF + tiền gửi trước paper.
- **Tiền mặt nhàn rỗi** (chủ dự án 28/11: SSI sinh lời tự động trên tiền mặt): tính **4%/năm**, theo ngày lịch / 365, cộng dồn mỗi ngày. Báo **kèm phương án 0%** để thấy phần lợi nhuận đến từ tiền nhàn rỗi. Quy tắc này **không** thay đổi cổng theo lệnh ở §4.

**Dời mốc 29/11 (chủ dự án quyết):** phép đo IS chạy từ **29/11/2026** thay vì 01/12. Điều kiện "245 đã có kết luận IS" đã thoả (04466be, âm thứ 33; `n_trials` = 36, 93428f3). Chỉ đổi ngày; §2–§4 giữ nguyên, chưa ai tính lợi nhuận sau sự kiện D1 trước quyết định này, niêm phong vẫn đóng. Vẫn là giả thuyết #2 tháng 12.

## 5. Các bước

1. **Builder:** `scripts/research249_core.py` (bộ dò D1 §2, nối vào hàm 245), `scripts/research249_explore.py` (IS → `docs/research/dot249/`, chế độ `--events-only`, chặn chạy lợi nhuận trên dữ liệu thật khi chưa mở khoá), `tests/test_research249_core.py` trên dữ liệu giả. Test bắt buộc:
   - biên `l_t` tại `−band − 0,02` và `−band + 0,005` (trong/ngoài) cho cả 3 sàn;
   - `close_t == close_{t−1}` là sự kiện; `close_t < close_{t−1}` không phải;
   - `t−1` là nến của chính mã khi có ngày nghỉ riêng/tạm ngừng ở giữa;
   - đầu chuỗi; thanh khoản chỉ dùng tới `t−1`; bỏ quỹ và nến đầu; bỏ `t` trước 2017;
   - loader IS từ chối ngày > 2022-12-30;
   - test đầu–cuối `main()` trên dữ liệu giả ra đủ file báo cáo, và khoá chặn khi chưa mở.
2. **Researcher oracle (trước khi đo, không giá sau sự kiện):** chạy bộ dò của Builder ở `--events-only` trên IS, so từng dòng với `count_d1_v2.py`; lệch → dừng, giải thích.
3. **Sau khi 245 có kết luận IS (và ≥ 01/12):** Lead đặt `IS_UNLOCK` của 249; Researcher tính tay ≥ 5 lệnh (seed 249) trước khi ai xem tổng hợp; rồi Builder chạy IS.
4. Lead audit, quyết cổng, cập nhật số họ đã thử, ghi spec H.

## 6. Phạm vi file và điều cấm

- **Tạo:** `scripts/research249_core.py`, `scripts/research249_explore.py`, `tests/test_research249_core.py`, `docs/research/dot249/`.
- **Không sửa:** `scripts/research245_core.py`, `scripts/research245_explore.py`, `scripts/trial_ledger.py`, `trading/`, mọi file đợt khác. Thấy vấn đề ngoài phạm vi → báo Lead.
- **Builder KHÔNG:** commit/push; DB; API; docker; `sched.sh`; `npx`; đọc `data/research244/v/`; thêm biến thể/bộ lọc/cấu hình (D1b, D2, D3 trong kiểm kê **không** được đo); tính lợi nhuận trên dữ liệu thật trước khi mở khoá.
- Kiểm GitNexus trước khi sửa (`gitnexus_impact` cho mọi hàm import từ 245), `gitnexus_detect_changes` sau khi sửa. Dùng `gitnexus` / `node .gitnexus/run.cjs`, không `npx`.

## 7. Cỡ mẫu đếm trước (Researcher, `docs/research/dot249_kiemke/count_d1_v2.py`)

Chỉ đếm sự kiện, không giá sau `t`. Lead chạy lại 28/11: JSON trùng từng byte.

| Bước lọc | IS 2017–2022 | IS theo năm (2017…2022) | Niêm phong 2023–11/2026 | V theo năm (2023…2026) |
|---|---:|---|---:|---|
| 0. Chạm sàn trong phiên | 54.996 | | 24.609 | |
| 1. + hồi (`close_t ≥ close_{t−1}`) | 12.529 | | 4.599 | |
| 2. Bỏ quỹ | 12.413 | | 4.510 | |
| 3. GTGD20 tới `t−1` ≥ 1 tỷ | 2.324 | | 732 | |
| 4. Đầu chuỗi | 2.207 | 149 / 207 / 96 / 256 / 501 / 998 | 687 | 163 / 149 / 243 / 132 |
| 4b. Loại trùng E3 245 | **1.886** | 136 / 186 / 86 / 229 / 458 / 791 | **643** | 155 / 141 / 223 / 124 |
| 5. Sau "đang giữ" H=10 (chỉ lịch phiên) | 1.585 | 108 / 162 / 73 / 200 / 396 / 646 | 588 | 142 / 121 / 210 / 115 |

- Theo sàn sau 4b: IS HOSE 1.397 / HNX 424 / UPCOM 65; V 367 / 237 / 39.
- Trùng 245: IS 321/2.207 (14,5%), V 44/687 (6,4%) — chênh lệch ghi vào báo cáo.
- **Cảnh báo tập trung:** năm 2022 chiếm 42% IS sau 4b; báo cáo phải có kết quả theo năm và kết quả IS bỏ năm 2022 (chỉ mô tả, không phải cổng).
- Cổng n ≥ 100: **đạt** ở cả hai tập.
