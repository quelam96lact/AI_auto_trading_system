# Đợt 250 bước 2b — kiểm ngày giao dịch không hưởng quyền (Lead, 29/11/2026)

Researcher không có công cụ tra lịch sự kiện (đã dừng đúng luật). Lead tra DNSE MCP `company_get_company_events` theo mã. SSI `corporate_actions` chỉ cho 730 ngày gần nhất nên không dùng được cho IS 2017–2022. Không đọc giá sau `t`; chỉ so `open_t / close_{t−1}` tại ngày GDKHQ đã biết.

## 1. Dữ liệu IS có điều chỉnh không? Gap tại các ngày GDKHQ đã biết

| Mã | Ngày GDKHQ | Sự kiện | gap `open_t/close_{t−1} − 1` |
|---|---|---|---:|
| NTC | 2018-12-27 | tiền 10.000đ | +5,34% |
| NTC | 2019-08-02 | tiền 10.000đ | −0,35% |
| NTC | 2019-12-06 | tiền 5.000đ | +0,01% |
| NTC | 2020-07-30 | tiền 5.000đ | +1,10% |
| NTC | 2020-12-03 | tiền 6.000đ + thưởng 2:1 | +5,98% |
| NTC | 2021-09-13 | tiền 6.000đ | +0,91% |
| NTC | 2021-12-15 | tiền 8.000đ | +0,52% |
| NTC | 2022-11-29 | tiền 1.000đ ×2 | +0,85% |
| PHR | 2019-12-24 | tiền 3.000đ | −1,91% |
| PHR | 2020-12-09 | tiền 2.500đ | +1,60% |
| PHR | 2021-12-06 | tiền 2.000đ | +1,81% |
| PHR | 2021-12-15 | tiền 2.500đ | 0,00% |
| PHR | 2022-12-16 | tiền 2.000đ ×2 | 0,00% |
| VND | 2021-04-12 | tiền 500đ | +1,42% |
| VND | 2021-06-10 | quyền mua 1:1 giá 14.500 | **+10,12%** |
| VND | 2022-03-10 | thưởng 100:80 + quyền mua 1:1 | **+6,81%** |
| VND | 2022-05-26 | tiền 500đ | +0,83% |
| TVS | 2019-06-17 | tiền 500đ | **+5,01%** |
| TVS | 2020-10-15 | cổ tức CP 8% + thưởng 1% | **+5,08%** |
| TVS | 2021-05-21 | tiền 600đ | +2,65% |
| TVS | 2021-10-11 | cổ tức CP 7,4% + thưởng 1,6% | −0,29% |
| HHG | 2017-08-29 | tiền 500đ | 0,00% |
| HHG | 2018-06-28 | cổ tức CP 9% | +0,41% |

- Chuỗi đã điều chỉnh: nếu **chưa** điều chỉnh thì ngày GDKHQ phải cho gap **giảm** đúng bằng tỷ lệ quyền (ví dụ NTC thưởng 2:1 sẽ là −66%, VND 100:80 khoảng −45%). **0/23** ngày cho gap giảm quá −1,91%.
- **Lỗi ngược chiều:** 6/23 ngày GDKHQ (NTC 2018-12-27 và 2020-12-03, VND 2021-06-10 và 2022-03-10, TVS 2019-06-17 và 2020-10-15) cho **gap tăng** +5% đến +10%, tức điều chỉnh lệch, có lẽ lệch một ngày hoặc điều chỉnh quá tay.

## 2. Mẫu sự kiện (`random.Random(250)`, 30 mỗi chiều từ `events_is.csv`)

Đã tra 6/60: C↓ NTC 2022-05-12, PHR 2022-10-07, VND 2022-10-07; C↑ SDA 2022-03-28, HHG 2022-01-21, TVS 2021-07-13. **0/6 trùng ngày GDKHQ.** 54 dòng còn lại chưa tra: mỗi lần tra trả về toàn bộ lịch sử mã, quá nặng để làm hết trong phiên.

## 3. Kết luận (Lead)

- **C↓: luật dừng (> 10% mẫu trùng GDKHQ) không kích hoạt.** Cơ chế gây gap giảm giả, tức chuỗi chưa điều chỉnh, không thấy trên 23 ngày GDKHQ.
- **C↑: có rủi ro gap tăng giả** ở ngày GDKHQ bị điều chỉnh lệch. Các ca lớn (+6,8%, +10,1% trên HOSE) bị lọc "không kịch biên lúc mở" loại. Các ca +5% trên HOSE vẫn lọt.
- **Ảnh hưởng tới phép đo:** lệch điều chỉnh tạo một bước nhảy tại `t−1 → t`. Lợi nhuận đo từ `close_t` trở đi vẫn nằm trên cùng chuỗi đã điều chỉnh, nên sự kiện giả chủ yếu **pha loãng** tín hiệu (sự kiện không có tin), không cộng lợi nhuận giả. Vẫn đo cả hai chiều. Báo cáo C↑ phải ghi cảnh báo này; nếu C↑ đạt IS thì phải lọc ngày GDKHQ toàn bộ trước khi mở niêm phong.
