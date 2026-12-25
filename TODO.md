# Yapılacaklar Listesi — Colure

Bu dosya, sonraki iterasyonlarda yapılacak teknik cilaları, yeni özellikleri ve domain/canlı yayın adımlarını tek yerde takip etmek için oluşturulmuştur.

---

## 1. Teknik Cilalar & Küçük Eksikler
- [x] **Google OAuth hesap silme & şifre belirleme (KVKK/GDPR):** Google ile giriş yapan kullanıcılara rastgele şifre atandığı için mevcut `delete-account` şifre zorunluluğu engel oluşturuyor (`backend/app/services/auth_service.py`). OAuth hesapları için onay metniyle şifresiz silme ve "Şifre belirle" akışı ekle.
- [x] **Eski `colure.app` referanslarını temizle:** `backend/app/static/js/ics.js` ve `backend/app/api/v1/calendar_export.py` içindeki `colure.app` adreslerini `colure.com` ile hizala.
- [ ] **Ana sayfa (`/`) `og:image` güncellemesi:** `backend/app/services/seo.py` içinde `/` rotası açılışta Radar göstermesine rağmen hâlâ `NVDA/card.png` döndürüyor; `/api/v1/radar/card.png` yap.
- [ ] **Kalan public GET uçlarına Cloudflare `Cache-Control`:** `/api/v1/fundamentals/{ticker}`, `/api/v1/macro/{event_type}`, `/api/v1/macro/upcoming`, `/api/v1/earnings/{ticker}` ve `/api/v1/earnings/search` uçlarına edge-cache uyumlu `Cache-Control` başlığı ekle (`?refresh=true` ise `no-store`).
- [ ] **Markalı 404 sayfası:** `/api/*` dışındaki geçersiz URL'ler için ham JSON yerine temiz EN/TR "Sayfa bulunamadı · Radar'a dön" HTML sayfası döndür.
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
  - Authorized redirect URI: `https://<domain>/api/v1/auth/google/callback`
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
