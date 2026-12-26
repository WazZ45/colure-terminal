"""Standalone, crawlable bilingual (EN/TR) Legal, Privacy (KVKK/GDPR), and Cookies pages."""

from __future__ import annotations

import html
import os
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.config import is_accounts_enabled

router = APIRouter(tags=["Legal"])

PageSlug = Literal["terms", "privacy", "cookies"]
LangCode = Literal["en", "tr"]

DEFAULT_CONTACT_EMAIL = "contact@colureterminal.com"
DEFAULT_PUBLIC_BASE_URL = "https://colureterminal.com"
DEFAULT_SOURCE_REPO_URL = "https://github.com/WazZ45/colure-terminal"
DEFAULT_DATA_CONTROLLER = ""
CURRENT_LEGAL_VERSION = "2026-12-26"

_FAVICON_DATA_URI = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
    "%3Crect width='32' height='32' rx='6' fill='%230F172A'/%3E"
    "%3Ctext x='15.5' y='23' text-anchor='middle' font-family='Georgia,serif' "
    "font-size='21' font-weight='700' fill='%23F8FAFC'%3EC%3C/text%3E%3C/svg%3E"
)


def _get_contact_email() -> str:
    return os.getenv("CONTACT_EMAIL", "").strip() or DEFAULT_CONTACT_EMAIL


def _get_public_base_url() -> str:
    raw = os.getenv("PUBLIC_BASE_URL", "").strip() or DEFAULT_PUBLIC_BASE_URL
    return raw.rstrip("/")


def _get_data_controller(lang: LangCode = "en") -> str:
    configured = os.getenv("DATA_CONTROLLER_NAME", "").strip()
    if configured:
        return configured
    return "Colure Platform İşletmecisi" if lang == "tr" else "Colure Platform Operator"


def get_legal_runtime_meta() -> dict[str, object]:
    """Return runtime legal metadata injected onto the SPA modal container."""
    return {
        "accounts_enabled": is_accounts_enabled(),
        "contact_email": _get_contact_email(),
        "data_controller": os.getenv("DATA_CONTROLLER_NAME", "").strip(),
        "source_repo_url": _get_source_repo_url(),
        "legal_version": CURRENT_LEGAL_VERSION,
    }


def _get_source_repo_url() -> str:
    return os.getenv("SOURCE_REPO_URL", "").strip() or DEFAULT_SOURCE_REPO_URL


def _normalize_lang(lang: str | None) -> LangCode:
    return "tr" if (lang or "").strip().lower() == "tr" else "en"


def _build_page_content(
    slug: PageSlug,
    lang: LangCode,
    contact_email: str,
    base_url: str,
    data_controller: str,
    source_repo_url: str,
) -> dict[str, object]:
    esc_email = html.escape(contact_email, quote=True)
    esc_base = html.escape(base_url, quote=True)
    esc_controller = html.escape(data_controller, quote=True)
    esc_source = html.escape(source_repo_url, quote=True)
    accounts_enabled = is_accounts_enabled()
    mailto_link = f'<a href="mailto:{esc_email}">{esc_email}</a>'
    source_link = (
        f'<a href="{esc_source}" target="_blank" rel="noopener noreferrer">{esc_source}</a>'
    )

    if lang == "tr":
        nav_labels = {
            "terms": "Kullanım &amp; Yasal Uyarı",
            "privacy": "Gizlilik &amp; KVKK",
            "cookies": "Çerezler &amp; Veri",
            "back": "← Platforma Dön",
            "updated": f"Son güncelleme: 26 Aralık 2026 (v{CURRENT_LEGAL_VERSION})",
            "footer_note": "Colure — Bilanço ve Makro Analiz Platformu · Yalnızca bilgilendirme amaçlıdır.",
            "contact_label": "İletişim",
        }
        if slug == "terms":
            return {
                "nav": nav_labels,
                "title": "Kullanım Koşulları ve Yasal Uyarı — Colure",
                "description": (
                    "Colure kullanım koşulları, SPK ve SEC yatırım tavsiyesi değildir uyarısı, "
                    "veri doğruluğu, yaş sınırı, uygulanacak hukuk ve sorumluluk sınırı."
                ),
                "eyebrow": "YASAL UYARI &amp; KOŞULLAR",
                "heading": "Kullanım Koşulları ve Yasal Uyarı",
                "lead": (
                    "Colure ücretsiz olarak sunulan bir araştırma ve analiz platformudur; tüm bilanço "
                    "istatistikleri, opsiyon beklenti oranları ve makroekonomik analizler yalnızca tarihsel "
                    "ve istatistiksel bilgi amaçlıdır."
                ),
                "sections": [
                    (
                        "Yatırım Tavsiyesi Değildir (SPK / SEC Uyarısı)",
                        (
                            "Colure; geçmiş bilanço tepkileri, makroekonomik olay çalışmaları, "
                            "beklenen/gerçekleşen hareket oranları (<em>Pahalı / Adil / Ucuz</em> — "
                            "<em>Rich / Fair / Cheap</em>) ve teorik Black-Scholes opsiyon modellerini yalnızca "
                            "ücretsiz, tarihsel, istatistiksel ve eğitimsel araştırma aracı olarak sunar. "
                            "Bu sitede yer alan hiçbir içerik, Sermaye Piyasası Kurulu (SPK) mevzuatı veya "
                            "ABD Menkul Kıymetler ve Borsa Komisyonu (SEC) düzenlemeleri kapsamında yatırım "
                            "danışmanlığı, alım-satım tavsiyesi, hukuki veya vergi danışmanlığı niteliği taşımaz."
                        ),
                    ),
                    (
                        "Veri Doğruluğu ve Piyasa Gecikmeleri",
                        (
                            "Piyasa fiyatları, bilanço tarihleri, opsiyon zincirleri ve ekonomik seriler kamuya "
                            "açık piyasa akışları ve düzenleyici kurum bildirimlerinden “olduğu gibi” (as-is) "
                            "derlenir. Veriler gecikmeli, eksik veya önceden bildirim yapılmaksızın revize "
                            "edilebilir. Finansal karar almadan önce tüm rakamları aracı kurumunuzdan ve resmi "
                            "borsa açıklamalarından teyit etmeniz gerekir."
                        ),
                    ),
                    (
                        "Sorumluluk Sınırı ve Adil Kullanım",
                        (
                            "Hizmeti aşırı otomatik tarama (scraping) ile zorlamamayı, hız sınırlarını aşmamayı "
                            "veya yetkisiz erişim girişiminde bulunmamayı kabul edersiniz. Yürürlükteki hukukun "
                            "izin verdiği azami ölçüde Colure hiçbir açık veya zımni garanti vermez; alım-satım "
                            "veya finansal kayıplardan sorumlu tutulamaz."
                        ),
                    ),
                    (
                        "Yaş Sınırı ve Ehliyet (18+)",
                        (
                            "Colure, 18 yaşını doldurmuş (veya bulunduğu ülkede yasal reşitlik yaşına ulaşmış) "
                            "bireylerin kullanımına yöneliktir. Platformu kullanarak veya hesap oluşturarak "
                            "bu yaş şartını sağladığınızı beyan etmiş olursunuz."
                        ),
                    ),
                    (
                        "Uygulanacak Hukuk ve Yetki",
                        (
                            "İşbu Kullanım Koşulları, yürürlükteki emredici tüketici ve kişisel verilerin "
                            "korunması hükümleri saklı kalmak kaydıyla Türkiye Cumhuriyeti kanunlarına tabidir. "
                            "Doğabilecek uyuşmazlıklarda Türkiye Cumhuriyeti mahkemeleri ve icra daireleri yetkilidir."
                        ),
                    ),
                    (
                        "Açık Kaynak Lisansı (AGPL-3.0) ve Üçüncü Taraf Markalar",
                        (
                            "Colure kaynak kodu <strong>GNU Affero General Public License v3.0 (AGPL-3.0)</strong> "
                            "kapsamında lisanslanmıştır. AGPL-3.0 Madde 13 uyarınca ağ üzerinden hizmete sunulan "
                            f"ilgili kaynak koduna {source_link} adresinden erişebilirsiniz. Arayüzde ve PNG "
                            "kartlarda gösterilen şirket adları, borsa sembolleri ve kurumsal logolar ilgili hak "
                            "sahiplerinin ticari markalarıdır; yalnızca tanımlayıcı (nominatif) bilgilendirme "
                            f"amacıyla yer alır ve herhangi bir onay veya ortaklık ima etmez. Marka veya kaldırma "
                            f"talepleri için {mailto_link} adresine başvurabilirsiniz."
                        ),
                    ),
                    (
                        "İletişim",
                        (
                            f"Kullanım koşulları veya yasal bildirimler hakkında bizimle {mailto_link} "
                            f"adresinden ({esc_base}) iletişime geçebilirsiniz."
                        ),
                    ),
                ],
            }
        if slug == "privacy":
            if not accounts_enabled:
                return {
                    "nav": nav_labels,
                    "title": "Gizlilik Politikası ve KVKK Aydınlatma Metni — Colure",
                    "description": (
                        "Colure hesap kaydının kapalı olduğu sıfır-kişisel-veri misafir modu için "
                        "6698 sayılı KVKK Madde 10 ve GDPR aydınlatma metni."
                    ),
                    "eyebrow": "GİZLİLİK &amp; KVKK AYDINLATMA METNİ",
                    "heading": "Gizlilik Politikası ve KVKK Aydınlatma Metni",
                    "lead": (
                        "Bu herkese açık Colure dağıtımında kullanıcı hesapları kapalıdır "
                        "(<code>ENABLE_ACCOUNTS=0</code>); kullanıcı profili, e-posta, parola veya "
                        "oturum çerezi toplanmaz ve hiçbir kullanıcı veritabanında saklanmaz."
                    ),
                    "sections": [
                        (
                            "Veri Sorumlusu ve İletişim (KVKK Madde 10)",
                            (
                                f"Veri Sorumlusu: <strong>{esc_controller}</strong> ({esc_base}). "
                                f"6698 sayılı KVKK’nın 10. ve 11. maddeleri ile GDPR kapsamındaki tüm "
                                f"soru ve taleplerinizi {mailto_link} adresine iletebilirsiniz. Başvurularınız "
                                "en geç 30 gün içinde yanıtlanır."
                            ),
                        ),
                        (
                            "Hesap Sistemi Kapalı — Kullanıcı Profili Toplanmaz",
                            (
                                "Bu canlı dağıtımda kayıt, giriş, Google OAuth, e-posta gönderimi ve "
                                "sunucu taraflı izleme listesi özellikleri devre dışıdır "
                                "(<code>ENABLE_ACCOUNTS=0</code>). E-posta adresi, isim, parola, oturum "
                                "çerezi veya kullanıcı profili toplanmaz ve hiçbir veritabanında saklanmaz. "
                                "Tema, dil, pro metrik paneli ve Hızlı İzleme seçimleriniz yalnızca "
                                "tarayıcınızın <code>localStorage</code> alanında tutulur."
                            ),
                        ),
                        (
                            "Geçici Ağ İletimi, Hız Sınırlama ve İsteğe Bağlı Tanılama",
                            (
                                "Standart HTTPS/TLS iletimi ve kötüye kullanım koruması kapsamında uç/barındırma "
                                "altyapısı (<strong>Cloudflare</strong> TLS/WAF/DDoS ve <strong>Render</strong> "
                                "HTTP barındırma), isteklerin güvenli şekilde karşılanması için geçici bağlantı "
                                "üst verilerini (IP adresi dahil) işler. Uygulama düzeyinde hız sınırlama sayaçları "
                                "diske veya veritabanına yazılmadan yalnızca bellekte en fazla 60 saniye tutulur. "
                                "İsteğe bağlı hata tanılama aracı <strong>Sentry</strong>, <code>SENTRY_DSN</code> "
                                "yapılandırılmadıkça kapalıdır ve açık olduğunda <code>send_default_pii=False</code> "
                                "ayarıyla çalışır. Reklam izleyicisi, web analizi veya harici font CDN/logo sunucusu isteği yoktur."
                            ),
                        ),
                        (
                            "KVKK Madde 11 ve GDPR Kapsamındaki Haklarınız",
                            (
                                "KVKK Madde 11 ve GDPR kapsamında bilgi talep etme ve şikâyette bulunma "
                                f"haklarınız saklıdır. Her türlü başvurunuz için {mailto_link} adresinden "
                                "bize ulaşabilir veya Kişisel Verileri Koruma Kurumu’na (KVKK) / yetkili AB "
                                "denetleyici otoritesine başvurabilirsiniz."
                            ),
                        ),
                    ],
                }
            return {
                "nav": nav_labels,
                "title": "Gizlilik Politikası ve KVKK Aydınlatma Metni — Colure",
                "description": (
                    "Colure 6698 sayılı KVKK Madde 10 aydınlatma metni, veri sorumlusu iletişimi, "
                    "saklama süreleri, yurt dışına veri aktarımı (KVKK Madde 9 / GDPR) ve veri sahibi hakları."
                ),
                "eyebrow": "GİZLİLİK &amp; KVKK AYDINLATMA METNİ",
                "heading": "Gizlilik Politikası ve KVKK Aydınlatma Metni",
                "lead": (
                    "6698 sayılı Kişisel Verilerin Korunması Kanunu (KVKK) Madde 10 ve Avrupa Birliği Genel "
                    "Veri Koruma Tüzüğü (GDPR) kapsamında kişisel verilerinizin nasıl işlendiğini, "
                    "saklandığını ve korunduğunu açıklar."
                ),
                "sections": [
                    (
                        "Veri Sorumlusu ve İletişim (KVKK Madde 10)",
                        (
                            f"Veri Sorumlusu: <strong>{esc_controller}</strong> ({esc_base}). "
                            f"6698 sayılı KVKK’nın 10. ve 11. maddeleri ile GDPR kapsamındaki tüm bilgi, erişim, "
                            f"düzeltme, dışa aktarma, itiraz ve silme taleplerinizi doğrudan {mailto_link} e-posta "
                            "adresine iletebilirsiniz. Başvurularınız yasal süre olan en geç 30 gün içinde yanıtlanır."
                        ),
                    ),
                    (
                        "İşlenen Kişisel Veri Kategorileri ve Toplama Yöntemi",
                        (
                            "Colure’u hesap açmadan misafir olarak kullanabilirsiniz. Hesap oluşturduğunuzda "
                            "elektronik ortamda (form girişi, tercih ettiyseniz Google OAuth yetkilendirmesi ve "
                            "otomatik oturum/güvenlik mekanizmaları aracılığıyla) şu veriler işlenir: "
                            "<strong>kimlik/iletişim verileri</strong> (e-posta adresi, isteğe bağlı görünen ad, "
                            "<code>scrypt</code> ile tek yönlü karmalanmış parola, yasal onay zaman damgası ve "
                            "sözleşme sürümü <code>legal_version</code>), <strong>tercih ve kullanıcı içeriği</strong> "
                            "(tema/dil tercihi, izleme listeleri, kişisel tez notları) ve <strong>işlem güvenliği verileri</strong> "
                            "(oturum <code>user_agent</code> bilgisi, hız sınırlama için yalnızca bellekte tutulan "
                            "geçici IP adresi ve Cloudflare uç güvenlik kayıtları). Parolalar asla düz metin olarak saklanmaz."
                        ),
                    ),
                    (
                        "İşleme Amacı, Hukuki Sebep ve Saklama Süreleri",
                        (
                            "Verileriniz yalnızca kimlik doğrulama, oturum güvenliği, kötüye kullanım/hız sınırlama "
                            "koruması ve tercih/izleme listelerinizin cihazlar arasında eşitlenmesi amacıyla "
                            "(KVKK m. 5/2-c hizmet sözleşmesinin ifası, m. 5/2-f meşru menfaat ve gereken hallerde "
                            "açık rızanız; GDPR Madde 6(1)(b) ve 6(1)(f) kapsamında) işlenir. Kişisel verileriniz "
                            "satılmaz, reklam izleyicisi çalıştırılmaz, pazarlama e-postası gönderilmez ve üçüncü "
                            "taraf web analizi yapılmaz. <strong>Somut saklama süreleri:</strong> hesap bilgileri, "
                            "tercihler, izleme listeleri ve notlar hesabınız aktif olduğu sürece (hesap silindiğinde "
                            "<code>ON DELETE CASCADE</code> ile anında ve kalıcı olarak silinir); oturum kayıtları en "
                            "fazla 30 gün (veya çıkış yapıldığında derhal); şifre sıfırlama tokenları 30 dakika "
                            "(tek kullanımlık, SHA-256 karmalı); e-posta doğrulama tokenları 24 saat (tek kullanımlık, "
                            "SHA-256 karmalı); hız sınırlama IP sayaçları diske veya veritabanına yazılmadan yalnızca "
                            "bellekte en fazla 60 saniye tutulur."
                        ),
                    ),
                    (
                        "Yurt Dışına Veri Aktarımı (KVKK Madde 9 / GDPR)",
                        (
                            "Hesap verileriniz, oturum kayıtlarınız ve uygulama trafiğiniz uluslararası altyapı "
                            "sağlayıcıları üzerinden işlenebilir ve barındırılabilir: DNS, HTTPS/TLS sonlandırma, "
                            "DDoS/WAF uç koruması ve <code>contact@colureterminal.com</code> e-posta yönlendirmesi "
                            "için <strong>Cloudflare</strong>; bulut uygulama barındırma için <strong>Render</strong>; "
                            "yönetilen veritabanı barındırma için <strong>Neon PostgreSQL / AWS "
                            "(US West 2 — Oregon, ABD)</strong>; yalnızca “Google ile Devam Et” seçeneğini "
                            "kullandığınızda kimlik doğrulama için <strong>Google LLC (Google OAuth 2.0)</strong>; "
                            "yalnızca şifre sıfırlama/e-posta doğrulama iletileri gönderildiğinde isteğe bağlı "
                            "e-posta sağlayıcısı (<strong>Resend</strong> veya yapılandırılan SMTP sunucusu); "
                            "ve yalnızca <code>SENTRY_DSN</code> yapılandırıldığında isteğe bağlı hata tanılama "
                            "aracı <strong>Sentry</strong> (<code>send_default_pii=False</code> ayarıyla, varsayılan "
                            "olarak kapalıdır). Arayüz yazı tipleri ve şirket logoları doğrudan Colure sunucusundan "
                            "sunulur (tarayıcıdan harici font CDN’i veya logo sunucusuna doğrudan istek yapılmaz). "
                            "Bu aktarımlar, herkese açık hesap kaydı etkinleştirilmeden önce KVKK Madde 9 "
                            "kapsamındaki uygulanabilir güvencelerin (ör. yeterlilik kararı veya imzalanıp "
                            "5 iş günü içinde KVKK Kurumu’na bildirilen Standart Sözleşmeler) ve GDPR Bölüm V "
                            "şartlarının sağlanmasını gerektirir; teknik ve idari olarak aktarım sırasında "
                            "TLS (Full strict) şifreleme, şifreli depolama, tuzlanmış <code>scrypt</code> "
                            "parola karmalama, <code>HttpOnly</code> çerezler ve sıkı erişim kontrolleriyle korunur."
                        ),
                    ),
                    (
                        "KVKK Madde 11 ve GDPR Kapsamındaki Haklarınız",
                        (
                            "İlgili kişi olarak kişisel verilerinizin işlenip işlenmediğini öğrenme, işlenmişse "
                            "bilgi talep etme, düzeltilmesini, işlenmesine itiraz edilmesini veya kalıcı olarak "
                            "silinmesini isteme ve verilerinizi taşınabilir biçimde alma hakkına sahipsiniz. "
                            "Giriş yapmış kullanıcılar sağ üstteki hesap menüsünden verilerini JSON olarak indirebilir "
                            f"veya hesaplarını kalıcı olarak silebilir; ayrıca her zaman {mailto_link} adresinden "
                            "bize ulaşabilirsiniz. Gerekli gördüğünüzde Kişisel Verileri Koruma Kurumu’na (KVKK) "
                            "veya bulunduğunuz AB ülkesindeki denetleyici otoriteye şikâyette bulunma hakkınız saklıdır."
                        ),
                    ),
                ],
            }
        return {
            "nav": nav_labels,
            "title": "Çerez Politikası ve Veri Kaynakları — Colure",
            "description": (
                "Colure zorunlu çerezleri, yerel yazı tipi (self-host) kullanımı, Cloudflare güvenlik "
                "katmanı ve SEC EDGAR / FRED kamuya açık veri kaynakları bildirimi."
            ),
            "eyebrow": "ÇEREZLER &amp; VERİ KAYNAKLARI",
            "heading": "Çerez Politikası ve Kamuya Açık Veri Kaynakları",
            "lead": (
                "Colure gizlilik odaklı bir mimari benimser: reklam çerezi, web analizi takipçisi, "
                "harici font CDN isteği veya üçüncü taraf izleme betiği kullanılmaz."
            ),
            "sections": (
                [
                    (
                        "Uygulama Katmanında HTTP Çerezi Kullanılmaz",
                        (
                            "Bu herkese açık dağıtımda kullanıcı hesapları kapalıdır "
                            "(<code>ENABLE_ACCOUNTS=0</code>). Bu nedenle Colure uygulaması "
                            "<code>catalyst_session</code> ve <code>colure_oauth_state</code> dahil hiçbir "
                            "oturum veya izleme çerezi oluşturmaz. <strong>Cloudflare</strong> uç güvenliği / "
                            "WAF / bot koruması ise hizmeti otomatik kötüye kullanıma karşı korumak için "
                            "gerektiğinde yalnızca zorunlu teknik güvenlik çerezleri "
                            "(ör. <code>__cf_bm</code> veya <code>cf_clearance</code>) oluşturabilir. "
                            "Reklam çerezi, pazarlama pikseli veya analiz takipçisi yoktur."
                        ),
                    ),
                ]
                if not accounts_enabled
                else [
                    (
                        "Yalnızca Zorunlu Birinci Taraf Çerezler",
                        (
                            "Colure en fazla iki adet birinci taraf, <code>HttpOnly</code> ve "
                            "<code>SameSite=Lax</code> çerez kullanır: (1) <strong><code>catalyst_session</code></strong> "
                            "(yalnızca giriş yaptığınızda oturumunuzu güvenli biçimde sürdürmek için; HTTPS üzerinde "
                            "<code>Secure</code>, en fazla 30 gün) ve (2) <strong><code>colure_oauth_state</code></strong> "
                            "(yalnızca Google OAuth ile giriş sırasında CSRF koruması için geçici 10 dakikalık çerez). "
                            "Ayrıca <strong>Cloudflare</strong> uç güvenliği / WAF / bot koruması gerektiğinde "
                            "yalnızca zorunlu teknik güvenlik çerezleri (ör. <code>__cf_bm</code> veya "
                            "<code>cf_clearance</code>) oluşturabilir. Reklam çerezleri, pazarlama pikselleri, "
                            "analiz takipçileri veya siteler arası izleme betikleri kullanılmaz."
                        ),
                    ),
                ]
            )
            + [
                (
                    "Tercihler İçin Tarayıcı Belleği ve PWA Önbelleği",
                    (
                        "Tema seçiminiz, dil tercihiniz, pro metrik paneli tercihiniz ve misafir Hızlı İzleme "
                        "seçimleriniz hesap açmadan da hızlı çalışması için doğrudan tarayıcınızın "
                        "<code>localStorage</code> alanında saklanır. İsteğe bağlı PWA Service Worker "
                        "(<code>/sw.js</code>) yalnızca herkese açık statik arayüz dosyalarını yerel olarak "
                        "önbelleğe alır; tüm <code>/api/v1/*</code> ve kimlik doğrulama uçlarını açıkça bypass eder."
                    ),
                ),
                (
                    "Yerel Yazı Tipleri (Self-Hosted) ve Uç Güvenlik",
                    (
                        "Arayüz yazı tipleri doğrudan Colure sunucusundan (self-hosted) sunulur; tarayıcınız "
                        "harici bir yazı tipi CDN’ine istek göndermez. <strong>Cloudflare</strong> yalnızca "
                        "DNS, HTTPS/TLS ve DDoS/WAF uç güvenliği sağlar; Cloudflare Web Analytics kapalıdır."
                    ),
                ),
                (
                    "Kamuya Açık Veri Kaynakları, Logolar ve Atıflar",
                    (
                        "Colure aşağıdaki kamuya açık kaynaklardan ve resmi bildirimlerden yararlanır: "
                        "<strong>SEC EDGAR</strong> (ABD Menkul Kıymetler ve Borsa Komisyonu 10-Q, 10-K ve "
                        "8-K şirket bildirimleri), <strong>FRED</strong> (Federal Reserve Economic Data kamuya "
                        "açık makroekonomik serileri) ve halka açık piyasa fiyat/opsiyon veri akışları. "
                        "Şirket logoları Colure sunucusu üzerinden aynı kaynaktan (same-origin) önbelleğe "
                        "alınarak sunulur (tarayıcınız üçüncü taraf logo sunucularına bağlanmaz) ve ilgili "
                        "hak sahiplerinin ticari markaları olarak kalır."
                    ),
                ),
                (
                    "İletişim",
                    f"Çerezler veya veri kaynakları hakkında sorularınız için {mailto_link} adresine yazabilirsiniz.",
                ),
            ],
        }

    # English (default)
    nav_labels = {
        "terms": "Terms &amp; Disclaimer",
        "privacy": "Privacy &amp; KVKK",
        "cookies": "Cookies &amp; Data",
        "back": "← Back to App",
        "updated": f"Last updated: December 26, 2026 (v{CURRENT_LEGAL_VERSION})",
        "footer_note": "Colure — Institutional Earnings &amp; Macro Analytics · Informational analytics only.",
        "contact_label": "Contact",
    }
    if slug == "terms":
        return {
            "nav": nav_labels,
            "title": "Terms of Use & Disclaimer — Colure",
            "description": (
                "Colure Terms of Use, SEC & SPK no-investment-advice disclaimer, market data accuracy, "
                "18+ eligibility, governing law, and limitation of liability."
            ),
            "eyebrow": "LEGAL NOTICE &amp; TERMS",
            "heading": "Terms of Use &amp; Disclaimer",
            "lead": (
                "Colure is a free informational and research analytics platform. All earnings statistics, "
                "options pricing ratios, and macroeconomic event studies are purely historical and statistical tools."
            ),
            "sections": [
                (
                    "No Investment Advice (SEC / SPK Disclaimer)",
                    (
                        "Colure provides historical earnings statistics, macroeconomic event studies, "
                        "implied vs. realized move ratios (<em>Rich / Fair / Cheap</em>), and theoretical "
                        "Black-Scholes options models strictly as free, purely historical and statistical "
                        "informational and educational research tools. Nothing on this site constitutes "
                        "investment, legal, or tax advice, nor a recommendation to buy, sell, or hold any "
                        "security or derivative under U.S. Securities and Exchange Commission (SEC) regulations "
                        "or Turkish Capital Markets Board (SPK — Sermaye Piyasası Kurulu) legislation."
                    ),
                ),
                (
                    "Data Accuracy &amp; Market Delays",
                    (
                        "Market prices, earnings dates, options chains, and economic series are sourced from "
                        "public market feeds and regulatory corporate filings on an “as-is” basis. Data may be "
                        "delayed, incomplete, or revised without notice. Always verify figures with your broker "
                        "or official exchange disclosures before making financial decisions."
                    ),
                ),
                (
                    "Limitation of Liability &amp; Acceptable Use",
                    (
                        "You agree not to abuse, aggressively scrape, circumvent rate limits, or attempt "
                        "unauthorized access to the service. To the maximum extent permitted by law, Colure is "
                        "provided without warranties of any kind and bears no liability for trading or "
                        "financial losses."
                    ),
                ),
                (
                    "Eligibility (18+)",
                    (
                        "Colure is intended for individuals aged 18 or older (or the legal age of majority in "
                        "your jurisdiction). By using the service or creating an account, you represent that "
                        "you meet this requirement."
                    ),
                ),
                (
                    "Governing Law",
                    (
                        "These Terms are governed by the laws of the Republic of Türkiye, without prejudice "
                        "to any mandatory consumer or data protection rights available to you under applicable "
                        "law. Disputes shall be subject to the competent courts and enforcement offices of the "
                        "Republic of Türkiye."
                    ),
                ),
                (
                    "Open-Source License (AGPL-3.0) &amp; Third-Party Trademarks",
                    (
                        "Colure’s source code is licensed under the <strong>GNU Affero General Public License "
                        "v3.0 (AGPL-3.0)</strong>. Pursuant to AGPL-3.0 Section 13, the corresponding source "
                        f"code for this network service is available at {source_link}. Company names, ticker "
                        "symbols, and corporate logos displayed in the interface or PNG cards are trademarks of "
                        "their respective owners, shown solely for nominative identification without implying "
                        f"endorsement or affiliation. Trademark or removal inquiries may be sent to {mailto_link}."
                    ),
                ),
                (
                    "Contact",
                    f"Questions regarding these Terms or legal notices may be directed to {mailto_link} ({esc_base}).",
                ),
            ],
        }
    if slug == "privacy":
        if not accounts_enabled:
            return {
                "nav": nav_labels,
                "title": "Privacy Policy & KVKK Notice — Colure",
                "description": (
                    "Colure Privacy Policy and KVKK Article 10 / GDPR notice for the public "
                    "zero-personal-data guest-only deployment (accounts disabled)."
                ),
                "eyebrow": "PRIVACY POLICY &amp; KVKK / GDPR",
                "heading": "Privacy Policy &amp; Data Protection Notice",
                "lead": (
                    "User accounts are disabled on this public Colure deployment "
                    "(<code>ENABLE_ACCOUNTS=0</code>). No user profiles, email addresses, passwords, "
                    "or authentication cookies are collected or stored in any user database."
                ),
                "sections": [
                    (
                        "Data Controller &amp; Contact (KVKK Article 10)",
                        (
                            f"Data Controller: <strong>{esc_controller}</strong> ({esc_base}). "
                            f"For any inquiries or requests under Turkish Law No. 6698 (KVKK Article 10 &amp; "
                            f"Article 11) or GDPR, contact {mailto_link}. Requests are answered within 30 days."
                        ),
                    ),
                    (
                        "Accounts Disabled — No User Profile Storage",
                        (
                            "Registration, sign-in, Google OAuth, transactional emails, and server-side "
                            "watchlists are disabled on this public deployment (<code>ENABLE_ACCOUNTS=0</code>). "
                            "No email addresses, names, passwords, session cookies, or user profiles are collected "
                            "or stored in any database. Theme, language, pro-metrics panel, and Quick Watch "
                            "preferences remain strictly inside your browser’s <code>localStorage</code>."
                        ),
                    ),
                    (
                        "Transient Network Delivery, Rate Limiting &amp; Optional Diagnostics",
                        (
                            "Standard HTTPS/TLS delivery and abuse protection are handled by edge/hosting "
                            "infrastructure (<strong>Cloudflare</strong> TLS/WAF/DDoS and <strong>Render</strong> "
                            "HTTP hosting), which process transient connection metadata (including IP address) "
                            "to serve requests securely. Application-level rate-limit counters exist strictly in "
                            "memory for up to 60 seconds and are never written to disk or database. Optional error "
                            "diagnostics via <strong>Sentry</strong> are disabled unless <code>SENTRY_DSN</code> "
                            "is configured and run with <code>send_default_pii=False</code> when enabled. Zero "
                            "advertising trackers, web analytics, or direct third-party font/logo browser requests are used."
                        ),
                    ),
                    (
                        "Your Rights (KVKK Article 11 &amp; GDPR)",
                        (
                            "You retain your statutory rights under KVKK Article 11 and GDPR. Contact "
                            f"{mailto_link} with any privacy inquiry, or lodge a complaint with the Turkish "
                            "Personal Data Protection Authority (KVKK Kurumu) or your relevant EU supervisory authority."
                        ),
                    ),
                ],
            }
        return {
            "nav": nav_labels,
            "title": "Privacy Policy & KVKK Notice — Colure",
            "description": (
                "Colure Privacy Policy, KVKK Article 10 Data Controller disclosure, retention periods, "
                "cross-border data transfer notice (KVKK Article 9 / GDPR), and user rights."
            ),
            "eyebrow": "PRIVACY POLICY &amp; KVKK / GDPR",
            "heading": "Privacy Policy &amp; Data Protection Notice",
            "lead": (
                "Information on how Colure collects, processes, retains, protects, and transfers personal "
                "data under Turkish Law No. 6698 (KVKK Article 10 &amp; Article 11) and GDPR."
            ),
            "sections": [
                (
                    "Data Controller &amp; Contact (KVKK Article 10)",
                    (
                        f"Data Controller: <strong>{esc_controller}</strong> ({esc_base}). "
                        f"For any inquiries or requests under Turkish Law No. 6698 (KVKK Article 10 &amp; "
                        f"Article 11) or GDPR — including access, correction, export, objection, or deletion "
                        f"requests — contact our Data Controller directly at {mailto_link}. Requests are "
                        "answered within 30 days."
                    ),
                ),
                (
                    "Personal Data Categories &amp; Collection Method",
                    (
                        "You can browse Colure as a guest without creating an account. When you voluntarily "
                        "register, we collect electronically via your input, Google OAuth authorization (if "
                        "chosen), and automated security/session mechanisms: <strong>account identity &amp; "
                        "contact data</strong> (email address, optional display name, <code>scrypt</code>-hashed "
                        "password, legal consent timestamp and <code>legal_version</code>), <strong>preferences "
                        "&amp; user content</strong> (theme, language, watchlists, personal thesis notes), and "
                        "<strong>security data</strong> (session <code>user_agent</code>, transient in-memory "
                        "IP address for rate limiting, and Cloudflare edge security logs). Passwords are never "
                        "stored in plain text."
                    ),
                ),
                (
                    "Purpose, Legal Basis &amp; Retention Periods",
                    (
                        "Data is processed solely for authentication, session security, abuse/rate-limit "
                        "protection, and cross-device preference/watchlist sync (KVKK Art. 5/2-c performance "
                        "of service, Art. 5/2-f legitimate interest for security, and explicit consent where "
                        "required; GDPR Art. 6(1)(b) and 6(1)(f)). We do not sell personal data, run advertising "
                        "trackers, send marketing emails, or enable web analytics. <strong>Concrete retention "
                        "periods:</strong> account data, preferences, watchlists, and notes are kept while "
                        "your account is active and permanently erased immediately upon account deletion "
                        "(<code>ON DELETE CASCADE</code>); sessions up to 30 days (or deleted immediately on "
                        "sign-out / sign-out-all); password reset tokens 30 minutes (single-use, SHA-256 "
                        "hashed); email verification tokens 24 hours (single-use, SHA-256 hashed); rate-limit "
                        "IP counters remain in memory only for up to 60 seconds and are never written to disk "
                        "or database."
                    ),
                ),
                (
                    "Cross-Border Data Transfer (KVKK Article 9 / GDPR)",
                    (
                        "Account data, session records, and application traffic may be processed and hosted on "
                        "international infrastructure providers: <strong>Cloudflare</strong> (DNS, HTTPS/TLS "
                        "termination, DDoS/WAF edge protection, and <code>contact@colureterminal.com</code> Email "
                        "Routing), <strong>Render</strong> (cloud application hosting), <strong>Neon PostgreSQL "
                        "/ AWS (US West 2 — Oregon, USA)</strong> (managed database hosting), <strong>Google "
                        "LLC (Google OAuth 2.0)</strong> (only when you choose “Continue with Google”), an "
                        "optional transactional email provider (<strong>Resend</strong> or configured SMTP — "
                        "only when password reset or email verification emails are sent), and optional error "
                        "diagnostics via <strong>Sentry</strong> (disabled unless <code>SENTRY_DSN</code> is "
                        "configured, with <code>send_default_pii=False</code>). Interface typography and company "
                        "logos are served directly via Colure’s server with zero direct browser requests to "
                        "external font CDNs or logo hosts. Before public account registration is enabled, "
                        "such transfers require applicable KVKK Article 9 safeguards (such as an adequacy "
                        "decision or executed Standard Contractual Clauses notified to the KVKK Authority "
                        "within 5 business days) and GDPR Chapter V safeguards. Technical and organizational "
                        "protections include TLS (Full strict) encryption in transit, encrypted storage, "
                        "salted <code>scrypt</code> password hashing, <code>HttpOnly</code> cookies, and "
                        "strict access controls."
                    ),
                ),
                (
                    "Your Rights (KVKK Article 11 &amp; GDPR)",
                    (
                        "Under KVKK Article 11 and GDPR, you have the right to access, export, rectify, object "
                        "to processing, or permanently erase your personal data at any time. Signed-in users "
                        "can download a JSON copy of their account data or permanently delete their account "
                        f"directly from the top-right account menu, or contact {mailto_link}. You also have "
                        "the right to lodge a complaint with the Turkish Personal Data Protection Authority "
                        "(KVKK Kurumu) or your relevant EU supervisory authority."
                    ),
                ),
            ],
        }
    return {
        "nav": nav_labels,
        "title": "Cookies & Public Data Attribution — Colure",
        "description": (
            "Colure strictly necessary cookies notice, self-hosted fonts disclosure, Cloudflare edge "
            "security, and public data attribution for SEC EDGAR, FRED, and market feeds."
        ),
        "eyebrow": "COOKIES &amp; DATA ATTRIBUTION",
        "heading": "Cookies &amp; Public Data Attribution",
        "lead": (
            "Colure uses a minimal, privacy-first footprint with zero advertising cookies, web analytics "
            "beacons, external font CDN requests, or cross-site tracking scripts."
        ),
        "sections": (
            [
                (
                    "Zero Application HTTP Cookies Set",
                    (
                        "User accounts are disabled on this public deployment "
                        "(<code>ENABLE_ACCOUNTS=0</code>). Consequently, the Colure application sets zero "
                        "session or tracking cookies (<code>catalyst_session</code> and "
                        "<code>colure_oauth_state</code> are inactive). <strong>Cloudflare</strong> edge "
                        "security / WAF / bot protection may set strictly necessary technical security cookies "
                        "(such as <code>__cf_bm</code> or <code>cf_clearance</code>) when required to protect "
                        "the service against automated abuse. We do not use advertising cookies, analytics "
                        "beacons, or tracking scripts."
                    ),
                ),
            ]
            if not accounts_enabled
            else [
                (
                    "Strictly Necessary First-Party Cookies",
                    (
                        "Colure sets at most two first-party, <code>HttpOnly</code>, <code>SameSite=Lax</code> "
                        "cookies: (1) <strong><code>catalyst_session</code></strong> (set only when signed in, "
                        "<code>Secure</code> over HTTPS, up to 30 days) and (2) "
                        "<strong><code>colure_oauth_state</code></strong> (temporary 10-minute TTL, set only "
                        "during Google OAuth sign-in for CSRF protection). In addition, <strong>Cloudflare</strong> "
                        "edge security / WAF / bot protection may set strictly necessary technical security "
                        "cookies (such as <code>__cf_bm</code> or <code>cf_clearance</code>) when required. "
                        "We do not use advertising cookies, analytics beacons, or third-party tracking scripts."
                    ),
                ),
            ]
        )
        + [
            (
                "Browser Storage &amp; PWA Static Cache",
                (
                    "Your theme, language, pro-metrics panel preference, and guest Quick Watch pins are stored "
                    "directly in your browser’s <code>localStorage</code> so your workspace stays responsive "
                    "even without an account. The optional PWA Service Worker (<code>/sw.js</code>) caches "
                    "only public static interface assets locally and explicitly bypasses all "
                    "<code>/api/v1/*</code> and authentication endpoints."
                ),
            ),
            (
                "Self-Hosted Fonts &amp; Edge Security",
                (
                    "Interface typography is self-hosted directly on Colure’s server with zero external font "
                    "CDN requests. <strong>Cloudflare</strong> provides edge DNS, HTTPS/TLS, and DDoS/WAF "
                    "protection; Cloudflare Web Analytics is disabled."
                ),
            ),
            (
                "Public Data Attribution &amp; Proxied Logos",
                (
                    "Colure aggregates and displays publicly available regulatory and statistical datasets, "
                    "including <strong>SEC EDGAR</strong> filings (U.S. Securities and Exchange Commission "
                    "10-Q, 10-K, and 8-K corporate disclosures), <strong>FRED</strong> (Federal Reserve "
                    "Economic Data public economic series), and public market price and options feeds. "
                    "Company logos are cached and served same-origin from Colure’s server (no direct "
                    "third-party browser requests) and remain trademarks of their respective owners."
                ),
            ),
            (
                "Contact",
                f"Questions about cookies or data attribution can be sent to {mailto_link}.",
            ),
        ],
    }


def _render_legal_page(slug: PageSlug, lang: LangCode) -> str:
    contact_email = _get_contact_email()
    base_url = _get_public_base_url()
    data_controller = _get_data_controller(lang)
    source_repo_url = _get_source_repo_url()
    content = _build_page_content(slug, lang, contact_email, base_url, data_controller, source_repo_url)
    nav: dict[str, str] = content["nav"]  # type: ignore[assignment]
    sections: list[tuple[str, str]] = content["sections"]  # type: ignore[assignment]

    esc_title = html.escape(str(content["title"]), quote=True)
    esc_desc = html.escape(str(content["description"]), quote=True)
    canonical_url = f"{base_url}/{slug}"
    esc_canonical = html.escape(canonical_url, quote=True)
    esc_alt_en = html.escape(f"{canonical_url}?lang=en", quote=True)
    esc_alt_tr = html.escape(f"{canonical_url}?lang=tr", quote=True)
    esc_email = html.escape(contact_email, quote=True)
    esc_source = html.escape(source_repo_url, quote=True)
    source_label = "Kaynak Kod (AGPL-3.0)" if lang == "tr" else "Source (AGPL-3.0)"

    lang_qs = f"?lang={lang}"
    nav_links_html = "\n".join(
        f'          <a href="/{item}{lang_qs}" class="legal-nav-link{" active" if item == slug else ""}"'
        f'{" aria-current=\"page\"" if item == slug else ""}>{nav[item]}</a>'
        for item in ("terms", "privacy", "cookies")
    )

    sections_html = "\n".join(
        f"""        <section class="doc-section">
          <h2>{sec_title}</h2>
          <p>{sec_body}</p>
        </section>"""
        for sec_title, sec_body in sections
    )

    en_active = " active" if lang == "en" else ""
    tr_active = " active" if lang == "tr" else ""

    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{esc_title}</title>
  <meta name="description" content="{esc_desc}" />
  <meta name="robots" content="index, follow" />
  <link rel="canonical" href="{esc_canonical}" />
  <link rel="alternate" hreflang="en" href="{esc_alt_en}" />
  <link rel="alternate" hreflang="tr" href="{esc_alt_tr}" />
  <link rel="alternate" hreflang="x-default" href="{esc_canonical}" />
  <link rel="icon" type="image/svg+xml" href="{_FAVICON_DATA_URI}" />
  <link rel="stylesheet" href="/static/css/fonts.css" />
  <style>
    :root {{
      color-scheme: light dark;
      --bg-base: #F6F8FB;
      --bg-surface: #FFFFFF;
      --bg-subtle: #F1F4F9;
      --border: #E4E8F0;
      --border-strong: #CBD3E1;
      --text-primary: #0F172A;
      --text-secondary: #475569;
      --text-muted: #64748B;
      --accent: #0F172A;
      --accent-text: #FFFFFF;
      --link: #2563EB;
      --shadow: 0 1px 2px rgba(15, 23, 42, 0.04), 0 8px 24px rgba(15, 23, 42, 0.05);
      --font-sans: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, "Helvetica Neue", Arial, sans-serif;
      --font-serif: "Newsreader", Georgia, serif;
      --font-mono: "IBM Plex Mono", Consolas, monospace;
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --bg-base: #0B101B;
        --bg-surface: #111827;
        --bg-subtle: #1A2334;
        --border: #233046;
        --border-strong: #32435F;
        --text-primary: #F1F5F9;
        --text-secondary: #94A3B8;
        --text-muted: #6E809B;
        --accent: #2563EB;
        --accent-text: #FFFFFF;
        --link: #60A5FA;
        --shadow: 0 1px 2px rgba(2, 6, 23, 0.45), 0 10px 28px rgba(2, 6, 23, 0.32);
      }}
    }}
    *, *::before, *::after {{ box-sizing: border-box; }}
    html, body {{
      margin: 0;
      padding: 0;
      min-height: 100%;
      background: var(--bg-base);
      color: var(--text-primary);
      font-family: var(--font-sans);
      font-size: 15px;
      line-height: 1.65;
      -webkit-font-smoothing: antialiased;
    }}
    .page-shell {{
      min-height: 100vh;
      display: flex;
      flex-direction: column;
    }}
    .topbar {{
      position: sticky;
      top: 0;
      z-index: 10;
      background: var(--bg-surface);
      border-bottom: 1px solid var(--border);
      padding: 12px 20px;
    }}
    .topbar-inner {{
      max-width: 860px;
      margin: 0 auto;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
    }}
    .brand-link {{
      text-decoration: none;
      color: var(--text-primary);
      font-family: var(--font-serif);
      font-size: 24px;
      font-weight: 700;
      letter-spacing: -0.02em;
      line-height: 1;
    }}
    .brand-dot {{ color: #2563EB; }}
    .topbar-controls {{
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }}
    .back-link {{
      text-decoration: none;
      color: var(--text-secondary);
      font-size: 13px;
      font-weight: 600;
      padding: 5px 10px;
      border-radius: 7px;
      border: 1px solid var(--border);
      background: var(--bg-subtle);
      transition: border-color 0.14s ease, color 0.14s ease;
    }}
    .back-link:hover {{
      color: var(--text-primary);
      border-color: var(--border-strong);
    }}
    .lang-switch {{
      display: inline-flex;
      border: 1px solid var(--border);
      border-radius: 7px;
      overflow: hidden;
      background: var(--bg-subtle);
    }}
    .lang-link {{
      text-decoration: none;
      color: var(--text-secondary);
      font-family: var(--font-mono);
      font-size: 11px;
      font-weight: 600;
      padding: 5px 9px;
      transition: background-color 0.14s ease, color 0.14s ease;
    }}
    .lang-link.active {{
      background: var(--accent);
      color: var(--accent-text);
    }}
    .content-wrap {{
      width: 100%;
      max-width: 860px;
      margin: 32px auto 48px;
      padding: 0 20px;
      flex: 1;
    }}
    .legal-nav {{
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      margin-bottom: 20px;
    }}
    .legal-nav-link {{
      text-decoration: none;
      color: var(--text-secondary);
      font-size: 13px;
      font-weight: 600;
      padding: 7px 14px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--bg-surface);
      transition: border-color 0.14s ease, color 0.14s ease, background-color 0.14s ease;
    }}
    .legal-nav-link:hover {{
      color: var(--text-primary);
      border-color: var(--border-strong);
    }}
    .legal-nav-link.active {{
      background: var(--accent);
      border-color: var(--accent);
      color: var(--accent-text);
    }}
    .doc-card {{
      background: var(--bg-surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      box-shadow: var(--shadow);
      padding: 36px 40px;
    }}
    .doc-eyebrow {{
      font-family: var(--font-mono);
      font-size: 11px;
      font-weight: 600;
      letter-spacing: 0.08em;
      color: var(--text-muted);
      margin: 0 0 8px;
    }}
    h1 {{
      margin: 0 0 12px;
      font-size: 28px;
      line-height: 1.25;
      letter-spacing: -0.02em;
      color: var(--text-primary);
    }}
    .doc-lead {{
      margin: 0 0 28px;
      font-size: 15px;
      color: var(--text-secondary);
      padding-bottom: 22px;
      border-bottom: 1px solid var(--border);
    }}
    .doc-section {{
      margin-bottom: 24px;
    }}
    .doc-section:last-of-type {{
      margin-bottom: 0;
    }}
    .doc-section h2 {{
      margin: 0 0 8px;
      font-size: 17px;
      font-weight: 700;
      color: var(--text-primary);
    }}
    .doc-section p {{
      margin: 0;
      color: var(--text-secondary);
    }}
    .doc-section a {{
      color: var(--link);
      font-weight: 600;
      text-decoration: underline;
      text-underline-offset: 2px;
    }}
    .doc-section code {{
      font-family: var(--font-mono);
      font-size: 0.9em;
      padding: 1px 5px;
      border-radius: 5px;
      background: var(--bg-subtle);
      border: 1px solid var(--border);
      color: var(--text-primary);
    }}
    .doc-meta {{
      margin-top: 28px;
      padding-top: 16px;
      border-top: 1px solid var(--border);
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
      font-family: var(--font-mono);
      font-size: 12px;
      color: var(--text-muted);
    }}
    .doc-meta a {{
      color: var(--text-secondary);
      text-decoration: none;
    }}
    .doc-meta a:hover {{
      text-decoration: underline;
    }}
    .site-footer {{
      border-top: 1px solid var(--border);
      background: var(--bg-surface);
      padding: 14px 20px;
      font-size: 12px;
      color: var(--text-muted);
    }}
    .site-footer-inner {{
      max-width: 860px;
      margin: 0 auto;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
    }}
    @media (max-width: 640px) {{
      .doc-card {{ padding: 24px 20px; }}
      h1 {{ font-size: 22px; }}
    }}
  </style>
</head>
<body>
  <div class="page-shell">
    <header class="topbar">
      <div class="topbar-inner">
        <a href="/{lang_qs}" class="brand-link" aria-label="Colure">colure<span class="brand-dot">.</span></a>
        <div class="topbar-controls">
          <a href="/{lang_qs}" class="back-link">{nav["back"]}</a>
          <div class="lang-switch" role="group" aria-label="Language">
            <a href="/{slug}?lang=en" class="lang-link{en_active}" hreflang="en">EN</a>
            <a href="/{slug}?lang=tr" class="lang-link{tr_active}" hreflang="tr">TR</a>
          </div>
        </div>
      </div>
    </header>

    <main class="content-wrap">
      <nav class="legal-nav" aria-label="Legal documents">
{nav_links_html}
      </nav>

      <article class="doc-card">
        <p class="doc-eyebrow">{content["eyebrow"]}</p>
        <h1>{content["heading"]}</h1>
        <p class="doc-lead">{content["lead"]}</p>

{sections_html}

        <div class="doc-meta">
          <span>{nav["updated"]}</span>
          <span>{nav["contact_label"]}: <a href="mailto:{esc_email}">{esc_email}</a></span>
        </div>
      </article>
    </main>

    <footer class="site-footer">
      <div class="site-footer-inner">
        <span>{nav["footer_note"]}</span>
        <span style="display: inline-flex; align-items: center; gap: 12px; font-family: var(--font-mono);">
          <a href="{esc_source}" target="_blank" rel="noopener noreferrer" style="color: inherit; text-decoration: none;">{source_label}</a>
          <span>COLURE</span>
        </span>
      </div>
    </footer>
  </div>
</body>
</html>
"""


@router.get("/terms", include_in_schema=False)
def terms_page(lang: str | None = None) -> HTMLResponse:
    return HTMLResponse(
        content=_render_legal_page("terms", _normalize_lang(lang)),
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/privacy", include_in_schema=False)
def privacy_page(lang: str | None = None) -> HTMLResponse:
    return HTMLResponse(
        content=_render_legal_page("privacy", _normalize_lang(lang)),
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/cookies", include_in_schema=False)
def cookies_page(lang: str | None = None) -> HTMLResponse:
    return HTMLResponse(
        content=_render_legal_page("cookies", _normalize_lang(lang)),
        headers={"Cache-Control": "no-cache"},
    )
