# Kết quả đợt 245: sự kiện chạm trần khoá — KHÔNG ĐẠT IS (phép đo âm thứ 33)

- **Ngày đo:** 28/11/2026 (chủ dự án dời mốc từ 01/12, commit 3a7bbc0; luật đo không đổi).
- **Brief:** `docs/superpowers/plans/2026-11-16-brief-dot-245-su-kien-cham-tran.md`. Báo cáo máy: `docs/research/dot245/is_report.md`, `is_results.json`.

## Kiểm chứng trước khi đọc tổng hợp

- Bộ dò sự kiện: khớp oracle Researcher 7.609/7.609 (16/11).
- Researcher tính tay độc lập 6 sự kiện × 3 H (`docs/research/dot245/hand_calc.*`, chọn bằng `random.Random(245)`), **trước** khi Builder chạy. Lead so 18/18 dòng với lệnh của `simulate_horizon`: giá vào, giá ra, `r_net`, `r_ew`, `X` khớp tới chữ số thứ 6.
- Builder chỉ đổi `IS_UNLOCK_DATE`; 15 test 245 pass.

## Kết quả

| H | n | mean_X | trung vị X | X > 0 | sharpe_X | p Holm |
|---:|---:|---:|---:|---:|---:|---:|
| 3 | 7.288 | −1,05% | −1,80% | 36,7% | −0,156 | 1,00 |
| 5 | 6.697 | −0,86% | −1,99% | 39,3% | −0,096 | 1,00 |
| 10 | 5.586 | −0,75% | −2,39% | 39,8% | −0,058 | 1,00 |

- `mean_X < 0` ở **cả ba** cấu hình và ở **mọi năm** 2017–2022 (H=10: −1,71% … −0,37%). Cao nguyên trượt, DSR ≈ 0 (n_trials 35). **Không mở niêm phong.**
- Chi phí khứ hồi ~0,76% không giải thích hết: với H=3, phần thua EW trước phí vẫn khoảng −0,3%/lệnh. Tức là sau khi chạm trần khoá, mã **đảo chiều** so với thị trường trong 3–10 phiên, không tiếp diễn; giá mở cửa `t+1` đã gap lên và phần còn lại là trả giá.
- Theo sàn (chỉ mô tả, **không** được dùng để chọn): HNX `mean_X` +0,84% (n 853, X > 0 chỉ 43,7%); HOSE −0,99%; UPCOM −2,58%. Đây là phân tích sau khi xem kết quả; muốn đo HNX phải là giả thuyết mới, đăng ký trước, và phải trả thêm vào số lần thử.

## Hệ quả

- Ước lượng trước của Lead ("thấp") đúng hướng. Họ "tiếp diễn sau chạm trần" **đóng**.
- Bài học thực hành (mô tả, không phải chiến lược): **mua đuổi mã vừa chạm trần khoá ở phiên sau là bất lợi** trên IS 2017–2022, trung bình thua rổ ~0,75–1,05%/lệnh sau phí. VN không bán khống cổ phiếu nên chiều ngược lại không giao dịch trực tiếp được.
- Số họ đã thử: 32 → **33** (`trial_ledger.PRIOR_NEGATIVE_FAMILIES`). DSR của D1 (đợt 249) dùng `n_trials = 3 + 33 = 36`.
- Chạy lại `research245_explore` sau khi cập nhật ledger sẽ in `n_trials = 36`; kết quả ghi nhận ở đây là bản 35 (không đổi kết luận, DSR ≈ 0 ở cả hai).
