# Báo cáo IS đợt 250: gap mở cửa — C↑ (gap tăng)

## 1. Cảnh báo dữ liệu & bộ đếm sự kiện (§1–§2)
- Thiên lệch sống sót và chuỗi giá điều chỉnh chưa hoàn toàn.
- Rủi ro riêng của họ C: ngày giao dịch không hưởng quyền chưa điều chỉnh tạo gap giảm giả.
- Tổng sự kiện C↑ (gap tăng) hợp lệ sau loại trùng & trần ATC: **2679** trên **968** ngày.
- Bộ đếm loại trừ §2: đầu chuỗi `3315`, trùng 245 E3 `235`, trùng 249 D1 `19`, đóng cửa trần (`r_t ≥ band − 0.005`) `382`, còn lại `2679`.
- Bộ đếm lọc trước đầu chuỗi: quỹ `393`, không liền phiên `3942`, kịch biên mở `27145`, thanh khoản `< 1 tỷ` `41864`, không đầu chuỗi `1155`.

## 2. Kết quả theo cấu hình (H ∈ {3, 5, 10}, vào ATC phiên t)

| H | n | mean_X | median_X | X > 0 | sharpe_X | p_boot (tuần t) | p_holm | Bỏ (thiếu vào / thiếu ra / đang giữ) |
|---:|---:|---:|---:|---:|---:|---:|---:|:---|
| 3 | 2573 | -1.157% | -1.784% | 34.7% | -0.1706 | 1.0000 | 1.0000 | 0 / 9 / 97 |
| 5 | 2480 | -1.343% | -2.192% | 36.5% | -0.1568 | 1.0000 | 1.0000 | 0 / 2 / 197 |
| 10 | 2334 | -1.260% | -2.755% | 37.8% | -0.1041 | 1.0000 | 1.0000 | 0 / 1 / 344 |

## 3. Cổng IS (§4)
- **PBO (tháng của t, chỉ báo cáo):** `0.2169` (72 tháng)
- **Cấu hình chọn (max sharpe_X):** `H=10` (`sharpe_X=-0.1041`)
- **Cao nguyên (láng giềng 3↔5↔10 có mean_X > 0):** `False`
- **DSR (n_trials=38):** `0.0000` (ngưỡng ≥ 0.95)
- **Cổng n ≥ 100:** `True`; **mean_X > 0:** `False`; **p_holm < 0.05:** `False`
- **Kết luận:** **KHÔNG ĐẠT IS**

## 4. Mô tả theo năm & sàn (H=10)

### Theo năm (t)
| Năm | n | mean_X | X > 0 | sharpe_X |
|---:|---:|---:|---:|---:|
| 2017 | 186 | -1.503% | 33.9% | -0.1230 |
| 2018 | 204 | -3.106% | 34.3% | -0.3239 |
| 2019 | 123 | -0.925% | 38.2% | -0.0783 |
| 2020 | 338 | -0.105% | 41.1% | -0.0078 |
| 2021 | 810 | -1.676% | 34.3% | -0.1262 |
| 2022 | 673 | -0.773% | 42.3% | -0.0746 |

### IS bỏ năm 2022 (chỉ mô tả)
- `n=1661`, `mean_X=-1.457%`, `X > 0=35.9%`, `sharpe_X=-0.1144`

### Theo sàn
| Sàn | n | mean_X | X > 0 | sharpe_X |
|:---|---:|---:|---:|---:|
| HNX | 392 | -0.778% | 40.3% | -0.0548 |
| HOSE | 1572 | -0.959% | 38.5% | -0.0963 |
| UPCOM | 370 | -3.050% | 32.2% | -0.1800 |
