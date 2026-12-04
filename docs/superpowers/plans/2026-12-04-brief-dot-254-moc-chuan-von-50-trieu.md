# Brief dot 254 — Moc chuan ETF + tien nhan roi o von 50 trieu

Ngay: 04/12/2026. Nguoi giao: Lead. Nguoi lam: Researcher. Chu du an chon "huong 2, so von 50 trieu" (04/12).

## Day KHONG phai gia thuyet moi

Khong tim tin hieu, khong toi uu tham so, khong ton suat muc F. Day la phep do **tinh hien thuc** cua
moc chuan dot 165 (15% E1VFVN30 + tien gui, xoay nam) khi von that la 50 trieu. Hon hop tinh ETF/tien gui
da mo niem phong 2023+ tu 08/10 (dot 165), nen do lai 2023+ khong nhiem them gi.
Bien the VN30F da LOAI: 1 hop dong ~190 trieu danh nghia = ~3,8 lan von, khong the giu 15%.

## Cau hoi can tra loi

1. O 50 trieu, lam tron lo 100 ccq lam ty trong ETF thuc te con bao nhieu, lech CAGR/MDD bao nhieu so voi
   mo phong co phan le cua dot 165?
2. Phan tien nhan roi: tien gui 6%/nam (gui ky han 12 thang khop lich xoay nam) so voi "sinh loi tu dong"
   SSI 4%/nam (rut duoc bat ky luc nao) — CAGR/MDD moi phuong an.

## Cach lam

- Viet `scripts/measure_benchmark_capital.py` (script MOI). Duoc import va goi lai ham tu
  `scripts/measure_etf_deposit_mix.py` (`per_side_rate`, `read_is_bars`, `cagr`, ...) nhung **KHONG sua**
  file do. Phi/thue/truot gia chi import tu `trading.paper_broker` (khong go so tay).
- Mo phong giong dot 165 (xoay nam o open phien dau nam, chi phi day du) + them hai tham so:
  `capital` va `lot` (0 = co phan le, 100 = lam tron xuong boi so 100 nhu `trading/daily_engine/strategy.py`:
  mua lan dau = floor(w*NAV/close/100)*100; xoay nam chi dat lenh khi |chenh| >= 100).
- Luoi chot truoc (KHONG them dong nao): capital in {50e6, 100e6} x lot in {0, 100} x r in {0.06, 0.04};
  w = 0,15 co dinh. Giai doan: IS 2017-01-03 -> 2022-12-30 va 2023-01-03 -> phien moi nhat co trong bars_daily.
- Moi dong bao: CAGR, MDD, ty trong ETF trung binh, so lenh, tong chi phi (dong).

## Tieu chi kiem chung

1. **Tai lap dot 165 truoc**: dong (lot=0, r=0.06) phai ra IS CAGR 7,04% / MDD 4,79% va 2023->30/09/2026
   CAGR 8,30% / MDD 2,20% (sai lech <= 0,01 diem %). Khong khop thi DUNG, bao cao chenh lech, khong lam tiep.
   (capital khong doi ket qua khi lot=0 — kiem luon: 50e6 va 100e6 ra cung so.)
2. Test `tests/test_measure_benchmark_capital.py`: (a) lot=100 khong bao gio mua le lo; (b) NAV 50e6, gia
   31.800 -> mua dung 200 ccq; (c) |chenh| < 100 -> khong dat lenh xoay nam; (d) r=0 va khong co ETF ->
   NAV khong doi. Pass.
3. `uv run ruff check scripts tests` -> 0 loi.
4. Bao cao `docs/research/2026-12-dot-254-moc-chuan-von-50-trieu.md`: bang 16 dong (8 cau hinh x 2 giai doan),
   tra loi cau hoi 1-2 bang so, ghi ro moi gia tri chua xac minh (dieu kien goi 4% SSI, phi toi thieu moi
   lenh neu co — KHONG tu bia so; neu nghi phi toi thieu anh huong, ghi thanh cau hoi cho Lead).

## Pham vi

DUOC: tao 3 file moi o tren. KHONG: sua bat ky file co san nao, `trading/`, `config/`, docker, DB ghi,
`sched.sh`, commit, push. Chi doc DB (bars_daily E1VFVN30).
GitNexus truoc khi viet: `node .gitnexus/run.cjs context` cho cac ham se import -> ghi vao bao cao.
Xong gui duong dan bao cao qua link.
