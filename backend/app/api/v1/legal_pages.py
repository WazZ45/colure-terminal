"""Standalone, crawlable bilingual (EN/TR) Legal, Privacy (KVKK/GDPR), and Cookies pages."""

from __future__ import annotations

import html
import os
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["Legal"])

PageSlug = Literal["terms", "privacy", "cookies"]
LangCode = Literal["en", "tr"]

DEFAULT_CONTACT_EMAIL = "contact@colureterminal.com"
DEFAULT_PUBLIC_BASE_URL = "https://colureterminal.com"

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


def _normalize_lang(lang: str | None) -> LangCode:
    return "tr" if (lang or "").strip().lower() == "tr" else "en"


def _build_page_content(
    slug: PageSlug,
    lang: LangCode,
    contact_email: str,
    base_url: str,
) -> dict[str, object]:
    esc_email = html.escape(contact_email, quote=True)
    esc_base = html.escape(base_url, quote=True)
    mailto_link = f'<a href="mailto:{esc_email}">{esc_email}</a>'

    if lang == "tr":
        nav_labels = {
            "terms": "Kullanım &amp; Yasal Uyarı",
            "privacy": "Gizlilik &amp; KVKK",
            "cookies": "Çerezler &amp; Veri",
            "back": "← Platforma Dön",
            "updated": "Son güncelleme: Aralık 2026",
            "footer_note": "Colure — Bilanço ve Makro Analiz Platformu · Yalnızca bilgilendirme amaçlıdır.",
            "contact_label": "İletişim",
        }
        if slug == "terms":
            return {
                "nav": nav_labels,
                "title": "Kullanım Koşulları ve Yasal Uyarı — Colure",
                "description": (
                    "Colure kullanım koşulları, SPK ve SEC yatırım tavsiyesi değildir uyarısı, "
                    "veri doğruluğu ve sorumluluk sınırı."
                ),
                "eyebrow": "YASAL UYARI &amp; KOŞULLAR",
                "heading": "Kullanım Koşulları ve Yasal Uyarı",
                "lead": (
                    "Colure’da sunulan tüm bilanço istatistikleri, opsiyon beklenti oranları ve makroekonomik "
                    "analizler yalnızca tarihsel ve istatistiksel bilgi amaçlıdır."
                ),
                "sections": [
                    (
                        "Yatırım Tavsiyesi Değildir (SPK / SEC Uyarısı)",
                        (
                            "Colure; geçmiş bilanço tepkileri, makroekonomik olay çalışmaları, "
                            "beklenen/gerçekleşen hareket oranları (<em>Pahalı / Adil / Ucuz</em> — "
                            "<em>Rich / Fair / Cheap</em>) ve teorik Black-Scholes opsiyon modellerini yalnızca "
                            "tarihsel, istatistiksel ve eğitimsel araştırma aracı olarak sunar. "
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
                        "İletişim",
                        (
                            f"Kullanım koşulları veya yasal bildirimler hakkında bizimle {mailto_link} "
                            f"adresinden ({esc_base}) iletişime geçebilirsiniz."
                        ),
                    ),
                ],
            }
        if slug == "privacy":
            return {
                "nav": nav_labels,
                "title": "Gizlilik Politikası ve KVKK Aydınlatma Metni — Colure",
                "description": (
                    "Colure 6698 sayılı KVKK Madde 10 aydınlatma metni, veri sorumlusu iletişimi, "
                    "yurt dışına veri aktarımı (KVKK Madde 9 / GDPR) ve veri sahibi hakları."
                ),
                "eyebrow": "GİZLİLİK &amp; KVKK AYDINLATMA METNİ",
                "heading": "Gizlilik Politikası ve KVKK Aydınlatma Metni",
                "lead": (
                    "6698 sayılı Kişisel Verilerin Korunması Kanunu (KVKK) Madde 10 ve Avrupa Birliği Genel "
                    "Veri Koruma Tüzüğü (GDPR) kapsamında kişisel verilerinizin nasıl işlendiğini açıklar."
                ),
                "sections": [
                    (
                        "Veri Sorumlusu ve İletişim (KVKK Madde 10)",
                        (
                            f"Veri Sorumlusu: <strong>Colure</strong> ({esc_base}). "
                            f"6698 sayılı KVKK’nın 10. ve 11. maddeleri ile GDPR kapsamındaki tüm bilgi, erişim, "
                            f"düzeltme, dışa aktarma ve silme taleplerinizi doğrudan {mailto_link} e-posta "
                            "adresine iletebilirsiniz."
                        ),
                    ),
                    (
                        "Hangi Kişisel Verileri İşliyoruz?",
                        (
                            "Colure’u hesap açmadan misafir olarak kullanabilirsiniz. Kendi isteğinizle hesap "
                            "oluşturduğunuzda yalnızca e-posta adresiniz, isteğe bağlı görünen adınız, güvenli "
                            "tek yönlü karma (hash) ile saklanan parolanız, tema/dil tercihleriniz, izleme "
                            "listeleriniz ve kişisel tez notlarınız saklanır. Şifreler asla düz metin olarak "
                            "tutulmaz."
                        ),
                    ),
                    (
                        "İşleme Amacı, Hukuki Sebep ve Saklama Süresi",
                        (
                            "Hesap verileriniz yalnızca kimlik doğrulama, oturum güvenliği ve tercih/izleme "
                            "listelerinizin cihazlar arasında eşitlenmesi amacıyla (hizmet sözleşmesinin ifası ve "
                            "açık rızanız kapsamında) işlenir. Kişisel verileriniz satılmaz, üçüncü taraf reklam "
                            "izleyicileri çalıştırılmaz ve pazarlama e-postası gönderilmez. Veriler yalnızca "
                            "hesabınız aktif olduğu sürece saklanır."
                        ),
                    ),
                    (
                        "Yurt Dışına Veri Aktarımı (KVKK Madde 9 / GDPR)",
                        (
                            "Hesap verileriniz, oturum kayıtlarınız ve uygulama altyapımız uluslararası bulut "
                            "hizmet sağlayıcıları üzerinde işlenebilir ve barındırılabilir: uygulama sunumu için "
                            "<strong>Render</strong>, yönetilen veritabanı ve bulut altyapısı için "
                            "<strong>Neon PostgreSQL / AWS</strong> ve arayüz yazı tipleri için "
                            "<strong>Google Fonts</strong>. Bu aktarımlar; aktarım sırasında TLS şifreleme, "
                            "şifreli depolama, tek yönlü parola karmalama ve sıkı erişim kontrolleri gibi uygun "
                            "teknik ve idari güvenlik önlemleri altında gerçekleştirilir."
                        ),
                    ),
                    (
                        "KVKK Madde 11 ve GDPR Kapsamındaki Haklarınız",
                        (
                            "İlgili kişi olarak kişisel verilerinizin işlenip işlenmediğini öğrenme, işlenmişse "
                            "bilgi talep etme, düzeltilmesini veya kalıcı olarak silinmesini isteme ve verilerinizi "
                            "taşınabilir biçimde alma hakkına sahipsiniz. Giriş yapmış kullanıcılar sağ üstteki "
                            "hesap menüsünden verilerini JSON olarak indirebilir veya hesaplarını kalıcı olarak "
                            f"silebilir; ayrıca her zaman {mailto_link} adresinden bize ulaşabilirsiniz."
                        ),
                    ),
                ],
            }
        return {
            "nav": nav_labels,
            "title": "Çerez Politikası ve Veri Kaynakları — Colure",
            "description": (
                "Colure zorunlu oturum çerezi, tarayıcı yerel belleği ve SEC EDGAR / FRED "
                "kamuya açık veri kaynakları bildirimi."
            ),
            "eyebrow": "ÇEREZLER &amp; VERİ KAYNAKLARI",
            "heading": "Çerez Politikası ve Kamuya Açık Veri Kaynakları",
            "lead": (
                "Colure gizlilik odaklı bir mimari benimser: reklam çerezi, analiz takipçisi veya "
                "üçüncü taraf izleme betiği kullanılmaz."
            ),
            "sections": [
                (
                    "Yalnızca Zorunlu Oturum Çerezi",
                    (
                        "Hesabınıza giriş yaptığınızda Colure, oturumunuzu güvenli biçimde sürdürmek amacıyla "
                        "yalnızca tek bir birinci taraf, <code>HttpOnly</code> oturum çerezi yerleştirir. "
                        "Reklam çerezleri, pazarlama pikselleri veya siteler arası izleme betikleri kullanılmaz."
                    ),
                ),
                (
                    "Tercihler İçin Tarayıcı Belleği",
                    (
                        "Tema seçiminiz, dil tercihiniz, takvim görünümünüz ve misafir Hızlı İzleme "
                        "seçimleriniz hesap açmadan da hızlı çalışması için doğrudan tarayıcınızın "
                        "<code>localStorage</code> alanında saklanır."
                    ),
                ),
                (
                    "Kamuya Açık Veri Kaynakları ve Atıflar",
                    (
                        "Colure aşağıdaki kamuya açık kaynaklardan ve resmi bildirimlerden yararlanır: "
                        "<strong>SEC EDGAR</strong> (ABD Menkul Kıymetler ve Borsa Komisyonu 10-Q, 10-K ve "
                        "8-K şirket bildirimleri), <strong>FRED</strong> (Federal Reserve Economic Data kamuya "
                        "açık makroekonomik serileri) ve halka açık piyasa fiyat/opsiyon veri akışları. "
                        "Arayüz tipografisi <strong>Google Fonts</strong> üzerinden yüklenir."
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
        "updated": "Last updated: December 2026",
        "footer_note": "Colure — Institutional Earnings &amp; Macro Analytics · Informational analytics only.",
        "contact_label": "Contact",
    }
    if slug == "terms":
        return {
            "nav": nav_labels,
            "title": "Terms of Use & Disclaimer — Colure",
            "description": (
                "Colure Terms of Use, SEC & SPK no-investment-advice disclaimer, market data accuracy, "
                "and limitation of liability."
            ),
            "eyebrow": "LEGAL NOTICE &amp; TERMS",
            "heading": "Terms of Use &amp; Disclaimer",
            "lead": (
                "All earnings statistics, options pricing ratios, and macroeconomic event studies on Colure "
                "are purely historical and statistical informational tools."
            ),
            "sections": [
                (
                    "No Investment Advice (SEC / SPK Disclaimer)",
                    (
                        "Colure provides historical earnings statistics, macroeconomic event studies, "
                        "implied vs. realized move ratios (<em>Rich / Fair / Cheap</em>), and theoretical "
                        "Black-Scholes options models strictly as purely historical and statistical "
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
                    "Contact",
                    f"Questions regarding these Terms or legal notices may be directed to {mailto_link} ({esc_base}).",
                ),
            ],
        }
    if slug == "privacy":
        return {
            "nav": nav_labels,
            "title": "Privacy Policy & KVKK Notice — Colure",
            "description": (
                "Colure Privacy Policy, KVKK Article 10 Data Controller disclosure, cross-border data "
                "transfer notice (KVKK Article 9 / GDPR), and user rights."
            ),
            "eyebrow": "PRIVACY POLICY &amp; KVKK / GDPR",
            "heading": "Privacy Policy &amp; Data Protection Notice",
            "lead": (
                "Information on how Colure collects, processes, protects, and transfers personal data under "
                "Turkish Law No. 6698 (KVKK Article 10 &amp; Article 11) and GDPR."
            ),
            "sections": [
                (
                    "Data Controller &amp; Contact (KVKK Article 10)",
                    (
                        f"Data Controller: <strong>Colure</strong> ({esc_base}). "
                        f"For any inquiries or requests under Turkish Law No. 6698 (KVKK Article 10 &amp; "
                        f"Article 11) or GDPR — including access, correction, export, or deletion requests — "
                        f"contact our Data Controller directly at {mailto_link}."
                    ),
                ),
                (
                    "What Data We Collect",
                    (
                        "You can browse Colure as a guest without creating an account. When you voluntarily "
                        "register, we store your email address, optional display name, securely hashed password, "
                        "theme/language preferences, watchlists, and personal thesis notes. Passwords are never "
                        "stored in plain text."
                    ),
                ),
                (
                    "Why We Process It &amp; Retention",
                    (
                        "Your account data is processed solely to authenticate your session and synchronize "
                        "your preferences, watchlists, and notes across devices. We do not sell your personal "
                        "data, run third-party advertising trackers, or send marketing emails. Account data is "
                        "retained only while your account remains active."
                    ),
                ),
                (
                    "Cross-Border Data Transfer (KVKK Article 9 / GDPR)",
                    (
                        "Account data, session records, and application infrastructure may be processed and "
                        "stored on international cloud infrastructure providers: <strong>Render</strong> "
                        "(application hosting), <strong>Neon PostgreSQL / AWS</strong> (managed database and "
                        "cloud infrastructure), and <strong>Google Fonts</strong> (interface typography). "
                        "All cross-border processing is protected by appropriate technical and organizational "
                        "safeguards, including TLS encryption in transit, encrypted storage, salted password "
                        "hashing, and strict access controls."
                    ),
                ),
                (
                    "Your Rights (KVKK Article 11 &amp; GDPR)",
                    (
                        "Under KVKK Article 11 and GDPR, you have the right to access, export, rectify, object "
                        "to processing, or permanently erase your personal data at any time. Signed-in users "
                        "can download a JSON copy of their account data or permanently delete their account "
                        f"directly from the top-right account menu, or contact {mailto_link}."
                    ),
                ),
            ],
        }
    return {
        "nav": nav_labels,
        "title": "Cookies & Public Data Attribution — Colure",
        "description": (
            "Colure strictly necessary session cookie notice, browser storage disclosure, and public data "
            "attribution for SEC EDGAR, FRED, and market feeds."
        ),
        "eyebrow": "COOKIES &amp; DATA ATTRIBUTION",
        "heading": "Cookies &amp; Public Data Attribution",
        "lead": (
            "Colure uses a minimal, privacy-first footprint with zero advertising cookies, analytics beacons, "
            "or cross-site tracking scripts."
        ),
        "sections": [
            (
                "Strictly Necessary Session Cookie",
                (
                    "When you sign in, Colure sets a single first-party, <code>HttpOnly</code> session cookie "
                    "strictly necessary to keep you authenticated securely. We do not use advertising cookies, "
                    "analytics beacons, or third-party tracking scripts."
                ),
            ),
            (
                "Browser Storage for Preferences",
                (
                    "Your theme, language, active calendar mode, and guest Quick Watch pins are stored "
                    "directly in your browser’s <code>localStorage</code> so your workspace stays responsive "
                    "even without an account."
                ),
            ),
            (
                "Public Data Attribution",
                (
                    "Colure aggregates and displays publicly available regulatory and statistical datasets, "
                    "including <strong>SEC EDGAR</strong> filings (U.S. Securities and Exchange Commission "
                    "10-Q, 10-K, and 8-K corporate disclosures), <strong>FRED</strong> (Federal Reserve "
                    "Economic Data public economic series), and public market price and options feeds. "
                    "Interface typography is served via <strong>Google Fonts</strong>."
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
    content = _build_page_content(slug, lang, contact_email, base_url)
    nav: dict[str, str] = content["nav"]  # type: ignore[assignment]
    sections: list[tuple[str, str]] = content["sections"]  # type: ignore[assignment]

    esc_title = html.escape(str(content["title"]), quote=True)
    esc_desc = html.escape(str(content["description"]), quote=True)
    canonical_url = f"{base_url}/{slug}"
    esc_canonical = html.escape(canonical_url, quote=True)
    esc_alt_en = html.escape(f"{canonical_url}?lang=en", quote=True)
    esc_alt_tr = html.escape(f"{canonical_url}?lang=tr", quote=True)
    esc_email = html.escape(contact_email, quote=True)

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
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link
    href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=Newsreader:opsz,wght@6..72,700&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap"
    rel="stylesheet"
  />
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
        <span style="font-family: var(--font-mono);">COLURE</span>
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
