"""Ekranların ortak arayüz yardımcıları (sayfa değildir, menüde yer almaz).

İş kuralı içermez; yalnızca gösterim ve gönderim akışı.
"""
from __future__ import annotations

import html
import logging
import time
from contextlib import contextmanager
from decimal import Decimal
from typing import Any, Callable

import streamlit as st

from core.ids import ONEKLER, yeni_id
from core.repo import BelirsizKayitHatasi, Repo, RepoHatasi
from services.ortak import IsKuraliHatasi, islem_durumu
from utils.para import tl_metin, tutar_coz, yuvarla

_log = logging.getLogger("bk_mobilya")
_TEKRAR_SURESI = 10  # sn: aynı içerik bu süre içinde tekrar gönderilirse yok sayılır


def repo() -> Repo:
    return st.session_state["repo"]


def kullanici() -> str:
    return st.session_state["kullanici"]


def bekleyen_bildirimi_goster() -> None:
    """Bir önceki çalıştırmada kaydedilen işlemin onayını gösterir (rerun sonrası)."""
    mesaj = st.session_state.pop("_bildirim", None)
    if mesaj:
        st.toast(mesaj, icon="✅")
    uyari = st.session_state.pop("_uyari", None)
    if uyari:
        st.warning(uyari)


def kaydet(anahtar: str, islem: Callable[[], Any], *, basari: str | Callable[[Any], str],
           imza: Any = None, yenile: bool = True, uyari: str | None = None) -> Any:
    """Kaydı kilitli ve tek sefer çalıştırır; hatayı Türkçe gösterir.

    - Kilit: aynı anahtarla çalışan bir kayıt varken ikincisi başlamaz.
    - imza: aynı içerik kısa süre içinde ikinci kez gönderilirse (çift tıklama) yok sayılır.
    - Başarıda onay mesajı saklanır ve sayfa yenilenir (listeler güncel görünsün).
    - basari: metin ya da işlemin sonucunu alıp metin üreten fonksiyon.
    - uyari: kayıt başarılıysa yenilemeden sonra gösterilecek (engellemeyen) uyarı.
    """
    kilit = f"_kilit_{anahtar}"
    son = f"_son_{anahtar}"
    if tutar_hatasi_var():
        return None
    if st.session_state.get(kilit):
        st.warning("Kayıt sürüyor, lütfen bekleyin.")
        return None
    if imza is not None:
        onceki = st.session_state.get(son)
        if onceki and onceki[0] == imza and time.time() - onceki[1] < _TEKRAR_SURESI:
            st.info("Bu kayıt az önce kaydedildi; tekrar gönderilmedi.")
            return None

    st.session_state[kilit] = True
    try:
        sonuc = islem()
    except (IsKuraliHatasi, RepoHatasi) as e:
        st.error(str(e))
        return None
    except Exception:
        _log.exception("Beklenmeyen hata (%s)", anahtar)
        st.error("Beklenmeyen bir hata oluştu. Kayıt tamamlanmamış olabilir; "
                 "listeyi kontrol edip tekrar deneyin.")
        return None
    finally:
        st.session_state[kilit] = False

    if imza is not None:
        st.session_state[son] = (imza, time.time())
    mesaj = basari(sonuc) if callable(basari) else basari
    st.session_state["_bildirim"] = mesaj
    if uyari:
        st.session_state["_uyari"] = uyari
    if yenile:
        st.rerun()
    st.toast(mesaj, icon="✅")
    return sonuc


def metrik(kap, etiket: str, deger, alt: str | None = None) -> None:
    """st.metric + altında gri açıklama (delta oku olmadan; eski sürümlerle uyumlu)."""
    kap.metric(etiket, deger)
    if alt:
        kap.caption(alt)


def tutar_girisi(etiket: str, *, key: str, deger=0, yardim: str | None = None,
                 kalici: bool = False, gizli_etiket: bool = False) -> Decimal:
    """TL tutarı girişi; Decimal olarak 2 haneye yuvarlanmış döner.

    Metin kutusudur: "10000" yazılıp kutudan çıkılınca "10.000,00" olarak gösterilir
    (st.number_input binlik ayıracı gösteremiyor). Türkçe yazım kabul edilir
    (utils.para.tutar_coz); hatalı yazımda kutunun altında uyarı çıkar ve 0 döner,
    böylece kayıt düğmeleri (hazir=tutar > 0) kaydı engeller.
    Biçimlendirme widget çizilmeden ÖNCE yapılır; bu yüzden form içinde de çalışır.
    `deger` yalnızca ilk açılışta kullanılır (kalici parametresi geriye uyumluluk için).
    """
    mevcut = st.session_state.get(key)
    if mevcut is None or not isinstance(mevcut, str):
        # ilk açılış ya da eski sürümden oturumda kalmış sayı
        baslangic = yuvarla(deger if mevcut is None else mevcut)
        st.session_state[key] = tl_metin(baslangic) if baslangic else ""
    else:
        try:
            d = tutar_coz(mevcut)
        except ValueError:
            pass
        else:
            bicimli = tl_metin(d) if d else ""
            if bicimli != mevcut:
                st.session_state[key] = bicimli
    yazi = st.text_input(f"{etiket} (₺)", key=key, help=yardim, placeholder="0,00",
                         label_visibility="collapsed" if gizli_etiket else "visible")
    try:
        return tutar_coz(yazi)
    except ValueError as e:
        st.error(f"{etiket}: {e}")
        hatali_tutarlar().add(etiket)
        return yuvarla(0)


_HATALI_TUTAR = "_hatali_tutarlar"


def hatali_tutarlar() -> set[str]:
    """Bu çalıştırmada hatalı yazılmış tutar kutularının etiketleri (stil_yukle sıfırlar).

    Hatalı kutu 0 döndüğü için kayıt yolları (kaydet, kayit_dugmesi, sepete ekle)
    bu küme boş değilse kaydetmez; form içinde 0 tutarla sessiz kayıt olmasın.
    """
    return st.session_state.setdefault(_HATALI_TUTAR, set())


def tutar_hatasi_var() -> bool:
    if hatali_tutarlar():
        st.error("Hatalı yazılmış tutar var (" + ", ".join(sorted(hatali_tutarlar()))
                 + "). Düzeltmeden kaydedilmez.")
        return True
    return False


def tutar_degeri(key: str, etiket: str) -> Decimal:
    """Kutu bu adımda çizilmese de tutarı session_state'ten okur (boşsa 0).

    Hatalı yazımda 0 döner ve kutu hatalı sayılır: kayıt düğmesi pasif kalır.
    """
    v = st.session_state.get(key)
    try:
        return tutar_coz(v) if isinstance(v, str) else yuvarla(v or 0)
    except ValueError:
        hatali_tutarlar().add(etiket)
        return yuvarla(0)


def adet_girisi(etiket: str, *, key: str, deger: int = 0, en_az: int = 0,
                yardim: str | None = None, kalici: bool = False) -> int:
    if kalici:
        st.session_state.setdefault(key, int(deger))
        return int(st.number_input(etiket, min_value=en_az, step=1, format="%d", key=key,
                                   help=yardim))
    return int(st.number_input(etiket, min_value=en_az, value=int(deger), step=1,
                               format="%d", key=key, help=yardim))


_STIL = """
<style>
/* Telefonda daha az boşluk: önemli düğmeler ilk ekrana sığsın */
@media (max-width: 640px) {
  .block-container, [data-testid="stMainBlockContainer"] {
    padding-top: 3.2rem !important; padding-left: .8rem !important; padding-right: .8rem !important;
  }
  h1 { font-size: 1.55rem !important; padding-bottom: .25rem !important; }
  [data-testid="stMetricValue"] { font-size: 1.35rem !important; }
}
/* "?" yardım simgesi: parmakla rahat basılsın (simge biraz büyük, dokunma alanı geniş) */
[data-testid="stTooltipIcon"] button[aria-label^="Help"] { position: relative; }
@media (pointer: coarse) {
  [data-testid="stTooltipIcon"] button[aria-label^="Help"] svg { width: 20px !important; height: 20px !important; }
  [data-testid="stTooltipIcon"] button[aria-label^="Help"]::after {
    content: ""; position: absolute; inset: -14px -10px -8px -24px;
  }
}
/* Toplam + Kaydet çubuğu ekranın altına yapışır */
/* (Streamlit 1.5x+ kabı stLayoutWrapper içine sarar: yapışma sarmalayıcıda olmalı) */
[class*="st-key-alt_cubuk"]:not([data-testid="stLayoutWrapper"] > *),
[data-testid="stLayoutWrapper"]:has(> [class*="st-key-alt_cubuk"]) {
  position: sticky; bottom: 0; z-index: 50;
  background: var(--background-color, #ffffff);
  border-top: 1px solid #e6dccf; padding: .5rem 0 .6rem 0;
}
/* Fatura sepet kartları ve alt çubuk: telefonda sütunlar alt alta düşmesin */
[class*="st-key-skart_"] [data-testid="stHorizontalBlock"],
[class*="st-key-yurenk_"] [data-testid="stHorizontalBlock"],
[class*="st-key-renksec_"] [data-testid="stHorizontalBlock"],
[class*="st-key-carikart_"] [data-testid="stHorizontalBlock"],
[class*="st-key-alt_cubuk"] [data-testid="stHorizontalBlock"] {
  flex-wrap: nowrap !important; gap: .5rem !important;
}
[class*="st-key-skart_"] [data-testid="stColumn"],
[class*="st-key-yurenk_"] [data-testid="stColumn"],
[class*="st-key-renksec_"] [data-testid="stColumn"],
[class*="st-key-carikart_"] [data-testid="stColumn"],
[class*="st-key-alt_cubuk"] [data-testid="stColumn"] { min-width: 0 !important; }
[class*="st-key-yurenk_"] .stButton button { padding-left: 0 !important; padding-right: 0 !important;
  width: 100%; }
[class*="st-key-skart_"] button[kind="secondary"],
[class*="st-key-cari_kaldir_"] button { color: #c0392b; }
/* Satış/alış özet kutusu */
[class*="st-key-ozet_"] { background: #faf6f0; }
/* Fatura türü 2×2: Satış / Alış, altında Satış iade / Alış iade */
.st-key-fatura_tur [role="radiogroup"] { display: grid !important;
  grid-template-columns: 1fr 1fr; gap: .35rem; }
.st-key-fatura_tur [role="radiogroup"] > button { width: 100%; margin: 0 !important;
  border-radius: .5rem !important; border-width: 1px !important; }
.st-key-fatura_tur [role="radiogroup"] > button:not([aria-checked="true"]) {
  border: 1px solid rgba(49, 51, 63, .2) !important; }
.oz-s { display: flex; justify-content: space-between; padding: .1rem 0; }
.oz-son { border-top: 1px dashed #d9cbb7; margin-top: .3rem; padding: .4rem 0 .3rem 0; font-weight: 700; }
/* Ana sayfa hızlı düğmeleri: büyük dokunma alanı */
[class*="st-key-hizli"] button { min-height: 3.1rem; font-size: 1.05rem; }
</style>
"""


# Telefonda tutar kutularında rakam klavyesi açılsın (kutu metin kutusu olduğu için).
# Etiketi "(₺)" veya "(%)" ile biten girişlere inputmode="decimal" verilir; yeniden çizimlerde
# MutationObserver ile korunur. Yalnızca bir kez kurulur.
_RAKAM_KLAVYESI = """
<script>
(function () {
  if (window.__bkRakamKlavyesi) return;
  window.__bkRakamKlavyesi = true;
  function uygula() {
    document.querySelectorAll('input[aria-label$="(₺)"], input[aria-label$="(%)"]').forEach(function (el) {
      if (el.getAttribute("inputmode") !== "decimal") el.setAttribute("inputmode", "decimal");
    });
  }
  uygula();
  new MutationObserver(uygula).observe(document.body, {childList: true, subtree: true});
})();
</script>
"""


# Seçim kutuları (selectbox/multiselect) aynı zamanda arama kutusudur: telefonda dokununca
# klavye açılır ve seçimden sonra imleç kutuda kalır. Listeden bir seçenek seçilince kutudan
# çıkılır (blur): klavye kapanır, imleç kaybolur. Yazarak arama aynen çalışır.
_SECIM_KLAVYESI = """
<script>
(function () {
  if (window.__bkSecimKlavyesi) return;
  window.__bkSecimKlavyesi = true;
  function birak() {
    var el = document.activeElement;
    if (el && el.tagName === "INPUT" &&
        el.closest('[data-testid="stSelectbox"], [data-testid="stMultiSelect"]')) {
      el.blur();
    }
  }
  function sonra() { setTimeout(birak, 60); setTimeout(birak, 300); }
  document.addEventListener("click", function (e) {
    if (e.target.closest && e.target.closest('[role="option"]')) sonra();
  }, true);
  document.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && e.target.closest &&
        e.target.closest('[data-testid="stSelectbox"], [data-testid="stMultiSelect"]')) sonra();
  }, true);
})();
</script>
"""


# "?" yardım simgeleri: iPhone'da düğme dokunuşla odak almadığı için açıklama açılmıyor ya da
# hemen kapanıyordu. Dokununca odak elle verilir (Streamlit açıklamayı odaktayken açık tutar);
# yeniden ya da başka yere dokununca kapanır. Dokunma alanı stil_yukle'de büyütülür.
_YARDIM_DOKUNUSU = """
<script>
(function () {
  if (window.__bkYardim) return;
  window.__bkYardim = true;
  var SEC = '[data-testid="stTooltipIcon"] button[aria-label^="Help"]', dokunus = false;
  function dugme(el) { return el && el.closest ? el.closest(SEC) : null; }
  document.addEventListener("pointerdown", function (e) { dokunus = e.pointerType === "touch"; }, true);
  document.addEventListener("pointerup", function (e) {
    if (e.pointerType !== "touch") return;
    var hedef = dugme(e.target), acik = dugme(document.activeElement);
    if (acik && !(e.target.closest && e.target.closest('[data-testid="stTooltipContent"]'))) acik.blur();
    if (hedef && hedef !== acik) hedef.focus({ preventScroll: true });
  }, true);
  document.addEventListener("mousedown", function (e) {
    if (dokunus && dugme(e.target)) e.preventDefault();   // odak yerinde kalsın
  }, true);
})();
</script>
"""


# Telefonda "Ana Ekrana Ekle" ile uygulama gibi açılsın: simge, ad, manifest.
# Dosyalar static/ klasöründen sunulur (config.toml: server.enableStaticServing).
# Streamlit Cloud uygulamayı aynı alan adındaki bir çerçevede çalıştırdığı için etiketler
# hem uygulama belgesine hem (erişilebiliyorsa) en üst belgeye eklenir; telefon
# simgeyi ve adı en üst belgeden okur. Yalnızca bir kez kurulur.
_UYGULAMA_KIMLIGI = """
<script>
(function () {
  if (window.__bkUygulama) return;
  window.__bkUygulama = true;
  var kok = new URL("app/static/", document.baseURI).href;
  var etiketler = [
    ["link", "rel", "apple-touch-icon", "href", kok + "apple-touch-icon.png?v=2"],
    ["link", "rel", "manifest", "href", kok + "manifest.webmanifest?v=2"],
    ["meta", "name", "apple-mobile-web-app-capable", "content", "yes"],
    ["meta", "name", "mobile-web-app-capable", "content", "yes"],
    ["meta", "name", "apple-mobile-web-app-title", "content", "B&K Home"],
    ["meta", "name", "application-name", "content", "B&K Home"],
    ["meta", "name", "apple-mobile-web-app-status-bar-style", "content", "default"],
    ["meta", "name", "theme-color", "content", "#FFFFFF"]
  ];
  var belgeler = [document];
  try {
    if (window.top !== window && window.top.document) belgeler.push(window.top.document);
  } catch (e) { /* farklı alan adı: yalnızca kendi belgemiz */ }
  belgeler.forEach(function (d) {
    etiketler.forEach(function (t) {
      var el = d.head.querySelector(t[0] + "[" + t[1] + '="' + t[2] + '"]');
      if (!el) { el = d.createElement(t[0]); el.setAttribute(t[1], t[2]); d.head.appendChild(el); }
      el.setAttribute(t[3], t[4]);
    });
  });
})();
</script>
"""


# Bir kutuya kaydırıp listesini açar (ör. müşteri seçilince "Ürün ekle"). Liste kaydırma
# sırasında açılırsa Streamlit hemen kapattığı için kaydırma durunca açılır; o arada kişi
# başka yere dokunduysa açılmaz.
_KUTUYA_GIT = """
<script>
(function () {
  var sec = ".st-key-__KEY__", dokundu = false, deneme = 0;
  function dokun(e) { if (e.isTrusted) dokundu = true; }
  function kaydiran(el) {
    for (var s = el.parentElement; s; s = s.parentElement) {
      if (s.scrollHeight > s.clientHeight + 5 &&
          /(auto|scroll)/.test(getComputedStyle(s).overflowY)) return s;
    }
    return null;
  }
  function ac(el) {
    document.removeEventListener("pointerdown", dokun, true);
    if (dokundu || !el.isConnected) return;
    // Kutunun ok düğmesi (metin alanına betikle dokunmak listeyi açmıyor)
    var ok = el.querySelector('button[aria-haspopup="listbox"]');
    if (ok && ok.getAttribute("aria-expanded") !== "true") ok.click();
  }
  function basla() {
    var el = document.querySelector(sec);
    if (!el) { if (deneme++ < 30) setTimeout(basla, 100); return; }
    document.addEventListener("pointerdown", dokun, true);
    var s = kaydiran(el);
    if (s) s.scrollBy({ top: el.getBoundingClientRect().top - s.getBoundingClientRect().top - 76,
                        behavior: "smooth" });
    var son = null, ayni = 0, tur = 0;
    var bekle = setInterval(function () {
      var y = el.getBoundingClientRect().top;
      ayni = y === son ? ayni + 1 : 0; son = y;
      if (ayni >= 4 || ++tur > 30) { clearInterval(bekle); ac(el); }
    }, 80);
  }
  setTimeout(basla, 150);
})();
</script>
"""


def kutuya_git(key: str) -> None:
    """Ekranı `key` anahtarlı seçim kutusuna kaydırır ve listesini açar."""
    st.html(_KUTUYA_GIT.replace("__KEY__", key), unsafe_allow_javascript=True)


def stil_yukle() -> None:
    st.session_state[_HATALI_TUTAR] = set()     # her çalıştırmanın başında
    st.markdown(_STIL, unsafe_allow_html=True)
    st.html(_RAKAM_KLAVYESI, unsafe_allow_javascript=True)
    st.html(_SECIM_KLAVYESI, unsafe_allow_javascript=True)
    st.html(_YARDIM_DOKUNUSU, unsafe_allow_javascript=True)
    st.html(_UYGULAMA_KIMLIGI, unsafe_allow_javascript=True)


# ---------------------------------------------------------------------------
# Kalıcı form durumu (adımlı satış vb.)
# ---------------------------------------------------------------------------
KALICI_ONEKLER = ("sat_",)


def kalici_durumu_koru() -> None:
    """Ekranda o an çizilmeyen widget'ların değerlerini korur.

    Streamlit, bir çalıştırmada çizilmeyen widget'ın değerini siler. Satış adımları
    arasında geri dönünce girilen değerler kaybolmasın diye app.py her çalıştırmada
    bu önekli anahtarları yeniden atar.
    """
    for k in list(st.session_state.keys()):
        if isinstance(k, str) and k.startswith(KALICI_ONEKLER):
            st.session_state[k] = st.session_state[k]


def kalici_temizle(*onekler: str) -> None:
    for k in list(st.session_state.keys()):
        if isinstance(k, str) and k.startswith(onekler):
            del st.session_state[k]


def genis(fn, *args, **kw):
    """Tam genişlik öğe (düğme, popover, link) — telefonda kolay basılır; eski sürümlerle uyumlu."""
    try:
        return fn(*args, width="stretch", **kw)
    except TypeError:
        return fn(*args, use_container_width=True, **kw)


def genis_dugme(etiket: str, **kw) -> bool:
    return genis(st.button, etiket, **kw)


# ---------------------------------------------------------------------------
# Kayıt akışı: "Kaydediliyor…", işlem numaralı sonuç, durum sorgulama
# ---------------------------------------------------------------------------
def _k(anahtar: str, ad: str) -> str:
    return f"_kayit_{ad}_{anahtar}"


def bekleyen_kimlik(anahtar: str, tur: str) -> str:
    """Bu form için kaydedilecek işlemin kimliği: kayıt başarıyla bitene kadar aynı kalır.
    Böylece kesintiden sonra tekrar basmak aynı kimlikle gider ve çift kayıt oluşmaz."""
    k = _k(anahtar, "kimlik")
    if not st.session_state.get(k, "").startswith(ONEKLER[tur] + "-"):
        st.session_state[k] = yeni_id(tur)
    return st.session_state[k]


def kayit_sonucu_goster(anahtar: str) -> None:
    """Son başarılı kaydın mesajını (işlem numarasıyla) kapatılana kadar gösterir."""
    mesaj = st.session_state.get(_k(anahtar, "sonuc"))
    if mesaj:
        c1, c2 = st.columns([5, 1], vertical_alignment="center")
        c1.success(mesaj, icon="✅")
        if c2.button("Tamam", key=_k(anahtar, "tamam")):
            st.session_state.pop(_k(anahtar, "sonuc"), None)
            st.rerun()


def kayit_dugmesi(anahtar: str, etiket: str, islem: Callable[[str | None], Any], *,
                  basari: Callable[[Any], str], tur: str | None = None,
                  hazir: bool = True, temizle: Callable[[], None] | None = None,
                  durum_sorgu: Callable[[str | None], str | None] | None = None,
                  form: bool = False, uyari: Callable[[Any], str | None] | None = None) -> None:
    """Kaydet düğmesi ve kaydın tüm durumları.

    - Basılınca düğme "Kaydediliyor…" olur ve devre dışı kalır (tekrar basılamaz).
    - tur verilirse işlem kimliği önceden üretilir ve `islem(kimlik)` ile gönderilir.
    - Başarıda işlem numaralı mesaj ekranda kalır (kayit_sonucu_goster), form temizlenir.
    - Bağlantı koparsa "İşlemin durumunu kontrol et" düğmesi aynı kimlikle sorgular.
    durum_sorgu(kimlik): kayıt yapılmışsa sonuç mesajı, değilse None döner.
    """
    gonder = _k(anahtar, "gonder")
    belirsiz = _k(anahtar, "belirsiz")
    hata = _k(anahtar, "hata")
    kimlik = bekleyen_kimlik(anahtar, tur) if tur else None

    def _sorgu(k):
        if durum_sorgu is not None:
            return durum_sorgu(k)
        i = islem_durumu(repo(), k) if k else None
        return f"Kayıt bulundu: {k}" if i else None

    if st.session_state.get(hata):
        st.error(st.session_state.pop(hata))
    if st.session_state.get(belirsiz):
        st.warning("Bağlantı koptu; son kaydın yapılıp yapılmadığı doğrulanamadı. "
                   + (f"İşlem numarası: **{kimlik}**. " if kimlik else "")
                   + "Tekrar kaydetmeden önce durumu kontrol edin.", icon="⚠️")
        if st.button("İşlemin durumunu kontrol et", key=_k(anahtar, "sorgu"), type="secondary"):
            try:
                mesaj = _sorgu(kimlik)
            except RepoHatasi as e:
                st.error(f"Durum sorgulanamadı: {e}")
            else:
                st.session_state.pop(belirsiz, None)
                if mesaj:
                    st.session_state[_k(anahtar, "sonuc")] = mesaj
                    st.session_state.pop(_k(anahtar, "kimlik"), None)
                    if temizle:
                        temizle()
                else:
                    st.session_state[hata] = ("Kayıt yapılmamış. Bilgileri kontrol edip tekrar "
                                              "kaydedebilirsiniz (aynı işlem numarasıyla gider, "
                                              "çift kayıt oluşmaz).")
                st.rerun()

    if hatali_tutarlar():
        tutar_hatasi_var()                  # düğme pasif; nedenini göster
        st.session_state.pop(gonder, None)  # (formda) hatalı tutarla gönderim başlamaz
    calisiyor = bool(st.session_state.get(gonder))
    dugme = st.form_submit_button if form else st.button
    ek = {} if form else {"key": _k(anahtar, "dugme")}
    try:
        dugme("Kaydediliyor…" if calisiyor else etiket, type="primary",
              disabled=calisiyor or not hazir or bool(hatali_tutarlar()), width="stretch",
              on_click=lambda: st.session_state.__setitem__(gonder, True), **ek)
    except TypeError:  # eski sürüm: width yok
        dugme("Kaydediliyor…" if calisiyor else etiket, type="primary",
              disabled=calisiyor or not hazir or bool(hatali_tutarlar()), use_container_width=True,
              on_click=lambda: st.session_state.__setitem__(gonder, True), **ek)
    if not calisiyor:
        return

    st.session_state.pop(gonder, None)  # tek sefer: tekrar çalıştırmada yeniden gönderilmez
    try:
        with st.spinner("Kaydediliyor…"):
            sonuc = islem(kimlik)
    except BelirsizKayitHatasi:
        st.session_state[belirsiz] = True
        st.rerun()
    except (IsKuraliHatasi, RepoHatasi) as e:
        st.session_state[hata] = str(e)
        st.rerun()
    except Exception:
        _log.exception("Beklenmeyen hata (%s)", anahtar)
        st.session_state[belirsiz] = True
        st.rerun()
    mesaj = basari(sonuc)
    st.session_state[_k(anahtar, "sonuc")] = mesaj
    st.session_state["_bildirim"] = mesaj
    ek_uyari = uyari(sonuc) if uyari else None
    if ek_uyari:
        st.session_state["_uyari"] = ek_uyari
    st.session_state.pop(_k(anahtar, "kimlik"), None)
    if temizle:
        temizle()
    st.rerun()


# ---------------------------------------------------------------------------
# Tablolarda satıra dokununca işlemi silme (iptal + ters kayıt; kayıt tablodan silinmez)
# ---------------------------------------------------------------------------
_TABLO_SURUM = "_tablo_surum"


def tablo_anahtari(ad: str) -> str:
    """Satır seçimli tablo anahtarı. Bir işlem silinince sürüm artar ve tüm seçimler
    temizlenir; böylece silinen satırın yerine kayan başka bir satır seçili kalmaz."""
    return f"{ad}_{st.session_state.get(_TABLO_SURUM, 0)}"


def secili_satir(olay) -> int | None:
    """st.dataframe(on_select=...) olayından seçili satırın sırası (satır ya da hücre)."""
    secim = getattr(olay, "selection", None)
    if secim is None:
        return None
    if secim.rows:
        return secim.rows[0]
    hucreler = getattr(secim, "cells", None)
    return hucreler[0][0] if hucreler else None


def secili_satirlar(olay) -> list[int]:
    """st.dataframe(on_select=...) olayından seçili satırların sıraları (tekrarsız)."""
    secim = getattr(olay, "selection", None)
    if secim is None:
        return []
    sira = list(secim.rows or [])
    sira += [h[0] for h in (getattr(secim, "cells", None) or [])]
    return list(dict.fromkeys(sira))


def secimi_temizle() -> None:
    """Tüm tablolardaki satır seçimlerini temizler (tablo anahtarlarının sürümü artar)."""
    st.session_state[_TABLO_SURUM] = st.session_state.get(_TABLO_SURUM, 0) + 1


def secimli_tablo(df, ad: str, *, tek: bool = False, **kw) -> list[int]:
    """Satır başında kutucuklu tablo; seçili satırların sıralarını döner."""
    veri = getattr(df, "data", df)  # pandas Styler da olabilir
    olay = st.dataframe(df, hide_index=True, on_select="rerun",
                        selection_mode="single-row" if tek else "multi-row",
                        key=f"tablo_{tablo_anahtari(ad)}", **kw)
    return [n for n in secili_satirlar(olay) if 0 <= n < len(veri)]


@contextmanager
def islem_kutusu(ad: str, baslik: str):
    """Seçili satırlar için tablonun altında çerçeveli işlem kutusu.

    İçine işlem düğmeleri yazılır; en altta "Seçimi kaldır" düğmesi eklenir.
    """
    with st.container(border=True, key=f"islem_kutusu_{tablo_anahtari(ad)}"):
        st.markdown(f"☑️ {baslik} — ne yapılsın?")
        yield
        if st.button("✖ Seçimi kaldır", key=f"sec_kaldir_{tablo_anahtari(ad)}", width="stretch"):
            secimi_temizle()
            st.rerun()


def silinebilir_tablo(df, ad: str, islem_idleri: list[str], *, ek=None, **kw) -> list[int]:
    """Satır başında kutucuklu işlem tablosu. Kutucuk işaretlenince tablonun hemen
    altında işlem kutusu açılır: "🗑 Sil" (onay penceresi) veya "Seçimi kaldır".

    Silme = iptal + ters kayıt (kayıt tablodan silinmez). Seçili satırların
    sıralarını döner (fiş göstermek vb. için). Kimliği boş satırlar silinemez.
    """
    satirlar = secimli_tablo(df, ad, **kw)
    satirlar = [n for n in satirlar if n < len(islem_idleri)]
    idler = list(dict.fromkeys(str(islem_idleri[n]) for n in satirlar if islem_idleri[n]))
    if satirlar:
        with islem_kutusu(ad, f"**{len(satirlar)} satır seçildi**"):
            if st.button("🗑 Sil", type="primary", key=f"sil_ac_{tablo_anahtari(ad)}",
                         disabled=not idler, width="stretch"):
                _sil_penceresi(idler, ad)
            if not idler:
                st.caption("Seçilen satırlarda silinecek kayıt yok.")
            if ek is not None:
                ek(idler)  # sayfaya özel ek düğmeler (ör. Banka'da hesap ekstresi)
    return satirlar


def _sil_penceresi_govde(idler: list[str], ad: str) -> None:
    from core import schema
    from services import iptal
    from services.ortak import aktif_mi, metin

    R = repo()
    if not idler:
        st.info("Önce silmek istediğiniz satırın başındaki kutucuğu işaretleyin; "
                "tablonun altında açılan kutudan 🗑 Sil'e basın.")
        return
    silinecek, engelli = [], False
    for iid in idler:
        i = R.find(schema.ISLEMLER, iid)
        if i is None:
            continue
        tip_ad = schema.ISLEM_TIP_ADLARI.get(metin(i["tip"]), metin(i["tip"]))
        from utils.tarih import gosterim
        baslik = f"**{tip_ad}** · {tl_metin(yuvarla(i['toplam']))} ₺ · {gosterim(i['tarih'])}"
        if aktif_mi(i["iptal"]):
            st.markdown(f"{baslik} — zaten silinmiş")
            continue
        st.markdown(baslik)
        try:
            o = iptal.onizleme(R, iid)
        except IsKuraliHatasi as e:
            st.error(str(e))
            engelli = True
            continue
        for u in o.uyarilar:
            st.warning(u)
        if o.engel:
            st.error(o.engel)
            engelli = True
            continue
        silinecek.append((iid, tip_ad))
    if not silinecek:
        st.caption("Silinecek işlem yok.")
        return
    st.caption("Stok, kasa, cari ve taksit etkileri geri alınır. Kayıt tablodan silinmez, "
               "'iptal edildi' olarak işaretlenir ve listelerde görünmez.")
    if engelli:
        st.caption("Engelli olanlar atlanır; yalnızca yukarıda hatasız görünenler silinir.")
    sebep = st.text_input("Sebep", key=f"sil_sebep_{ad}", placeholder="İsteğe bağlı")
    c1, c2 = st.columns(2)
    if c1.button(f"Evet, sil ({len(silinecek)})", type="primary", key=f"sil_evet_{ad}"):
        tamam, hatalar = [], []
        for iid, tip_ad in silinecek:
            try:
                iptal.iptal_et(R, kullanici(), iid, sebep)
                tamam.append(tip_ad)
            except (IsKuraliHatasi, RepoHatasi) as e:
                hatalar.append(f"{tip_ad}: {e}")
        secimi_temizle()
        if tamam:
            st.session_state["_bildirim"] = (f"{len(tamam)} işlem silindi: " + ", ".join(tamam))
        if hatalar:
            st.session_state["_uyari"] = "Silinemeyenler: " + "; ".join(hatalar)
        st.rerun()
    if c2.button("Vazgeç", key=f"sil_vazgec_{ad}"):
        st.rerun()


try:
    _sil_penceresi = st.dialog("🗑 İşlemi sil")(_sil_penceresi_govde)
except AttributeError:  # eski sürüm: st.dialog yok
    def _sil_penceresi(idler, ad):
        with st.container(border=True):
            _sil_penceresi_govde(idler, ad)


def takvim(key: str, *, gun: int = 30, tum_gecmis: bool = False):
    """📅 düğmesiyle tarih aralığı seçimi (ayrı Başlangıç/Bitiş kutusu yerine).

    Düğmenin yanında seçili aralık yazar. Dönüş (başlangıç, bitiş); "Tüm geçmiş"
    açıksa (None, None). Yalnızca başlangıç seçiliyken bitiş bugündür.
    """
    from datetime import timedelta

    from utils.tarih import bugun, gosterim

    g = bugun()
    with st.container(horizontal=True, vertical_alignment="center", key=f"takvim_satir_{key}"):
        with st.popover("📅", help="Tarih aralığı", key=f"{key}_takvim"):
            tum = st.toggle("Tüm geçmiş", value=tum_gecmis, key=f"{key}_tum")
            secim = st.date_input("Tarih aralığı", value=(g - timedelta(days=gun), g),
                                  format="DD.MM.YYYY", key=f"{key}_aralik", disabled=tum)
            st.caption("Tüm geçmişi kapatıp önce başlangıç, sonra bitiş gününe dokunun.")
        if tum:
            st.caption("📅 Tüm geçmiş")
            return None, None
        secim = tuple(secim) if isinstance(secim, (tuple, list)) else (secim,)
        bas = secim[0] if secim else g - timedelta(days=gun)
        bit = secim[1] if len(secim) > 1 else g
        st.caption(f"📅 {gosterim(bas)} – {gosterim(bit)}")
        return bas, bit


# ---------------------------------------------------------------------------
# PDF'i WhatsApp'tan gönderme (paylaş menüsü)
# ---------------------------------------------------------------------------
_PAYLAS_JS = """
<div class="bk-paylas"><button id="__ID__" type="button">__ETIKET__</button></div>
<style>
.bk-paylas button{width:100%;padding:.7rem 1rem;border-radius:.5rem;border:0;cursor:pointer;
 background:#25D366;color:#fff;font-size:1rem;font-weight:600}
</style>
<script>
(function () {
  var b = document.getElementById("__ID__");
  if (!b || b.dataset.hazir) return;
  b.dataset.hazir = "1";
  var veri = "__VERI__", ad = "__AD__", wa = "__WA__";
  function dosya(W) {
    var ham = atob(veri), dizi = new Uint8Array(ham.length);
    for (var k = 0; k < ham.length; k++) dizi[k] = ham.charCodeAt(k);
    return new W.File([dizi], ad, {type: "application/pdf"});
  }
  function indir() {
    var a = document.createElement("a");
    a.href = "data:application/pdf;base64," + veri; a.download = ad;
    document.body.appendChild(a); a.click(); a.remove();
  }
  b.addEventListener("click", function () {
    var pencereler = [window];
    try { if (window.top !== window && window.top.navigator) pencereler.unshift(window.top); }
    catch (e) { /* farklı alan adı */ }
    for (var n = 0; n < pencereler.length; n++) {
      var W = pencereler[n], f;
      try { f = dosya(W); } catch (e) { continue; }
      if (W.navigator.canShare && W.navigator.canShare({files: [f]})) {
        W.navigator.share({files: [f], title: ad}).catch(function (h) {
          if (h && h.name !== "AbortError") { indir(); if (wa) window.open(wa, "_blank"); }
        });
        return;
      }
    }
    // Paylaşım desteklenmiyor (ör. bilgisayar): PDF iner, WhatsApp açılır, dosya eklenir.
    indir();
    if (wa) window.open(wa, "_blank");
  });
})();
</script>
"""


def pdf_paylas(pdf: bytes, ad: str, key: str, *, telefon: str = "",
               etiket: str = "📲 PDF'i WhatsApp'tan gönder") -> None:
    """WhatsApp'tan PDF gönderme düğmesi + "⬇ PDF indir".

    Telefonun paylaş menüsünü PDF dosyasıyla açar (WhatsApp seçilir). Desteklemeyen
    tarayıcıda PDF iner ve WhatsApp (carinin numarası varsa onun sohbeti) açılır.
    Hiçbir mesaj otomatik gönderilmez."""
    import base64

    from utils.telefon import uluslararasi

    try:
        numara = uluslararasi(telefon) if telefon else ""
    except ValueError:
        numara = ""
    wa = f"https://wa.me/{numara}" if numara else "https://wa.me/"
    guvenli = "".join(ch if ch.isascii() and ch.isalnum() else "-" for ch in key)
    st.html(_PAYLAS_JS.replace("__ID__", f"bk-paylas-{guvenli}")
            .replace("__ETIKET__", html.escape(etiket))
            .replace("__VERI__", base64.b64encode(pdf).decode("ascii"))
            .replace("__AD__", ad).replace("__WA__", wa),
            unsafe_allow_javascript=True)
    try:
        st.download_button("⬇ PDF indir", data=pdf, file_name=ad, mime="application/pdf",
                           key=f"{key}_indir", width="stretch")
    except TypeError:  # eski sürüm: width yok
        st.download_button("⬇ PDF indir", data=pdf, file_name=ad, mime="application/pdf",
                           key=f"{key}_indir", use_container_width=True)


def fis_goster(d, i, anahtar: str) -> None:
    """İşlemin sade fişi (yazdırılabilir HTML) + PDF'i WhatsApp'tan gönder / indir."""
    import streamlit.components.v1 as components

    from services import dokum, fis_pdf
    fis = dokum.fis_html(d, i)
    yukseklik = 300 + 50 * len(i.urunler) + (40 if i.indirim else 0)
    components.html(fis, height=min(yukseklik, 800), scrolling=True)
    pdf_paylas(fis_pdf.fis_pdf(d, i), fis_pdf.fis_pdf_adi(d, i), anahtar, telefon=d.telefon)
