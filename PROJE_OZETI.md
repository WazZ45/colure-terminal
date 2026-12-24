# Proje Özeti: Colure

> **Amaç:** ABD borsalarındaki bilanço ve makroekonomik katalizörler için sıfır veri girişi gerektiren, tarihsel olay çalışması (*event study*) ve opsiyon beklentisi (*Implied vs Realized Move*) analizi sunan iki dilli (**EN / TR**) web platformu.

---

## 1. Ürün: 6 Entegre Çalışma Alanı

1. **Catalyst Radar (`/radar`):** Günlük özet ekranı — opsiyon fiyatlamasında görece pahalı (*Rich*) ve ucuz (*Cheap*) yaklaşan bilançolar, tarihsel tepki serileri (*streaks*), sıradaki makro olayın `T-1` VIX rejimi özeti, son beklenen-vs-gerçekleşen bilanço karnesi ve tek tıkla 2400×1350 PNG özet kartı.
2. **Earnings Memory (`/earnings/{ticker}`):** Seçilen ABD hissesi için çok çeyrekli tarihsel bilanço tepkileri (BMO/AMC hizalı), Black-Scholes *Implied Move* ile tarihsel *Realized Move* karşılaştırması (*Rich / Fair / Cheap*), *Gap & Go / Fade* oranları, ATM Greeks, SEC EDGAR XBRL çeyreklik finansalları, `.ics` takvim çıktısı ve retina PNG veri kartı.
3. **Macro Catalysts (`/macro/{event_type}`):** **FOMC, CPI, NFP ve PCE** günlerinde başlıca ETF/endekslerin (`SPY`, `QQQ`, `DIA`, `TLT`, `GLD`, `IWM`, `US10Y`) veya herhangi bir ABD hissesinin `T-1` VIX rejim filtreli (`vix_min`/`vix_max`) 1G / 5G / 20G tarihsel getiri dağılımları ve makro PNG veri kartları.
4. **Screener (`/screener`):** **5.700+ ABD hissesini** kapsayan sunucu taraflı sayfalamalı, sektör, değerleme, marj, büyüme ve opsiyon *implied move* filtreli tarama ekranı.
5. **Calendar (`/calendar`):** Yaklaşan bilanço ve makro açıklama tarihlerini tek görünümde birleştiren, gün detayı ve RFC 5545 `.ics` dışa aktarımı destekleyen takvim.
6. **Watchlist (`/watchlist`):** Hesaplı kullanıcılarda bulut senkronlu çoklu izleme listeleri (Neon PostgreSQL), misafirlerde yerel tarayıcı *Quick Watch* desteği, 30G/90G yaklaşan bilanço özeti ve toplu `.ics` dışa aktarımı.

---

## 2. Teknik Mimari

| Katman | Gerçek Uygulama |
|---|---|
| **Quant Motoru (`engine/`)** | **Rust** (`cdylib` + `rlib`, sıfır harici crate) — Black-Scholes fiyatlama, Greeks, korumalı Newton-Raphson + Bisection IV çözücü, vade yapısı (*term structure*) ayrıştırma ve C-ABI (`ffi.rs`) köprüsü (`ctypes` + şeffaf pure-Python fallback) |
| **Backend & API (`backend/`)** | **Python 3.12 + FastAPI** — modüler `api/v1/`, `services/`, `models/`, `middleware/` katmanları; anahtarsız SEC EDGAR US-GAAP XBRL, Nasdaq/Yahoo piyasa verisi ve resmi makro takvim JSON kaynağı |
| **Önbellek & Kalıcılık (`db/`)** | **Hibrit L1 yerel SQLite WAL + L2 Neon PostgreSQL** önbelleği (açılışta hidrasyon + eşzamanlı yazma-geçiş), **Radar-first warmup**, Cloudflare-safe `Cache-Control` başlıkları; kullanıcı/oturum/izleme listesi için Neon PostgreSQL (yerelde SQLite WAL fallback) |
| **Veri Kartları** | Sunucu içi **Pillow 2400×1350** açık/koyu (*light/dark*) retina PNG kart motoru ve önbellekli şirket logoları (`/api/v1/logo/{ticker}`, SVG monogram fallback) |
| **Frontend (`static/`)** | Derleme adımı gerektirmeyen (*zero-build*) modüler ES JavaScript, paketlenmiş değişmez CSS (`/static/bundle.css?v=...`), **Selective GZip** sıkıştırma, **PWA** (`manifest.webmanifest`, `/sw.js`, uygulama ikonları), EN/TR dil desteği ve `⌘K` komut paleti |
| **Kimlik Doğrulama & Uyum** | `scrypt` parola hashleme, **Google OAuth 2.0** (PKCE + HMAC-SHA256 imzalı `state`), şifresiz OAuth hesap silme ve ilk kez şifre belirleme, bloklamayan e-posta doğrulama, reverse-proxy güvenli IP çıkarımı ve hız sınırlama (`TRUSTED_PROXY_HOPS`, `TRUST_CLOUDFLARE_HEADER`), iki dilli KVKK/GDPR & SPK/SEC yasal sayfaları (`/privacy`, `/terms`, `/cookies`) |
| **Gözlemlenebilirlik** | Yapılandırılmış JSON loglama (`LOG_FORMAT=json`), `X-Request-ID` izleme, opsiyonel Sentry entegrasyonu (`SENTRY_DSN`) ve gelişmiş `/health` uç noktası |
| **CI/CD & Otomasyon** | GitHub Actions: `cargo test`, `cargo clippy`, `ruff`, `pytest`, `node --check`, gizlilik/konfigürasyon hijyen kontrolleri (`.github/workflows/ci.yml`) + günlük oran-sınırlı önbellek ısıtma ETL'i (`.github/workflows/daily_etl.yml`) |

---

## 3. Performans Benchmark'ı (Rust vs Pure Python)

`50.000` opsiyon sözleşmesi üzerinde korumalı Newton-Raphson IV çözümü:

| Motor | Süre | İşlem Hacmi | Hızlanma | Maks. \|Py − Rust\| |
|---|---:|---:|---:|---:|
| Pure Python | `275.32 ms` | `181.605 çözüm/sn` | `1.0x` | — |
| **Rust (`engine/`)** | **`12.88 ms`** | **`3.880.692 çözüm/sn`** | **`21.4x`** | **`0.00e+00`** |

---

## 4. İlgili Belgeler

- [README (EN)](README.md) — Kurulum, ortam değişkenleri ve Docker/Render/VPS yayına alma rehberi
- [API Kontratı & Mimari (v1)](docs/API_CONTRACT.md) — Tüm REST uç noktaları, SPA rotaları ve dizin yapısı
- [Rust Engine Rehberi (TR)](docs/RUST_ENGINE_GUIDE.md) — C-ABI mimarisi ve derleme notları
- [Değişiklik Günlüğü](CHANGELOG.md) — Sürüm geçmişi
