# Yapılacaklar Listesi — Colure

Bu dosya, sonraki iterasyonlarda yapılacak teknik cilaları, yeni özellikleri ve domain/canlı yayın adımlarını tek yerde takip etmek için oluşturulmuştur.

---

## 1. Teknik Cilalar & Küçük Eksikler
- [x] **Google OAuth hesap silme & şifre belirleme (KVKK/GDPR):** Google ile giriş yapan kullanıcılara rastgele şifre atandığı için mevcut `delete-account` şifre zorunluluğu engel oluşturuyor (`backend/app/services/auth_service.py`). OAuth hesapları için onay metniyle şifresiz silme ve "Şifre belirle" akışı ekle.
- [x] **Eski `colure.app` referanslarını temizle:** `backend/app/static/js/ics.js` ve `backend/app/api/v1/calendar_export.py` içindeki `colure.app` adreslerini `colureterminal.com` ile hizala.
- [x] **Ana sayfa (`/`) `og:image` güncellemesi:** `backend/app/services/seo.py` içinde `/` rotası artık `/api/v1/radar/card.png` döndürüyor.
- [x] **Kalan public GET uçlarına Cloudflare `Cache-Control`:** `/api/v1/fundamentals/{ticker}`, `/api/v1/macro/{event_type}`, `/api/v1/macro/upcoming`, `/api/v1/earnings/{ticker}` ve `/api/v1/earnings/search` uçlarına edge-cache uyumlu `Cache-Control` başlığı eklendi (`?refresh=true` ise `no-store`).
- [x] **Markalı 404 sayfası:** `/api/*` dışındaki geçersiz URL'ler için HTML isteklerinde temiz EN/TR "Sayfa bulunamadı · Radar'a dön" sayfası döndürülüyor (`backend/app/main.py`).
- [ ] **PNG kart cilaları:** Macro PNG kartındaki `-0.0%` yuvarlama görünümü `0.0%` olarak düzeltildi; isteğe bağlı `?lang=tr|en` desteğini değerlendir.

---

## 2. Yeni Özellikler & Büyüme
- [ ] **Cloudflare Turnstile bot koruması:** Kayıt ve "Şifremi unuttum" formlarına env anahtarı girilince otomatik açılan Turnstile doğrulaması ekle.
- [ ] **Watchlist bilanço e-posta uyarıları:** Resend + günlük ETL (`daily_etl.yml`) üzerinden bilanço tarihine 1–3 gün kala takip edilen hisseler için özet bildirim e-postası gönder (ör. *"NVDA bilançosuna 2 gün kaldı, opsiyonlar ±%7,2 fiyatlıyor — Rich"*).
- [ ] **İki hisseyi yan yana kıyaslama (`NVDA vs AMD`):** Implied move, tarihsel gerçekleşen hareket, gap davranışı ve EPS beat oranını tek ekranda karşılaştır.
- [x] **Mobil PWA desteği:** `manifest.webmanifest` + `/sw.js` + `apple-touch-icon` eklendi; telefondan "Ana Ekrana Ekle" deneyimi iyileştirildi.

---

## 3. Domain Alınca / Canlı Yayın Kontrol Listesi
- [ ] **Google ile Giriş (OAuth 2.0) aktivasyonu:**
  - Google Cloud Console → OAuth 2.0 Client ID (Web) oluştur.
  - Authorized redirect URI: `https://colureterminal.com/api/v1/auth/google/callback`
  - Render Environment: `GOOGLE_CLIENT_ID` ve `GOOGLE_CLIENT_SECRET` ekle (buton otomatik görünür).
- [ ] **Cloudflare kurulumu:**
  - DNS + SSL (`Full (strict)`) + `Always Use HTTPS` + WAF + Bot Fight Mode + Edge Cache.
  - Origin erişimi Cloudflare'e kilitlendikten sonra Render Environment'ta `TRUST_CLOUDFLARE_HEADER=1`, `CORS_ORIGINS` ve `PUBLIC_BASE_URL` ayarlarını güncelle.
- [ ] **Render üretim ayarları:**
  - `REQUIRE_PERSISTENT_DB=1` ve `DISABLE_DOCS=1` kontrolü.
  - Şifre sıfırlama ve bildirim e-postaları için `RESEND_API_KEY` (ve `MAIL_FROM`).
  - Trafik artınca soğuk başlangıcı tamamen bitirmek için `plan: starter` (veya VPS) geçişi.
- [ ] **İzleme & analitik:**
  - Gizlilik dostu analitik (Plausible / Umami) ve `/health` için uptime monitörü (Better Stack / UptimeRobot).

---

## 4. Hukuki Uyum & Veri Lisansları
- [x] **KVKK Madde 9 (canlı demo risk azaltımı):** `ENABLE_ACCOUNTS=0` bayrağı eklendi ve `render.yaml` üzerinde kapatıldı (canlıda kişisel veri toplanmaz, çerez set edilmez, `UserStore` açılmaz). *Not: İleride `ENABLE_ACCOUNTS=1` ile halka açık üyelik açılacaksa Cloudflare, Render, Neon, Google OAuth ve Resend/SMTP için Standart Sözleşme + 5 iş günü Kurum bildirimi veya TR sunucu geçişi gerekir.*
- [ ] **Ticari/gelir aşamasında lisanslı piyasa verisi:** Abonelik, reklam veya ticari yeniden dağıtıma geçilmeden önce `yahoo_direct.py` / `yfinance` ve `nasdaq_direct.py` yerine lisanslı bir piyasa verisi sağlayıcısına (ör. Polygon, Databento, Tradier) geç.
- [x] **Veri Sorumlusu adı & ticari künye (`DATA_CONTROLLER_NAME`):** Kişisel ad public repodan temizlendi (`legal_pages.py`, `index.html`, `i18n.js` varsayılanı nötr `"Colure Platform Operator"` / `"Colure Platform İşletmecisi"`). Canlı ortamda Render Dashboard → Environment üzerinden `DATA_CONTROLLER_NAME` tanımlayın; ticari faaliyette künye bilgilerini ekleyin.
- [ ] **Watchlist e-posta uyarıları için ETK (6563) / İYS uyumu:** Bilanço bildirim e-postaları eklendiğinde açık `opt-in` onayı ve tek tık `unsubscribe` bağlantısı ekle; pazarlama/tanıtım içeriği olursa İYS yükümlülüğünü kontrol et.
- [ ] **SPK / SEC sınırı (ürün ilkesi):** Yeni özelliklerde "Al / Sat / Tut" sinyali, hedef fiyat veya kişiselleştirilmiş yatırım tavsiyesi niteliğinde ifadeler kullanma.

---

## 5. GitHub Repo & Yayın Hijyeni
- [x] **Yerel hukuki/repo değişikliklerini commit & push et:** `OFL-1.1.txt`, `THIRD_PARTY_LICENSES.md`, `CODE_OF_CONDUCT.md`, `.github/dependabot.yml`, Issue/PR şablonları ve AGPL-3.0 / KVKK güncellemelerini GitHub'a gönder; push sonrası CI (`ruff`, `cargo clippy`, `node --check`) yeşil olduğunu doğrula.
- [x] **Git tag & GitHub Release yayınla:** `v3.0.0` sonrasında biriken değişiklikler için `v3.2.1` tag ve Release oluştur.
- [x] **Eski branch ve worktree temizliği:** `main`'e merge edilmiş uzak `feat/backend-mvp` ve `feat/rust-engine` branch'lerini ve yereldeki 3 eski `swarm-*` worktree'yi temizle.
- [x] **`main` branch protection & CodeQL:** `main` branch protection aktif (4 CI check zorunlu, force-push/silme kapalı, `strict` güncel dal şartı ve `delete_branch_on_merge`), `.github/workflows/codeql.yml` eklendi ve Dependabot security updates yapılandırıldı.
