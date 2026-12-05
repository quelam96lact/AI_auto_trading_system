# Đếm số lệnh đợt 257 — VN30F đa khung (ngày + 1h + 15m)

- Tổng phiên đọc được: **126** | Phiên hợp lệ: **123** (CHÍNH: 67, LẶP LẠI: 56) | Không hợp lệ: 3
- Ngưỡng đủ điều kiện đo (`eligible`): tổng lệnh ≥ 100
- Quy ước bảo thủ cho điểm mơ hồ: mỗi thiết lập 1h chỉ vào tối đa 1 lệnh trong cửa sổ 4 nến 15m; không vào lệnh nếu thời điểm khớp >= 14:25:00; ngày roll là phiên hợp lệ đầu tiên có mã hợp đồng mới.

| Cấu hình | n (SMA ngày) | k (ATR 15m) | Tổng lệnh | CHÍNH | LẶP LẠI | Eligible |
|:---|---:|---:|---:|---:|---:|:---:|
| n20_k1.5 | 20 | 1.5 | 1 | 0 | 1 | false |
| n20_k2.5 | 20 | 2.5 | 1 | 0 | 1 | false |
| n50_k1.5 | 50 | 1.5 | 8 | 3 | 5 | false |
| n50_k2.5 | 50 | 2.5 | 8 | 3 | 5 | false |
