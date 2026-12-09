from datetime import timedelta
from decimal import Decimal

import pandas as pd
import streamlit as st

from core import schema
from services import alis, cari, gider, satis, stok
from services.ortak import IsKuraliHatasi, satirlari_coz
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import (
    adet_girisi, bekleyen_bildirimi_goster, kaydet, kullanici, repo, tutar_girisi,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

HESAP_AD = {"NAKIT": "Nakit", "BANKA": "Banka", "POS": "POS"}
# Eksi stok izni Ayarlar ekranında (Faz 5) açılabilecek; o zamana kadar varsayılan kapalı.
EKSI_STOK_IZNI = bool(st.session_state.get("ayar_eksi_stok_izni", False))

st.title("➕ İşlem Gir")

aktif_varyantlar = stok.varyant_listesi(R, sadece_aktif=True)
cariler = cari.cari_listesi(R)
musteriler = [c for c in cariler if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id)]
tedarikciler = [c for c in cariler if c.tip == "TEDARIKCI"]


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
            c1, c2, c3 = st.columns([1, 2, 1], vertical_alignment="bottom")
            with c1:
                adet = adet_girisi("Adet", key=f"{skey}_adet_{vid}", deger=1, en_az=1)
            with c2:
                fiyat = tutar_girisi("Birim fiyat", key=f"{skey}_fiyat_{vid}",
                                     deger=getattr(v, fiyat_alani))
            if c3.form_submit_button("Sepete ekle"):
                satirlar.append({"varyant_id": vid, "adet": adet, "birim_fiyat": str(fiyat)})

    if not satirlar:
        st.caption("Sepet boş.")
        return []

    istenen: dict[str, int] = {}
    for s in satirlar:
        istenen[s["varyant_id"]] = istenen.get(s["varyant_id"], 0) + int(s["adet"])
    for i, s in enumerate(satirlar):
        v = vmap.get(s["varyant_id"])
        ad = v.etiket if v else "(pasif/bulunamadı)"
        c1, c2, c3 = st.columns([6, 3, 1], vertical_alignment="center")
        c1.write(ad)
        c2.write(f"{s['adet']} × {tl(s['birim_fiyat'])} = **{tl(Decimal(s['birim_fiyat']) * int(s['adet']))}**")
        if c3.button("🗑", key=f"{skey}_sil_{i}", help="Satırı çıkar"):
            satirlar.pop(i)
            st.rerun()
        if stok_uyarisi and v and istenen[s["varyant_id"]] > v.stok and not EKSI_STOK_IZNI:
            ad_kisa = " ".join(p for p in (v.urun_ad, v.renk, v.ebat) if p)
            st.warning(f"Yetersiz stok: {ad_kisa} için stokta {v.stok} adet var.")
    return satirlar


def sepeti_bosalt(anahtar: str, *ek_anahtarlar: str) -> None:
    st.session_state[f"sepet_{anahtar}"] = []
    for k in ek_anahtarlar:
        st.session_state.pop(k, None)


def ara_toplam(satirlar: list[dict]):
    try:
        return satis.ozet_hesapla(satirlari_coz(satirlar, fiyat_sifir_olabilir=True), 0).ara_toplam
    except IsKuraliHatasi:
        return None


tab_satis, tab_alis, tab_tahsilat, tab_odeme, tab_gider = st.tabs(
    ["🛒 Satış", "📥 Alış", "💵 Tahsilat", "📤 Ödeme", "🧾 Gider"]
)

# ---------------------------------------------------------------------------
# SATIŞ (peşin)
# ---------------------------------------------------------------------------
with tab_satis:
    st.caption("Ödeme şekli: **Peşin**. Taksitli ve açık hesap satış bir sonraki aşamada eklenecek.")
    satirlar = sepet("satis", "satis_fiyat", stok_uyarisi=True)
    if satirlar:
        ara = ara_toplam(satirlar)
        c1, c2, c3 = st.columns(3)
        with c1:
            indirim = tutar_girisi("İndirim", key="satis_indirim")
        c2.metric("Ara toplam", tl(ara))
        if indirim > ara:
            c3.metric("Toplam", "—")
            st.error("İndirim ara toplamdan büyük olamaz.")
        else:
            c3.metric("Toplam", tl(ara - indirim))

        mmap = {c.cari_id: c for c in musteriler}
        with st.form("satis_kaydet"):
            musteri_id = st.selectbox(
                "Müşteri (isteğe bağlı)", [""] + list(mmap),
                format_func=lambda i: mmap[i].etiket if i else f"— {schema.PERAKENDE_CARI_AD} —",
            )
            hesap = st.radio("Ödeme hesabı *", list(HESAP_AD), format_func=HESAP_AD.get,
                             horizontal=True)
            aciklama = st.text_input("Açıklama")
            with st.expander("🚚 Teslimat / montaj"):
                teslimat_var = st.checkbox("Teslimat kaydı aç")
                t1, t2 = st.columns(2)
                t_tarih = t1.date_input("Planlanan tarih", value=bugun() + timedelta(days=1),
                                        format="DD.MM.YYYY")
                t_montaj = t2.checkbox("Montaj yapılacak")
                t_adres = st.text_area("Teslimat adresi", height=70,
                                       placeholder="Boş bırakılırsa müşterinin kayıtlı adresi kullanılır.")
                t_not = st.text_input("Teslimat notu")
            if st.form_submit_button("Satışı kaydet", type="primary"):
                teslimat = (satis.TeslimatGirdisi(planlanan_tarih=t_tarih, adres=t_adres,
                                                  montaj=t_montaj, notlar=t_not)
                            if teslimat_var else None)

                def _satis_kaydet():
                    iid = satis.pesin_satis(
                        R, K, satirlar=list(satirlar), odeme_hesabi=hesap, indirim=indirim,
                        cari_id=musteri_id or None, aciklama=aciklama, teslimat=teslimat,
                        eksi_stok_izni=EKSI_STOK_IZNI)
                    sepeti_bosalt("satis", "satis_indirim")
                    return iid

                kaydet("satis", _satis_kaydet,
                       basari=lambda iid: f"Satış kaydedildi: {tl(ara - indirim)} ({HESAP_AD[hesap]}) — {iid}",
                       imza=(tuple(tuple(sorted(s.items())) for s in satirlar), str(indirim),
                             musteri_id, hesap))

# ---------------------------------------------------------------------------
# ALIŞ
# ---------------------------------------------------------------------------
with tab_alis:
    if not tedarikciler:
        st.info("Alış için önce Cariler ekranından bir tedarikçi ekleyin.")
    else:
        tmap = {c.cari_id: c for c in tedarikciler}
        tedarikci_id = st.selectbox("Tedarikçi *", list(tmap), index=None,
                                    placeholder="Tedarikçi seçin…", key="alis_tedarikci",
                                    format_func=lambda i: tmap[i].etiket)
        satirlar_a = sepet("alis", "alis_fiyat", stok_uyarisi=False)
        if satirlar_a:
            ara_a = ara_toplam(satirlar_a)
            st.metric("Toplam", tl(ara_a))
            c1, c2 = st.columns(2)
            odeme = c1.radio("Ödeme", ["VERESIYE", "PESIN"], horizontal=True, key="alis_odeme",
                             format_func={"VERESIYE": "Veresiye (tedarikçiye borç)",
                                          "PESIN": "Peşin ödendi"}.get)
            hesap_a = None
            if odeme == "PESIN":
                hesap_a = c2.radio("Ödeme hesabı *", list(HESAP_AD), format_func=HESAP_AD.get,
                                   horizontal=True, key="alis_hesap")
            with st.form("alis_kaydet"):
                aciklama_a = st.text_input("Açıklama", placeholder="ör. fatura no")
                st.caption("Kaydedilince varyantların alış fiyatı bu alıştaki birim fiyatla güncellenir.")
                if st.form_submit_button("Alışı kaydet", type="primary"):
                    def _alis_kaydet():
                        iid = alis.alis(R, K, cari_id=tedarikci_id, satirlar=list(satirlar_a),
                                        pesin=odeme == "PESIN", odeme_hesabi=hesap_a,
                                        aciklama=aciklama_a)
                        sepeti_bosalt("alis")
                        return iid

                    kaydet("alis", _alis_kaydet,
                           basari=lambda iid: f"Alış kaydedildi: {tl(ara_a)} — {iid}",
                           imza=(tuple(tuple(sorted(s.items())) for s in satirlar_a),
                                 tedarikci_id, odeme, hesap_a))

# ---------------------------------------------------------------------------
# TAHSİLAT / ÖDEME (Faz 3)
# ---------------------------------------------------------------------------
with tab_tahsilat:
    st.info("Müşteriden tahsilat ve taksit dağıtımı bir sonraki aşamada (Faz 3) eklenecek.")
with tab_odeme:
    st.info("Tedarikçiye ödeme bir sonraki aşamada (Faz 3) eklenecek.")

# ---------------------------------------------------------------------------
# GİDER
# ---------------------------------------------------------------------------
with tab_gider:
    with st.form("gider_kaydet", clear_on_submit=True):
        c1, c2 = st.columns(2)
        kategori = c1.selectbox("Kategori *", schema.VARSAYILAN_GIDER_KATEGORILERI)
        with c2:
            tutar_g = tutar_girisi("Tutar *", key="gider_tutar")
        hesap_g = st.radio("Ödeme hesabı *", list(HESAP_AD), format_func=HESAP_AD.get,
                           horizontal=True)
        aciklama_g = st.text_input("Açıklama")
        if st.form_submit_button("Gideri kaydet", type="primary"):
            kaydet("gider",
                   lambda: gider.gider(R, K, kategori=kategori, tutar=tutar_g,
                                       odeme_hesabi=hesap_g, aciklama=aciklama_g),
                   basari=f"Gider kaydedildi: {kategori} {tl(tutar_g)} ({HESAP_AD[hesap_g]})",
                   imza=(kategori, str(tutar_g), hesap_g, aciklama_g))

    son = [i for i in R.read(schema.ISLEMLER) if i["tip"] == "GIDER"][-5:]
    if son:
        st.caption("Son giderler")
        st.dataframe(pd.DataFrame([{
            "Tarih": gosterim(i["tarih"]), "Kategori": i["gider_kategori"],
            "Tutar": tl(i["toplam"]), "Hesap": HESAP_AD.get(i["odeme_hesabi"], ""),
            "Açıklama": i["aciklama"],
        } for i in reversed(son)]), hide_index=True)
