# Yo'riqnoma (o'zbekcha) – loyiha holati, har bir checkpoint bo'yicha vazifalar va viva tayyorgarligi

> Bu fayl talaba (Abdihakimov Bahodir) uchun yozilgan ichki qo'llanma. Rasmiy hujjatlar ingliz tilida:
> `README.md`, `docs/CHECKPOINT1..4.md`, `docs/decisions/ADR-*.md`, `docs/REPORT_DRAFT.md`.
> Oxirgi yangilanish: 2026-11-29.

---

## 1. Loyiha nima qiladi (bir paragrafda)

Har soatda (:05 UTC) **GitHub Actions** Open-Meteo API'dan (kalit kerak emas, bepul) 4 ta sayt uchun
(Farg'ona, Guliston, Samarqand, Urganch) ob-havo prognozini oladi, xom javobni `data/raw/` ga saqlaydi
(SHA-256 bilan) va repozitoriyga commit qiladi. Kompyuteringizda `python -m irrigation rebuild` shu fayllardan
PostgreSQL bazasini qayta quradi. Keyin: kunlik belgilar (features) → qoidalar (R0–R5) → ertangi kun uchun tavsiya
(CONSIDER / POSTPONE / REVIEW) → statistik tahlil (gipoteza, 3 model + baseline, 3 robustness) → API + dashboard.

**API kaliti haqida:** Open-Meteo bepul va **kalitsiz** ishlaydi. Brief ham kalit talab qiladigan manbani
taqiqlaydi. Shuning uchun hech qanday API kaliti qo'yilmaydi va qo'yish shart ham emas.

---

## 2. Hozirgi holat (2026-11-29 tekshiruvi)

| Narsa | Holat |
|---|---|
| Kod (CP1–CP4 komponentlari) | Bor, ishlaydi; `git tag` → `cp1 cp2 cp3 cp4` |
| Avtomatik yig'ish (GitHub Actions, har soat) | **Ishlayapti**: `github-actions[bot]` commitlari 2026-11-28 22:02Z dan boshlab keladi |
| Lokal PostgreSQL 16 | Ishlayapti (port 5432); `rebuild` → 12 snapshot, 1152 soatlik qator |
| Testlar | Hammasi o'tishi kerak: `python -m pytest -q` (natija pastda, 9-bo'lim) |
| O'rganish oynasi | 30 Noy – 26 Dek 2026 (ADR-007, +14 kun siljitilgan) |
| Approval havolasi | **To'ldirilmagan**: `<< ... >>` (ADR-007, ADR-008, CHECKPOINT1.md 5-qator) |

> **Yangilanish 2026-12-08 (ADR-011).** 36 site-day'dan 24 tasi yaroqli. 1–4-dekabrdagi 12 site-day `STALE` bo'ldi,
> chunki cutoff'dan oldingi 6 soat ichida (07:00–13:00 UTC, Toshkent 12:00–18:00) birorta ham run boshlanmagan.
> Shu sababli Fergana uchun O1 (≥ 24/27) endi bajarilmaydi. O'tgan kunlar **qayta yuklab olinmaydi**: brief buni
> taqiqlaydi, Previous Runs API esa tuproq namligini bermaydi. 6 soatlik chegara ham o'zgartirilmaydi. Yechim:
> cron-job.org'da 2 ta job (har soat + 08/10/12 UTC). Hisobotda buni "failure → correction" ketma-ketligi sifatida yozing.
> Dalil: `docs/evidence/collection_report_2026-12-08.txt`.

### Bugun topilgan va tuzatilgan xatolar

1. **Tahlil hech qachon ishga tushmas edi (ADR-009).** `analyze` "≥ 96 site-day, saytga ≥ 24 sana" shartini faqat
   train + validation qismida tekshirgan. U qismda esa eng ko'pi 19 sana × 4 = 76 site-day bor.
   Endi tasdiqlangan ulush (24/27) tahlil qilinayotgan qismga moslab qo'llanadi: development rejimida 17 sana/sayt va
   68 site-day, final rejimida 23 va 89. Bu xatoni ko'rsatadigan va tuzatilganini isbotlaydigan 3 ta yangi test qo'shildi.
2. CP3/CP4 sarlavhalarida **LO3/LO4** deb yozilgan edi. Brief bo'yicha bu LO'lar baholanmaydi: CP3 = **LO5**,
   CP4 = **LO1, LO2, LO5**. Tuzatildi.
3. CP3 hujjatida eski sanalar (16–30 Noy) qolgan edi. Yangi oynaga moslandi.
4. `scripts/checkpoint1_check.sh` Windows'da `.venv/Scripts/activate` ni topmas edi. Tuzatildi.

---

## 3. ⚠️ Eng muhim xavflar (albatta o'qing)

1. **Checkpoint muddatlari va ma'lumot vaqti.** Real ma'lumot faqat 2026-11-28 kechqurundan yig'ilmoqda.
   Development tahlili (CP3) real ma'lumot bilan eng erta **~21–22 Dekabrda**, final test esa **~28 Dekabrda**
   ishlaydi (arxiv ~2 kun kechikadi). LMS'dagi Week 9 (CP3) va Week 10 (CP4) sanalarini tekshiring. Agar ular
   bundan oldin bo'lsa, **Module Leader bilan yozma kelishing**. Variant: CP3 da kod + testlar + "data target'ga
   progress" hisoboti, real natijalar esa keyin. Sintetik ma'lumotni natija sifatida ko'rsatish **taqiqlangan**.
2. **Approval (tasdiq).** Brief: tasdiqsiz ish 0/100 bo'lishi mumkin. Oynani siljitish (ADR-007) va RC2 o'zgarishi
   (ADR-008) "material change", shuning uchun **yozma** tasdiq kerak. Tasdiq xatining sanasi va mavzusini
   `<< ... >>` joylarga yozing.
3. **Git tarixini o'zgartirmang.** `rebase`, `--force push`, sanani orqaga surish, `cp*` teglarini ko'chirish
   mumkin emas. Brief buni "fabricated development evidence" deb hisoblaydi. CP1–CP4 kodi 16-Noyabrda 30 daqiqa
   ichida commit qilingan. Marker buni "bulk addition" deb ko'rishi mumkin, shuning uchun bundan keyingi real
   ish (tuzatishlar, tahlil, issue'lar) kichik va izohli commitlar bilan borsin.
4. **Repo private.** Muddatdan oldin Module Leader'ga (assessor) GitHub'da kirish huquqini bering:
   Settings → Collaborators → Add people.
5. **Viva ≥ 16/40 bo'lishi shart.** Har bir faylni tushuntira olishingiz kerak (8-bo'lim).

---

## 4. Har bir checkpoint bo'yicha: nima topshiriladi va siz nima qilasiz

Har bir checkpoint formasiga yoziladi: **repo URL**, **branch (`main`)**, **to'liq 40 belgili commit hash**,
qisqa tavsif, buyruqlar, nima o'zgargani, issue/ADR havolasi, test natijasi, cheklovlar, AI yordami.
Hash olish: `git rev-parse HEAD`. Teg bo'yicha: `git rev-parse cp1`.

### Checkpoint 1 – Data collection MVP (Week 7, LO1+LO2)
* **Komponent:** `collect` → validatsiya → PostgreSQL → `show`/`verify` (provenance bilan).
* **Siz qilasiz:**
  1. `bash scripts/checkpoint1_check.sh` ni ishga tushiring. Chiqishini `docs/evidence/cp1_live_run.txt` ga
     saqlang va `docs/CHECKPOINT1.md` 52-qatoriga havola qiling.
  2. `docs/CHECKPOINT1.md` 5-qator: approval sanasi va havolasi.
  3. Evidence register qatori: deadline va hash (`docs/EVIDENCE_REGISTER.md`).
* **Demo (viva'da ham):** `python -m irrigation collect --site Fergana` → `python -m irrigation show --site Fergana --hours 6`
  → `python -m irrigation verify --site Fergana`.

### Checkpoint 2 – Reliable collection & data quality (Week 8, LO2)
* **Komponent:** recovery (:20/:35), archive (later estimates), S1/S2/S6 so'rovlari, offline `rebuild` + checksum.
* **Siz qilasiz:**
  1. Bir necha kun yig'ilgandan keyin: `git pull && python -m irrigation rebuild && python -m irrigation report > docs/evidence/cp2_report_$(date +%F).txt`
  2. `python -m irrigation checksum` chiqishini ham saqlang (O2: rebuild bir xil checksum beradi).
  3. `docs/CHECKPOINT2.md` 55-qatorga shu hisobotni yopishtiring.

### Checkpoint 3 – Statistical analysis & decision support (Week 9, LO5)
* **Komponent:** leakage-safe features, qoidalar, Q2 gipoteza (block bootstrap), persistence + LR + RF + provider,
  RC1–RC3, sensitivity, `reports/`.
* **Siz qilasiz (sanalar bilan):**
  1. Har kuni (yoki 2–3 kunda bir): `git pull && python -m irrigation rebuild && python -m irrigation advise`
  2. **~21–22 Dek dan keyin:** `python -m irrigation collect-archive && python -m irrigation collect-archive --model era5 && python -m irrigation build-features && python -m irrigation analyze --out reports`
     Agar "not enough usable data" chiqsa, 1–2 kun kuting. Bu to'g'ri xatti-harakat.
  3. `reports/results.json`, `reports/summary.md`, `reports/figures/*` ni commit qiling. Ular **real** natijalar.
  4. Muddat bundan oldin bo'lsa, 3-bo'lim 1-bandiga qarang.

### Checkpoint 4 – Integrated system (Week 10, LO1+LO2+LO5)
* **Komponent:** `python -m irrigation serve` → http://127.0.0.1:8000/ (dashboard), `/docs` (API).
* **Siz qilasiz:**
  1. `python -m irrigation serve`, brauzerda oching, skrinshotni `docs/evidence/dashboard.png` ga saqlang.
  2. End-to-end demo: `curl -X POST http://127.0.0.1:8000/api/collect` → yangi yozuv saqlanadi →
     `curl http://127.0.0.1:8000/api/live/Fergana`.
  3. `python -m pytest -q` natijasini `docs/evidence/tests_$(date +%F).txt` ga saqlang.

### Final test va hisobot (Week 12)
* **~28 Dek dan keyin, faqat BIR MARTA:** `python -m irrigation analyze --out reports --final`
  (test qismi bir marta baholanadi va `evaluation_log` ga yoziladi).
* **~31 Dek:** ERA5 (RC2) to'liq bo'ladi.
* `python -m irrigation export-snapshot` → ma'lumot snapshot'i (SHA256SUMS bilan) → commit.
* Hisobot: `docs/REPORT_DRAFT.md` (tuzilma tayyor, raqamlarni real natijalardan to'ldirasiz) → PDF:
  `UDE5014CM_CW2_<StudentID>.pdf`. Birinchi sahifa (cover page) **barcha** maydonlari bilan, aks holda 10/20 cap.
* Topshirishdan oldin **toza checkout** bilan tekshiring:
  `git clone <url> test-clone && cd test-clone && bash scripts/checkpoint1_check.sh && python -m pytest -q`

---

## 5. Kundalik / haftalik ro'yxat

* [ ] GitHub → **Actions** → `collect` yashilmi? Qizil bo'lsa: log'ni o'qing, sababini `docs/AI_USE_LOG.md` yoki issue'ga yozing.
* [ ] `git pull` (Actions har soat commit qiladi). **Avval pull, keyin o'z o'zgarishingizni push qiling.**
* [ ] Haftada bir: `python -m irrigation rebuild && python -m irrigation report`. Progress (O1: ≥ 96 site-day).
* [ ] AI'dan foydalangan har safar `docs/AI_USE_LOG.md` ga sana, maqsad, nimani tekshirganingizni yozing.
* [ ] Har bir muhim o'zgarish uchun GitHub **Issue** oching (acceptance criteria bilan), commit xabarida `#raqam` ni yozing.

### GitHub Issues (brief: kamida 4 ta to'liq "evidence chain")
Quyidagilarni **hozir** oching. Ular haqiqiy, hali tugamagan yoki bugun bajarilgan ishlar:
1. *Defect: sufficiency gate can never pass with real thresholds*: ADR-009, bugungi commit, testlar → **Close**.
2. *CP3: run development analysis on collected data (≥ 17 dates/site)*: AC: `reports/results.json` real ma'lumotdan.
3. *Final: evaluate test partition once (after 28 Dec)*: AC: `evaluation_log` da 1 ta `final_test`.
4. *Evidence: dashboard screenshot + clean-checkout run*: AC: `docs/evidence/` dagi fayllar.
5. *Report: final report with cover page and evidence register*.

`docs/issues/CP*_work_items.md` dagi eski work item'larni orqaga sanalab "yaratilgan" qilib ko'rsatmang.
Brief "retroactively created issues" ni hisobga olmaydi.

---

## 6. Vaqt jadvali (real ma'lumotga bog'liq)

| Sana | Nima bo'ladi |
|---|---|
| 28–29 Noy | Yig'ish boshlandi (Actions) |
| 30 Noy | Birinchi target kun (29-Noy 18:00 gacha olingan snapshot) |
| 14 Dek | Train oxiri |
| 15, 20 Dek | Embargo kunlari |
| 16–19 Dek | Validation |
| ~21–22 Dek | Development `analyze` ishlay boshlaydi (≥ 17 sana/sayt, archive lag ~2 kun) |
| 21–26 Dek | Test kunlari (ularga tegmang!) |
| ~28 Dek | `analyze --final` (bir marta) |
| ~31 Dek | ERA5 to'liq → RC2 |

---

## 7. Arxitektura (viva uchun qisqa sxema)

```
GitHub Actions (har soat :05 UTC)            Sizning kompyuteringiz
  openmeteo.py  -> HTTP GET (retry/backoff)     git pull
  validation.py -> tekshiruv (RH 0..100 ...)    rebuild.py   data/raw -> PostgreSQL (idempotent)
  rawstore.py   -> data/raw/*.json.gz + SHA256  features.py  18:00 Tashkent cutoff, leakage-safe
  collector.py  -> PostgreSQL (append-only)     rules.py     R0..R5 -> CONSIDER/POSTPONE/REVIEW
  git commit (github-actions[bot])              stats.py / models.py / robustness.py / analysis.py
                                                api.py + web/index.html  -> dashboard
```

---

## 8. Har bir fayl nima qiladi (viva'da so'raladi)

| Fayl | Vazifasi | Viva'da so'ralishi mumkin |
|---|---|---|
| `openmeteo.py` | API klienti, retry/backoff, timeout | "API 500 qaytarsa nima bo'ladi?" → `collection_runs` da `failed`, eski ma'lumot saqlanadi (T5) |
| `validation.py` | Strukturaviy + diapazon tekshiruvi; noto'g'ri qiymat rad etiladi va `data_quality_issues` ga yoziladi, **imputatsiya yo'q** | "RH=105 bo'lsa?" |
| `rawstore.py` | Xom javob gzip + SHA-256 manifest | "Bazani qanday qayta qurasiz?" |
| `collector.py` | fetch → raw → validate → persist (bitta tranzaksiya) → log | Idempotentlik: `UNIQUE(site, endpoint, slot)` |
| `db.py`, `migrations/*.sql` | Sxema: PK/FK, CHECK, append-only trigger | "hourly_forecasts ni UPDATE qilib ko'ring" → trigger rad etadi |
| `archive.py`, `later.py` | Keyingi versiya (archive) → `later_estimates` (target y) | Nega archive? → forecast emas, keyinroq tuzatilgan baho |
| `aggregate.py` | Soatlik → mahalliy kun (Asia/Tashkent, UTC+5) | 23:00/00:00 chegarasi (T3) |
| `features.py` | D kuni uchun D−1 18:00 gacha olingan **eng oxirgi** snapshot | **Leakage**: cutoff'dan keyingi snapshot ishlatilmaydi (T6, DB CHECK) |
| `rules.py` | R0 (MISSING/STALE/IMPLAUSIBLE) → R1 θrz → R2 Dr1 → R3–R5 | Dr1 = RAW = 35.75 → CONSIDER; 25.025 → REVIEW (T8) |
| `advise.py` | Tavsiyalarni saqlash (forecast va later-version basis) | Agreement metrikasi |
| `dataset.py` | Features + target birlashtirish, split, sufficiency gate | ADR-009 xatosi |
| `stats.py` | Moving-block bootstrap (blok 3 kun, 5000, seed), HAC regressiya, Spearman | Nega Welch t-test emas? → kunlar mustaqil emas |
| `models.py` | Persistence (baseline), Linear Regression, Random Forest, provider ET₀ | Forward-chaining CV + embargo |
| `robustness.py` | RC1 (H2 horizont), RC2 (ERA5 target), RC3 (masking 5/10/20 %), sensitivity | |
| `analysis.py` | Hammasini bir joyda ishga tushiradi; test qismi faqat `--final` bilan, bir marta | |
| `api.py`, `web/index.html` | FastAPI + dashboard, 127.0.0.1, 422/404 xatolar | |
| `scheduler.py` | Lokal avtomatik rejim (`run`) | |

**Viva'da "unseen live modification" mashqi (o'zingiz sinab ko'ring):**
1. `rules.py`: borderline ulushini 0.70 → 0.60 qiling va qaysi test buzilishini ko'ring (`pytest tests/test_rules.py`).
2. `validation.py`: shamol tezligiga yuqori chegara qo'shing (masalan 60 m/s) va test yozing.
3. `sql/S4_recommendation_distribution.sql` ga sayt bo'yicha foiz ustunini qo'shing.
4. `config/study.json`: `bootstrap_block_days` ni 5 qiling. Natija qanday o'zgaradi?
5. Dashboard'ga yangi ustun (masalan ETc) chiqaring.

Har bir o'zgarishdan keyin `git checkout -- .` bilan qaytaring (yoki alohida branch'da qiling).

---

## 9. Buyruqlar (Windows PowerShell)

```powershell
cd D:\irrigation-advisor
.venv\Scripts\activate
$env:CODE_VERSION = (git rev-parse HEAD)
git pull
python -m irrigation rebuild        # data/raw -> baza
python -m irrigation status
python -m irrigation report         # O1 progress
python -m pytest -q                 # testlar
python -m irrigation serve          # http://127.0.0.1:8000/
```

---

## 10. GitHub'ga yuklash qoidasi

```powershell
git pull --rebase       # Actions'ning yangi data commitlarini oling (faqat SIZNING push qilinmagan commitlaringiz qayta joylanadi)
python -m pytest -q
git add <fayllar>
git commit -m "Qisqa, aniq xabar (#issue)"
git push
```
`git push --force` ishlatmang. `data/raw/` dagi fayllarni qo'lda o'zgartirmang yoki o'chirmang.
