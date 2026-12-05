# Brief đợt 259a — Nạp nến VN30F1M từ DNSE OHLC 2018–2026 (việc dữ liệu)

Người giao: Lead. Người làm: Builder. **Không commit, không push.** Báo lại qua link khi xong.
Nền: đợt 258 (`docs/research/dot258/nguon_vn30f_intraday.md`, `scripts/research258_probe_vn30f_sources.py`) đã xác minh nguồn.

## 0. Trước khi viết code
- `node .gitnexus/run.cjs context front_month_symbol --repo .` và các hàm DNSE định dùng lại. Không dùng `npx`.

## 1. Việc
Viết `scripts/load_dnse_ohlc_vn30f.py`:
- Gọi `GET /price/ohlc` (DnseClient như đợt 258), `symbol=VN30F1M`, `type=DERIVATIVE`, resolution **`5`, `15`, `1H`**, từ **2018-08-13** đến **2026-09-24** (cứng; ngày > 2026-09-24 → từ chối, không gọi). Lặp theo khối ngày, xử lý `nextTime` (phân trang) cho tới khi hết; tôn trọng giới hạn tần suất (sleep giữa lệnh, retry có backoff khi 429/5xx, tối đa 5 lần rồi báo lỗi rõ).
- Lưu `data/dnse_ohlc/VN30F1M_{5m,15m,1h}.csv.gz`: cột `ts` (ISO, giờ VN +07:00, mốc BẮT ĐẦU nến), `open,high,low,close,volume`, `session_date`. Ghi đè an toàn (ghi file tạm rồi rename). Bỏ trùng theo `ts`.
- Lưu `data/dnse_ohlc/sessions.csv`: mỗi phiên một dòng — `session_date, n_5m, first_5m, last_5m, complete (bool), contract (front_month_symbol(d)), is_roll_day (bool)`.
  - `complete` = có nến 5m bắt đầu 09:00 và 14:25 VÀ n_5m (trong phiên liên tục 09:00–11:30, 13:00–14:30) ≥ 44/48.
  - `is_roll_day` = phiên hợp lệ đầu tiên có `contract` khác phiên trước. Kiểm `front_month_symbol` cho ngày 2018–2020 có chạy không; nếu không, tính ngày đáo hạn = **thứ Năm thứ ba của tháng** (ngày nghỉ → phiên giao dịch liền trước) và ghi rõ đã dùng quy tắc nào.
- `--verify`: đọc file, in bảng theo năm: số phiên, số phiên complete, tỉ lệ, số ngày roll; in 5 phiên thiếu nhiều nhất. Return 1 nếu có năm < 90% complete (chỉ báo, vẫn giữ dữ liệu).
- **Niêm phong**: không in/thống kê giá hay lợi nhuận. `--verify` chỉ đếm nến/phiên.

## 2. Test `tests/test_load_dnse_ohlc_vn30f.py` (không gọi mạng — tiêm client giả)
1. Phân trang `nextTime` gộp đủ và bỏ trùng.
2. Từ chối ngày > 2026-09-24 mà không gọi client (spy).
3. `complete` đúng cho phiên đủ / thiếu buổi sáng (như 12/03/2019 chỉ 20 nến từ 13:00) / thiếu 14:25.
4. `is_roll_day` đúng ở ranh giới đổi hợp đồng; quy tắc thứ Năm thứ ba (nếu dùng) đúng cho 2020-03-19 và một tháng có lễ.
5. Giờ: `t` epoch → ts +07:00 đúng mốc bắt đầu nến.
6. Retry 429 rồi thành công; 5 lần thất bại → lỗi rõ ràng.

## 3. Tiêu chí xong (dán output)
- pytest file test xanh (dán danh sách `def test_`), `ruff check` sạch, `tests/test_scripts_convention.py` xanh (script được tests nhắc tên nên không cần dòng README).
- Chạy thật toàn bộ 2018-08-13 → 2026-09-24; dán output `--verify` (bảng theo năm).
- `node .gitnexus/run.cjs detect-changes --scope all --repo .`

## 4. Phạm vi
Chỉ tạo mới script + test; dữ liệu chỉ trong `data/dnse_ohlc/` (gitignored — kiểm `git check-ignore`). Không ghi DB, không sửa file có sẵn. Điều khoản DNSE: dữ liệu chỉ cho giao dịch của chính chủ tài khoản, không đưa lên repo.
