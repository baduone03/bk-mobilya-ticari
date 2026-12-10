from datetime import timedelta

import pandas as pd
import streamlit as st

from services import cari
from utils import telefon
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import bekleyen_bildirimi_goster, kaydet, kullanici, repo, metrik

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

TIP_AD = {"MUSTERI": "Müşteri", "TEDARIKCI": "Tedarikçi"}


def durum(bakiye, tip: str) -> str:
    if bakiye > 0:
        return "Bize borçlu" if tip == "MUSTERI" else "Tedarikçide avansımız"
    if bakiye < 0:
        return "Müşteri avansı (biz borçluyuz)" if tip == "MUSTERI" else "Biz borçluyuz"
    return "—"


st.title("👥 Cariler")
cariler = cari.cari_listesi(R)
tab_liste, tab_ekle, tab_duzenle, tab_ekstre = st.tabs(
    ["📋 Liste", "➕ Yeni cari", "✏️ Düzenle", "📄 Hesap ekstresi"]
)

# ---------------------------------------------------------------------------
with tab_liste:
    c1, c2 = st.columns([1, 2])
    tip_sec = c1.radio("Tip", ["Tümü", "Müşteri", "Tedarikçi"], horizontal=True, key="cari_tip")
    arama = c2.text_input("Ara", placeholder="Ad…", key="cari_ara").strip().casefold()
    tip_kod = {"Müşteri": "MUSTERI", "Tedarikçi": "TEDARIKCI"}.get(tip_sec)
    gosterilen = [c for c in cariler
                  if (tip_kod is None or c.tip == tip_kod) and (not arama or arama in c.ad.casefold())]

    oz = cari.bakiye_ozeti(cariler)
    m1, m2 = st.columns(2)
    metrik(m1, "Müşterilerden alacağımız", tl(oz.musteri_alacagimiz),
           f"Müşteri avansları (bizim borcumuz): {tl(oz.musteri_avanslari)}")
    metrik(m2, "Tedarikçilere borcumuz", tl(oz.tedarikci_borcumuz),
           f"Tedarikçideki avanslarımız: {tl(oz.tedarikci_avanslari)}")

    if not gosterilen:
        st.info("Kayıt yok.")
    else:
        st.dataframe(pd.DataFrame([{
            "Ad": c.ad, "Tip": TIP_AD.get(c.tip, c.tip), "Telefon": telefon.gosterim(c.telefon),
            "Adres": c.adres, "Bakiye": tl(abs(c.bakiye)), "Durum": durum(c.bakiye, c.tip),
        } for c in gosterilen]), hide_index=True)

# ---------------------------------------------------------------------------
with tab_ekle:
    with st.form("cari_ekle", clear_on_submit=True):
        tip = st.radio("Tip *", list(TIP_AD), format_func=TIP_AD.get, horizontal=True)
        ad = st.text_input("Ad / Unvan *")
        tel = st.text_input("Telefon", placeholder="0532 123 45 67")
        adres = st.text_area("Adres", height=80)
        notlar = st.text_area("Notlar", height=60)
        st.caption("Yalnızca ad, telefon ve adres tutulur. TC kimlik, kart veya IBAN bilgisi girmeyin.")
        if st.form_submit_button("Cariyi kaydet", type="primary"):
            kaydet("cari_ekle",
                   lambda: cari.cari_ekle(R, K, tip=tip, ad=ad, telefon=tel, adres=adres, notlar=notlar),
                   basari=f"Cari eklendi: {ad.strip()}",
                   imza=(tip, ad.strip().casefold(), tel.strip()),
                   uyari=cari.ayni_ad_uyarisi(R, tip, ad))

# ---------------------------------------------------------------------------
with tab_duzenle:
    duzenlenebilir = [c for c in cariler if not cari.sabit_mi(c.cari_id)]
    if not duzenlenebilir:
        st.info("Düzenlenecek cari yok.")
    else:
        cmap = {c.cari_id: c for c in duzenlenebilir}
        cid = st.selectbox("Cari", list(cmap), key="cari_duzenle_sec",
                           format_func=lambda i: f"{cmap[i].etiket} — {TIP_AD.get(cmap[i].tip, '')}")
        c = cmap[cid]
        with st.form(f"cari_duzenle_{cid}"):
            yeni_ad = st.text_input("Ad / Unvan *", value=c.ad)
            yeni_tel = st.text_input("Telefon", value=telefon.gosterim(c.telefon))
            yeni_adres = st.text_area("Adres", value=c.adres, height=80)
            yeni_not = st.text_area("Notlar", value=c.notlar, height=60)
            if st.form_submit_button("Değişiklikleri kaydet", type="primary"):
                kaydet("cari_guncelle",
                       lambda: cari.cari_guncelle(R, K, cid, ad=yeni_ad, telefon=yeni_tel,
                                                  adres=yeni_adres, notlar=yeni_not),
                       basari="Cari güncellendi.",
                       uyari=cari.ayni_ad_uyarisi(R, c.tip, yeni_ad, haric=cid))

# ---------------------------------------------------------------------------
with tab_ekstre:
    emap = {c.cari_id: c for c in cariler}
    eid = st.selectbox("Cari", list(emap), key="ekstre_cari",
                       format_func=lambda i: f"{emap[i].etiket} — {TIP_AD.get(emap[i].tip, '')}")
    c1, c2 = st.columns(2)
    bas = c1.date_input("Başlangıç", value=bugun() - timedelta(days=90), format="DD.MM.YYYY",
                        key="ekstre_bas")
    bit = c2.date_input("Bitiş", value=bugun(), format="DD.MM.YYYY", key="ekstre_bit")
    try:
        e = cari.ekstre(R, eid, bas, bit)
    except ValueError as hata:
        st.error(str(hata))
    else:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Devreden", tl(e.devir))
        m2.metric("Borç", tl(e.toplam_borc))
        m3.metric("Alacak", tl(e.toplam_alacak))
        metrik(m4, "Bakiye", tl(abs(e.son_bakiye)), durum(e.son_bakiye, emap[eid].tip))
        if not e.satirlar:
            st.info("Bu tarih aralığında hareket yok.")
        else:
            st.dataframe(pd.DataFrame([{
                "Tarih": gosterim(s.tarih), "Açıklama": s.aciklama, "İşlem": s.islem_id,
                "Borç": tl(s.borc) if s.borc else "", "Alacak": tl(s.alacak) if s.alacak else "",
                "Bakiye": tl(s.bakiye),
            } for s in e.satirlar]), hide_index=True)
        st.caption("Bakiye = borç − alacak. Pozitif: cari bize borçlu; negatif: biz cariye borçluyuz.")
