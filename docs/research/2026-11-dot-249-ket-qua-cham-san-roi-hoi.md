# Kết quả đợt 249: chạm sàn trong phiên rồi hồi (D1) — KHÔNG ĐẠT IS (phép đo âm thứ 34)

- **Ngày đo:** 29/11/2026 (chủ dự án dời mốc từ 01/12, commit f93b87a; luật đo không đổi). Giả thuyết #2 tháng 12.
- **Brief:** `docs/superpowers/plans/2026-11-28-brief-dot-249-cham-san-roi-hoi.md`. Báo cáo máy: `docs/research/dot249/is_report.md`, `is_results.json`.

## Kiểm chứng trước khi đọc tổng hợp

- Bộ dò sự kiện: khớp oracle Researcher 1.886/1.886 (28/11).
- Researcher tính tay độc lập 6 sự kiện × 3 H (`docs/research/dot249/hand_calc.*`, chọn bằng `random.Random(249)`), **trước** khi Builder chạy; Lead chạy lại, JSON trùng SHA256. Lead so với `simulate_horizon`: **16/18** dòng khớp giá vào, ngày/giá ra, `r_net`, `r_ew`, `X` tới 1e-9; 2 dòng còn lại (CTI 2022-11-16, H3 và H10) bị `simulate_horizon` bỏ đúng theo quy tắc đang giữ (vào 17/11 ≤ ngày bán của lệnh D1 trước đó của CTI), Researcher đã gắn cờ trước.
- Builder chạy đúng một lệnh mặc định (`python -m scripts.research249_explore`, seed 249, 10.000 bootstrap, `n_trials` 36), không sửa code. Lead chạy lại cùng lệnh vào thư mục tạm: `is_results.json` trùng hoàn toàn (mọi khoá, kể cả `gate_result`).

## Kết quả

| H | n | mean_X | trung vị X | X > 0 | sharpe_X | p Holm |
|---:|---:|---:|---:|---:|---:|---:|
| 3 | 1.813 | −1,98% | −2,34% | 31,8% | −0,268 | 1,00 |
| 5 | 1.734 | −2,21% | −2,77% | 34,8% | −0,236 | 1,00 |
| 10 | 1.575 | −2,91% | −3,57% | 34,1% | −0,243 | 1,00 |

- `mean_X < 0` ở **cả ba** cấu hình và ở **mọi năm** 2017–2022 (H=5: −3,52% … −1,71%). IS bỏ năm 2022 (chỉ mô tả): H=5 `mean_X` −2,43%, n 1.005 — không phải do 2022. Cao nguyên trượt, DSR ≈ 0 (`n_trials` 36), PBO 0,63. **Không mở niêm phong.**
- Chi phí khứ hồi ~0,76% không giải thích được: trước phí D1 vẫn thua rổ EW khoảng −1,2% (H3) đến −2,2% (H10) mỗi lệnh. Tức là phiên "rút chân" về ≥ tham chiếu **không** báo cầu đã kiểm soát; trong 3–10 phiên sau, mã tiếp tục yếu hơn thị trường, và mức thua gấp 2–4 lần đợt 245 (H3 −1,98% so với −1,05%; H10 −2,91% so với −0,75%).
- Theo sàn (chỉ mô tả, **không** được dùng để chọn): HOSE H=5 −2,52% (n 1.284), HNX −2,22% (n 391), UPCOM **+4,75%** (n 59, X > 0 61%). UPCOM có n < 100 và là phân tích sau khi xem kết quả; muốn đo phải là giả thuyết mới, đăng ký trước, và trả thêm vào số lần thử.
- Sự kiện nghi ngày không hưởng quyền (`l_t < −band − 0,005`): 7–13 mỗi năm, 58/1.886 tổng — quá ít để đổi kết luận.

## Hệ quả

- Ước lượng trước của Lead ("thấp") đúng hướng. Họ "chạm sàn rồi hồi trong phiên" **đóng**.
- Bài học thực hành (mô tả, không phải chiến lược): **bắt đáy mã vừa quét sàn rồi kéo về tham chiếu, mua ở mở cửa phiên sau, là bất lợi** trên IS 2017–2022, trung bình thua rổ ~2–3%/lệnh sau phí. VN không bán khống cổ phiếu nên chiều ngược lại không giao dịch trực tiếp được.
- Số họ đã thử: 33 → **34** (`trial_ledger.PRIOR_NEGATIVE_FAMILIES`). `DEFAULT_N_TRIALS_249` ghim ở 36 để chạy lại mặc định vẫn ra đúng kết quả ghi ở đây; 245 vẫn suy ra từ ledger (chạy lại sẽ in 37, kết luận không đổi).
