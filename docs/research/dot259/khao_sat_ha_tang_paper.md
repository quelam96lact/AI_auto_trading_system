# Đợt 259r — Khảo sát hạ tầng chạy paper VN30F trong ngày

- **Phạm vi**: Chỉ đọc code, tài liệu đợt 258/259a và log (`logs/orderbook-recorder.log`); không sửa code, không gọi API, không chạy `sched.sh` / Docker, không ghi DB.
- **Mục tiêu đối chiếu**: Chuẩn bị triển khai **paper 1 hợp đồng VN30F** theo chiến lược đa khung (đợt 257/259): tín hiệu ngày (`E1VFVN30` close `d-1` vs `SMA`) + nến `1h` (`RSI(14)` Wilder) + nến `15m` (phá đỉnh/đáy trong cửa sổ 4 nến `15m`), thực thi trong ngày trên khung `5m`: vào lệnh, cắt lỗ, đóng `14:25`, ngừng ngày khi lỗ thực ≥ 10 điểm ròng.

---

## 1. Nguồn giá VN30F trực tiếp đang chạy hàng ngày

### 1.1 Orderbook recorder (`scripts/record_vn30f_orderbook.py`)
- **Cơ chế hoạt động**: Kết nối WebSocket SSI qua `ssi_sdk.AsyncStream` và `subscribe_symbol([symbol])` (`scripts/record_vn30f_orderbook.py:675-682`), ghi nguyên văn mọi tin `QUOTE` và `TRADE` kèm `recv_ts` vào `data/orderbook/<symbol>/<YYYY-MM-DD>.jsonl.gz` (`:7-8, :504-509, :649`), mỗi tin đều gọi `gz_file.flush()` (`:508`). Tự xác định mã hợp đồng front-month qua SSI API kèm đường lùi công thức thứ Năm thứ ba (`:185-241, :597-612`), tự nối lại tối đa 10 lần liên tiếp (`:654-669, :728-751`), và tự dừng tại `--until 14:46` (`scripts/sched.sh:118`, `scripts/record_vn30f_orderbook.py:698-703`).
- **Phụ thuộc Docker/Postgres kép (rất dễ bị tắt)**:
  1. Qua cổng `sched.sh` → `scripts/run_if_docker_up.sh:104-129`: kiểm container `*-postgres-1`; nếu Docker tắt thì ghi `SKIP: docker chua chay` rồi thoát `0` trước khi recorder kịp chạy. Thực tế ghi nhận trong `logs/orderbook-recorder.log` có **26 dòng `SKIP: docker chua chay`** (ví dụ các dòng `:1492, :1543, :1545..:1556, :1583`).
  2. Bên trong code (`scripts/record_vn30f_orderbook.py:593-599, :674`): khởi tạo `Storage(db_dsn)` và gọi `ensure_authenticated(app_cfg, storage)`, mà hàm này bắt buộc đọc/ghi token SSI trong bảng `ssi_auth_state` của Postgres (`trading/collector/ssi_auth.py:48,70,94`).
- **Hạn chế khi đọc trực tiếp để giao dịch**: File `.jsonl.gz` đang bị tiến trình recorder mở ghi append suốt phiên, đồng thời chỉ chứa tick thô `QUOTE`/`TRADE` (chưa tổng hợp sẵn nến `5m`/`15m`/`1h`) và chỉ có dữ liệu của chính ngày hôm đó nếu muốn làm ấm `RSI(14)` `1h` / `ATR(14)` `15m` liên phiên.

### 1.2 Collector (`trading/collector/`)
- **Không stream phái sinh và không ghi `bars_derivative` / `bars_derivative_tf`**:
  - `SSIFeed._run()` (`trading/collector/feed.py:187-189`) chỉ gọi `subscribe_symbol_ohlcv(self._cfg.symbols, Timeframe.MINUTE_5)` cho danh sách `cfg.symbols`. Hiện `config/config.yaml:8` đặt `symbols: []` (đã tắt stream cổ phiếu từ đợt 229/231), nên `collector` log `"collector chay khong stream: cfg.symbols rong"` (`trading/collector/main.py:465-468`).
  - `run_backfill` (`trading/collector/backfill.py:247-301`) cũng chỉ kéo cho `cfg.symbols` và `held_symbols_for_pricing` (cổ phiếu đang giữ trong `cfg.ssi_equity_accounts`, `trading/collector/main.py:37-59, 349-360`).
  - Phần phái sinh duy nhất trong `collector` là `sync_derivative_data(cfg, storage)` (`trading/collector/main.py:338-341`, `trading/collector/derivative_sync.py:38-159`): cứ 5 phút chỉ đồng bộ số dư, margin (PPMMR) và vị thế tài khoản thật `0434228`, **không lấy dữ liệu giá/nến VN30F**.
  - Ngoài ra `collector` chạy trong Docker và gắn chặt với Postgres + NATS (`docker-compose.yml:101-123`).

### 1.3 DNSE `GET /price/ohlc` (đối chiếu từ tài liệu/code đợt 258 — không gọi API)
- **Đã xác minh ở đợt 258 (`docs/research/dot258/nguon_vn30f_intraday.md:16, 25-44`, `scripts/research258_probe_vn30f_sources.py:284-405`)**:
  - Endpoint `GET https://openapi.dnse.com.vn/price/ohlc` với `symbol=VN30F1M`, `type=DERIVATIVE` trả sẵn chuỗi nến liên tục cho `resolution` `1`, `5`, `15`, `1H`, `1D` (Unix epoch quy đổi chính xác sang giờ VN `09:00..14:45+0700`; sau KRX có `49` nến `5m`, `17` nến `15m`, `5` nến `1H` mỗi phiên).
  - Giới hạn tần suất rất rộng: **50.000 req/giờ**, **100.000 req/ngày** (`docs/research/dot258/nguon_vn30f_intraday.md:16`), xác thực HMAC-SHA256 qua `dnse.DnseClient` (`pyproject.toml:12`) dùng `PRODUCT_DNSE_API_Key` và `PRODUCT_DNSE_API_Secret` trong `.env` (`scripts/research258_probe_vn30f_sources.py:288-297`).
  - Có sẵn điểm cuối khớp lệnh chi tiết `GET /price/{symbol}/trades` đang dùng ở `scripts/fetch_dnse_vn30f_trades.py:185-199` (cũng dùng `DnseClient`, giới hạn 10.000 req/giờ).
- **Độ trễ khi gọi trong phiên (trả lời thẳng)**: **Đợt 258 chưa đo độ trễ thời gian thực trong phiên.** Cả `docs/research/dot258/nguon_vn30f_intraday.md:1-4,27` lẫn `scripts/research258_probe_vn30f_sources.py:11,362` chỉ thăm dò dữ liệu lịch sử `<= 2026-09-24` (`SEAL_DATE = 2026-09-25`), không gọi trong lúc phiên đang chạy. Do đó, chưa có số đo thực tế về: (a) sau mốc đóng nến `5m` bao nhiêu giây thì `/price/ohlc` trả nến vừa đóng; và (b) `/price/ohlc` có trả nến đang hình thành (partial bar) hay chỉ trả nến đã đóng.

### 1.4 Phương án ít phụ thuộc Docker nhất
- **Chọn DNSE OpenAPI (`DnseClient`) chạy trực tiếp trên host với lưu trạng thái cục bộ (SQLite hoặc JSON/CSV trong `data/` / `logs/`):**
  - Lấy nến `VN30F1M` (`5`, `15`, `1H`) qua `GET /price/ohlc` (`type=DERIVATIVE`) — vừa có sẵn ~30+ ngày làm ấm liên tục để tính `RSI(14)` `1h` và `ATR(14)` `15m` ngay khi khởi động, vừa không phụ thuộc `ssi_auth_state` (tránh cả Postgres lẫn quy trình OTP SSI ở `trading/collector/ssi_auth.py:63-69`).
  - Lấy `E1VFVN30` close ngày `d-1` (`SMA_n`) trực tiếp từ `GET /price/ohlc?symbol=E1VFVN30&type=STOCK&resolution=1D` (hoặc đọc fallback từ file cache cục bộ / `bars_daily` khi Docker bật).
  - **Không dùng Docker/Postgres/NATS**; chạy qua `sched.sh` bằng nhánh riêng không đi qua `run_if_docker_up.sh`, hoặc chạy trực tiếp tiến trình host.

---

## 2. Hạ tầng mô phỏng lệnh phái sinh hiện có

| Thành phần | Vị trí (`file:dòng`) | Có sẵn gì | Thiếu / Không khớp với paper đợt 257/259 |
|---|---|---|---|
| **Broker cổ phiếu** (`PaperBroker`) | `trading/paper_broker.py:42-246` | Mô phỏng cổ phiếu, `Lot` T+3 (`SETTLE_DAYS=3`, `:29`), `sellable_qty` (`:100-108`), `restore()` (`:222-246`). | **Không hỗ trợ phái sinh**: không cho short (`SELL` bị chặn nếu `sellable_qty <= 0`, `:174-178`), tính phí % kiểu cổ phiếu (`:182-184`). |
| **Vị thế & Broker phái sinh** (`DerivativePaperBroker`) | `trading/derivative_position.py:94-215` | `DerivativePosition(symbol, qty, avg_price, open_fee)` (`:94-103`); `open_long` (`:134-154`), `open_short` (`:156-174`), `close` (`:176-215`), `position_qty` (`:130-132`); tách `open_fee`, `contract_multiplier=100_000.0` (`:24`), trả `Fill` với `pnl` ròng đã trừ cả phí mở lẫn phí đóng (`:204-215`). | **Chỉ sống in-memory**: chưa có `restore()`, chưa có lưu trạng thái/lệnh/equity vào DB hay file qua các lần gọi hoặc sau restart. |
| **Biểu phí phái sinh** (`derivative_side_cost`) | `trading/derivative_position.py:13-91` | Đủ cả 3 khoản/lượt mở hoặc đóng: SSI+HNX `5.700` đ/HĐ (`:13`) + VSDC `2.550` đ/HĐ (`:19`) + thuế TNCN `0.1%` trên `(price * 100_000 * qty * 0.17) / 2` (`:41-57`). | Dùng được ngay (`derivative_side_cost(P, 1, ...) / DERIVATIVE_CONTRACT_MULTIPLIER` như `research257_vn30f_mtf.py`). |
| **Quản trị rủi ro** (`DerivativeRiskManager`) | `trading/derivative_risk.py:6-62` | `max_contracts=1` (`:18`), `approve_open` (`:50-62`), `record_trade_result` (`:39-48`). | **Sai luật so với đợt 257**: chặn khi lỗ `>= 2% * capital` hoặc `2` lệnh thua liên tiếp (`:19-36`), trong khi đợt 257 yêu cầu chặn khi **lỗ thực trong ngày ≥ 10 điểm ròng** (cố định theo điểm, không tính chuỗi thua). Cũng chưa persist `halted_date` ra disk/DB. |
| **Backtest loop** (`run_derivative_backtest`) | `trading/derivative_backtest.py:44-231` | Vòng lặp 5m cho `SmaCrossStrategy`, kiểm SL/TP theo `bar.low`/`bar.high`, đóng EOD tại `intraday_close_time` (`:90-134`), tính `daily_pnl` (`:79-84`). | Chỉ chạy batch lịch sử trên list `Bar` 5m của `SmaCrossStrategy`; không có bộ máy tín hiệu đa khung `1d + 1h + 15m` và không lưu state trực tuyến. |
| **Schema DB `derivative_*` & `bars_*`** | `trading/storage/schema.sql:17-45, 208-241, 370-414` | Có `bars_derivative` (`5m`, `:17-29`), `bars_derivative_tf` (`15m/1h/4h`, `:32-45`), và 3 bảng `derivative_balance_snapshot`, `derivative_margin_snapshot`, `derivative_position_snapshot` (`:208-241`, `trading/storage/accounts.py:176-260`) phục vụ sync tài khoản SSI thật. | **Chưa có bảng sổ paper phái sinh** (tương tự `paper_daily_state`/`paper_daily_orders`/`paper_daily_nav` của cổ phiếu ở `:370-414`). Nếu chọn chạy không phụ thuộc Docker, cần lưu state cục bộ (SQLite/JSON) thay vì bắt buộc Postgres. |

---

## 3. Scheduler và cảnh báo Telegram

### 3.1 `trading/scheduler/main.py` (service `scheduler` trong Docker)
- Chạy như daemon trong Docker (`trading/scheduler/main.py:1`, `docker-compose.yml:124-148`), dùng `calculate_next_event` (`trading/scheduler/main.py:306-339`) chỉ hỗ trợ **2 mốc cố định trong ngày giao dịch**: `06:40` (`morning_catchup`) và `21:45` (`evening_jobs`: `daily-data-check`, `daily-engine`, `universe-refresh`, `:47-48, 473-535`).
- Dùng `pg_advisory_lock` (`:105-133`) nên phụ thuộc hoàn toàn Docker/Postgres. **Không phù hợp** để chạy paper trong phiên mà không phụ thuộc Docker, và hiện không có vòng lặp 5 phút.

### 3.2 `scripts/sched.sh` + Windows Task Scheduler / Cron
- `scripts/sched.sh:1-217` là nguồn định nghĩa lệnh duy nhất; trên Windows chạy qua `wscript.exe //B //Nologo scripts/run_hidden.vbs <job>` (`scripts/run_hidden.vbs:11-37`, `DEPLOYMENT.md:632-671`), trên Ubuntu chạy qua cron `cd /opt/trading && scripts/sched.sh <job>` (`DEPLOYMENT.md:588-621`).
- **Hai mẫu chạy trong phiên đã có sẵn**:
  1. **Nhịp 5 phút/lần (`09:00–14:30`)**: Theo mẫu `trading-heartbeat-check` (`DEPLOYMENT.md:638, 707-709`), dùng repetition interval `5 phút` trên khung giờ phiên giao dịch, `run_hidden.vbs:37` đặt `bWaitOnReturn = True` nên Task Scheduler chờ lần trước xong mới chạy lần sau.
  2. **Tiến trình sống cả phiên (`08:55–14:35`)**: Theo mẫu `trading-orderbook-recorder` (`DEPLOYMENT.md:641`, `scripts/sched.sh:114-119`), bật 1 lần đầu phiên và tự thoát sạch sau mốc `--until` (ví dụ `14:35`), bên trong dùng vòng `sleep`/timer đồng bộ theo mốc đóng nến `5m` (`:00, :05, ... + vài giây đệm`).
- **Điểm cần chú ý khi bỏ phụ thuộc Docker**: Hiện toàn bộ `case` trong `scripts/sched.sh:57-211` đều gọi qua `RUN="$REPO/scripts/run_if_docker_up.sh"`, mà file này sẽ `SKIP` ngay khi `*-postgres-1` không chạy (`scripts/run_if_docker_up.sh:116-129`). Để chạy paper không phụ thuộc Docker, cần tách một wrapper mới (ví dụ `scripts/run_host_job.sh` chỉ làm `log_rotate.sh`, kiểm `.env` + CRLF, `set -a && . ./.env`, `PYTHONIOENCODING=utf-8`, rồi `exec "$@"` — bỏ bước `docker ps`).

### 3.3 Cảnh báo Telegram (`trading/alerts.py`, `trading/telegram.py`)
- `alert("WARN" | "CRITICAL", msg, **fields)` (`trading/alerts.py:364-378`) gọi `send_telegram(text)` (`trading/telegram.py:12-51`) qua `urllib.request` dùng `TELEGRAM_BOT_TOKEN` và `TELEGRAM_CHAT_ID` từ môi trường — **hoàn toàn không đụng DB hay Docker** (đã được kiểm chứng bởi `scripts/docker_down_alert.py:8-10`).
- `start_outbox(service, directory=...)` (`trading/alerts.py:316-354`) cung cấp hàng đợi JSONL gửi lại mỗi 60s khi rớt mạng tạm thời. Lưu ý: `DEFAULT_OUTBOX_DIR = "/app/logs"` (`:45`) chỉ có trong Docker; khi chạy trên host (Windows/Ubuntu), phải truyền `directory=REPO_LOGS_DIR` (`logs/`) thì outbox mới bật (nếu không `Path("/app/logs").is_dir()` trả `False` và `start_outbox` trả `None`, `:328-329`).

---

## 4. Lỗ hổng cần xây để chạy paper (thứ tự làm, kích thước, rủi ro)

Tổng cộng có **7 mảnh cần làm** (ưu tiên chạy thuần host + DNSE API + state cục bộ SQLite/JSON để **miễn nhiễm với tình trạng tắt Docker**):

| Thứ tự | Mảnh cần xây | Mô tả cụ thể & file dự kiến | Kích thước | Rủi ro & lưu ý |
|---|---|---|---|---|
| **1** | **Đo thực tế độ trễ & hành vi partial bar của DNSE `/price/ohlc`** | Viết probe nhỏ gọi `VN30F1M` (`5`, `15`, `1H`) và `E1VFVN30` (`1D`) trong phiên để đo: độ trễ sau phút `:00/:05` bao nhiêu giây có nến mới; `/price/ohlc` có trả nến đang chạy dở hay chỉ nến đã đóng; đối chiếu giá với `GET /price/{symbol}/trades` tại cùng phút. | **S** (~0.5 ngày) | Nếu `/price/ohlc` trễ > 15–30s hoặc gộp nến chưa đóng làm sai `close` `15m`/`1h`, phải dùng `/price/{symbol}/trades` (phân trang từ mốc nến cuối) hoặc chốt dùng thanh nến đã đóng hẳn. |
| **2** | **Engine tín hiệu & thực thi 5m đa khung (tách logic thuần + state)** | Tách logic thuần dùng lại được từ `scripts/research257_vn30f_mtf.py` (`compute_daily_direction`, `compute_wilder_rsi`, `compute_wilder_atr`, quy tắc cửa sổ 4 nến `15m`, SL `min(k*ATR14, 8.0)`, đóng `14:25`, ngừng ngày khi lỗ thực ≥ 10 điểm) để xử lý từng bước theo bar `5m` mới nhất (không dùng tick tương lai) và tương thích với `DerivativePaperBroker` + `derivative_side_cost`. | **M** (~1–2 ngày) | Lệch quy ước giờ nến (`ts` bắt đầu nến ở DNSE OHLC vs `t_end` đóng nến ở `research257`), hoặc xử lý sai trường hợp SL & breakout cùng nến `5m` (phải luôn kiểm SL/timeout trên vị thế đang mở trước khi xét tín hiệu mới). |
| **3** | **Tầng lưu trữ state cục bộ (SQLite) & sổ paper phái sinh** | Tạo module lưu trạng thái bền vững (`data/paper_vn30f/paper_vn30f.sqlite` — hoặc tuỳ chọn đồng bộ sang Postgres nếu Docker lên): lưu vị thế mở (`symbol/contract, qty, avg_price, open_fee, stop_price, entry_ts`), trạng thái thiết lập `1h` đang hiệu lực (`setup_expires_at`), `daily_realized_net_pts` / `daily_stopped`, lịch sử mọi lệnh/fill (`side, price, fee, net_pts, reason`), đường equity/NAV ngày, và khóa chống xử lý trùng cùng `bar_ts` (idempotent). | **M** (~1 ngày) | Nếu không idempotent theo `bar_ts`, chạy lại khi mất mạng hoặc Task Scheduler gọi bù sẽ vào/đóng lệnh hai lần. State file chỉ đọc/ghi qua atomic commit (SQLite WAL/transaction). |
| **4** | **Bộ nạp dữ liệu trực tuyến không cần Docker (`DnseClient`)** | Viết `DnsePaperDataFeed`: lấy đủ lịch sử làm ấm (`E1VFVN30` `1D` ≥ `n + 10` phiên `< hôm nay`; `VN30F1M` `1H` ≥ 30 ngày, `15m` ≥ 10 ngày, `5m` ≥ 5 ngày) và cập nhật từng nến `5m` trong phiên; tự xác định hợp đồng front-month (`front_month_symbol` / quy tắc thứ Năm thứ ba) để chặn vào lệnh ở **ngày roll**; kiểm tra nến thiếu/lệch giờ VN. | **M** (~1 ngày) | **Ngày roll**: `VN30F1M` của DNSE nối ghép front-month; ngày đáo hạn tháng mới có gap chuyển hợp đồng làm nhảy `RSI`/`ATR` (đã quy ước nối chuỗi nhưng cấm vào lệnh ở ngày roll). Cần kiểm dữ liệu ngày `E1VFVN30` `d-1` thực sự đã có trước `09:00` sáng (tránh phiên hôm qua chưa kịp cập nhật trên DNSE `1D`). |
| **5** | **Runner phiên + Wrapper host không qua cổng Docker (`sched.sh`)** | Chọn mô hình **lặp mỗi 5 phút** (`09:00–14:30` T2–T6) hoặc **daemon trong phiên** (`08:55–14:35`, `--until 14:35`) gọi `uv run python -m ...`: bật `start_outbox(..., directory=REPO_LOGS_DIR)`, bỏ qua ngày nghỉ/lễ (`is_trading_day` + `config.yaml:holidays`), xử lý `14:25` đóng vị thế hết giờ. Thêm `scripts/run_host_job.sh` (xoay log + nạp `.env` + `PYTHONIOENCODING=utf-8`, **không** `docker ps`) và nhánh mới trong `scripts/sched.sh`. | **S** (~0.5 ngày) | Nếu chọn **daemon sống cả phiên** trên Windows: máy ngủ/mạng rớt dễ treo; cần cơ chế tự phát hiện wake-up/catch-up và Task Scheduler chỉ khởi chạy 1 lần lúc `08:55`. Nếu chọn **lặp mỗi 5 phút** (Task Scheduler `08:55–14:35` mỗi 5 phút + catch-up các bar `5m` lỡ): chịu đựng restart/ngủ máy tốt hơn nhưng phải chú ý độ trễ chạm SL (chỉ kiểm được ở cuối mỗi chu kỳ 5 phút dựa trên `high`/`low` bar `5m` — hoặc lấy thêm `/trades` trong 5 phút vừa qua để khớp giá chạm/vượt SL chính xác hơn!). |
| **6** | **Giám sát & cảnh báo Telegram (stale data / SL / lỗi / tổng kết EOD)** | Phát `alert("WARN"/"CRITICAL", ...)` khi: API DNSE lỗi liên tiếp ≥ 2 lần hoặc nến `5m` bị trễ/thiếu trong phiên; khi mở/đóng lệnh (SL/timeout/dừng lỗ 10 điểm — gửi báo cáo Telegram rõ ràng); tổng kết cuối ngày sau `14:30`; và kiểm tra chéo với `heartbeat_check.py` / `schedule-watch`. | **S** (~0.5 ngày) | Nhớ gọi `start_outbox(..., directory=REPO_LOGS_DIR)` để không mất tin Telegram khi mạng rớt; áp dụng `_print_safe` và `PYTHONIOENCODING=utf-8` để không chết vì lỗi encoding cp1252 trên Windows. |
| **7** | **Bộ test tổng hợp + chạy thử `--dry-run` / replay 1 phiên lịch sử** | Unit + integration test với `DnseClient` giả: test khôi phục state sau restart giữa phiên, test idempotency khi chạy trùng bar `5m`, test ngày roll, test đóng `14:25`, test dừng ngày lỗ ≥ 10 điểm, test nến thiếu/API 429/5xx, và chạy replay 1 phiên lịch sử trước khi bật live paper. | **M** (~1 ngày) | Cần đối chiếu 100% với kết quả của `scripts/research257_vn30f_mtf.py` trên cùng bộ nến lịch sử để chắc chắn không lệch logic giữa backtest (đợt 257/259) và live paper. |

### Tóm tắt rủi ro chính & khuyến nghị kiến trúc
1. **Docker tắt thường xuyên** (26 lần `SKIP` trong `logs/orderbook-recorder.log`): **không nên** đặt paper VN30F vào container `scheduler`/`collector` hay phụ thuộc Postgres. Chạy thẳng trên host qua `scripts/run_host_job.sh` + SQLite cục bộ.
2. **Độ trễ & độ khớp SL trên khung 5 phút**: Chiến lược gốc khớp SL theo từng tick (`clean_trades`), còn thực thi trên nến `5m` chỉ nhìn `bar.high`/`bar.low` mỗi 5 phút (nên nếu gap/rút râu trong nến `5m`, cần chốt rõ quy ước khớp SL theo `bar.low`/`bar.high` hay gọi thêm `/price/{symbol}/trades` của 5 phút vừa đóng để giữ đúng mô phỏng thật).
3. **Ngày roll & ngày thiếu dữ liệu**: Cần `front_month_symbol` + `holidays` từ `config/config.yaml` để khóa giao dịch ngày roll và không chạy vào ngày lễ/cuối tuần; đồng thời kiểm tra freshness của `E1VFVN30` `1D` trước `09:00` sáng (cảnh báo nếu thiếu nến `d-1`).
4. **Hành vi thực tế của DNSE `/price/ohlc` trong phiên chưa đo ở đợt 258**: Đây là bước **số 1** bắt buộc phải đo trước khi viết feed chạy thật.
