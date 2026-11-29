# Kết quả đợt 250: gap mở cửa, hai chiều — CẢ HAI KHÔNG ĐẠT IS (phép đo âm thứ 35 và 36)

- **Ngày đo:** 29/11/2026. C↓ (gap giảm → mua) = giả thuyết #3 tháng 12; C↑ (gap tăng → mua) = #4 tháng 12. Vào lệnh ATC phiên `t`.
- **Brief:** `docs/superpowers/plans/2026-11-29-brief-dot-250-gap-mo-cua.md` (đăng ký 56d9d21, mở khoá 83d12fc). Báo cáo máy: `docs/research/dot250/{down,up}/is_report.md`, `is_results.json`.

## Kiểm chứng trước khi đọc tổng hợp

- **Đếm mẫu:** Researcher đếm độc lập (`dot250_kiemke/count_gap.py`). Lead chạy lại, kết quả trùng byte. So từng dòng với bộ dò của Builder: chỉ lệch 5 dòng, đều là giá trị nằm đúng biên ngưỡng, và Builder xử lý đúng nghĩa brief.
- **Ngày giao dịch không hưởng quyền** (`dot250_kiemke/exrights_check.md`): 0/23 ngày GDKHQ cho gap giảm giả, nên C↓ không kích luật dừng. 6/23 ngày cho gap **tăng** giả +5…+10% do dữ liệu điều chỉnh lệch, là cảnh báo cho C↑.
- **Tính tay:** Researcher tính tay 6 sự kiện × 3 H mỗi chiều (seed 250/251), trước khi chạy tổng hợp. Lead so với `simulate_horizon_atc`: 24/36 dòng khớp tuyệt đối. 12 dòng bị bỏ theo quy tắc đang giữ, và cả 12 đều đã được Researcher gắn cờ trước.
- **Chạy lại:** Builder chạy hai lệnh mặc định. Lead chạy lại vào thư mục tạm: `is_results.json` của cả hai chiều trùng hoàn toàn.

## Kết quả

| Chiều | H | n | mean_X | trung vị X | X > 0 | sharpe_X | p Holm |
|---|---:|---:|---:|---:|---:|---:|---:|
| C↓ | 3 | 3.920 | −0,87% | −1,14% | 40,2% | −0,138 | 1,00 |
| C↓ | 5 | 3.688 | −0,94% | −1,45% | 40,5% | −0,113 | 1,00 |
| C↓ | 10 | 3.308 | −1,12% | −1,73% | 41,1% | −0,100 | 1,00 |
| C↑ | 3 | 2.573 | −1,16% | −1,78% | 34,7% | −0,171 | 1,00 |
| C↑ | 5 | 2.480 | −1,34% | −2,19% | 36,5% | −0,157 | 1,00 |
| C↑ | 10 | 2.334 | −1,26% | −2,75% | 37,8% | −0,104 | 1,00 |

- **Âm ở mọi năm** 2017–2022, cả ba H, cả hai chiều. Ở H=10: C↓ từ −2,34% đến −0,77%, C↑ từ −3,11% đến −0,11%.
- **Âm ở mọi sàn.** UPCOM tệ nhất (C↓ −2,03%, C↑ −3,05%).
- **IS bỏ năm 2022** (chỉ mô tả): C↓ −1,29%, C↑ −1,46%. Kết quả xấu không phải do 2022.
- **Các cổng còn lại:** cao nguyên trượt, DSR ≈ 0 (`n_trials` 37/38), PBO C↓ 0,76 / C↑ 0,22. **Không mở niêm phong chiều nào.**
- **Trước phí:** chi phí khứ hồi ~0,76%, nên chưa trừ phí X chỉ còn khoảng 0 đến −0,6%/lệnh. Không có lợi thế thô nào để phí "ăn mất": cả hai chiều đều không thắng rổ EW ngay cả trước phí.
- **Cảnh báo C↑:** gap tăng giả do điều chỉnh lệch có làm loãng mẫu. Nhưng X âm đều ở mọi năm và mọi sàn, nên lọc bỏ chúng khó đổi được dấu.

## Hệ quả

- Ước lượng trước của Lead ("thấp cả hai") đúng. **Họ C "gap mở cửa" đóng cả hai chiều.** Cùng với 245 (chạm trần) và 249 (quét sàn rồi hồi): ba họ sự kiện giá ngày không dùng chỉ báo đều âm. Mua theo cú sốc giá một phiên, theo bất kỳ chiều nào, thua rổ sau phí.
- Số họ đã thử: 34 → **36** (`trial_ledger.PRIOR_NEGATIVE_FAMILIES`). Đợt 250 ghim `N_TRIALS_250` = 37/38 nên chạy lại vẫn ra đúng kết quả ghi ở đây. 245 suy ra từ sổ (chạy lại sẽ in 39, kết luận không đổi). Test 249 nay so `n_trials` của 245 với `3 + PRIOR_NEGATIVE_FAMILIES` thay vì một số gõ cứng.
- Tháng 12 đã dùng tới giả thuyết #4 (249 = #2, 250 = #3–#4).
