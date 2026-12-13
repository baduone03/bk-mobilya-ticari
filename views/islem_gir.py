"""İşlem Gir: fatura (satış / alış), tahsilat, gider, ödeme, devir.

Telefonda hızlı kullanım için sekmeler yerine işlem seçici kullanılır; yalnızca seçilen
işlemin ekranı çizilir. Satış iki sayfadır: müşteri + ürünler + açık hesap (kaydet) →
satış özeti ve PDF fişi WhatsApp'tan paylaşma. `sat_` önekli değerler sayfalar arasında
korunur (views.ortak.kalici_durumu_koru).
"""
from datetime import timedelta
from decimal import Decimal

import pandas as pd
import streamlit as st

from core import schema
from services import (
    alis,
    ayarlar,
    cari,
    devir,
    dokum,
    fis_pdf,
    gider,
    kasa,
    satis,
    stok,
    tahsilat,
    taksit,
)
from services import kart as kart_srv
from services import odeme as odeme_srv
from services.ortak import IsKuraliHatasi, aktif_mi, islem_durumu, satirlari_coz
from utils.para import tl
from utils.tarih import bugun, gosterim
from utils.telefon import uluslararasi
from views.ortak import (
    adet_girisi,
    bekleyen_bildirimi_goster,
    genis_dugme,
    kalici_temizle,
    kayit_dugmesi,
    kayit_sonucu_goster,
    kullanici,
    metrik,
    repo,
    silinebilir_tablo,
    tutar_girisi,
    tutar_hatasi_var,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

HESAP_AD = {"NAKIT": "Nakit", "BANKA": "Banka", "POS": "POS"}
# Kredi Kartları ekranı kullanıcı isteğiyle kaldırıldı: kartla ödeme seçeneği sunulmaz
# (kart borcu ödenecek ekran yok). Eski kart kayıtları servislerde aynen durur.
KARTLAR: dict = {}
CIKIS_AD = {**HESAP_AD, **{kid: k.etiket for kid, k in KARTLAR.items()}}
AYAR = ayarlar.oku(R)
EKSI_STOK_IZNI = AYAR.eksi_stok_izni

ISLEMLER = ["📄 Fatura", "💵 Tahsilat", "🧾 Gider", "📤 Ödeme", "📒 Devir"]
FATURA_TURLERI = ["Satış", "Alış"]

st.title("➕ İşlem Gir")
if st.session_state.get("islem_secim") not in (*ISLEMLER, None):
    st.session_state["islem_secim"] = ISLEMLER[0]
st.session_state.setdefault("islem_secim", ISLEMLER[0])
secim = st.segmented_control("İşlem", ISLEMLER, key="islem_secim", label_visibility="collapsed")
if secim is None:  # seçili olana tekrar basınca boşalmasın
    secim = st.session_state.get("_son_islem", ISLEMLER[0])
st.session_state["_son_islem"] = secim

aktif_varyantlar = stok.varyant_listesi(R, sadece_aktif=True)
cariler = cari.cari_listesi(R)
musteriler = [c for c in cariler if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id)]
tedarikciler = [c for c in cariler if c.tip == "TEDARIKCI"]
cari_etiket = {c.cari_id: c.ad for c in cariler}


def surum(ad: str) -> int:
    """Form girişlerinin anahtar eki: kayıttan sonra artırılarak girişler boşaltılır."""
    return st.session_state.get(f"_surum_{ad}", 0)


def surum_artir(ad: str) -> None:
    st.session_state[f"_surum_{ad}"] = surum(ad) + 1


def alt_cubuk(ad: str):
    """Telefonda ekranın altına yapışan toplam/kaydet çubuğu (CSS: app.py)."""
    try:
        return st.container(key=f"alt_cubuk_{ad}")
    except TypeError:
        return st.container()


AKTAR = schema.CARI_AKTARIM
AKTAR_AD = "🔁 Cariye aktar"


def aktarim_secimi(key: str, *, giris: bool, tutar=Decimal(0), haric: str | None = None) -> str | None:
    """"Cariye aktar" seçilince karşı cari seçimi ve bakiyeye etkisi. Seçilen cari_id döner.

    giris=True: para bize gelecekti, doğrudan karşı cariye gitti (karşı cariye borç).
    giris=False: ödemeyi karşı cari bizim yerimize yaptı (karşı cariye alacak).
    """
    hmap = {c.cari_id: c for c in sorted(
        (c for c in cariler if c.cari_id != haric and not cari.sabit_mi(c.cari_id)),
        key=lambda c: (c.tip != "TEDARIKCI", c.ad.casefold()))}
    if not hmap:
        st.info("Aktarılacak başka cari yok. Önce Cariler ekranından cari ekleyin.")
        return None
    kid = st.selectbox(
        "Paranın aktarıldığı cari *" if giris else "Ödemeyi yapan / hesabına yazılacak cari *",
        list(hmap), index=None, key=key, placeholder="Tedarikçi veya cari seçin…",
        format_func=lambda i: f"{hmap[i].etiket} — {'Tedarikçi' if hmap[i].tip == 'TEDARIKCI' else 'Müşteri'}")
    if kid:
        tutar = tutar or Decimal(0)
        b = cari.bakiye(R, kid)
        yeni = b + tutar if giris else b - tutar
        st.caption(f"{hmap[kid].ad}: {dokum.bakiye_metni(b, hmap[kid].tip)} → aktarımdan sonra "
                   f"**{dokum.bakiye_metni(yeni, hmap[kid].tip)}**")
    return kid


def yer_metni(hesap: str, karsi: str | None) -> str:
    """Başarı mesajında paranın nereden/nereye gittiği."""
    if hesap == AKTAR:
        return f"→ {cari_etiket.get(karsi, '')} hesabına aktarıldı"
    return f"({CIKIS_AD.get(hesap) or HESAP_AD.get(hesap, hesap)})"


def cikis_hesabi_sec(etiket: str, key: str, tutar, *, aktarim_key: str | None = None,
                     haric: str | None = None) -> tuple[str, bool, str | None]:
    """Nakit/Banka/POS, kredi kartı veya "Cariye aktar" seçimi.

    (hesap, kayda engel var mı, karşı cari) döner. Engel: kart limiti aşıldı ya da
    cariye aktarımda cari seçilmedi."""
    secenek = {**CIKIS_AD, **({AKTAR: AKTAR_AD} if aktarim_key else {})}
    yardim = []
    if KARTLAR:
        yardim.append("Kredi kartı: para kasadan çıkmaz; tutar kartın borcuna yazılır.")
    if aktarim_key:
        yardim.append("Cariye aktar: ödemeyi başka bir cari bizim yerimize yaptı; kasadan para "
                      "çıkmaz, o cariye borçlanırız (müşteriyse onun borcundan düşülür).")
    hesap = st.radio(etiket, list(secenek), format_func=secenek.get, horizontal=True, key=key,
                     help=" ".join(yardim) or None)
    if hesap == AKTAR:
        karsi = aktarim_secimi(aktarim_key, giris=False, tutar=tutar, haric=haric)
        return hesap, not karsi, karsi
    if hesap not in KARTLAR:
        return hesap, False, None
    k = KARTLAR[hesap]
    tutar = tutar or Decimal(0)
    st.caption(f"💳 **{k.ad}** · Limit {tl(k.limit)} · Borç {tl(k.borc)} · "
               f"Kalan limit **{tl(k.kalan_limit)}**"
               + (f" → bu işlemden sonra **{tl(k.kalan_limit - tutar)}**" if tutar > 0 else ""))
    uyari = kart_srv.limit_uyarisi(R, hesap, tutar) if tutar > 0 else None
    if uyari:
        st.error(uyari)
    return hesap, bool(uyari), None


# ---------------------------------------------------------------------------
# Sepet (satış ve alış satırları)
# ---------------------------------------------------------------------------
def sepet(anahtar: str, fiyat_alani: str, *, stok_uyarisi: bool) -> list[dict]:
    """Ürün satırlarını oturumda tutar; satır listesini döner."""
    skey = f"sepet_{anahtar}"
    satirlar: list[dict] = st.session_state.setdefault(skey, [])
    vmap = {v.varyant_id: v for v in aktif_varyantlar}
    if not vmap:
        st.info("Aktif ürün yok. Önce Stok ekranından ürün ve varyant ekleyin.")
        return []

    vid = st.selectbox("Ürün ekle", list(vmap), index=None, key=f"{skey}_varyant",
                       placeholder="Ürün – Renk – Ebat seçin…",
                       format_func=lambda i: vmap[i].etiket)
    if vid:
        v = vmap[vid]
        with st.form(f"{skey}_ekle_{vid}", clear_on_submit=True, border=False):
            c1, c2 = st.columns(2)
            with c1:
                adet = adet_girisi("Adet", key=f"{skey}_adet_{vid}", deger=1, en_az=1)
            with c2:
                fiyat = tutar_girisi("Birim fiyat", key=f"{skey}_fiyat_{vid}",
                                     deger=getattr(v, fiyat_alani))
            try:
                ekle = st.form_submit_button("➕ Sepete ekle", width="stretch")
            except TypeError:
                ekle = st.form_submit_button("➕ Sepete ekle", use_container_width=True)
            if ekle and not tutar_hatasi_var():
                satirlar.append({"varyant_id": vid, "adet": adet, "birim_fiyat": str(fiyat)})
                st.session_state.pop(f"{skey}_varyant", None)
                st.rerun()

    if not satirlar:
        st.caption("Sepet boş.")
        return []

    istenen: dict[str, int] = {}
    for s in satirlar:
        istenen[s["varyant_id"]] = istenen.get(s["varyant_id"], 0) + int(s["adet"])
    for i, s in enumerate(satirlar):
        v = vmap.get(s["varyant_id"])
        ad = v.etiket if v else "(pasif/bulunamadı)"
        with st.container(border=True):
            c1, c2 = st.columns([5, 1], vertical_alignment="center")
            c1.markdown(f"**{ad}**  \n{s['adet']} × {tl(s['birim_fiyat'])} = "
                        f"**{tl(Decimal(s['birim_fiyat']) * int(s['adet']))}**")
            if c2.button("🗑", key=f"{skey}_sil_{i}", help="Satırı çıkar"):
                satirlar.pop(i)
                st.rerun()
        if stok_uyarisi and v and istenen[s["varyant_id"]] > v.stok and not EKSI_STOK_IZNI:
            ad_kisa = " ".join(p for p in (v.urun_ad, v.renk, v.ebat) if p)
            st.warning(f"Yetersiz stok: {ad_kisa} için stokta {v.stok} adet var.")
    return satirlar


def ara_toplam(satirlar: list[dict]):
    try:
        return satis.ozet_hesapla(satirlari_coz(satirlar, fiyat_sifir_olabilir=True), 0).ara_toplam
    except IsKuraliHatasi:
        return None


# ---------------------------------------------------------------------------
# SATIŞ — 2 sayfa: (müşteri + ürünler + açık hesap, kaydet) → satış özeti + PDF paylaş
# ---------------------------------------------------------------------------
SATIS_SEKLI = "Açık hesap (veresiye)"
SATIS_OZET = "satis_ozet"   # kaydedilen satış: {"cari": …, "islem": …} (sat_ öneki DEĞİL)


def satis_temizle() -> None:
    st.session_state["sepet_satis"] = []
    kalici_temizle("sat_")


def yeni_satis() -> None:
    st.session_state.pop(SATIS_OZET, None)
    st.session_state.pop("_kayit_sonuc_satis", None)   # views.ortak._k("satis", "sonuc")


def satis_ekrani() -> None:
    ozet = st.session_state.get(SATIS_OZET)
    if ozet:
        satis_ozeti_sayfasi(ozet["cari"], ozet["islem"])
        return
    kayit_sonucu_goster("satis")
    mmap = {c.cari_id: c for c in musteriler}

    # 1) Önce müşteri
    st.session_state.setdefault("sat_musteri", None)
    musteri = st.selectbox("Müşteri *", list(mmap), index=None, key="sat_musteri",
                           placeholder="Müşteri seçin…",
                           format_func=lambda i: mmap[i].etiket if i in mmap else str(i))
    if not mmap:
        st.info("Önce Cariler ekranından müşteri ekleyin.")
    if musteri not in mmap:
        st.caption("Satış için önce müşteriyi seçin; ardından ürünleri ekleyin.")
        return

    # 2) Aynı sayfada ne satılacağı ve ödeme şekli
    satirlar = sepet("satis", "satis_fiyat", stok_uyarisi=True)
    toplam = None
    if satirlar:
        indirim = tutar_girisi("İndirim", key="sat_indirim", kalici=True)
        ara = ara_toplam(satirlar)
        toplam = ara - indirim if ara is not None and indirim <= ara else None
        if toplam is None:
            st.error("İndirim ara toplamdan büyük olamaz.")
        st.radio("Ödeme şekli", [SATIS_SEKLI], key="sat_odeme_sekli", horizontal=True)
        if toplam is not None:
            st.markdown(f"Müşterinin hesabına borç yazılır: **{tl(toplam)}**")
        st.session_state.setdefault("sat_aciklama", "")
        st.text_input("Açıklama", key="sat_aciklama")

    g = st.session_state

    def kaydet_satis(kimlik):
        # Açık hesapta vade sorulmaz; kayıt için 30 gün sonrası yazılır (ekranda gösterilmez).
        return satis.acik_hesap_satis(R, K, satirlar=list(satirlar), cari_id=musteri,
                                      vade=bugun() + timedelta(days=30), indirim=indirim,
                                      aciklama=g.get("sat_aciklama", ""),
                                      eksi_stok_izni=EKSI_STOK_IZNI, islem_id=kimlik)

    def basari(iid):
        st.session_state[SATIS_OZET] = {"cari": musteri, "islem": iid}
        return f"Satış kaydedildi — İşlem no: {iid} — {tl(toplam)}"

    def sorgu(kimlik):
        i = islem_durumu(R, kimlik)
        if not i:
            return None
        st.session_state[SATIS_OZET] = {"cari": i["cari_id"], "islem": kimlik}
        return f"Satış kaydedilmiş: {kimlik} — {tl(i['toplam'])}"

    with alt_cubuk("satis"):
        st.markdown(f"**Toplam: {tl(toplam) if toplam is not None else '—'}**"
                    + (f" · {len(satirlar)} kalem · Açık hesap" if satirlar else ""))
        kayit_dugmesi("satis", "✔ Satışı kaydet", kaydet_satis, tur="SATIS",
                      hazir=bool(satirlar) and toplam is not None, basari=basari,
                      temizle=satis_temizle, durum_sorgu=sorgu)


def satis_ozeti_sayfasi(cari_id: str, islem_id: str) -> None:
    """Kaydedilen satışın özeti ve PDF fişini WhatsApp'tan paylaşma."""
    try:
        d, i = dokum.islem_ozeti(R, cari_id, islem_id)
    except IsKuraliHatasi as e:
        st.error(str(e))
        genis_dugme("➕ Yeni satış", key="satbtn_yeni", type="primary", on_click=yeni_satis)
        return
    st.success(f"Satış kaydedildi — İşlem no: {islem_id}", icon="✅")
    st.subheader("🧾 Satış özeti")
    st.markdown(f"**{d.cari_ad}** · {gosterim(i.tarih)} · Açık hesap (veresiye)")
    st.dataframe(pd.DataFrame([{
        "Ürün": u.urun, "Adet": u.adet, "Birim": tl(u.birim_fiyat), "Tutar": tl(u.tutar),
    } for u in i.urunler]), hide_index=True)
    st.markdown((f"Ara toplam {tl(i.ara_toplam)} · İndirim {tl(i.indirim)} · "
                 if i.indirim else "") + f"**Toplam {tl(i.toplam)}**")
    st.caption(f"Müşterinin hesabına borç yazıldı: {tl(i.toplam)}")
    if i.aciklama:
        st.caption(f"Açıklama: {i.aciklama}")

    pdf, ad = fis_pdf.fis_pdf(d, i), fis_pdf.fis_pdf_adi(d, i)
    tel = next((c.telefon for c in cariler if c.cari_id == cari_id), "")
    pdf_paylas(pdf, ad, telefon=tel)
    st.download_button("⬇ PDF indir", data=pdf, file_name=ad, mime="application/pdf",
                       key="satbtn_pdf", width="stretch")
    st.caption("Fiş bilgi amaçlıdır; fatura yerine geçmez.")
    genis_dugme("➕ Yeni satış", key="satbtn_yeni", type="primary", on_click=yeni_satis)


_PAYLAS_JS = """
<div class="bk-paylas"><button id="__ID__" type="button">📲 PDF'i WhatsApp'tan paylaş</button></div>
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


def pdf_paylas(pdf: bytes, ad: str, *, telefon: str = "") -> None:
    """Telefonun paylaş menüsünü PDF ile açar (WhatsApp seçilir). Desteklemeyen
    tarayıcıda PDF indirilir ve WhatsApp (müşterinin numarası varsa onun sohbeti) açılır."""
    import base64

    try:
        numara = uluslararasi(telefon) if telefon else ""
    except ValueError:
        numara = ""
    wa = f"https://wa.me/{numara}" if numara else "https://wa.me/"
    st.html(_PAYLAS_JS.replace("__ID__", f"bk-paylas-{abs(hash(ad)) % 10**8}")
            .replace("__VERI__", base64.b64encode(pdf).decode("ascii"))
            .replace("__AD__", ad).replace("__WA__", wa),
            unsafe_allow_javascript=True)


# ---------------------------------------------------------------------------
# TAHSİLAT
# ---------------------------------------------------------------------------
def tahsilat_ekrani() -> None:
    kayit_sonucu_goster("tahsilat")
    tmmap = {c.cari_id: c for c in musteriler}
    if not tmmap:
        st.info("Kayıtlı müşteri yok.")
        return
    v = surum("tahsilat")
    tcid = st.selectbox("Müşteri *", list(tmmap), index=None, key=f"tah_musteri_{v}",
                        placeholder="Müşteri seçin…", format_func=lambda i: tmmap[i].etiket)
    if not tcid:
        return
    # Taksitler ekranda gösterilmez; servis tutarı en eski vadeden otomatik dağıtır.
    b = cari.bakiye(R, tcid)
    metrik(st, "Cari bakiye", tl(abs(b)),
           "Bize borçlu" if b > 0 else ("Biz borçluyuz" if b < 0 else None))

    t_tutar = tutar_girisi("Tutar *", key=f"tah_tutar_{tcid}_{v}")
    if t_tutar > 0 and t_tutar > max(b, 0):
        fazla = t_tutar - max(b, 0)
        st.info(f"Tutar müşterinin borcundan {tl(fazla)} fazla; fark müşterinin hesabında "
                "kalır (biz müşteriye borçlu oluruz).")
    hesap_secenek = {**HESAP_AD, schema.CARI_AKTARIM: "🔁 Cariye aktar"}
    t_hesap = st.radio("Ödeme hesabı *", list(hesap_secenek), format_func=hesap_secenek.get,
                       horizontal=True, key=f"tah_hesap_{v}",
                       help="Cariye aktar: para kasaya girmeden başka bir cariye gitti "
                            "(ör. müşterinin ödemesi doğrudan tedarikçiye yapıldı). "
                            "Kasa değişmez; müşterinin borcu ve tedarikçiye borcumuz azalır.")
    hedef_id = None
    komisyon_orani, komisyon, oran_hatali, pos_taksit = 0, 0, False, 0
    if t_hesap == "POS":
        # Çekim şekli seçilir; oran Ayarlar > POS komisyon oranları'ndan gelir.
        oranlar = dict(AYAR.pos_secenekleri())
        pos_taksit = st.segmented_control(
            "Çekim şekli *", [*oranlar, 0], key=f"tah_pos_taksit_{v}", default=1,
            format_func=lambda n: ("Komisyonsuz" if n == 0 else
                                   f"{ayarlar.taksit_adi(n)} · {tahsilat.oran_metni(oranlar[n])}"),
            help="Seçilen çekim şeklinin komisyonu 'POS komisyonu' gideri olarak yazılır, "
                 "kalanı POS hesabına gelir olarak geçer. Müşterinin hesabından tutarın "
                 "tamamı düşer. Oranlar Ayarlar > Genel'den değiştirilir.")
        if pos_taksit is None:
            st.warning("Çekim şeklini seçin.")
            oran_hatali = True
            pos_taksit = 0
        komisyon_orani = oranlar.get(pos_taksit, 0)
        komisyon = tahsilat.komisyon_hesapla(t_tutar, komisyon_orani)
        if komisyon > 0:
            if komisyon >= t_tutar:
                st.error("Komisyon tahsilat tutarından küçük olmalı.")
                oran_hatali = True
            else:
                st.info(f"Kesinti ({ayarlar.taksit_adi(pos_taksit)} "
                        f"{tahsilat.oran_metni(komisyon_orani)}) **gider**: {tl(komisyon)}  \n"
                        f"POS'a geçen **gelir**: {tl(t_tutar - komisyon)}")
    if t_hesap == schema.CARI_AKTARIM:
        # Tedarikçiler önce; müşterinin kendisi ve Perakende Müşteri hariç.
        hmap = {c.cari_id: c for c in sorted(
            (c for c in cariler if c.cari_id != tcid and not cari.sabit_mi(c.cari_id)),
            key=lambda c: (c.tip != "TEDARIKCI", c.ad.casefold()))}
        if not hmap:
            st.info("Aktarılacak başka cari yok. Önce Cariler ekranından tedarikçi ekleyin.")
        else:
            hedef_id = st.selectbox(
                "Paranın aktarıldığı cari *", list(hmap), index=None, key=f"tah_hedef_{tcid}_{v}",
                placeholder="Tedarikçi veya cari seçin…",
                format_func=lambda i: f"{hmap[i].etiket} — {'Tedarikçi' if hmap[i].tip == 'TEDARIKCI' else 'Müşteri'}")
            if hedef_id:
                hb = cari.bakiye(R, hedef_id)
                if hmap[hedef_id].tip == "TEDARIKCI":
                    borcumuz = max(-hb, 0)
                    st.caption(f"{hmap[hedef_id].ad}: tedarikçiye borcumuz {tl(borcumuz)} → "
                               f"aktarımdan sonra {tl(max(borcumuz - t_tutar, 0))}")
                    if t_tutar > borcumuz:
                        st.info(f"Aktarım borçtan {tl(t_tutar - borcumuz)} fazla; "
                                "fark tedarikçinin bize borcu olarak görünür.")
                else:
                    st.caption(f"{hmap[hedef_id].ad} müşteridir: bu tutar onun hesabına "
                               "borç olarak yazılır.")
    t_aciklama = st.text_input("Açıklama", key=f"tah_aciklama_{v}")
    hedef_ad = cari_etiket.get(hedef_id, "") if hedef_id else ""
    with alt_cubuk("tahsilat"):
        kayit_dugmesi(
            "tahsilat", f"✔ Tahsilatı kaydet ({tl(t_tutar)})",
            lambda kimlik: tahsilat.tahsilat(R, K, cari_id=tcid, tutar=t_tutar, odeme_hesabi=t_hesap,
                                             aciklama=t_aciklama, hedef_cari_id=hedef_id,
                                             komisyon_orani=komisyon_orani,
                                             pos_taksit=pos_taksit, islem_id=kimlik),
            tur="TAHSILAT",
            hazir=(t_tutar > 0 and not oran_hatali
                   and (t_hesap != schema.CARI_AKTARIM or bool(hedef_id))),
            basari=lambda s: (f"Tahsilat kaydedildi — İşlem no: {s.islem_id} — {tmmap[tcid].ad} "
                              f"{tl(t_tutar)} "
                              + (f"→ {hedef_ad} hesabına aktarıldı" if t_hesap == schema.CARI_AKTARIM
                                 else f"({HESAP_AD[t_hesap]})")
                              + f", {s.taksit_sayisi} taksite işlendi."
                              + (f" POS komisyonu {tl(s.komisyon)} gider yazıldı."
                                 if s.komisyon > 0 else "")),
            temizle=lambda: surum_artir("tahsilat"))


# ---------------------------------------------------------------------------
# GİDER
# ---------------------------------------------------------------------------
def gider_ekrani() -> None:
    kayit_sonucu_goster("gider")
    v = surum("gider")
    kategori = st.selectbox("Kategori *", AYAR.gider_kategorileri, key=f"gid_kat_{v}",
                            help="Kategoriler Ayarlar ekranından düzenlenir.")
    tutar_g = tutar_girisi("Tutar *", key=f"gid_tutar_{v}")
    hesap_g, asim_g, karsi_g = cikis_hesabi_sec("Ödeme hesabı *", f"gid_hesap_{v}", tutar_g,
                                                aktarim_key=f"gid_aktar_{v}")
    aciklama_g = st.text_input("Açıklama", key=f"gid_aciklama_{v}")
    with alt_cubuk("gider"):
        kayit_dugmesi(
            "gider", f"✔ Gideri kaydet ({tl(tutar_g)})",
            lambda kimlik: gider.gider(R, K, kategori=kategori, tutar=tutar_g, odeme_hesabi=hesap_g,
                                       aciklama=aciklama_g, aktarim_cari_id=karsi_g,
                                       islem_id=kimlik),
            tur="GIDER", hazir=tutar_g > 0 and not asim_g,
            basari=lambda iid: (f"Gider kaydedildi — İşlem no: {iid} — {kategori} {tl(tutar_g)} "
                                f"{yer_metni(hesap_g, karsi_g)}"),
            temizle=lambda: surum_artir("gider"))

    son = [i for i in R.read(schema.ISLEMLER) if i["tip"] == "GIDER"][-5:]
    if son:
        st.caption("Son giderler")
        son = list(reversed(son))
        silinebilir_tablo(pd.DataFrame([{
            "Tarih": gosterim(i["tarih"]), "Kategori": i["gider_kategori"],
            "Tutar": tl(i["toplam"]), "Hesap": (AKTAR_AD if i["odeme_hesabi"] == AKTAR
                      else kart_srv.hesap_adi(R, i["odeme_hesabi"])),
            "Durum": f"İptal edildi ({i['iptal_ref']})" if aktif_mi(i["iptal"]) else "Geçerli",
            "Açıklama": i["aciklama"],
        } for i in son]), "son_giderler", [str(i["islem_id"]) for i in son])
        st.caption("İptal edilen (silinen) giderler kasaya ve raporlara yansımaz. Silmek için "
                   "satır başındaki kutucuğu işaretleyin; tablonun altında işlem kutusu açılır.")


# ---------------------------------------------------------------------------
# ALIŞ
# ---------------------------------------------------------------------------
def alis_ekrani() -> None:
    kayit_sonucu_goster("alis")
    if not tedarikciler:
        st.info("Alış için önce Cariler ekranından bir tedarikçi ekleyin.")
        return
    tmap = {c.cari_id: c for c in tedarikciler}
    v = surum("alis")
    tedarikci_id = st.selectbox("Tedarikçi *", list(tmap), index=None,
                                placeholder="Tedarikçi seçin…", key=f"alis_tedarikci_{v}",
                                format_func=lambda i: tmap[i].etiket)
    satirlar_a = sepet("alis", "alis_fiyat", stok_uyarisi=False)
    if not satirlar_a:
        return
    ara_a = ara_toplam(satirlar_a)
    odeme = st.radio("Ödeme", ["VERESIYE", "PESIN"], horizontal=True, key=f"alis_odeme_{v}",
                     format_func={"VERESIYE": "Veresiye (tedarikçiye borç)",
                                  "PESIN": "Peşin ödendi"}.get)
    hesap_a, asim_a, karsi_a = None, False, None
    if odeme == "PESIN":
        hesap_a, asim_a, karsi_a = cikis_hesabi_sec("Ödeme hesabı *", f"alis_hesap_{v}", ara_a,
                                                    aktarim_key=f"alis_aktar_{v}",
                                                    haric=tedarikci_id)
    aciklama_a = st.text_input("Açıklama", placeholder="ör. fatura no", key=f"alis_aciklama_{v}")
    st.caption("Kaydedilince varyantların alış fiyatı bu alıştaki birim fiyatla güncellenir.")

    def temizle():
        st.session_state["sepet_alis"] = []
        surum_artir("alis")

    with alt_cubuk("alis"):
        kayit_dugmesi(
            "alis", f"✔ Alışı kaydet ({tl(ara_a)})",
            lambda kimlik: alis.alis(R, K, cari_id=tedarikci_id, satirlar=list(satirlar_a),
                                     pesin=odeme == "PESIN", odeme_hesabi=hesap_a,
                                     aciklama=aciklama_a, aktarim_cari_id=karsi_a,
                                     islem_id=kimlik),
            tur="ALIS", hazir=bool(tedarikci_id) and not asim_a,
            basari=lambda iid: f"Alış kaydedildi — İşlem no: {iid} — {tl(ara_a)}",
            temizle=temizle)


# ---------------------------------------------------------------------------
# ÖDEME
# ---------------------------------------------------------------------------
def odeme_ekrani() -> None:
    kayit_sonucu_goster("odeme")
    omap = {c.cari_id: c for c in tedarikciler}
    if not omap:
        st.info("Kayıtlı tedarikçi yok.")
        return
    v = surum("odeme")
    ocid = st.selectbox("Tedarikçi *", list(omap), index=None, key=f"odm_tedarikci_{v}",
                        placeholder="Tedarikçi seçin…", format_func=lambda i: omap[i].etiket)
    if not ocid:
        return
    borc = -cari.bakiye(R, ocid)
    metrik(st, "Tedarikçiye borcumuz", tl(max(borc, 0)),
           None if borc >= 0 else f"Tedarikçi bize borçlu: {tl(-borc)}")
    o_tutar = tutar_girisi("Tutar *", key=f"odm_tutar_{ocid}_{v}", deger=max(borc, 0))
    o_hesap, asim_o, karsi_o = cikis_hesabi_sec("Ödeme hesabı *", f"odm_hesap_{v}", o_tutar,
                                                aktarim_key=f"odm_aktar_{ocid}_{v}", haric=ocid)
    if o_hesap == AKTAR:
        st.caption("Not: Bu aktarımı Tahsilat ekranından (müşterinin parası → bu tedarikçi) "
                   "zaten girdiyseniz burada tekrar girmeyin.")
    o_aciklama = st.text_input("Açıklama", key=f"odm_aciklama_{v}")
    if o_tutar > max(borc, 0):
        st.info(f"Ödeme borçtan {tl(o_tutar - max(borc, 0))} fazla; fark tedarikçinin bize borcu olarak görünür.")
    with alt_cubuk("odeme"):
        kayit_dugmesi(
            "odeme", f"✔ Ödemeyi kaydet ({tl(o_tutar)})",
            lambda kimlik: odeme_srv.odeme(R, K, cari_id=ocid, tutar=o_tutar, odeme_hesabi=o_hesap,
                                           aciklama=o_aciklama, aktarim_cari_id=karsi_o,
                                           islem_id=kimlik),
            tur="ODEME", hazir=o_tutar > 0 and not asim_o,
            basari=lambda iid: (f"Ödeme kaydedildi — İşlem no: {iid} — {omap[ocid].ad} "
                                f"{tl(o_tutar)} {yer_metni(o_hesap, karsi_o)}"),
            temizle=lambda: surum_artir("odeme"))


# ---------------------------------------------------------------------------
# DEVİR (programdan önceki borç / alacak)
# ---------------------------------------------------------------------------
DEVIR_TURLERI = ["Cari", "Stok", "Kasa / Banka"]


def devir_ekrani() -> None:
    """Programdan önceki durum: cari bakiyesi, depodaki stok veya kasa/banka parası."""
    st.session_state.setdefault("devir_tur", DEVIR_TURLERI[0])
    tur = st.segmented_control("Devir türü", DEVIR_TURLERI, key="devir_tur",
                               format_func={"Cari": "👥 Cari", "Stok": "📦 Stok",
                                            "Kasa / Banka": "🏦 Kasa / Banka"}.get)
    if tur is None:
        tur = st.session_state.get("_son_devir_tur", DEVIR_TURLERI[0])
    st.session_state["_son_devir_tur"] = tur
    {"Cari": cari_devir_ekrani, "Stok": stok_devir_ekrani,
     "Kasa / Banka": kasa_devir_ekrani}.get(tur, cari_devir_ekrani)()


def stok_devir_ekrani() -> None:
    kayit_sonucu_goster("stok_devir")
    st.caption("Programı kullanmaya başlamadan önce depoda olan ürünleri bir kez girin. "
               "Stok artar; kasaya ve cariye dokunmaz, alış/kâr raporuna girmez. Birim fiyat "
               "alış fiyatıdır: girilirse ürünün alış fiyatı da güncellenir.")
    satirlar_s = sepet("stok_devir", "alis_fiyat", stok_uyarisi=False)
    if not satirlar_s:
        return
    v = surum("stok_devir")
    aciklama_s = st.text_input("Açıklama", placeholder="ör. 2025 sonu sayım",
                               key=f"sdv_aciklama_{v}")
    adet_s = sum(int(x["adet"]) for x in satirlar_s)

    def temizle():
        st.session_state["sepet_stok_devir"] = []
        surum_artir("stok_devir")

    with alt_cubuk("stok_devir"):
        kayit_dugmesi(
            "stok_devir", f"✔ Stok devrini kaydet ({adet_s} adet)",
            lambda kimlik: stok.stok_devri(R, K, satirlar=list(satirlar_s),
                                           aciklama=aciklama_s, islem_id=kimlik),
            tur="DEPO_GIRIS", hazir=True,
            basari=lambda iid: f"Stok devri kaydedildi — İşlem no: {iid} — {adet_s} adet",
            temizle=temizle)


def kasa_devir_ekrani() -> None:
    kayit_sonucu_goster("kasa_devir")
    st.caption("Programı kullanmaya başlamadan önce kasada (nakit), bankada ve POS'ta olan "
               "para. Her hesap için bir kez girilir; gelir sayılmaz.")
    acilislar = kasa.gecerli_acilislar(R)
    v = surum("kasa_devir")
    hesap = st.radio("Hesap *", list(HESAP_AD), format_func=HESAP_AD.get, horizontal=True,
                     index=1, key=f"kdv_hesap_{v}")
    if hesap in acilislar:
        a = acilislar[hesap]
        st.info(f"{HESAP_AD[hesap]} devri zaten girilmiş: {tl(a['toplam'])} "
                f"({gosterim(a['tarih'])}). Değiştirmek için Kasa > Açılış tablosunda satırı "
                "işaretleyip silin, sonra yeniden girin.")
        return
    k_tutar = tutar_girisi("Tutar *", key=f"kdv_tutar_{hesap}_{v}",
                           yardim="Devir tarihindeki hesap bakiyesi.")
    k_tarih = st.date_input("Devir tarihi *", value=bugun(), max_value=bugun(),
                            format="DD.MM.YYYY", key=f"kdv_tarih_{v}")
    k_aciklama = st.text_input("Açıklama", key=f"kdv_aciklama_{v}")
    with alt_cubuk("kasa_devir"):
        kayit_dugmesi(
            "kasa_devir", f"✔ {HESAP_AD[hesap]} devrini kaydet ({tl(k_tutar)})",
            lambda kimlik: kasa.acilis_bakiyesi(R, K, hesap=hesap, tutar=k_tutar, tarih=k_tarih,
                                                aciklama=k_aciklama, islem_id=kimlik),
            tur="ACILIS", hazir=k_tutar > 0,
            basari=lambda iid: f"{HESAP_AD[hesap]} devri kaydedildi — İşlem no: {iid} — {tl(k_tutar)}",
            temizle=lambda: surum_artir("kasa_devir"))


def cari_devir_ekrani() -> None:
    kayit_sonucu_goster("devir")
    st.caption("Programı kullanmaya başlamadan önceki borç ve alacakları bir kez girin. "
               "Kasaya ve stoğa dokunmaz, satış raporuna girmez; yalnızca carinin "
               "bakiyesini (ve istenirse taksitlerini) açar.")
    dmap = {c.cari_id: c for c in cariler if not cari.sabit_mi(c.cari_id)}
    if not dmap:
        st.info("Önce Cariler ekranından müşteri veya tedarikçi ekleyin.")
        return
    v = surum("devir")
    tip_adi = {"MUSTERI": "Müşteri", "TEDARIKCI": "Tedarikçi"}
    dcid = st.selectbox("Cari *", list(dmap), index=None, key=f"dvr_cari_{v}",
                        placeholder="Müşteri veya tedarikçi seçin…",
                        format_func=lambda i: f"{dmap[i].etiket} — {tip_adi.get(dmap[i].tip, '')}")
    if not dcid:
        return
    c = dmap[dcid]
    if onceki := devir.onceki_devirler(R, dcid):
        st.warning(f"Bu cariye daha önce {len(onceki)} devir girilmiş "
                   f"({', '.join(str(i['islem_id']) for i in onceki)}). "
                   "Aynı borcu iki kez girmediğinizden emin olun.")
    yonler = [True, False]
    bize_borclu = st.radio(
        "Durum *", yonler, horizontal=True, key=f"dvr_yon_{dcid}_{v}",
        format_func=lambda b: devir.YON_ADLARI[(c.tip, b)])
    d_tutar = tutar_girisi("Kalan tutar *", key=f"dvr_tutar_{dcid}_{v}",
                           yardim="Bugün itibarıyla kalan (ödenmemiş) tutar.")
    d_tarih = st.date_input("Devir tarihi *", value=bugun(), max_value=bugun(),
                            format="DD.MM.YYYY", key=f"dvr_tarih_{v}")
    taksit_sayisi, ilk_vade = 0, None
    if c.tip == "MUSTERI" and bize_borclu:
        if st.toggle("Kalan tutarı taksitlere böl", key=f"dvr_taksitli_{dcid}_{v}"):
            c1, c2 = st.columns(2)
            taksit_sayisi = c1.number_input("Kalan taksit sayısı *", min_value=1,
                                            max_value=taksit.EN_FAZLA_TAKSIT, value=1, step=1,
                                            key=f"dvr_ts_{dcid}_{v}")
            ilk_vade = c2.date_input("Sıradaki taksitin vadesi *", value=bugun(),
                                     format="DD.MM.YYYY", key=f"dvr_vade_{dcid}_{v}",
                                     help="Geçmiş bir tarih olabilir; o taksit geciken görünür.")
            if d_tutar > 0:
                try:
                    plan = devir.plan_onizleme(d_tutar, taksit_sayisi, ilk_vade)
                    st.dataframe(pd.DataFrame([
                        {"Sıra": p_.sira, "Vade": gosterim(p_.vade), "Tutar": tl(p_.tutar)}
                        for p_ in plan]), hide_index=True)
                except IsKuraliHatasi as e:
                    st.warning(str(e))
    d_aciklama = st.text_input("Açıklama", placeholder="ör. eski defter, 2025 koltuk satışı",
                               key=f"dvr_aciklama_{v}")
    with alt_cubuk("devir"):
        kayit_dugmesi(
            "devir", f"✔ Devri kaydet ({tl(d_tutar)})",
            lambda kimlik: devir.devir(R, K, cari_id=dcid, tutar=d_tutar,
                                       bize_borclu=bize_borclu, tarih=d_tarih,
                                       taksit_sayisi=taksit_sayisi, ilk_vade=ilk_vade,
                                       aciklama=d_aciklama, islem_id=kimlik),
            tur="DEVIR", hazir=d_tutar > 0,
            basari=lambda iid: (f"Devir kaydedildi — İşlem no: {iid} — {c.ad} "
                                f"{devir.YON_ADLARI[(c.tip, bize_borclu)].lower()} {tl(d_tutar)}"
                                + (f", {taksit_sayisi} taksit" if taksit_sayisi else "")),
            temizle=lambda: surum_artir("devir"))


def fatura_ekrani() -> None:
    """Satış ve alış tek 'Fatura' başlığında: önce tür seçilir (yasal fatura kesilmez)."""
    st.session_state.setdefault("fatura_tur", FATURA_TURLERI[0])
    tur = st.segmented_control("Fatura türü", FATURA_TURLERI, key="fatura_tur",
                               format_func=lambda t: f"🛒 {t} faturası" if t == "Satış"
                               else f"📥 {t} faturası")
    if tur is None:  # seçili olana tekrar basınca boşalmasın
        tur = st.session_state.get("_son_fatura_tur", FATURA_TURLERI[0])
    st.session_state["_son_fatura_tur"] = tur
    st.caption("Satış: müşteriye mal sattık · Alış: tedarikçiden mal aldık. "
               "Bu kayıt yasal fatura yerine geçmez; fatura GİB portalından kesilir.")
    (satis_ekrani if tur == "Satış" else alis_ekrani)()


{
    "📄 Fatura": fatura_ekrani, "💵 Tahsilat": tahsilat_ekrani, "🧾 Gider": gider_ekrani,
    "📤 Ödeme": odeme_ekrani, "📒 Devir": devir_ekrani,
}.get(secim, fatura_ekrani)()
