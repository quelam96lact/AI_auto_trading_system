# Đợt 258 — Thăm dò nguồn lịch sử VN30F trong ngày (nhiều năm)

- **Phạm vi**: Nghiên cứu nguồn dữ liệu (không phải kiểm định giả thuyết). Toàn bộ số liệu đo từ lệnh gọi API/SDK thật bởi `scripts/research258_probe_vn30f_sources.py` (kết quả mẫu lưu tại `data/research258/probe_results.json`).
- **Niêm phong (`>= 2026-09-25`)**: Không tải hàng loạt, không xem/in/thống kê giá hoặc lợi nhuận từ ngày `2026-09-25` trở đi (chỉ kiểm tra đếm số nến/ngày có dữ liệu và siêu dữ liệu cấu trúc), không ghi dữ liệu thị trường vào DB.

---

## 1. Bảng tổng hợp các nguồn ứng viên (đã gọi thật)

> **Quy ước ngày mẫu**: `2020-05-15` (thứ Sáu), `2023-05-15` (thứ Hai), `2026-05-15` (thứ Sáu). Các mã hợp đồng lẻ kiểm tra: `VN30F2006`/`VN30F2005` (2020), `VN30F2306`/`VN30F2312` (2023), `41I1G5000`/`41I1G6000` (2026-05).

| Ứng viên | Endpoint chính xác (đã gọi thật) | Auth | Giới hạn tần suất | Khung thời gian có | Ngày sớm nhất trả được | Liên tục hay từng HĐ | Có Volume? | Giờ / Múi giờ | Số nến/phiên (`2020-05-15` / `2023-05-15` / `2026-05-15`) |
|---|---|---|---|---|---|---|---|---|---|
| **1. SSI v3 Data File** (`VN30F1M`, `41I1G4000`, `41I1G5000`, `41I1GC000`, `VN30F2006`, `VN30F2306`) | `GET https://api.ssi.com.vn/api/v3/data/file` + `GET /api/v3/data/download?token=...` (Parquet) | Bearer JWT (`ensure_authenticated`, cần scope `data:file:get`) | Header `x-ratelimit-limit: 20` (20 req/chu kỳ) | Tài liệu hỗ trợ `1m`, `15m`, `1d`; gọi `5m`/`1h` trả `HTTP 400: Invalid Timeframe` | **`15m`: `2026-11-01`**; **`1m`: `2026-11-16`**; **`1d`: `2025-03-11`** (`VN30F1M`, 401 dòng tới `2026-11-22`). Mọi truy vấn intraday `<= 2026-09-24` trả `HTTP 400: No data in requested range` | Hỗ trợ cả `VN30F1M` và mã HĐ mới (`41I1G4000`, `41I1G5000`, `41I1GC000`); mã cũ `VN30F2006`/`VN30F2312` trả `HTTP 400: No data in requested range` | Có (`total_qty` ở `1d`) | `trading_date` theo ngày/giờ VN | **`0 / 0 / 0`** ở `1m` và `15m` (`HTTP 400: No data in requested range`) |
| **2. SSI FastConnect OHLC** (`VN30F1M`, `41I1G5000`, `41I1G6000`, `VN30F2306`, `VN30F2006`) | `GET https://api.ssi.com.vn/api/v3/data/ohlc` (qua `ssi_sdk`) | Bearer JWT (`ensure_authenticated`) | Header `x-ratelimit-limit: 20` (20 req/chu kỳ) | `1m`, `3m`, `5m`, `15m`, `30m`, `1h`, `1d` | **Intraday `5m`: `2026-04-03`** (~8 tháng; `2026-04-02` trở về trước trả `HTTP 200` với `0` nến). `1d` `VN30F1M`: `2025-03-12` (271 dòng tới `2026-05-20`). Tài liệu ghi "1 năm gần nhất" nhưng thực tế bị cắt ở ~8 tháng | Hỗ trợ cả `VN30F1M` và HĐ mới (`41I1G5000` có 34 nến `1d` `2026-04-01..2026-05-21`); HĐ cũ `VN30F2306`, `VN30F2006` trả `200` rỗng (`0` nến) | Có (`volume > 0`) | Chuỗi `YYYY/MM/DD HH:mm:ss` **giờ VN (UTC+7)** (`09:00:00..14:45:00`, không lệch UTC) | `VN30F1M` (`5m`): **`0 / 0 / 49`** (`1m`: `0 / 0 / 241`; `15m`: `0 / 0 / 17`; `1h`: `0 / 0 / 5`). `41I1G5000` (`5m`): `0 / 0 / 49` |
| **3a. DNSE OpenAPI OHLC (Khuyến nghị)** (`VN30F1M`, `VN30F2M`, `VN30F1Q`, `VN30F2Q`) | `GET https://openapi.dnse.com.vn/price/ohlc` (`type=DERIVATIVE`) | HMAC-SHA256 (`X-API-Key`, `X-Aux-Date`, `X-Signature` qua `dnse.DnseClient`) | Tài liệu: **50,000 req/giờ**, **100,000 req/ngày** (Header `x-ratelimit-limit: 100000`) | `1`, `3`, `5`, `15`, `30`, `1H`, `1D`, `1W` | **`2018-08-13 09:00:00+0700`** (hơn **8.1 năm** tới `2026-09-24`: `102,329` nến `5m` trên `2,012` ngày; `459,403` nến `1m`) | **Liên tục (`VN30F1M` nối front-month)**; cũng có `VN30F2M`, `VN30F1Q`, `VN30F2Q`. Mã HĐ lẻ (`41I1G5000`, `VN30F2306`, `VN30F2006`) bị từ chối `HTTP 400 BAD_REQUEST: invalid symbol` | Có (`v > 0`) | `t` là Unix epoch giây (UTC), quy đổi thẳng ra **giờ VN `09:00..14:45+0700`** (`1H`: `09:00..14:00+0700`), **không lệch múi giờ** | `VN30F1M` (`5m`): **`51 / 51 / 49`**; (`15m`): **`19 / 19 / 17`**; (`1H`): **`5 / 5 / 5`**; (`1m`): **`243 / 0 / 241`** *(xem §2 về khuyết 1m năm 2023)* |
| **3b. DNSE OpenAPI Trades** (đang dùng ở `fetch_dnse_vn30f_trades.py`) | `GET https://openapi.dnse.com.vn/price/{symbol}/trades` | HMAC-SHA256 (`dnse.DnseClient`) | Tài liệu: 10,000 req/giờ, 100,000 req/ngày | Tick khớp lệnh lẻ | Không đủ nhiều năm (~125 phiên gần nhất theo đợt 257; gọi `VN30F2306` ngày `2023-05-15` trả `HTTP 200` với `0` lệnh) | Theo từng HĐ (`41I1G5000` ngày `2026-05-15` trả `HTTP 200`, có lệnh) | Có (`match_qtty`) | Epoch / ISO UTC+7 | Tick lịch sử: `0 / 0 / có lệnh` |
| **3c. Entrade Chart API (công khai, không auth)** | `https://services.entrade.com.vn/chart-api/v2/ohlcs/derivative` | Không cần auth | Không công bố header limit | `1`, `3`, `5`, `15`, `30`, `1H`, `1D`, `1W` | `2018-08-13 09:00:00+0700` (cùng backend dữ liệu `VN30F1M` với 3a) | Liên tục (`VN30F1M`); HĐ lẻ trả `HTTP 400` | Có | Unix epoch giây -> VN UTC+7 | `VN30F1M` (`5m`): **`51 / 51 / 49`** *(không khuyến nghị vì 3a là API chính thức có điều khoản & SLA rõ ràng)* |
| **4a. Proxy VN30 (tiền mặt) — DNSE OpenAPI OHLC** *(CHỈ LÀ PROXY)* | `GET https://openapi.dnse.com.vn/price/ohlc` (`symbol=VN30`, `type=INDEX`) | HMAC-SHA256 (`dnse.DnseClient`) | 50,000 req/giờ, 100,000 req/ngày | `1`, `3`, `5`, `15`, `30`, `1H`, `1D`, `1W` | **`2020-05-11 11:25:00+0700`** (`5m`), **`2020-05-11 11:28:00+0700`** (`1m`) (~6.4 năm tới `2026-09-24`: `73,192` nến `5m`) | Chỉ số cơ sở `VN30` (proxy, không có rollover nhưng thiếu ATO `09:00–09:14` và lệch basis phái sinh) | Có (`v > 0`) | Unix epoch giây -> VN UTC+7 (`09:15..14:45+0700`) | `VN30` (`5m`): **`35 / 46 / 46`** (`1m`: **`162 / 226 / 226`**; `15m` 2023: `16`; `1H` 2023: `5`) |
| **4b. Proxy VN30 (tiền mặt) — SSI FastConnect OHLC** *(CHỈ LÀ PROXY)* | `GET https://api.ssi.com.vn/api/v3/data/ohlc` (`symbol=VN30`) | Bearer JWT (`ensure_authenticated`) | `x-ratelimit-limit: 20` | `1m`, `3m`, `5m`, `15m`, `30m`, `1h`, `1d` | **Intraday `5m`: `2026-04-03`** (~8 tháng; `2026-04-02` trở về trước = `0` nến; phát hiện hụt `2026-09-08` trả `0` nến). `1d` đủ sâu (`1,000` nến trang 1 lùi tới `2022-05-17`) | Chỉ số cơ sở `VN30` (proxy) | Có | Giờ VN (UTC+7) `09:15..14:45` | `VN30` (`5m`): **`0 / 0 / 48`** (`1m`: `0 / 0 / 228`) |
| **4c. Proxy VN30 (tiền mặt) — SSI Data File** *(CHỈ LÀ PROXY)* | `GET https://api.ssi.com.vn/api/v3/data/file` (`symbol=VN30`) | Bearer JWT | `x-ratelimit-limit: 20` | `15m` (`2026-11-01`), `1m` (`2026-11-16`); `1d` trả `HTTP 400: No data in requested range` | **`2026-11-01`** (`15m`), **`2026-11-16`** (`1m`) | Chỉ số cơ sở `VN30` | Không có file pre-seal | — | **`0 / 0 / 0`** (`HTTP 400: No data in requested range`) |

---

## 2. Kiểm tra độ phủ theo năm của DNSE OpenAPI `VN30F1M` (trước mốc niêm phong `2026-09-25`)

Đo trực tiếp trên `GET https://openapi.dnse.com.vn/price/ohlc?symbol=VN30F1M&type=DERIVATIVE` (`from=2012-01-01`, `to=2026-09-24`):

| Năm | `1m` (`res=1`): nến / ngày | `5m` (`res=5`): nến / ngày | `15m` (`res=15`): nến / ngày | `1H` (`res=1H`): nến / ngày | `1D` (`res=1D`): nến / ngày |
|---|---|---|---|---|---|
| 2018 *(từ 13/08)* | 23,804 / 98 | 4,994 / 98 | 1,858 / 98 | 490 / 98 | 98 / 98 |
| 2019 | 60,547 / 250 | 12,708 / 250 | 4,730 / 250 | 1,248 / 250 | 250 / 250 |
| 2020 | 60,378 / 249 | 12,688 / 249 | 4,723 / 249 | 1,245 / 249 | 232 / 232 |
| 2021 | 60,654 / 250 | 12,737 / 250 | 4,745 / 250 | 1,248 / 250 | 260 / 250 |
| 2022 | 60,488 / 249 | 12,696 / 249 | 4,730 / 249 | 1,245 / 249 | 250 / 249 |
| **2023** | **30,615 / 126** *(khuyết)* | **12,695 / 249** | **4,721 / 249** | **1,243 / 249** | 249 / 248 |
| 2024 | 60,002 / 247 | 12,742 / 250 | 4,739 / 250 | 1,248 / 250 | 250 / 250 |
| 2025 | 60,017 / 249 | 12,347 / 249 | 4,386 / 249 | 1,245 / 249 | 249 / 249 |
| 2026 *(tới 24/09)* | 42,898 / 178 | 8,722 / 178 | 3,026 / 178 | 890 / 178 | 178 / 178 |
| **Tổng (pre-seal)** | **459,403 / 1,896** | **102,329 / 2,012** | **37,658 / 2,012** | **10,102 / 2,012** | **2,016 / 2,004** |

**Hai phát hiện kỹ thuật quan trọng**:
1. **`1m` bị khuyết ~6 tháng giữa năm 2023**: Cụ thể số nến `1m` theo tháng năm 2023 là `01: 3,888`, `02: 4,860`, `03: 3,888`, `04: 0`, `05: 243` (1 phiên), `06: 0`, `07: 0`, `08: 486` (2 phiên), `09: 1,458` (6 phiên), `10: 5,346`, `11: 5,344`, `12: 5,102`. Trong khi đó **`5m`, `15m`, `1H` đầy đủ 247–250 phiên/năm liên tục từ 2019 đến 2026**.
2. **Đổi cấu trúc phiên KRX từ 05/2025**: Trên `5m`, các phiên `2020-05-15` và `2023-05-15` có **51 nến** (gồm thêm mốc biên `11:30` và `14:30`), còn phiên `2026-05-15` (sau KRX) có **49 nến** (không còn mốc `11:30` và `14:30`, khớp đúng với SSI `/api/v3/data/ohlc` ngày `2026-05-15` = 49 nến). Tương tự `15m` giảm từ 19 xuống 17 nến/phiên.

---

## 3. Điều khoản sử dụng (trích nguyên văn từ URL đã mở được)

Tất cả các URL dưới đây đều đã mở và kiểm tra HTTP `200` trong phiên làm việc:

### 3.1 DNSE Lightspeed API (áp dụng cho `openapi.dnse.com.vn/price/ohlc`)
- **URL điều khoản**: `https://hdsd.dnse.com.vn/die-u-khoa-n-di-ch-vu-dnse/dieu-khoan-san-pham-dich-vu/dieu-khoan-san-pham-lightspeed-api`
- **URL đặc tả endpoint OHLC**: `https://developers.dnse.com.vn/docs/dnse/get-ohlc-history/`
- **URL giới hạn tần suất**: `https://developers.dnse.com.vn/docs/guide/ratelimits/`
- **Trích nguyên văn**:
  > *"Dịch vụ cung cấp dữ liệu thị trường Lightspeed Market Data là một dịch vụ con của Dịch vụ Lightspeed API bao gồm các API cung cấp dữ liệu OHLC hàng ngày, EOD và intraday lịch sử, dữ liệu rổ chỉ số, thông tin chi tiết mã và streaming dữ liệu thị trường theo thời gian thực do DNSE cung cấp theo từng thời kỳ."*
  >
  > *"đ) Khách hàng cam kết mọi thông tin hay dữ liệu nhận được từ Dịch vụ Lightspeed API chỉ được phục vụ cho mục đích giao dịch chứng khoán của Khách hàng. Khách hàng không được sử dụng cho mục đích khác, không được cung cấp cho bên thứ ba nào khác một phần hay toàn bộ các thông tin (bao gồm thông tin nguyên bản nhận được từ API và thông tin đã được xử lý từ thông tin nguyên bản đó)."*
  >
  > *"tuân thủ giới hạn và tần suất gọi Lightspeed API theo yêu cầu của DNSE theo chính sách từng thời kỳ (nếu có nhu cầu vượt quá giới hạn mặc định, cần thông báo và được DNSE chấp thuận)"*
- **Đánh giá tuân thủ**: Được phép gọi tự động và lưu trữ nội bộ phục vụ giao dịch chứng khoán/backtest cá nhân của chính chủ tài khoản; **cấm** chia sẻ/phân phối lại cho bên thứ ba. Repo đã có sẵn API key hợp pháp trong `.env`.

### 3.2 SSI FastConnect API (áp dụng cho `/api/v3/data/ohlc` và `/api/v3/data/file`)
- **URL điều khoản**: `https://developers.ssi.com.vn/term-condition`
- **URL đặc tả `data-marketFile`**: `https://developers.ssi.com.vn/docs/api-reference/data-marketFile`
- **URL đặc tả `data-ohlc`**: `https://developers.ssi.com.vn/docs/api-reference/data-ohlc`
- **Trích nguyên văn**:
  > *"Thông tin nhận được từ API chỉ phục vụ cho mục đích giao dịch chứng khoán của Khách hàng. Khách hàng không được sử dụng cho mục đích khác, không được cung cấp cho bên thứ ba bất kỳ dù là một phần hay toàn bộ thông tin, thông tin nguyên gốc hay đã được xử lý."*
  >
  > *"Tiêu chuẩn tạm khóa: Nếu hệ thống không ghi nhận bất kỳ tín hiệu kết nối hoặc giao dịch nào từ định danh API của Khách hàng trong vòng 90 (chín mươi) ngày liên tục, dịch vụ sẽ được chuyển sang trạng thái Tạm ngừng hoạt động."*
- **Đánh giá tuân thủ**: Cho phép dùng nội bộ phục vụ giao dịch của chính khách hàng (cấm phân phối cho bên thứ ba). Tuy nhiên dữ liệu intraday bị giới hạn ~8 tháng (`/data/ohlc`) hoặc chỉ có từ 11/2026 (`/data/file`).

---

## 4. Kết luận & Đề xuất kết nối vào `data/` (chỉ đề xuất, chưa làm)

1. **Nguồn tốt nhất**: **DNSE OpenAPI `GET https://openapi.dnse.com.vn/price/ohlc` (`symbol=VN30F1M`, `type=DERIVATIVE`)**, ưu tiên khung **`5m` (`resolution=5`)**, `15m`, `1H`.
2. **Độ sâu lịch sử**: **> 8.1 năm** liên tục từ **`2018-08-13` đến `2026-09-24`** (`102,329` nến `5m` qua `2,012` ngày giao dịch; thêm `2026-09-25+` cho phần OOS khi mở khóa). Tránh dùng `1m` năm 2023 làm chuỗi chính vì khuyết ~6 tháng (04–09/2023).
3. **Đề xuất kết nối vào `data/` và DB** *(chưa triển khai)*:
   - **Tầng file thô (`data/`)**: Tạo script tải theo từng cửa sổ 1 năm/1 quý lưu về `data/dnse_ohlc/VN30F1M/<resolution>/<YYYY>.json.gz` (thư mục `/data/` đã được `.gitignore` loại trừ), áp dụng cùng cơ chế khóa ngày `< 2026-09-25` cho tải nghiên cứu và `--archive` tới hôm qua như `scripts/fetch_dnse_vn30f_trades.py`.
   - **Tầng DB (`trading/storage/schema.sql`)**: Bảng `bars_derivative(symbol, ts, open, high, low, close, volume, source)` và `bars_derivative_tf(symbol, interval, ts, open, high, low, close, volume, source)` đã có sẵn cột `source`. Nạp nến `5m` của `VN30F1M` vào `bars_derivative` với `source='dnse_ohlc'` (và `15m`, `1h` vào `bars_derivative_tf`), tách biệt hẳn với `source='ssi'` của các mã hợp đồng lẻ `41I1...`.
   - **Kiểm tra bắt buộc trước khi dùng cho backtest**: (a) Đối chiếu chéo chuỗi `DNSE VN30F1M` với `SSI VN30F1M` trong vùng giao nhau (`2026-04-03` .. `2026-09-24`) để xác nhận độ lệch giá/volume; (b) Kiểm tra tại các ngày đáo hạn (thứ Năm tuần thứ 3 hàng tháng) xem `VN30F1M` của DNSE nối ghép thô (có bước nhảy gap rollover) hay đã điều chỉnh (back-adjusted) — **không tính lợi nhuận qua đêm ngày đáo hạn nếu là ghép thô chưa xử lý roll**.
