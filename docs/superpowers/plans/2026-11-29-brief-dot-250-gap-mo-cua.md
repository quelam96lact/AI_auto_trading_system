# Brief đợt 250: gap mở cửa, hai chiều (ĐĂNG KÝ TRƯỚC)

- **Ngày đăng ký:** 29/11/2026. **Hai giả thuyết riêng:** C↓ (gap giảm → mua) = **#3 tháng 12**, C↑ (gap tăng → mua) = **#4 tháng 12**. Mỗi chiều có cổng riêng, kết luận riêng.
- **Nguồn:** chủ dự án 29/11: "Đăng ký họ C gap mở cửa làm giả thuyết tiếp"; chọn **đo cả hai chiều** và **vào lệnh ATC phiên t**. Họ C trong kiểm kê đợt 249 (`docs/research/dot249_kiemke/count_events.py`, candidate_C).
- **Cơ chế:**
  - C↓: tin xấu qua đêm làm giá mở cửa giảm sâu (chưa sàn); phản ứng thái quá của nhà đầu tư cá nhân → hồi trong vài phiên.
  - C↑: tin tốt qua đêm làm giá mở cửa tăng mạnh (chưa trần); thông tin thấm dần → tiếp diễn vài phiên.
- **Ước lượng trước của Lead:** thấp cho **cả hai**. Đợt 245: mã chạm trần khoá đảo chiều đi xuống (bằng chứng ngược C↑). Đợt 249: mã quét sàn rồi hồi tiếp tục yếu 2–3%/lệnh (bằng chứng ngược C↓). Chi phí khứ hồi ~0,76%. **0 ứng viên là kết quả hợp lệ.**
- **Khác 249:** sự kiện là gap lúc mở cửa (không phải biên độ trong phiên); vào lệnh tại giá đóng cửa của **chính phiên t** (ATC), không phải mở cửa `t+1`.

## 1. Dữ liệu

- IS: `data/research244/is/` (2016-01-04 → 2022-12-30). Niêm phong: `data/research244/v/`; **Builder không được đọc**; chỉ mở khi IS đạt, ghi `docs/holdout-unlock-log.md` trước.
- Cảnh báo thiên lệch sống sót và chuỗi giá điều chỉnh chưa hoàn toàn ghi vào báo cáo.
- **Rủi ro riêng của họ C:** ngày giao dịch không hưởng quyền chưa điều chỉnh tạo **gap giảm giả** (cổ tức tiền 3–6% nằm đúng vùng ngưỡng C↓). Kiểm ở §5 bước 2b trước khi đo.

## 2. Sự kiện (chốt trước)

Tại phiên `t` của mã `m` (không phải chứng chỉ quỹ theo `research237_core.is_fund_symbol`):
- `band` theo sàn (`exchanges.csv`): HOSE 0,07; HNX 0,10; UPCOM 0,15. Ngưỡng gap `thr = band × 4/7` (HOSE 4%, HNX ≈5,714%, UPCOM ≈8,571%).
- **Phiên liền kề:** mã có nến ở `t−1` = phiên ngay trước `t` trên `sessions.csv` (gap sau tạm ngừng không phải gap qua đêm → không tính). Đây là quy ước của kiểm kê, **khác** 245/249.
- `gap_t = open_t / close_{t−1} − 1`.
- **Không kịch biên lúc mở:** `−band + 0,005 < gap_t < band − 0,005`.
- **C↓:** `gap_t ≤ −thr`. **C↑:** `gap_t ≥ thr`.
- **Đầu chuỗi:** `|gap_{t−1}| < thr`, với `gap_{t−1} = open_{t−1} / close_{t−2} − 1` (nến `t−2` = nến liền trước của chính mã; không có → không phải sự kiện).
- **Thanh khoản:** GTGD trung bình 20 nến tới `t−1` (`close × volume`) ≥ 1 tỷ.
- **Cửa sổ IS:** `t` từ 2017-01-01 tới 2022-12-30.
- **Loại trùng (sau đầu chuỗi):** bỏ `(m, t)` là sự kiện E3 của 245 (`research245_core.detect_ceiling_events`) hoặc sự kiện D1 của 249 (`research249_core.detect_d1_events`), để ba họ độc lập.
- **Không mua được ở trần:** bỏ nếu `r_t = close_t / close_{t−1} − 1 ≥ band − 0,005` (lệnh ATC mua không khớp khi đóng cửa ở trần). Đếm riêng.

## 3. Giao dịch (3 cấu hình mỗi chiều)

- **Vào:** giá đóng cửa phiên `t` (ATC).
- **Ra:** giá đóng cửa phiên `t+H` (theo `sessions.csv`), `H ∈ {3, 5, 10}`. Thiếu nến ở `t+H` → bán ở nến gần nhất trong **`[t+2, t+H]`** (T+2 tính từ ngày mua `t`); không có → bỏ, đếm.
- Một mã đang giữ (cùng chiều) không vào lệnh mới: bỏ nếu `t ≤` ngày bán lệnh trước. Đếm.
- **Chi phí:** dùng `research245_core.compute_trade_net_return` (đã import `FEE_RATE`, `SELL_TAX_RATE`, `SLIPPAGE_BPS` từ `trading.paper_broker`).
- **Đối chứng EW:** universe không quỹ, có nến ở `t` và phiên bán, GTGD20 tới `t−1` ≥ 1 tỷ; lợi suất `close_t → close_exit`. `X_i = r_net,i − r_ew,i`.
- Hàm mô phỏng mới trong `research250_core.py` (245 cố định giá vào mở cửa `t+1`). Trả về `Trade245` để dùng lại thống kê 245; trường `entry_open` chứa **giá vào = close_t**, `entry_date = t` (ghi rõ trong docstring).

## 4. Thống kê và cổng — giống 245 §4

- Mỗi chiều, mỗi H: `n`, `mean_X`, trung vị, tỷ lệ `X > 0`, `sharpe_X`, p một phía bootstrap **cụm theo tuần lịch của `t`** (10.000 lần; **seed 250 cho C↓, 251 cho C↑**), Holm trên 3 H **trong từng chiều**. Theo năm, theo sàn, IS bỏ năm 2022 (chỉ mô tả).
- **PBO** (hàng = tháng của `t`, cột = H3/H5/H10): chỉ báo cáo.
- **Chọn:** `sharpe_X` lớn nhất. **Cao nguyên:** láng giềng (3↔5↔10) cùng dấu `mean_X > 0`.
- **Đạt IS:** `n ≥ 100`, `mean_X > 0`, p Holm < 0,05, cao nguyên đạt, **DSR ≥ 0,95**. `n_trials` **ghim hằng số**: C↓ = 3 + 34 = **37**; C↑ = 3 + 35 = **38** (C↓ tính là một họ đã thử dù kết quả ra sao).
- Không đạt → phép đo âm, không mở niêm phong chiều đó. Đạt → niêm phong một lần (cấu hình đã chọn, `mean_X > 0`, p < 0,05 một phía), rồi bước danh mục như 249 §4b (tiền mặt nhàn rỗi 4%/năm, kèm phương án 0%).

## 5. Các bước

1. **Researcher — đếm mẫu với định nghĩa §2 đầy đủ (chỉ sự kiện, không giá sau `t`).** Script `docs/research/dot250_kiemke/count_gap.py`, IS và niêm phong, theo từng bước lọc × năm × sàn × chiều, kể cả "loại trùng", "không mua được ở trần", và "đang giữ H=10" chỉ theo lịch phiên. Xuất thêm danh sách sự kiện IS `(symbol, t, exchange, chiều, gap_t)`. Lead chạy lại, điền §7. Chiều nào n < 100 sau mọi lọc → đóng chiều đó trước khi đo.
2. **Builder — hạ tầng:** `scripts/research250_core.py` (bộ dò C↓/C↑, mô phỏng vào ATC, EW), `scripts/research250_explore.py` (`--direction down|up`, `--events-only`, khoá `IS_UNLOCK = None` chặn chạy lợi nhuận trên IS thật), `tests/test_research250_core.py` trên dữ liệu giả. Test bắt buộc:
   - biên ngưỡng gap `±thr` và biên kịch `±(band − 0,005)` (trong/ngoài) cho cả 3 sàn;
   - phiên không liền kề (mã nghỉ phiên `t−1`) không phải sự kiện; đầu chuỗi;
   - thanh khoản chỉ dùng tới `t−1`; bỏ quỹ; bỏ `t` trước 2017; loader IS từ chối ngày > 2022-12-30;
   - loại trùng 245 E3 và 249 D1; bỏ khi `r_t ≥ band − 0,005`;
   - giá vào = `close_t`; bán sớm nhất `t+2`; quy tắc đang giữ dùng `t`; EW `close_t → close_exit` với GTGD20 tới `t−1` — so số **tính tay**;
   - `n_trials` 37/38 và seed 250/251 theo chiều;
   - test đầu–cuối `main()` trên dữ liệu giả ra đủ file báo cáo, và khoá chặn khi chưa mở.
2b. **Researcher oracle + kiểm không hưởng quyền:** chạy bộ dò của Builder `--events-only` trên IS, so từng dòng với danh sách bước 1 (lệch → dừng). Lead lấy mẫu ngẫu nhiên 30 sự kiện mỗi chiều (`random.Random(250)`), đối chiếu ngày giao dịch không hưởng quyền qua SSI; **> 10% mẫu C↓ trùng ngày không hưởng quyền → dừng C↓, thiết kế lại**.
3. **Mở khoá:** Lead đặt `IS_UNLOCK`; Researcher tính tay ≥ 5 lệnh mỗi chiều trước khi ai xem tổng hợp; Builder chạy IS hai chiều.
4. Lead audit, quyết cổng từng chiều, cập nhật số họ đã thử (+1 mỗi chiều đã đo), ghi kết quả.

## 6. Phạm vi file và điều cấm

- **Tạo:** `scripts/research250_core.py`, `scripts/research250_explore.py`, `tests/test_research250_core.py`, `docs/research/dot250/`, `docs/research/dot250_kiemke/` (Researcher).
- **Dùng lại bằng import, không sửa:** `scripts/research245_core.py`, `scripts/research249_core.py`, `scripts/research237_core.py`, `scripts/trial_ledger.py`. Thiếu gì → báo Lead.
- **Không sửa:** `trading/`, mọi file đợt khác.
- **Builder KHÔNG:** commit/push; DB; API; docker; `sched.sh`; `npx`; đọc `data/research244/v/`; thêm biến thể/bộ lọc/cấu hình/chiều; tính lợi nhuận trên dữ liệu thật trước khi mở khoá.
- Kiểm GitNexus trước khi sửa (`impact` cho mọi hàm import), `detect_changes` sau khi sửa. Dùng `node .gitnexus/run.cjs`, không `npx`. Chạy script dạng module: `uv run python -m scripts.research250_explore`.

## 7. Cỡ mẫu đếm trước

Researcher, `docs/research/dot250_kiemke/count_gap.py` (chỉ sự kiện, không giá sau `t`). Lead chạy lại 29/11: `counts_gap.json` (SHA256 cb1ec6e5…81fa) và `events_is.csv` (52be1453…79ce) trùng byte.

| Bước lọc | IS C↓ | IS C↑ | V C↓ | V C↑ |
|---|---:|---:|---:|---:|
| 0. `\|gap\| ≥ thr` | 93.408 | 77.700 | 39.967 | 38.568 |
| 1. Bỏ quỹ | 92.991 | 77.307 | 39.530 | 38.003 |
| 2. Phiên liền kề | 87.335 | 73.365 | 26.655 | 29.033 |
| 3. Không kịch biên lúc mở | 58.125 | 46.226 | 19.195 | 19.929 |
| 4. GTGD20 tới `t−1` ≥ 1 tỷ | 5.890 | 4.470 | 1.834 | 2.191 |
| 5. Đầu chuỗi | 4.497 | 3.314 | 1.438 | 1.672 |
| 6. Loại trùng 245 E3 / 249 D1 | 4.224 (−120/−153) | 3.060 (−235/−19) | 1.399 | 1.527 |
| 7. Bỏ đóng cửa ở trần | **4.212** | **2.678** | **1.398** | **1.382** |
| 8. Sau "đang giữ" H=10 (lịch phiên) | 3.315 | 2.334 | 1.199 | 1.228 |

- IS theo năm sau bước 7 (2017…2022): C↓ 225 / 517 / 197 / 725 / 885 / 1.663 (2022 = 39,5%); C↑ 214 / 224 / 133 / 382 / 943 / 782 (29,2%). Theo sàn: C↓ HOSE 3.165 / HNX 685 / UPCOM 362; C↑ 1.800 / 433 / 445.
- **Oracle bộ dò Builder** (`research250_core`, sai số 1e-12 như 245/249 — định nghĩa chính thức): C↓ 4.213, C↑ 2.679. Lead so từng dòng: 5 dòng lệch đều là giá trị nằm đúng biên (gap đúng −4% / +8,571% được tính; gap đúng −6,5% / +9,5% bị loại vì "<" nghiêm ngặt), Builder đúng nghĩa brief.
- Cổng n ≥ 100: **đạt** cả hai chiều, cả hai tập. Năm 2022 nặng → báo cáo phải có kết quả bỏ 2022.
