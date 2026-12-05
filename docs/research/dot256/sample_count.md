# Đợt 256-0 — Đếm mẫu sự kiện MUA CỔ PHIẾU QUỸ (không đọc giá)

- Nguồn duy nhất: `data/corporate_actions/all_events.csv` (`110,791` dòng tổng cộng).
- Số dòng chứa `"co phieu quy"` (không phân biệt dấu/hoa-thường): **1,212** dòng.
- Cột `exchange` khác rỗng toàn file: `0 / 110,791` (trong nhóm cổ phiếu quỹ: `0 / 1,212`).

## 1. Quy tắc phân loại tiêu đề (4 nhóm)

Chuẩn hóa `eventTitle`: chuyển `đ/Đ -> d/D`, bỏ dấu Unicode NFD, viết thường, lấy phần sau dấu `-` đầu tiên (nếu có), gộp khoảng trắng. Áp dụng tuần tự theo thứ tự ưu tiên:

1. **(d) Nghị quyết / khác** nếu khớp `\bnghi quyet\b`.
2. **(c) Bán cổ phiếu quỹ** nếu khớp `\bban\b` (bao gồm đăng ký bán, đã bán, bán thành công/thất bại, điều chỉnh kết quả bán, sử dụng CPQ bán ESOP).
3. **(b) Kết quả đã mua / thực hiện mua** nếu khớp `\b(da mua|thanh cong|bat thanh|khong mua|da thu hoi)\b` (kiểm trước từ khóa `thuong` để không nhầm dòng thu hồi cổ phiếu thưởng ESOP).
4. **(d) Nghị quyết / khác** nếu khớp `\b(chia|thuong|tra co tuc|huy|khong duoc phep giao dich|thuc hien quyen mua|su dung|phan phoi)\b`.
5. **(a) Đăng ký / công bố kế hoạch mua** nếu khớp đồng thời `\b(dang ky|dang ki)\b` và `\b(mua|thu hoi)\b`.
6. **(d) Nghị quyết / khác** nếu khớp `\b(phat hanh|dieu chinh|gia han|chuyen nhuong)\b` (ví dụ phát hành cổ phiếu quỹ cho NLĐ).
7. **(b) Kết quả đã mua / thực hiện mua** (mặc định còn lại): các tiêu đề mua/thu hồi không ghi `đăng ký` (chủ yếu là mẫu rút gọn `SYM - Mua cổ phiếu quỹ` giai đoạn 2018–04/2021).

| Nhóm | Mô tả | Số dòng (2016–2026) |
|---|---|---:|
| `a` | (a) Đăng ký / công bố kế hoạch mua | 214 |
| `b` | (b) Kết quả đã mua / thực hiện mua | 554 |
| `c` | (c) Bán cổ phiếu quỹ | 388 |
| `d` | (d) Nghị quyết / khác | 56 |
| **Tổng** | Tất cả dòng chứa `co phieu quy` | **1,212** |

## 2. Kiểm tra `issueDate` cho nhóm (a)

- Tổng số dòng nhóm `(a)`: **214**
- Số dòng có `issueDate` hợp lệ (`YYYY/MM/DD`): **214 / 214 (100.00%)**
- Tỷ lệ thiếu / lỗi `issueDate`: **0 / 214 (0.00%)**
- Dòng nhóm `(a)` có nêu cụm `từ ngày DD/MM/YYYY` trong tiêu đề: **42** dòng -> khớp 100% `issueDate == từ ngày` (**42/42**).
- Dòng nhóm `(a)` không có ngày đầy đủ `DD/MM/YYYY` trong tiêu đề (dạng rút gọn `SYM - Đăng ký Mua cổ phiếu quỹ` hoặc `trong tháng M/YYYY`): **172** dòng.
- **Nhận xét về ý nghĩa ngày**: `issueDate` trong nhóm `(a)` là **ngày bắt đầu hiệu lực giao dịch (`từ ngày`)** đối với các tiêu đề chi tiết (thường sau ngày nộp công bố thông tin lên UBCK/Sở ~7 ngày làm việc, không gây look-ahead nếu vào lệnh từ `issueDate` trở đi). Tuy nhiên ở giai đoạn 2020–01/2021, mẫu rút gọn `Đăng ký Mua cổ phiếu quỹ` đôi khi trùng chính xác `issueDate` với dòng `Mua cổ phiếu quỹ` / `Đã mua` cùng mã (ví dụ `DIG 2020/04/25`, `CTD 2021/01/28`), cho thấy `issueDate` giai đoạn này có thể bị gán theo ngày chốt/kết thúc hoặc ngày đồng bộ feed.

## 3. Quy tắc khử trùng

- Khóa sự kiện: `(symbol, đợt đăng ký)`. Sắp xếp các dòng nhóm `(a)` theo `(symbol, issueDate, thứ tự dòng CSV)`.
- Với mỗi `symbol`, giữ bản ghi đầu tiên làm mốc đợt `d_anchor`; mọi bản ghi kế tiếp có `(issueDate - d_anchor).days <= 30` được gộp vào cùng đợt (bỏ `7` dòng lặp). Bản ghi có khoảng cách `> 30` ngày mở đợt mới.

## 4. Bảng đếm nhóm (a) theo năm và theo sàn

### 4.1 Theo năm (2016–2026)

| Giai đoạn / Năm | Nhóm (a) trước khử trùng | Nhóm (a) sau khử trùng (30 ngày) | Ghi chú |
|---|---:|---:|---|
| 2016 | 30 | 29 |  |
| 2017 | 53 | 48 |  |
| 2018 | 3 | 3 | Feed gộp về `Mua cổ phiếu quỹ`, mất tiền tố `Đăng ký` |
| 2019 | 0 | 0 | Feed gộp về `Mua cổ phiếu quỹ`, mất tiền tố `Đăng ký` |
| 2020 | 64 | 63 | Feed dùng `Đăng ký Mua cổ phiếu quỹ` (không ghi khối lượng/ESOP) |
| 2021 | 17 | 17 |  |
| 2022 | 7 | 7 |  |
| **IS (2017–2022)** | **144** | **138** | **Cửa sổ In-Sample** |
| 2023 (OOS, chỉ đếm) | 8 | 8 | Không xem chi tiết sự kiện |
| 2024 (OOS, chỉ đếm) | 8 | 8 | Không xem chi tiết sự kiện |
| 2025 (OOS, chỉ đếm) | 7 | 7 | Không xem chi tiết sự kiện |
| 2026 (OOS, chỉ đếm) | 17 | 17 | Không xem chi tiết sự kiện |
| **2023+ (Tổng OOS)** | **40** | **40** | **Chỉ đếm tổng** |
| **Tổng toàn bộ (2016–2026)** | **214** | **207** | |

### 4.2 Theo sàn (`exchange`)

| Giá trị cột `exchange` | Số sự kiện nhóm (a) sau khử trùng |
|---|---:|
| `(trong)` | 207 |

## 5. Kết luận CỔNG (Gate n >= 100 trong IS 2017–2022)

- **CỔNG `n >= 100` trong IS (2017–2022): `DAT`** (`n = 138` sự kiện độc lập sau khử trùng 30 ngày; trước khử trùng `144`).
- **Cảnh báo chất lượng mẫu cần Lead xem xét trước khi đăng ký giả thuyết**:
  1. Trong `138` sự kiện IS, có ít nhất `13` sự kiện ghi rõ ESOP / cổ phiếu lô lẻ / thu hồi nhân viên nghỉ việc ngay trong tiêu đề (tập trung ở 2017 và 2021–2022). Riêng năm 2020 (`63` sự kiện) tiêu đề rút gọn thành `SYM - Đăng ký Mua cổ phiếu quỹ` nên không lọc được ESOP/lô lẻ chỉ bằng tiêu đề.
  2. Giai đoạn 2018–2019 gần như trống (`3` + `0` sự kiện) do `all_events.csv` gộp hết thành `SYM - Mua cổ phiếu quỹ` (`118` + `139` dòng, lẫn với báo cáo kết quả và báo cáo định kỳ hàng tháng như `MBS`, `FTS`, `SSI`).
  3. Cần quyết định ở bước thiết kế giả thuyết xem có chấp nhận dữ liệu `all_events.csv` (nhiễu ESOP/lô lẻ ở 2020 và khuyết 2018–2019) hay phải bổ sung nguồn công bố thông tin chính thức (HOSE/HNX/UBCK) và lọc bỏ ESOP/lô lẻ (có thể kéo số lượng IS thực chất xuống dưới 100).

## 6. 30 dòng mẫu ngẫu nhiên kiểm tay (seed = 256)

| # | `issueDate` | `symbol` | `eventTitle` | Nhóm gán |
|---:|---|---|---|---|
| 1 | `2023/04/03` | `GDT` | GDT - Đã mua 83.200 cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 2 | `2020/04/29` | `VCS` | VCS - Mua cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 3 | `2021/06/29` | `MWG` | MWG - Đã mua 120.698 cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 4 | `2020/11/17` | `TPH` | TPH - Bán cổ phiếu quỹ | `c` ((c) Bán cổ phiếu quỹ) |
| 5 | `2020/12/17` | `AGG` | AGG -  Đăng ký Mua cổ phiếu quỹ | `a` ((a) Đăng ký / công bố kế hoạch mua) |
| 6 | `2016/10/05` | `IMP` | IMP-Đăng ký mua lại 10.300 cổ phiếu làm cổ phiếu quỹ | `a` ((a) Đăng ký / công bố kế hoạch mua) |
| 7 | `2021/12/16` | `PTC` | PTC - Đăng ký bán 1.700.000 cổ phiếu quỹ | `c` ((c) Bán cổ phiếu quỹ) |
| 8 | `2019/06/25` | `HDC` | HDC - Bán cổ phiếu quỹ | `c` ((c) Bán cổ phiếu quỹ) |
| 9 | `2024/01/04` | `CTD` | CTD - Đăng ký phát hành cho NLĐ từ 713.295 cổ phiếu quỹ | `d` ((d) Nghị quyết / khác) |
| 10 | `2018/08/15` | `VNB` | VNB - Mua cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 11 | `2020/02/25` | `SBA` | SBA - Mua cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 12 | `2020/05/14` | `ITQ` | ITQ - Mua cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 13 | `2025/12/05` | `ELC` | ELC - Đăng ký mua 15.120 cổ phiếu quỹ | `a` ((a) Đăng ký / công bố kế hoạch mua) |
| 14 | `2020/05/27` | `GDT` | GDT -  Đăng ký Mua cổ phiếu quỹ | `a` ((a) Đăng ký / công bố kế hoạch mua) |
| 15 | `2020/06/26` | `FMC` | FMC -  Đăng ký Mua cổ phiếu quỹ | `a` ((a) Đăng ký / công bố kế hoạch mua) |
| 16 | `2017/09/07` | `VND` | VND-Đăng ký bán 6.000.000 cổ phiếu quỹ từ ngày 07/09/2017 đến ngày 06/10/2017 | `c` ((c) Bán cổ phiếu quỹ) |
| 17 | `2025/07/01` | `INN` | INN - Đã bán 27.800 cổ phiếu quỹ | `c` ((c) Bán cổ phiếu quỹ) |
| 18 | `2020/02/21` | `SSI` | SSI - Mua cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 19 | `2025/12/12` | `CMG` | CMG - Đã mua 14.900 cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 20 | `2018/06/30` | `VCI` | VCI - Bán cổ phiếu quỹ | `c` ((c) Bán cổ phiếu quỹ) |
| 21 | `2019/11/06` | `VND` | VND - Mua cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 22 | `2016/12/30` | `NDN` | NDN-Đã mua thành công 2.500.000 cổ phiếu làm cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 23 | `2025/01/15` | `TVC` | TVC - Đã mua 8.000.000 cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 24 | `2022/02/18` | `PVC` | PVC - Đã bán 2.500.000 cổ phiếu quỹ | `c` ((c) Bán cổ phiếu quỹ) |
| 25 | `2016/08/23` | `PSD` | PSD-Thu hồi 15.900 cổ phiếu của CBCNV nghỉ việc làm cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 26 | `2021/01/29` | `PAN` | PAN -  Đăng ký Mua cổ phiếu quỹ | `a` ((a) Đăng ký / công bố kế hoạch mua) |
| 27 | `2019/03/05` | `VLB` | VLB - Mua cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 28 | `2026/02/06` | `MWG` | MWG - Đã mua 33.234 cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 29 | `2018/03/29` | `SSI` | SSI - Mua cổ phiếu quỹ | `b` ((b) Kết quả đã mua / thực hiện mua) |
| 30 | `2016/07/13` | `MWG` | MWG-Đăng ký mua lại 22.075 cổ phiếu làm cổ phiếu quỹ | `a` ((a) Đăng ký / công bố kế hoạch mua) |

## 7. Ghi nhận ngoài phạm vi (chỉ ghi chú, không tự sửa)

- Cột `exchange` trong `data/corporate_actions/all_events.csv` rỗng hoàn toàn (`0 / 110,791` dòng có dữ liệu), không thể tách sàn HOSE/HNX/UPCoM nếu chỉ dùng file này.
- Có 2 dòng mua lại cổ phiếu ESOP của nhân viên nghỉ việc năm 2016–2017 không chứa cụm `"cổ phiếu quỹ"` trong tiêu đề nên không nằm trong tập `1,212` dòng lọc theo từ khóa `"co phieu quy"`.
