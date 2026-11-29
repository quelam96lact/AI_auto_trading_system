# Báo cáo IS đợt 250: gap mở cửa — C↓ (gap giảm)

## 1. Cảnh báo dữ liệu & bộ đếm sự kiện (§1–§2)
- Thiên lệch sống sót và chuỗi giá điều chỉnh chưa hoàn toàn.
- Rủi ro riêng của họ C: ngày giao dịch không hưởng quyền chưa điều chỉnh tạo gap giảm giả.
- Tổng sự kiện C↓ (gap giảm) hợp lệ sau loại trùng & trần ATC: **4213** trên **987** ngày.
- Bộ đếm loại trừ §2: đầu chuỗi `4499`, trùng 245 E3 `120`, trùng 249 D1 `154`, đóng cửa trần (`r_t ≥ band − 0.005`) `12`, còn lại `4213`.
- Bộ đếm lọc trước đầu chuỗi: quỹ `417`, không liền phiên `5656`, kịch biên mở `29218`, thanh khoản `< 1 tỷ` `52271`, không đầu chuỗi `1394`.

## 2. Kết quả theo cấu hình (H ∈ {3, 5, 10}, vào ATC phiên t)

| H | n | mean_X | median_X | X > 0 | sharpe_X | p_boot (tuần t) | p_holm | Bỏ (thiếu vào / thiếu ra / đang giữ) |
|---:|---:|---:|---:|---:|---:|---:|---:|:---|
| 3 | 3920 | -0.873% | -1.136% | 40.2% | -0.1381 | 1.0000 | 1.0000 | 0 / 29 / 264 |
| 5 | 3688 | -0.942% | -1.450% | 40.5% | -0.1134 | 1.0000 | 1.0000 | 0 / 14 / 511 |
| 10 | 3308 | -1.118% | -1.725% | 41.1% | -0.1005 | 1.0000 | 1.0000 | 0 / 8 / 897 |

## 3. Cổng IS (§4)
- **PBO (tháng của t, chỉ báo cáo):** `0.7596` (72 tháng)
- **Cấu hình chọn (max sharpe_X):** `H=10` (`sharpe_X=-0.1005`)
- **Cao nguyên (láng giềng 3↔5↔10 có mean_X > 0):** `False`
- **DSR (n_trials=37):** `0.0000` (ngưỡng ≥ 0.95)
- **Cổng n ≥ 100:** `True`; **mean_X > 0:** `False`; **p_holm < 0.05:** `False`
- **Kết luận:** **KHÔNG ĐẠT IS**

## 4. Mô tả theo năm & sàn (H=10)

### Theo năm (t)
| Năm | n | mean_X | X > 0 | sharpe_X |
|---:|---:|---:|---:|---:|
| 2017 | 191 | -2.340% | 36.6% | -0.1815 |
| 2018 | 412 | -1.220% | 41.5% | -0.1111 |
| 2019 | 161 | -0.774% | 42.2% | -0.0765 |
| 2020 | 556 | -1.053% | 38.8% | -0.1034 |
| 2021 | 735 | -1.334% | 38.4% | -0.1199 |
| 2022 | 1253 | -0.843% | 44.2% | -0.0739 |

### IS bỏ năm 2022 (chỉ mô tả)
- `n=2055`, `mean_X=-1.285%`, `X > 0=39.3%`, `sharpe_X=-0.1173`

### Theo sàn
| Sàn | n | mean_X | X > 0 | sharpe_X |
|:---|---:|---:|---:|---:|
| HNX | 556 | -0.564% | 42.3% | -0.0389 |
| HOSE | 2451 | -1.131% | 41.0% | -0.1217 |
| UPCOM | 301 | -2.033% | 40.5% | -0.1240 |
