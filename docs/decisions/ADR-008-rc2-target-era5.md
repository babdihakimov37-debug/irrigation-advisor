# ADR-008 – RC2 alternative target: ERA5 (0.25°) instead of ERA5-Land

**Status:** accepted – Module Leader (Sanjar Bekov) approval reported by the student on 2026-11-29 (material change to RC2, proposal Section 11.4); written approval reference: `<< date, route (email/LMS), message subject >>` · **Date:** 2026-11-29

**Context.** Proposal Section 11.4 (RC2) uses ERA5-Land ET₀ as an alternative target. A live check of the Open-Meteo Historical Weather API on 2026-11-29 (Fergana, 40.38 N 71.78 E, 2026-11-20 … 2026-11-27, `hourly=et0_fao_evapotranspiration`) returned:

| `models=` | non-null hourly ET₀ | latest non-null hour (UTC) |
|---|---|---|
| `best_match` | 192 / 192 | 2026-11-27T23:00 |
| `era5_land` | **0 / 192** | – |
| `era5` | 120 / 168 (18–24 Nov) | 2026-11-22T23:00 (≈ 5-day delay) |

With `era5_land`, no archive day would ever be complete. Those days would stay pending (ADR-004), and RC2 would have no data.

**Decision.** RC2 uses `models=era5` (ERA5 0.25°, Hersbach et al., 2023, already in the proposal's references) for ET₀ and temperature. Code: `archive.MODEL_VARIABLES`, `dataset.py` (`source_model='era5'`), `analysis.py` (`RC2_era5_target`). The purpose of RC2 is unchanged: to check whether the conclusions hold against an independent reanalysis target. The ≈ 5-day publication delay is also unchanged.

**Consequences.** ERA5 is coarser (0.25° vs 0.1°), so the grid cell differs more from the city point. The report must state this. ERA5 attribution and citation are used in `config.ATTRIBUTION_ERA5`. Tests were updated (`tests/test_archive.py`, `tests/test_rebuild.py`, `tests/test_analysis.py`).
