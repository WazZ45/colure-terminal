# Proje Özeti: Catalyst & Earnings Backtest Terminal

> **Amaç:** ABD borsalarındaki bilanço ve makroekonomik katalizörler için sıfır veri girişi gerektiren, tarihsel istatistik ve opsiyon beklentisi (Implied vs Realized Move) analizi sunan web tabanlı fintech platformu.  
> **Hedef:** 2026–2027 staj başvuruları için canlıda çalışan güçlü bir mühendislik projesi + potansiyel mikro-SaaS.

---

## 1. Hangi Problemi Çözüyor?

Bireysel yatırımcılar ve aktif trader'lar büyük bilançolar (NVDA, AAPL, TSLA vb.) veya makro günler (CPI, FOMC, NFP) öncesinde dağınık kaynaklarda geziyor:
- Haber siteleri ve X hesapları sadece **"EPS beklentiyi geçti"** der, istatistiksel bağlam vermez.
- Broker ekranları ve mevcut analiz araçları ya çok karmaşık ya da pahalı abonelik ister.
- Kullanıcıların elle portföy/işlem girmesini isteyen araçlar ise zahmetli olduğu için terk edilir.

**Bizim Çözümümüz (Sıfır Manuel Giriş):**
1. **Bilanço Hafızası (Earnings Edge):** Seçilen hissenin son 12–20 çeyrekteki bilanço tepkisi — açılış boşluğu (*Gap-Up / Gap-Down*), gün içi devam vs geri çekilme (*Gap & Go* vs *Fade*), 1 / 5 / 20 günlük sürüklenme (*Post-Earnings Drift*).
2. **Opsiyon Beklentisi vs Gerçek:** Opsiyon piyasasının yaklaşan bilanço için fiyatladığı hareket (**Implied Move ±%X**) ile hissenin tarihsel ortalama gerçek hareketinin (**Realized Move ±%Y**) karşılaştırması.
3. **Makro Katalizör Hafızası (Macro Edge):** CPI, FOMC, NFP gibi kritik günlerde SPY, QQQ, 10Y tahvil (TLT), Altın (GLD) ve VIX'in tarihsel getiri dağılımları ve koşul filtreleri (ör. *"VIX < 20 iken FOMC günleri"*).
4. **Paylaşılabilir Veri Kartı (Büyüme Motoru):** Her hisse ve makro olay için X/Reddit'te tek tıkla paylaşılabilecek temiz PNG istatistik kartı.

---

## 2. Neden Staj CV'si İçin Çok Güçlü?

- **Gerçek Veri Mühendisliği:** SEC EDGAR (resmi bilanço), FRED (resmi ABD makro verisi), piyasa & opsiyon zinciri verileriyle çalışan otomatik ETL pipeline'ı.
- **Yüksek Performanslı Hibrit Mimari:** Hesaplama/backtest çekirdeğinin **Rust** ile yazılması + **Python (FastAPI)** backend + modern **Web UI**.
- **Canlı Ürün & Ekip Akışı:** Sadece localhost'ta kalan bir ödev değil; canlı domainde çalışan, GitHub branch/PR akışı, API kontratı (OpenAPI) ve testleri olan gerçek bir ürün.
- **Maliyet:** Geliştirme ve canlı MVP aşaması **0 TL** (`.com` domain alınırsa ~600 TL/yıl, GitHub Student Developer Pack ile ücretsiz seçenekler mevcut).

---

## 3. Önerilen Teknoloji Yığını

| Katman | Teknoloji |
|---|---|
| **Veri Pipeline & API** | Python, FastAPI, PostgreSQL (Supabase / Neon) |
| **Backtest & İstatistik Çekirdeği** | **Rust** (PyO3 veya bağımsız microservice) |
| **Frontend & Veri Görselleştirme** | React / Next.js, TypeScript, Tailwind CSS, Recharts / Lightweight Charts |
| **Hosting / Deploy** | Vercel / Cloudflare Pages + Render / Fly.io (ücretsiz tier) |

---

## 4. 2 Kişilik İş Bölümü Seçenekleri

### Seçenek A — İdeal Bölüşüm (Backend/Quant + Frontend/UI)
- **Kişi 1 (Backend, Veri & Finansal Motor):**
  - Finansal mantık (bilanço metrikleri, implied move, makro event study)
  - Veri toplama pipeline'ı (FRED, SEC EDGAR, fiyat/opsiyon) ve veritabanı tasarımı
  - **Rust** backtest/istatistik motoru + FastAPI uç noktaları
- **Kişi 2 (Frontend, Görselleştirme & Ürün Arayüzü):**
  - Next.js / React uygulama mimarisi ve temiz finansal arayüz (dashboard)
  - İnteraktif grafikler (tarihsel dağılım, implied vs realized karşılaştırma)
  - Paylaşılabilir PNG istatistik kartı üreticisi ve SEO sayfaları

### Seçenek B — İki Kişi de Backend Odaklı İse
- **Kişi 1:** **Rust** hesaplama/backtest & opsiyon istatistik motoru + finansal modelleme
- **Kişi 2:** Python ETL pipeline, PostgreSQL şeması, FastAPI REST katmanı, cron/otomasyon ve deploy
- **Ortak:** Sade ve modern bir web arayüzü (hazır bileşen kütüphanesiyle hızlı kurulum)

---

## 5. 8 Haftalık Yol Haritası (Staj Başvurularına Hazır)

| Dönem | Hedef & Çıktı |
|---|---|
| **Hafta 1 (Faz 0)** | Veri kaynaklarını doğrulama, mimari & JSON API kontratını netleştirme, GitHub repo ve görev panosu kurulumu |
| **Hafta 2–4 (Faz 1 — MVP)** | Top 100–200 ABD hissesi için Bilanço Hafızası + Opsiyon Implied Move + temel web arayüzü + paylaşılabilir PNG kart + **ilk canlı deploy** |
| **Hafta 5–7 (Faz 2)** | Hesaplama/backtest çekirdeğinin **Rust** ile hızlandırılması + Makro Katalizör Modu (CPI, FOMC, NFP) |
| **Hafta 8 (Cilalama)** | Testler, hız benchmark'ı (Python vs Rust), mimari diyagram, profesyonel GitHub README ve staj CV maddeleri |

---

## 6. Buluşmada Netleştirilecek 4 Karar

1. **Rol paylaşımı:** Seçenek A mı, Seçenek B mi?
2. **Haftalık tempo:** İkimiz de haftada ortalama kaç saat ayırabiliriz? (Öneri: kişi başı 8–12 saat)
3. **Hedef tarih:** İlk canlı MVP'yi hangi tarihe kadar yayına alıyoruz? (Öneri: 4–5 hafta)
4. **Çalışma düzeni:** Haftada 1 kısa senkronizasyon + GitHub Issues & Pull Request akışı.
