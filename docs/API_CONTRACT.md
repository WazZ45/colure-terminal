# Mimari & API Kontratı (v0.1 — Taslak)

Bu belge, Backend ve Frontend (veya iki Backend geliştiricisi) birbirini beklemeden paralel çalışabilsin diye ilk JSON kontratını ve klasör yapısını tanımlar.

---

## 1. Önerilen Monorepo Klasör Yapısı

```text
.
├── backend/                  # Python (FastAPI) REST API + ETL pipeline
│   ├── app/
│   │   ├── main.py           # FastAPI giriş noktası
│   │   ├── api/v1/           # Endpoint'ler (earnings, macro, health)
│   │   ├── services/         # Veri çekme & iş mantığı
│   │   ├── models/           # Pydantic şemaları & DB modelleri
│   │   └── db/               # SQLite (dev) -> PostgreSQL (prod)
│   └── tests/
├── engine/                   # (Faz 2) Rust hesaplama & backtest çekirdeği
│   ├── Cargo.toml
│   └── src/
├── frontend/                 # React / Next.js arayüz + paylaşılabilir kartlar
├── scripts/                  # Faz 0 doğrulama & tek seferlik veri araçları
└── docs/                     # Mimari ve API belgeleri
```

---

## 2. Çekirdek Endpoint'ler (MVP)

### `GET /api/v1/earnings/{ticker}?quarters=12`
Seçilen ABD hissesi için tarihsel bilanço tepkileri, özet istatistikler ve opsiyon beklentisi döner.

**Örnek Yanıt (`200 OK`):**
```json
{
  "ticker": "NVDA",
  "as_of": "2026-12-07",
  "spot_price": 130.87,
  "quarters_analyzed": 12,
  "summary": {
    "avg_realized_move_pct": 5.6,
    "median_realized_move_pct": 4.36,
    "eps_beat_rate_pct": 100.0,
    "gap_up_count": 8,
    "gap_up_fade_rate_pct": 62.5,
    "gap_down_count": 3,
    "gap_down_bounce_rate_pct": 0.0,
    "avg_drift_5d_pct": -2.85,
    "avg_drift_20d_pct": 1.56
  },
  "options_implied": {
    "next_earnings_date": "2027-02-24",
    "selected_expiry": "2027-03-19",
    "dte_days": 101,
    "is_earnings_expiry": true,
    "atm_strike": 130.0,
    "total_expiry_implied_move_pct": 21.17,
    "pure_earnings_implied_move_pct": null,
    "note": "DTE > 14; term-structure ayrıştırması gerekir"
  },
  "events": [
    {
      "earnings_date": "2026-11-17",
      "session": "AMC",
      "reaction_date": "2026-11-18",
      "eps_estimate": 0.74,
      "eps_actual": 0.80,
      "eps_surprise_pct": 8.3,
      "gap_pct": 2.4,
      "intraday_pct": -5.2,
      "day1_move_pct": -2.9,
      "abs_move_pct": 2.9,
      "gap_behavior": "Gap-Up & Fade",
      "drift_5d_pct": -1.1,
      "drift_20d_pct": null
    }
  ]
}
```

### `GET /api/v1/earnings/upcoming?days=7`
Önümüzdeki 7 gün içinde bilançosu olan popüler hisseleri önem/likidite sırasıyla ve özet istatistikleriyle listeler (Ana ekran takvimi için).

### `GET /api/v1/macro/{event_type}?asset=SPY&vix_max=20` *(Faz 2)*
`event_type`: `CPI`, `FOMC`, `NFP`, `PCE`  
Seçilen makro olay günlerinde varlığın (SPY, QQQ, TLT, GLD, VIX) 1G ve 5G tarihsel dağılımını döner.
