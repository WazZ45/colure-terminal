# Yapılacaklar Listesi — Colure

Bu dosya, sonraki iterasyonlarda yapılacak teknik cilaları, yeni özellikleri ve domain/canlı yayın adımlarını tek yerde takip etmek için oluşturulmuştur.

---

## 1. Teknik Cilalar & Küçük Eksikler
- [x] **Üyelik sistemi tamamen kaldırıldı (sıfır hesap / sıfır uygulama çerezi):** `auth.py`, `auth_service.py`, `user_store.py`, `google_oauth.py`, `mailer.py`, `auth.js`, `auth.css` ve ilgili auth modalları temizlendi; Watchlist yerel `localStorage` + `/api/v1/watchlists/guest/summary` ile çalışıyor.
- [x] **Eski `colure.app` referanslarını temizle:** `backend/app/static/js/ics.js` ve `backend/app/api/v1/calendar_export.py` içindeki `colure.app` adreslerini `colureterminal.com` ile hizala.
- [x] **Ana sayfa (`/`) `og:image` güncellemesi:** `backend/app/services/seo.py` içinde `/` rotası artık `/api/v1/radar/card.png` döndürüyor.
- [x] **Kalan public GET uçlarına Cloudflare `Cache-Control`:** `/api/v1/fundamentals/{ticker}`, `/api/v1/macro/{event_type}`, `/api/v1/macro/upcoming`, `/api/v1/earnings/{ticker}` ve `/api/v1/earnings/search` uçlarına edge-cache uyumlu `Cache-Control` başlığı eklendi (`?refresh=true` ise `no-store`).
- [x] **Markalı 404 sayfası:** `/api/*` dışındaki geçersiz URL'ler için HTML isteklerinde temiz EN/TR "Sayfa bulunamadı · Radar'a dön" sayfası döndürülüyor (`backend/app/main.py`).
- [ ] **PNG kart cilaları:** Macro PNG kartındaki `-0.0%` yuvarlama görünümü `0.0%` olarak düzeltildi; isteğe bağlı `?lang=tr|en` desteğini değerlendir.
- [ ] **Frontend JS ilk açılış waterfall optimizasyonu (soğuk/mobil ziyaret):** `<link rel="modulepreload">` eklendi (26 ES modülü paralel indiriliyor); ileride isteğe bağlı olarak sekme bazlı dinamik `import()` lazy-loading ve `i18n.js` EN/TR bölme değerlendirilebilir.

---

## 2. Yeni Özellikler & Büyüme
- [ ] **İki hisseyi yan yana kıyaslama (`NVDA vs AMD`):** Implied move, tarihsel gerçekleşen hareket, gap davranışı ve EPS beat oranını tek ekranda karşılaştır.
- [ ] **Senaryo simülatörünü geliştir:** Mevcut IV crush & straddle simülatörünü (`backend/app/static/js/simulator.js`) daha kapsamlı senaryo ve görselleştirme özellikleriyle geliştir.
- [x] **Mobil PWA desteği:** `manifest.webmanifest` + `/sw.js` + `apple-touch-icon` eklendi; telefondan "Ana Ekrana Ekle" deneyimi iyileştirildi.

---

## 3. Domain Alınca / Canlı Yayın Kontrol Listesi
- [ ] **Cloudflare kurulumu:**
  - DNS + SSL (`Full (strict)`) + `Always Use HTTPS` + WAF + Bot Fight Mode + Edge Cache.
  - Origin erişimi Cloudflare'e kilitlendikten sonra Render Environment'ta `TRUST_CLOUDFLARE_HEADER=1`, `CORS_ORIGINS` ve `PUBLIC_BASE_URL` ayarlarını güncelle.
- [ ] **Render üretim ayarları:**
  - `REQUIRE_PERSISTENT_DB=1` (Neon PostgreSQL kullanılıyorsa) ve `DISABLE_DOCS=1` kontrolü.
  - Trafik artınca soğuk başlangıcı tamamen bitirmek için `plan: starter` (veya VPS) geçişi.
- [x] **İzleme & analitik:**
  - Çerezsiz Cloudflare Web Analytics için CSP izni ve `/privacy` + `/cookies` bilgilendirmesi eklendi; `/health` için uptime monitörü aktif (ileride gerekirse Plausible / Umami değerlendirilebilir).

---

## 4. Hukuki Uyum & Veri Lisansları
- [x] **KVKK Madde 9 (üyelik tamamen kaldırıldı):** Hesap, oturum çerezi, Google OAuth, e-posta gönderimi ve kullanıcı veritabanı tamamen kaldırıldı; canlıda hiçbir kullanıcı profili veya yurt dışı hesap aktarımı yok.
- [ ] **Ticari/gelir aşamasında lisanslı piyasa verisi:** Abonelik, reklam veya ticari yeniden dağıtıma geçilmeden önce `yahoo_direct.py` / `yfinance` ve `nasdaq_direct.py` yerine lisanslı bir piyasa verisi sağlayıcısına (ör. Polygon, Databento, Tradier) geç.
- [x] **Veri Sorumlusu adı & ticari künye (`DATA_CONTROLLER_NAME`):** Kişisel ad public repodan temizlendi (`legal_pages.py`, `index.html`, `i18n.js` varsayılanı nötr `"Colure Platform Operator"` / `"Colure Platform İşletmecisi"`). Canlı ortamda Render Dashboard → Environment üzerinden `DATA_CONTROLLER_NAME` tanımlayın; ticari faaliyette künye bilgilerini ekleyin.
- [ ] **SPK / SEC sınırı (ürün ilkesi):** Yeni özelliklerde "Al / Sat / Tut" sinyali, hedef fiyat veya kişiselleştirilmiş yatırım tavsiyesi niteliğinde ifadeler kullanma.

---

## 5. GitHub Repo & Yayın Hijyeni
- [x] **Yerel hukuki/repo değişikliklerini commit & push et:** `OFL-1.1.txt`, `THIRD_PARTY_LICENSES.md`, `CODE_OF_CONDUCT.md`, `.github/dependabot.yml`, Issue/PR şablonları ve AGPL-3.0 / KVKK güncellemelerini GitHub'a gönder; push sonrası CI (`ruff`, `cargo clippy`, `node --check`) yeşil olduğunu doğrula.
- [x] **Git tag & GitHub Release yayınla:** `v3.0.0` sonrasında biriken değişiklikler için `v3.2.1` tag ve Release oluştur.
- [x] **Eski branch ve worktree temizliği:** `main`'e merge edilmiş uzak `feat/backend-mvp` ve `feat/rust-engine` branch'lerini ve yereldeki 3 eski `swarm-*` worktree'yi temizle.
- [x] **`main` branch protection & CodeQL:** `main` branch protection aktif (4 CI check zorunlu, force-push/silme kapalı, `strict` güncel dal şartı ve `delete_branch_on_merge`), `.github/workflows/codeql.yml` eklendi ve Dependabot security updates yapılandırıldı.
