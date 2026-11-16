# ADR-006 – Local FastAPI service, dashboard without external assets, separate live preview

**Status:** accepted · **Date:** 2026-11-16

* **Framework:** FastAPI + uvicorn: typed validation (422), automatic OpenAPI docs, easy dependency injection of fetcher and clock for tests.
* **Dashboard:** one static HTML file, vanilla JS, no CDN (works offline, no third-party requests, no supply-chain surface). All text from the API is escaped before insertion.
* **Binding:** 127.0.0.1 only (compose publishes `127.0.0.1:8000`). No authentication because there is no secret and no multi-user data; documented limitation.
* **Live preview vs stored recommendation:** stored forecast-basis recommendations use the snapshot at the 18:00 cutoff (the evaluated, leakage-safe definition). The farmer also wants "what do the newest data say now?", so `/api/live` computes it with the same rules but marks it `stored: false`; it is never used in the analysis.
* **Idempotence:** `POST /api/collect` uses the minute slot; repeating within the same minute returns `duplicate` and makes no API call.
