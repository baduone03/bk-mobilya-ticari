"""İşlem Gir: fatura (satış / alış), tahsilat, ödeme, devir.
(Gider girişi Kasa > Giderler'dedir.)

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
from core.ids import ONEKLER, asil_id, duzenleme_id
from services import (
    alis,
    ayarlar,
    cari,
    devir,
    dokum,
    fatura_iade,
    fis_pdf,
    kasa,
    rapor,
    satis,
    fatura_duzenle,
    stok,
    tahsilat,
    taksit,
)
from services import banka as banka_srv
from services import odeme as odeme_srv
from services.ortak import IsKuraliHatasi, islem_durumu, satirlari_coz
from utils.para import tl
from utils.tarih import bugun, gosterim, gunlu, sonraki_is_gunu, tarih_coz
from views.ortak import (
    bekleyen_bildirimi_goster,
    genis_dugme,
    kalici_temizle,
    kayit_dugmesi,
    kayit_sonucu_goster,
    kullanici,
    metrik,
    pdf_paylas,
    repo,
    tutar_girisi,
    kutuya_git,
)
from views.hesap import (
    AKTAR, HESAP_AD, alt_cubuk, banka_degeri, banka_sec, cikis_hesabi_sec, surum,
    surum_artir, yer_metni,
)
from views.sepet import PARCASIZ, kart_sepeti, kisa_ad, parca_eksik, parca_uyarisi, sepetten_cikar

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

AYAR = ayarlar.oku(R)
EKSI_STOK_IZNI = AYAR.eksi_stok_izni

ISLEMLER = ["📄 Fatura", "💵 Tahsilat", "📤 Ödeme", "📒 Devir"]
# 2×2 düğme: üst satır Satış / Alış, altında Satış iade / Alış iade (kullanıcı isteği)
FATURA_TURLERI = ["Satış", "Alış", "Satış iade", "Alış iade"]
FATURA_SIMGE = {"Satış": "🛒", "Alış": "📥", "Satış iade": "↩️", "Alış iade": "↪️"}

st.title("➕ İşlem Gir")
if "_git_duzenle" in st.session_state:   # Cariler > ✏️ Faturayı düzenle
    st.session_state["islem_secim"] = ISLEMLER[0]
    st.session_state["fatura_tur"] = ("Alış" if st.session_state["_git_duzenle"].startswith(
        ONEKLER["ALIS"]) else "Satış")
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
BANKA_AD = banka_srv.banka_adlari(R)


def ara_toplam(satirlar: list[dict]):
    try:
        return satis.ozet_hesapla(satirlari_coz(satirlar, fiyat_sifir_olabilir=True), 0).ara_toplam
    except IsKuraliHatasi:
        return None


# ---------------------------------------------------------------------------
# SATIŞ — 2 sayfa: (müşteri + ürünler + açık hesap, kaydet) → satış özeti + PDF paylaş
# ---------------------------------------------------------------------------
ALIS_OZET = "alis_ozet"     # kaydedilen alış (aynı biçim)
SATIS_OZET = "satis_ozet"   # kaydedilen satış: {"cari": …, "islem": …} (sat_ öneki DEĞİL)


def satis_temizle() -> None:
    st.session_state["sepet_satis"] = []
    kalici_temizle("sat_")


def yeni_satis() -> None:
    st.session_state.pop(SATIS_OZET, None)
    st.session_state.pop("_kayit_sonuc_satis", None)   # views.ortak._k("satis", "sonuc")


def yeni_alis() -> None:
    st.session_state.pop(ALIS_OZET, None)
    st.session_state.pop("_kayit_sonuc_alis", None)


SAT_SEPET = "sepet_satis"
ALIS_SEPET = "sepet_alis"


def ozet_kutusu(satirlar: list[tuple[str, str]], son: tuple[str, str], key: str) -> None:
    """Toplam / önceki / sonraki bakiye kutusu (yalnızca sayılar ve sabit metin)."""
    govde = "".join(f"<div class='oz-s'><span>{a}</span><span>{b}</span></div>"
                    for a, b in satirlar)
    with st.container(border=True, key=key):
        st.markdown(f"{govde}<div class='oz-s oz-son'><span>{son[0]}</span>"
                    f"<span>{son[1]}</span></div>", unsafe_allow_html=True)


def musteri_borc_metni(bakiye: Decimal) -> tuple[str, str]:
    """Müşteri bakiyesi günlük dille: ("borcu", tutar) / ("alacağı", tutar)."""
    return ("alacağı", tl(-bakiye)) if bakiye < 0 else ("borcu", tl(bakiye))


def tedarikci_borc_metni(bakiye: Decimal) -> tuple[str, str]:
    """Tedarikçi bakiyesi bizim açımızdan: ("borcumuz", tutar) / ("alacağımız", tutar)."""
    return ("alacağımız", tl(bakiye)) if bakiye > 0 else ("borcumuz", tl(-bakiye))


def cari_sec(etiket: str, cmap: dict, key: str, ad: str, urun_key: str,
             borc_satiri, bos_not: str) -> tuple[str | None, bool]:
    """Faturanın carisi: (cari_id, değiştiriliyor mu).

    Seçilince liste kapanır, yerine tek kart kalır (ad, borç, "Değiştir") ve ekran ürün
    kutusuna kayar. "Değiştir" sepeti ve girilenleri silmez; yenisi seçilene ya da
    vazgeçilene kadar eski cari geçerlidir (kaydet pasif). "✕" cariyi kaldırır, sepet durur."""
    secili_key, degis_key, git_key = f"{key}_secili", f"{key}_degis", f"_git_{ad}"
    g = st.session_state

    def secildi():
        if g.get(key):
            g[git_key] = True
            g[secili_key], g[degis_key] = g[key], False

    def degistir(acik: bool):
        g[key], g[degis_key] = None, acik

    def kaldir():
        g[key], g[secili_key], g[degis_key] = None, None, False

    secili = g.get(secili_key)
    if secili not in cmap:
        secili = None
    degisiyor = bool(secili and g.get(degis_key))
    if secili and not degisiyor:
        with st.container(border=True, key=f"carikart_{ad}"):
            c1, c2, c3 = st.columns([8, 4, 2], vertical_alignment="center")
            c1.markdown(f"**{cmap[secili].ad}**  \n{borc_satiri(cari.bakiye(R, secili))}")
            with c2:
                genis_dugme("Değiştir", key=f"degistir_{ad}", on_click=degistir, args=(True,))
            c3.button("✕", key=f"cari_kaldir_{ad}", help=f"{etiket} seçimini kaldır",
                      on_click=kaldir)
        # Sepette ürün varken cari değiştirildiyse ekran yerinde kalır
        if g.pop(git_key, False) and not g.get(f"sepet_{ad}"):
            kutuya_git(urun_key)
        return secili, False
    g.setdefault(key, None)
    st.selectbox(f"{etiket} *", list(cmap), index=None, key=key, on_change=secildi,
                 placeholder=f"{etiket} seçin…",
                 format_func=lambda i: cmap[i].etiket if i in cmap else str(i))
    if degisiyor:
        genis_dugme(f"Vazgeç, {cmap[secili].ad} kalsın", key=f"degisme_{ad}",
                    on_click=degistir, args=(False,))
    else:
        n = len(g.get(f"sepet_{ad}") or [])
        st.caption(f"Sepetteki {n} ürün duruyor; {etiket.lower()} seçince geri gelir."
                   if n else bos_not)
    return secili, degisiyor


def urun_boslugu() -> None:
    """Sepet boşken ürün kutusu ekranın üstüne kayabilsin, listesi altına sığsın."""
    st.html("<div style='height:62vh'></div>")


def sayim_metni(satirlar: list[dict]) -> str:
    return f"{len(satirlar)} ürün · {sum(int(s['adet']) for s in satirlar)} adet"


# ---- Kesilmiş satış faturasını düzenleme (Cariler > işlem kutusu > ✏️ Faturayı düzenle) ----
DUZENLE = "sat_duzenle"          # düzenlenen satışın işlem kimliği (sat_: sayfa değişince korunur)
YARIM_SATIS = "_yarim_satis"     # düzenlemeye girerken sepette duran bitmemiş satış


def duzenlemeyi_baslat(islem_id: str) -> None:
    """Faturanın ürünlerini, ayaklarını, ödeme şeklini ve notunu satış sepetine koyar.
    Sepette bitmemiş bir satış varsa kenara alınır, düzenleme bitince geri gelir."""
    g = st.session_state
    try:
        f = fatura_duzenle.oku(R, islem_id)
    except IsKuraliHatasi as e:
        st.error(str(e))
        return
    if not g.get(DUZENLE) and g.get(SAT_SEPET):
        g[YARIM_SATIS] = {k: v for k, v in g.items()
                          if k == SAT_SEPET or (isinstance(k, str) and k.startswith("sat_"))}
    satis_temizle()
    yeni_satis()
    ayak_fiyati = {v.varyant_id: v.satis_fiyat for v in aktif_varyantlar}
    sepet = []
    for s in f.satirlar:
        vid, pid = s["varyant_id"], s["parca_id"]
        satir = {"varyant_id": vid, "adet": s["adet"], "birim_fiyat": str(s["birim_fiyat"])}
        if pid in ayak_fiyati:   # fiyat faturadaki gibi kalır; ayak değişirse farkı yansır
            g[f"sat_parca_{vid}"], g[f"sat_padet_{vid}"] = pid, s["parca_adet"]
            satir["ayak_fiyat"] = str(ayak_fiyati[pid] * s["parca_adet"])
        elif f.ayak_kesin and not pid:
            g[f"sat_parca_{vid}"] = PARCASIZ
        sepet.append(satir)
    g[SAT_SEPET] = sepet
    g["sat_odeme_sekli"] = (f.fis_odeme_sekli
                            if f.fis_odeme_sekli in schema.FIS_ODEME_SEKILLERI else None)
    g["sat_aciklama"] = f.aciklama
    g[DUZENLE] = islem_id
    # Kayıt kimliği eski faturadan türetilir: fiş numarası aynı kalır
    for ad in ("belirsiz", "hata", "sonuc", "gonder"):
        g.pop(f"_kayit_{ad}_duzenle", None)
    g["_kayit_kimlik_duzenle"] = duzenleme_id(islem_id)


ALIS_DUZENLE = "alis_duzenleme"            # {"islem": eski kimlik, "not": açıklama}
ALIS_DUZENLE_SEPET = "sepet_alis_duzenle"  # ayrı sepet: bitmemiş alış sepetine dokunmaz


def alis_duzenlemeyi_temizle() -> None:
    st.session_state.pop(ALIS_DUZENLE, None)
    st.session_state.pop(ALIS_DUZENLE_SEPET, None)
    kalici_temizle("alis_d_")


def alis_duzenlemeyi_baslat(islem_id: str) -> None:
    g = st.session_state
    try:
        f = fatura_duzenle.oku(R, islem_id)
    except IsKuraliHatasi as e:
        st.error(str(e))
        return
    alis_duzenlemeyi_temizle()
    yeni_alis()
    g[ALIS_DUZENLE] = {"islem": islem_id, "not": f.aciklama}
    g[ALIS_DUZENLE_SEPET] = [{"varyant_id": s["varyant_id"], "adet": s["adet"],
                              "birim_fiyat": str(s["birim_fiyat"])} for s in f.satirlar]
    for ad in ("belirsiz", "hata", "sonuc", "gonder"):
        g.pop(f"_kayit_{ad}_duzenle_alis", None)
    g["_kayit_kimlik_duzenle_alis"] = duzenleme_id(islem_id)


def duzenleme_karti(f: fatura_duzenle.Fatura, vazgec) -> None:
    with st.container(border=True, key="carikart_duzenle"):
        c1, c2 = st.columns([8, 4], vertical_alignment="center")
        c1.markdown(f"✏️ **{f.fis_no} nolu {'alış' if f.tip == 'ALIS' else 'satış'} "
                    f"düzenleniyor**  \n{cari_etiket.get(f.cari_id, '')} · "
                    f":gray[{gosterim(f.tarih)}]")
        with c2:
            genis_dugme("Vazgeç", key="duzenle_vazgec", on_click=vazgec)


def alis_duzenleme_ekrani() -> None:
    """Alış ekranının düzenleme hali: tedarikçi ve ödeme şekli sabit."""
    d = st.session_state[ALIS_DUZENLE]
    try:
        f = fatura_duzenle.oku(R, d["islem"])
    except IsKuraliHatasi as e:
        st.error(str(e))
        genis_dugme("Kapat", key="duzenle_kapat", on_click=alis_duzenlemeyi_temizle)
        return
    duzenleme_karti(f, alis_duzenlemeyi_temizle)
    satirlar = kart_sepeti(ALIS_DUZENLE_SEPET, "alis_d_", "alis_fiyat", stok_uyarisi=False)
    toplam = ara_toplam(satirlar) if satirlar else None
    engel = fatura_duzenle.alis_stok_engeli(R, f, satirlar) if satirlar else None
    if engel:
        st.error(engel)
    if toplam is not None:
        adet = sum(int(s["adet"]) for s in satirlar)
        simdi = cari.bakiye(R, f.cari_id)
        ne, tutar = tedarikci_borc_metni(simdi)
        ne2, tutar2 = tedarikci_borc_metni(simdi if f.pesin else simdi + f.toplam - toplam)
        ozet_kutusu([("Faturanın eski tutarı", tl(f.toplam)),
                     (f"Yeni tutarı ({adet} adet)", tl(toplam)), (f"Şu anki {ne}", tutar)],
                    (f"Düzenleyince {ne2}", tutar2), "ozet_duzenle_alis")
        st.caption(f"Ödeme aynı kalır: **peşin, {f.odeme_yeri}**. Tutar değişirse fark oradan "
                   "düşülür ya da oraya geri döner." if f.pesin
                   else "Ödeme aynı kalır: **veresiye** (tedarikçiye borç).")
    if satirlar:
        with st.expander("📝 Not ekle (isteğe bağlı)", expanded=bool(d["not"])):
            st.session_state.setdefault("alis_d_not", d["not"])
            d["not"] = st.text_input("Not", key="alis_d_not", placeholder="ör. fatura no")
        if toplam is not None:
            fatura_onizleme(satirlar, cari_etiket.get(f.cari_id, ""), f.onceki_bakiye,
                            tip="ALIS", pesin=f.pesin, fatura=f)

    def basari(iid):
        st.session_state[ALIS_OZET] = {"cari": f.cari_id, "islem": iid}
        return f"{f.fis_no} nolu alış güncellendi — {tl(toplam)}"

    def sorgu(kimlik):
        i = islem_durumu(R, kimlik)
        if not i:
            return None
        st.session_state[ALIS_OZET] = {"cari": i["cari_id"], "islem": kimlik}
        return f"Fatura güncellenmiş — {tl(i['toplam'])}"

    with alt_cubuk("duzenle_alis"):
        c1, c2 = st.columns([1, 1], vertical_alignment="center")
        c1.markdown((f":gray[{sayim_metni(satirlar)}]  \n" if satirlar else "")
                    + f"**{tl(toplam) if toplam is not None else '—'}**")
        with c2:
            kayit_dugmesi(
                "duzenle_alis", "✔ Değişikliği kaydet",
                lambda kimlik: fatura_duzenle.alis_duzenle(
                    R, K, f.islem_id, satirlar=list(satirlar), aciklama=d["not"],
                    islem_id=kimlik),
                tur="ALIS", basari=basari, temizle=alis_duzenlemeyi_temizle, durum_sorgu=sorgu,
                hazir=bool(satirlar) and bool(toplam) and not engel)


def yarim_satisi_getir() -> None:
    """Düzenleme bitince kenara alınmış bitmemiş satışı sepete geri koyar (kutular çizilmeden)."""
    for k, v in (st.session_state.pop(YARIM_SATIS, None) or {}).items():
        st.session_state[k] = v


def duzenleme_ekrani() -> None:
    """Satış ekranının düzenleme hali: müşteri sabit, sepet faturanın ürünleriyle dolu."""
    eski = st.session_state[DUZENLE]
    try:
        f = fatura_duzenle.oku(R, eski)
    except IsKuraliHatasi as e:
        st.error(str(e))
        genis_dugme("Kapat", key="duzenle_kapat", on_click=satis_temizle)
        return
    ad = cari_etiket.get(f.cari_id, "")
    duzenleme_karti(f, satis_temizle)
    if not f.ayak_kesin:
        st.warning("Bu faturada hangi üründe hangi ayağın verildiği kesin bulunamadı; "
                   "ayak seçimlerini kontrol edin.")
    satirlar = kart_sepeti(SAT_SEPET, "sat_", "satis_fiyat", stok_uyarisi=True, parcali="satis",
                           geri=f.geri)
    toplam, sekil = None, None
    if satirlar:
        parca_uyarisi(satirlar, f.geri)
        toplam = ara_toplam(satirlar)
        sekil = odeme_sekli_sec()
    if toplam is not None:
        adet = sum(int(s["adet"]) for s in satirlar)
        simdi = cari.bakiye(R, f.cari_id)
        ne, tutar = musteri_borc_metni(simdi)
        ne2, tutar2 = musteri_borc_metni(simdi - f.toplam + toplam)
        ozet_kutusu([("Faturanın eski tutarı", tl(f.toplam)),
                     (f"Yeni tutarı ({adet} adet)", tl(toplam)), (f"Şu anki {ne}", tutar)],
                    (f"Düzenleyince {ne2}", tutar2), "ozet_duzenle")
    if satirlar:
        not_ekle()
        if toplam is not None:
            fatura_onizleme(satirlar, ad, f.onceki_bakiye, tip="SATIS", fatura=f,
                            odeme_sekli=schema.FIS_ODEME_SEKILLERI.get(sekil, ""))

    def basari(iid):
        st.session_state[SATIS_OZET] = {"cari": f.cari_id, "islem": iid}
        return f"{f.fis_no} nolu satış güncellendi — {tl(toplam)}"

    def sorgu(kimlik):
        i = islem_durumu(R, kimlik)
        if not i:
            return None
        st.session_state[SATIS_OZET] = {"cari": i["cari_id"], "islem": kimlik}
        return f"Fatura güncellenmiş — {tl(i['toplam'])}"

    with alt_cubuk("duzenle"):
        c1, c2 = st.columns([1, 1], vertical_alignment="center")
        c1.markdown((f":gray[{sayim_metni(satirlar)}]  \n" if satirlar else "")
                    + f"**{tl(toplam) if toplam is not None else '—'}**")
        with c2:
            kayit_dugmesi(
                "duzenle", "✔ Değişikliği kaydet",
                lambda kimlik: fatura_duzenle.satis_duzenle(
                    R, K, eski, satirlar=list(satirlar), fis_odeme_sekli=sekil or "",
                    aciklama=st.session_state.get("sat_aciklama", ""),
                    eksi_stok_izni=EKSI_STOK_IZNI, islem_id=kimlik),
                tur="SATIS", basari=basari, temizle=satis_temizle, durum_sorgu=sorgu,
                hazir=(bool(satirlar) and bool(toplam) and bool(sekil)
                       and not parca_eksik(satirlar)))


def odeme_sekli_sec() -> str | None:
    sekiller = schema.FIS_ODEME_SEKILLERI
    st.session_state.setdefault("sat_odeme_sekli", None)
    return st.selectbox(
        "Ödeme şekli *", list(sekiller), index=None, key="sat_odeme_sekli",
        placeholder="Ödeme şeklini seçin…", format_func=lambda k: sekiller.get(k, str(k)),
        help="Fişte yazar. Kasaya ya da bankaya para girmez; satış müşterinin borcuna "
             "eklenir. Para gelince Tahsilat ekranından girin.")


def not_ekle() -> None:
    st.session_state.setdefault("sat_aciklama", "")
    with st.expander("📝 Not ekle (isteğe bağlı)",
                     expanded=bool(st.session_state.get("sat_aciklama"))):
        st.text_input("Not", key="sat_aciklama", placeholder="ör. teslim cumartesi")


def satis_ekrani() -> None:
    if (git := st.session_state.pop("_git_duzenle", None)):
        duzenlemeyi_baslat(git)
    ozet = st.session_state.get(SATIS_OZET)
    if ozet:
        fatura_ozeti_sayfasi(ozet["cari"], ozet["islem"])
        return
    if st.session_state.get(DUZENLE):
        duzenleme_ekrani()
        return
    yarim_satisi_getir()
    kayit_sonucu_goster("satis")
    mmap = {c.cari_id: c for c in musteriler}

    # 1) Önce müşteri; seçilince karta dönüşür ve ekran ürün kutusuna kayar
    if not mmap:
        st.info("Önce Cariler ekranından müşteri ekleyin.")
    musteri, degisiyor = cari_sec(
        "Müşteri", mmap, "sat_musteri", "satis", "sat_urun_sec",
        lambda b: ":gray[Şu anki {}:] **:orange[{}]**".format(*musteri_borc_metni(b)),
        "Satış için önce müşteriyi seçin; ardından ürünleri ekleyin.")
    if not musteri:
        return
    onceki = cari.bakiye(R, musteri)
    ne, tutar = musteri_borc_metni(onceki)

    # 2) Ürün kartları, özet, not
    satirlar = kart_sepeti(SAT_SEPET, "sat_", "satis_fiyat", stok_uyarisi=True, parcali="satis")
    if not satirlar:
        urun_boslugu()
    parca_uyarisi(satirlar)
    toplam = ara_toplam(satirlar) if satirlar else None
    odeme_sekli = None
    if satirlar:
        odeme_sekli = odeme_sekli_sec()
    if satirlar and toplam is not None:
        adet = sum(int(s["adet"]) for s in satirlar)
        sonra = onceki + toplam
        ne2, tutar2 = musteri_borc_metni(sonra)
        ozet_kutusu([(f"Bu satış ({adet} adet)", tl(toplam)), (f"Önceki {ne}", tutar)],
                    (f"Satıştan sonra {ne2}", tutar2), "ozet_satis")
    if satirlar:
        not_ekle()
        if toplam is not None:
            fatura_onizleme(satirlar, mmap[musteri].ad, onceki, tip="SATIS",
                            odeme_sekli=schema.FIS_ODEME_SEKILLERI.get(odeme_sekli, ""))

    g = st.session_state

    def kaydet_satis(kimlik):
        # Vade sorulmaz: Ayarlar'daki süre fişe yazılır; kapalıysa kayıt için 30 gün tutulur.
        gun = AYAR.satis_vade_gun
        return satis.acik_hesap_satis(R, K, satirlar=list(satirlar), cari_id=musteri,
                                      vade=bugun() + timedelta(days=gun or 30), vade_gun=gun,
                                      fis_odeme_sekli=odeme_sekli or "",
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
        c1, c2 = st.columns([1, 1], vertical_alignment="center")
        c1.markdown((f":gray[{sayim_metni(satirlar)}]  \n" if satirlar else "")
                    + f"**{tl(toplam) if toplam is not None else '—'}**")
        with c2:
            kayit_dugmesi("satis", "✔ Satışı kaydet", kaydet_satis, tur="SATIS",
                          hazir=(bool(satirlar) and toplam is not None and bool(odeme_sekli)
                                 and not degisiyor
                                 and not parca_eksik(satirlar)), basari=basari,
                          temizle=satis_temizle, durum_sorgu=sorgu)


def fatura_onizleme(satirlar: list[dict], cari_ad: str, onceki: Decimal, *, tip: str,
                    pesin: bool = False, odeme_sekli: str = "",
                    fatura: fatura_duzenle.Fatura | None = None) -> None:
    """Kaydetmeden önce fişin görünümü: PDF ile aynı bilgiler (kayıt yazmaz).
    fatura: düzenlenen satış; tarihi, fiş numarası ve vadesi aynı kalır."""
    adlar = {v.varyant_id: kisa_ad(v) for v in stok.varyant_listesi(R)}
    with st.expander("🧾 Fatura önizlemesi"):
        st.html(fis_pdf.onizleme_html(
            cari_ad, [dokum.UrunSatiri(adlar.get(s["varyant_id"], "Ürün"), int(s["adet"]),
                                       Decimal(s["birim_fiyat"])) for s in satirlar],
            onceki, tarih_coz(fatura.tarih) if fatura else bugun(), tip=tip, pesin=pesin,
            fis_no=fatura.fis_no if fatura else dokum.siradaki_fis_no(R, tip),
            vade_gun=fatura.vade_gun if fatura else AYAR.satis_vade_gun,
            odeme_sekli=odeme_sekli))


def fatura_ozeti_sayfasi(cari_id: str, islem_id: str, *, alis_mi: bool = False) -> None:
    """Kaydedilen satışın / alışın özeti ve PDF fişini WhatsApp'tan paylaşma."""
    ad, onek = ("Alış", "alisbtn") if alis_mi else ("Satış", "satbtn")
    yeni = {"etiket": f"➕ Yeni {ad.lower()}", "key": f"{onek}_yeni", "type": "primary",
            "on_click": yeni_alis if alis_mi else yeni_satis}
    try:
        d, i = dokum.islem_ozeti(R, cari_id, islem_id)
    except IsKuraliHatasi as e:
        st.error(str(e))
        genis_dugme(**yeni)
        return
    veresiye = bool(i.borc or i.alacak)   # peşin alışta tedarikçinin hesabı değişmez
    st.success(f"{i.fis_no} nolu {ad.lower()} güncellendi" if asil_id(islem_id) != islem_id
               else f"{ad} kaydedildi — İşlem no: {islem_id}", icon="✅")
    st.subheader(f"🧾 {ad} özeti")
    st.markdown(f"**{d.cari_ad}** · {gosterim(i.tarih)} · Fiş No: **{i.fis_no}** · "
                + ("Açık hesap (veresiye)" if veresiye else "Peşin ödendi")
                + (f" · Ödeme şekli: **{i.fis_odeme_sekli}**" if i.fis_odeme_sekli else ""))
    st.dataframe(pd.DataFrame([{
        "Ürün": u.urun, "Adet": u.adet, "Birim": tl(u.birim_fiyat), "Tutar": tl(u.tutar),
    } for u in i.urunler]), hide_index=True)
    st.markdown((f"Ara toplam {tl(i.ara_toplam)} · İndirim {tl(i.indirim)} · "
                 if i.indirim else "") + f"**Toplam {tl(i.toplam)}**")
    if veresiye:
        st.caption(f"Tedarikçiye borcumuza eklendi: {tl(i.toplam)}" if alis_mi else
                   f"Müşterinin hesabına borç yazıldı: {tl(i.toplam)}")
    if i.aciklama:
        st.caption(f"Açıklama: {i.aciklama}")

    pdf_paylas(fis_pdf.fis_pdf(d, i), fis_pdf.fis_pdf_adi(d, i), f"{onek}_pdf",
               telefon=d.telefon)
    genis_dugme(**yeni)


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
    # Tahsilatta POS seçeneğinin yalnızca adı "QNBpay" (kullanıcı isteği); kayıt yine POS.
    hesap_secenek = {**HESAP_AD, "POS": "QNBpay", schema.CARI_AKTARIM: "🔁 Cariye aktar"}
    t_hesap = st.radio("Ödeme hesabı *", list(hesap_secenek), format_func=hesap_secenek.get,
                       horizontal=True, key=f"tah_hesap_{v}",
                       help="Cariye aktar: para kasaya girmeden başka bir cariye gitti "
                            "(ör. müşterinin ödemesi doğrudan tedarikçiye yapıldı). "
                            "Kasa değişmez; müşterinin borcu ve tedarikçiye borcumuz azalır.")
    hedef_id = t_sekil = None
    t_banka: str | None = ""
    if t_hesap == "BANKA":
        t_banka = banka_sec(f"tah_banka_{v}")
    komisyon_orani, komisyon, oran_hatali, pos_taksit = 0, 0, False, 0
    if t_hesap == "POS":
        # Çekim şekli seçilir; oran Ayarlar > POS komisyon oranları'ndan gelir.
        oranlar = dict(AYAR.pos_secenekleri())
        pos_taksit = st.segmented_control(
            "Çekim şekli *", [*oranlar, 0], key=f"tah_pos_taksit_{v}", default=1,
            format_func=lambda n: ("Komisyonsuz" if n == 0 else
                                   f"{ayarlar.taksit_adi(n)} · {tahsilat.oran_metni(oranlar[n])}"),
            help="Seçilen çekim şeklinin komisyonu 'POS komisyonu' gideri olarak yazılır, "
                 "kalanı 1 iş günü sonra seçtiğiniz bankaya geçer. Müşterinin hesabından tutarın "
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
        # QNBpay parası bankaya geçer (kullanıcı isteği): banka seçimi zorunlu.
        if not banka_srv.bankalar(R, pasifler=False):
            st.warning("QNBpay parası bankaya geçer: önce Banka > Bankalar'dan banka ekleyin.")
            t_banka = None
        else:
            t_banka = banka_sec(f"tah_pos_banka_{v}", etiket="Hangi bankaya geçecek? *")
        yer = ""
        if t_banka:
            ad = BANKA_AD.get(t_banka, "")
            yer = f"**{ad}** " + ("hesabına" if "bank" in ad.casefold() else "bankasına")
        if t_banka and not oran_hatali and t_tutar > 0:
            st.info((f"Kesinti ({ayarlar.taksit_adi(pos_taksit)} "
                     f"{tahsilat.oran_metni(komisyon_orani)}) **gider**: {tl(komisyon)}  \n"
                     if komisyon > 0 else "")
                    + f"{yer} geçecek **gelir**: {tl(t_tutar - komisyon)}  \n"
                    f"Bankaya{' ve gidere' if komisyon > 0 else ''} yazılacağı gün: "
                    f"**{gunlu(sonraki_is_gunu(bugun()))}** (1 iş günü sonra)")
    if t_hesap == schema.CARI_AKTARIM:
        # Tedarikçiler önce; müşterinin kendisi hariç.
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
        t_sekil = st.selectbox(
            "Ödeme şekli *", list(schema.AKTARIM_ODEME_SEKILLERI), index=None,
            key=f"tah_sekil_{v}", placeholder="Ödeme şeklini seçin…",
            format_func=schema.AKTARIM_ODEME_SEKILLERI.get,
            help="Müşterinin parayı karşı cariye nasıl ödediği. Yalnızca bilgidir: iki carinin "
                 "ekstresinde yazar; kasa, banka ve komisyon değişmez.")
    t_aciklama = st.text_input("Açıklama", key=f"tah_aciklama_{v}")
    if t_tutar > 0:
        with st.expander("🧾 Tahsilat önizlemesi"):   # PDF ile aynı bilgiler (kayıt yazmaz)
            st.html(fis_pdf.onizleme_html(tmmap[tcid].ad, [], b, bugun(), tip="TAHSILAT",
                                          tutar=t_tutar, aktarim=dokum.aktarim_bilgisi(
                                              cari_etiket.get(hedef_id, ""),
                                              schema.AKTARIM_ODEME_SEKILLERI.get(t_sekil, ""))
                                          if hedef_id else [],
                                          serit_adi=dokum.tahsilat_adi(t_hesap)))
    hedef_ad = cari_etiket.get(hedef_id, "") if hedef_id else ""
    with alt_cubuk("tahsilat"):
        kayit_dugmesi(
            "tahsilat", f"✔ Tahsilatı kaydet ({tl(t_tutar)})",
            lambda kimlik: tahsilat.tahsilat(R, K, cari_id=tcid, tutar=t_tutar, odeme_hesabi=t_hesap,
                                             aciklama=t_aciklama, hedef_cari_id=hedef_id,
                                             komisyon_orani=komisyon_orani,
                                             pos_taksit=pos_taksit,
                                             banka_id=t_banka or "",
                                             aktarim_odeme_sekli=t_sekil or "",
                                             islem_id=kimlik),
            tur="TAHSILAT",
            hazir=(t_tutar > 0 and not oran_hatali
                   and (t_hesap != schema.CARI_AKTARIM or bool(hedef_id and t_sekil))
                   and t_banka is not None),
            basari=lambda s: (f"Tahsilat kaydedildi — İşlem no: {s.islem_id} — {tmmap[tcid].ad} "
                              f"{tl(t_tutar)} "
                              + (f"→ {hedef_ad} hesabına aktarıldı" if t_hesap == schema.CARI_AKTARIM
                                 else f"({hesap_secenek[t_hesap]}"
                                      + (f" → {s.banka_ad}" if s.banka_ad else "") + ")")
                              + f", {s.taksit_sayisi} taksite işlendi."
                              + (f" POS komisyonu {tl(s.komisyon)} gider yazıldı."
                                 if s.komisyon > 0 else "")
                              + (f" Para {gunlu(s.banka_gunu)} günü bankaya geçer."
                                 if s.banka_gunu else "")
                              ),
            temizle=lambda: surum_artir("tahsilat"))


# ---------------------------------------------------------------------------
# ALIŞ
# ---------------------------------------------------------------------------
def alis_ekrani() -> None:
    if (git := st.session_state.pop("_git_duzenle", None)):
        alis_duzenlemeyi_baslat(git)
    ozet = st.session_state.get(ALIS_OZET)
    if ozet:
        fatura_ozeti_sayfasi(ozet["cari"], ozet["islem"], alis_mi=True)
        return
    if st.session_state.get(ALIS_DUZENLE):
        alis_duzenleme_ekrani()
        return
    kayit_sonucu_goster("alis")
    if not tedarikciler:
        st.info("Alış için önce Cariler ekranından bir tedarikçi ekleyin.")
        return
    tmap = {c.cari_id: c for c in tedarikciler}
    v = surum("alis")
    tedarikci_id, degisiyor = cari_sec(
        "Tedarikçi", tmap, f"alis_tedarikci_{v}", "alis", "alis_k_urun_sec",
        lambda b: ":gray[Tedarikçiye {}:] **:orange[{}]**".format(*tedarikci_borc_metni(b)),
        "Alış için önce tedarikçiyi seçin; ardından ürünleri ekleyin.")
    if not tedarikci_id:
        return
    onceki = cari.bakiye(R, tedarikci_id)
    ne, tutar = tedarikci_borc_metni(onceki)

    satirlar_a = kart_sepeti(ALIS_SEPET, "alis_k_", "alis_fiyat", stok_uyarisi=False)
    if not satirlar_a:
        urun_boslugu()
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
    if ara_a is not None:
        adet = sum(int(s["adet"]) for s in satirlar_a)
        sonra = onceki - ara_a if odeme == "VERESIYE" else onceki
        ne2, tutar2 = tedarikci_borc_metni(sonra)
        ozet_kutusu([(f"Bu alış ({adet} adet)", tl(ara_a)), (f"Önceki {ne}", tutar)],
                    (f"Alıştan sonra {ne2}", tutar2), "ozet_alis")
    with st.expander("📝 Not ekle (isteğe bağlı)",
                     expanded=bool(st.session_state.get(f"alis_aciklama_{v}"))):
        aciklama_a = st.text_input("Not", placeholder="ör. fatura no", key=f"alis_aciklama_{v}")
    if ara_a is not None:
        fatura_onizleme(satirlar_a, tmap[tedarikci_id].ad, onceki, tip="ALIS",
                        pesin=odeme == "PESIN")
    st.caption("Kaydedilince ürünlerin alış fiyatı bu alıştaki birim fiyatla güncellenir.")

    def temizle():
        for s in st.session_state.get(ALIS_SEPET, []):
            sepetten_cikar(ALIS_SEPET, "alis_k_", s["varyant_id"])
        st.session_state[ALIS_SEPET] = []
        surum_artir("alis")

    def basari(iid):
        st.session_state[ALIS_OZET] = {"cari": tedarikci_id, "islem": iid}
        return f"Alış kaydedildi — İşlem no: {iid} — {tl(ara_a)}"

    def sorgu(kimlik):
        i = islem_durumu(R, kimlik)
        if not i:
            return None
        st.session_state[ALIS_OZET] = {"cari": i["cari_id"], "islem": kimlik}
        return f"Alış kaydedilmiş: {kimlik} — {tl(i['toplam'])}"

    with alt_cubuk("alis"):
        c1, c2 = st.columns([1, 1], vertical_alignment="center")
        c1.markdown(f":gray[{sayim_metni(satirlar_a)}]  \n"
                    f"**{tl(ara_a) if ara_a is not None else '—'}**")
        with c2:
            kayit_dugmesi(
                "alis", "✔ Alışı kaydet",
                lambda kimlik: alis.alis(R, K, cari_id=tedarikci_id, satirlar=list(satirlar_a),
                                         pesin=odeme == "PESIN", odeme_hesabi=hesap_a,
                                         banka_id=banka_degeri(f"alis_hesap_{v}_banka", hesap_a)
                                         if odeme == "PESIN" else "",
                                         aciklama=aciklama_a, aktarim_cari_id=karsi_a,
                                         islem_id=kimlik),
                tur="ALIS", hazir=not degisiyor and not asim_a and ara_a is not None,
                basari=basari, temizle=temizle, durum_sorgu=sorgu)


# ---------------------------------------------------------------------------
# FATURA İADE: satış iade (müşteri malı geri getirdi) / alış iade (tedarikçiye geri)
# ---------------------------------------------------------------------------
def iade_ekrani(satis_iadesi: bool) -> None:
    ad = "siade" if satis_iadesi else "aiade"
    onek, skey = f"{ad}_k_", f"sepet_{ad}"
    kayit_sonucu_goster(ad)
    liste = musteriler if satis_iadesi else tedarikciler
    kim = "müşteri" if satis_iadesi else "tedarikçi"
    if not liste:
        st.info(f"İade için önce Cariler ekranından bir {kim} ekleyin.")
        return
    cmap = {c.cari_id: c for c in liste}
    v = surum(ad)
    borc_metni = musteri_borc_metni if satis_iadesi else tedarikci_borc_metni
    borc_basi = "Şu anki" if satis_iadesi else "Tedarikçiye"
    cari_id, degisiyor = cari_sec(
        kim.capitalize(), cmap, f"{ad}_cari_{v}", ad, f"{onek}urun_sec",
        lambda b: ":gray[{} {}:] **:orange[{}]**".format(borc_basi, *borc_metni(b)),
        f"İade için önce {kim}yi seçin; ardından geri "
        + ("gelen" if satis_iadesi else "gönderilen") + " ürünleri ekleyin.")
    if not cari_id:
        return
    onceki = cari.bakiye(R, cari_id)
    ne, tutar = borc_metni(onceki)

    satirlar = kart_sepeti(skey, onek, "satis_fiyat" if satis_iadesi else "alis_fiyat",
                           stok_uyarisi=not satis_iadesi,
                           parcali="iade" if satis_iadesi else "")
    if not satirlar:
        urun_boslugu()
        return
    toplam = ara_toplam(satirlar)
    if toplam is not None:
        adet = sum(int(s["adet"]) for s in satirlar)
        # Satış iadesi müşterinin borcunu, alış iadesi tedarikçiye borcumuzu azaltır
        sonra = onceki - toplam if satis_iadesi else onceki + toplam
        ne2, tutar2 = borc_metni(sonra)
        ozet_kutusu([(f"Bu iade ({adet} adet)", tl(toplam)), (f"Önceki {ne}", tutar)],
                    (f"İadeden sonra {ne2}", tutar2), f"ozet_{ad}")
    with st.expander("📝 Not ekle (isteğe bağlı)",
                     expanded=bool(st.session_state.get(f"{ad}_aciklama_{v}"))):
        aciklama = st.text_input("Not", placeholder="ör. hasarlı geldi",
                                 key=f"{ad}_aciklama_{v}")
    if toplam is not None:
        fatura_onizleme(satirlar, cmap[cari_id].ad, onceki,
                        tip="SATIS_IADE" if satis_iadesi else "ALIS_IADE")
    st.caption("Ürünler stoğa geri girer, tutar müşterinin borcundan düşer."
               if satis_iadesi else
               "Ürünler stoktan düşer, tutar tedarikçiye borcumuzdan düşer.")
    stok_asimi = not satis_iadesi and not EKSI_STOK_IZNI and any(
        int(s["adet"]) > next((x.stok for x in aktif_varyantlar
                               if x.varyant_id == s["varyant_id"]), 0) for s in satirlar)

    def temizle():
        for s in st.session_state.get(skey, []):
            sepetten_cikar(skey, onek, s["varyant_id"])
        st.session_state[skey] = []
        surum_artir(ad)

    def kaydet(kimlik):
        fn = fatura_iade.satis_iade if satis_iadesi else fatura_iade.alis_iade
        kw = {} if satis_iadesi else {"eksi_stok_izni": EKSI_STOK_IZNI}
        return fn(R, K, cari_id=cari_id, satirlar=list(satirlar), aciklama=aciklama,
                  islem_id=kimlik, **kw)

    tip_ad = "Satış iadesi" if satis_iadesi else "Alış iadesi"
    with alt_cubuk(ad):
        c1, c2 = st.columns([1, 1], vertical_alignment="center")
        c1.markdown(f":gray[{sayim_metni(satirlar)}]  \n"
                    f"**{tl(toplam) if toplam is not None else '—'}**")
        with c2:
            kayit_dugmesi(
                ad, "✔ İadeyi kaydet", kaydet,
                tur="SATIS_IADE" if satis_iadesi else "ALIS_IADE",
                hazir=not degisiyor and toplam is not None and not stok_asimi and not parca_eksik(satirlar),
                basari=lambda iid: f"{tip_ad} kaydedildi — İşlem no: {iid} — {tl(toplam)}",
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
                                                aktarim_key=f"odm_aktar_{ocid}_{v}", haric=ocid,
                                                kart=True)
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
                                            banka_id=banka_degeri(f"odm_hesap_{v}_banka", o_hesap),
                                           aciklama=o_aciklama, aktarim_cari_id=karsi_o,
                                           islem_id=kimlik),
            tur="ODEME", hazir=o_tutar > 0 and not asim_o,
            basari=lambda iid: (f"Ödeme kaydedildi — İşlem no: {iid} — {omap[ocid].ad} "
                                f"{tl(o_tutar)} {yer_metni(o_hesap, karsi_o)}"),
            temizle=lambda: surum_artir("odeme"))


# ---------------------------------------------------------------------------
# DEVİR (programdan önceki borç / alacak)
# ---------------------------------------------------------------------------
DEVIR_TURLERI = ["Cari", "Stok", "Kasa / Banka", "Yıl sonu"]


def devir_ekrani() -> None:
    """Programdan önceki durum: cari bakiyesi, depodaki stok veya kasa/banka parası."""
    st.session_state.setdefault("devir_tur", DEVIR_TURLERI[0])
    tur = st.segmented_control("Devir türü", DEVIR_TURLERI, key="devir_tur",
                               format_func={"Cari": "👥 Cari", "Stok": "📦 Stok",
                                            "Kasa / Banka": "🏦 Kasa / Banka",
                                            "Yıl sonu": "📅 Yıl sonu"}.get)
    if tur is None:
        tur = st.session_state.get("_son_devir_tur", DEVIR_TURLERI[0])
    st.session_state["_son_devir_tur"] = tur
    {"Cari": cari_devir_ekrani, "Stok": stok_devir_ekrani,
     "Kasa / Banka": kasa_devir_ekrani,
     "Yıl sonu": yil_sonu_ekrani}.get(tur, cari_devir_ekrani)()


def yil_sonu_ekrani() -> None:
    """Yıl sonu devir bakiyesi: bir yıldan ötekine devreden bakiyeler (bilgi amaçlı)."""
    st.subheader("📅 Yıl sonu devir bakiyesi")
    bu_yil = bugun().year
    yillar = list(range(bu_yil, 2024, -1))
    yil = st.selectbox("Yıl", yillar, key="yil_sonu_yil",
                       format_func=lambda y: f"{y}'den {y + 1}'ye devir")
    d = rapor.yil_sonu_devri(R, yil)
    if d.bitti:
        st.info(f"**{d.yil}'den {d.yil + 1}'ye devir bakiyesi** — 31.12.{d.yil} gün sonu "
                f"itibarıyla {d.yil + 1} yılına devreden bakiyeler.")
    else:
        st.info(f"**{d.yil}'den {d.yil + 1}'ye devir bakiyesi** — {d.yil} henüz bitmedi; "
                f"bugün ({gosterim(d.tarih)}) itibarıyla devredecek bakiyeler. Yıl bitince "
                f"31.12.{d.yil} kapanışı görünür.")
    st.caption("Bilgi amaçlıdır, kayıt yazmaz: program bakiyeleri yeni yıla kendiliğinden "
               "devreder, ayrıca devir girmeniz gerekmez.")
    m1, m2 = st.columns(2)
    m1.metric("Kasa + banka", tl(d.kasa_toplam))
    m2.metric("Stok (alış fiyatıyla)", tl(d.stok_degeri))
    st.caption(f"Stokta {d.stok_adet} adet ürün")
    m3, m4 = st.columns(2)
    m3.metric("Bize borçlu", tl(d.bize_borclu))
    m4.metric("Biz borçluyuz", tl(d.biz_borcluyuz))

    st.markdown("**Kasa / Banka**")
    st.dataframe(pd.DataFrame([{"Hesap": ad, "Devreden": tl(b)} for ad, b in d.hesaplar]),
                 hide_index=True, width="stretch")
    st.markdown("**Cariler**")
    if not d.cariler:
        st.caption("Devreden cari bakiyesi yok.")
    else:
        st.dataframe(pd.DataFrame([{
            "Cari": c.ad, "Tip": "Müşteri" if c.tip == "MUSTERI" else "Tedarikçi",
            "Durum": "Bize borçlu" if c.bakiye > 0 else "Biz borçluyuz",
            "Devreden": tl(abs(c.bakiye)),
        } for c in d.cariler]), hide_index=True, width="stretch")


def stok_devir_ekrani() -> None:
    kayit_sonucu_goster("stok_devir")
    st.caption("Programı kullanmaya başlamadan önce depoda olan ürünleri bir kez girin. "
               "Stok artar; kasaya ve cariye dokunmaz, alış/kâr raporuna girmez. Birim fiyat "
               "alış fiyatıdır: girilirse ürünün alış fiyatı da güncellenir.")
    satirlar_s = kart_sepeti("sepet_stok_devir", "sdv_k_", "alis_fiyat", stok_uyarisi=False)
    if not satirlar_s:
        return
    v = surum("stok_devir")
    aciklama_s = st.text_input("Açıklama", placeholder="ör. 2025 sonu sayım",
                               key=f"sdv_aciklama_{v}")
    adet_s = sum(int(x["adet"]) for x in satirlar_s)

    def temizle():
        st.session_state["sepet_stok_devir"] = []
        kalici_temizle("sdv_k_")
        surum_artir("stok_devir")

    with alt_cubuk("stok_devir"):
        kayit_dugmesi(
            "stok_devir", f"✔ Stok devrini kaydet ({adet_s} adet)",
            lambda kimlik: stok.stok_devri(R, K, satirlar=list(satirlar_s),
                                           aciklama=aciklama_s, islem_id=kimlik),
            tur="DEPO_GIRIS", hazir=ara_toplam(satirlar_s) is not None,
            basari=lambda iid: f"Stok devri kaydedildi — İşlem no: {iid} — {adet_s} adet",
            temizle=temizle)


def kasa_devir_ekrani() -> None:
    kayit_sonucu_goster("kasa_devir")
    st.caption("Programı kullanmaya başlamadan önce kasada ve bankada olan "
               "para. Her hesap (her banka) için bir kez girilir; gelir sayılmaz.")
    acilislar = kasa.gecerli_acilislar(R)
    v = surum("kasa_devir")
    hesap = st.radio("Hesap *", ["NAKIT", "BANKA"], format_func=HESAP_AD.get, horizontal=True,
                     index=1, key=f"kdv_hesap_{v}")
    k_banka = banka_sec(f"kdv_banka_{v}") if hesap == "BANKA" else ""
    if k_banka is None:
        return
    ad = kasa.hesap_etiketi(R, hesap, k_banka)
    anahtar = kasa.acilis_anahtari(hesap, k_banka)
    if anahtar in acilislar:
        a = acilislar[anahtar]
        st.info(f"{ad} devri zaten girilmiş: {tl(a['toplam'])} "
                f"({gosterim(a['tarih'])}). Değiştirmek için "
                f"{'Banka' if hesap == 'BANKA' else 'Kasa'} > Açılış tablosunda satırı "
                "işaretleyip silin, sonra yeniden girin.")
        return
    k_tutar = tutar_girisi("Tutar *", key=f"kdv_tutar_{anahtar}_{v}",
                           yardim="Devir tarihindeki hesap bakiyesi.")
    k_tarih = st.date_input("Devir tarihi *", value=bugun(), max_value=bugun(),
                            format="DD.MM.YYYY", key=f"kdv_tarih_{v}")
    k_aciklama = st.text_input("Açıklama", key=f"kdv_aciklama_{v}")
    with alt_cubuk("kasa_devir"):
        kayit_dugmesi(
            "kasa_devir", f"✔ {ad} devrini kaydet ({tl(k_tutar)})",
            lambda kimlik: kasa.acilis_bakiyesi(R, K, hesap=hesap, tutar=k_tutar, tarih=k_tarih,
                                                aciklama=k_aciklama, banka_id=k_banka,
                                                islem_id=kimlik),
            tur="ACILIS", hazir=k_tutar > 0,
            basari=lambda iid: f"{ad} devri kaydedildi — İşlem no: {iid} — {tl(k_tutar)}",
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
    """Satış, alış ve iadeleri tek 'Fatura' başlığında: önce tür seçilir (yasal fatura
    kesilmez). Düğmeler 2×2: Satış / Alış, altında Satış iade / Alış iade."""
    st.session_state.setdefault("fatura_tur", FATURA_TURLERI[0])
    tur = st.segmented_control("Fatura türü", FATURA_TURLERI, key="fatura_tur",
                               format_func=lambda t: f"{FATURA_SIMGE.get(t, '')} {t}",
                               label_visibility="collapsed", width="stretch")
    if tur is None:  # seçili olana tekrar basınca boşalmasın
        tur = st.session_state.get("_son_fatura_tur", FATURA_TURLERI[0])
    st.session_state["_son_fatura_tur"] = tur
    {"Satış": satis_ekrani, "Alış": alis_ekrani,
     "Satış iade": lambda: iade_ekrani(True),
     "Alış iade": lambda: iade_ekrani(False)}.get(tur, satis_ekrani)()


{
    "📄 Fatura": fatura_ekrani, "💵 Tahsilat": tahsilat_ekrani,
    "📤 Ödeme": odeme_ekrani, "📒 Devir": devir_ekrani,
}.get(secim, fatura_ekrani)()
