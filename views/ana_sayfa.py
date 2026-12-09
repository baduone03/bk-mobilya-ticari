import pandas as pd
import streamlit as st

from services import cari, rapor, stok, taksit, teslimat
from utils import telefon
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import bekleyen_bildirimi_goster, repo, metrik

bekleyen_bildirimi_goster()
R = repo()
g = bugun()

st.title("🏠 Ana Sayfa")
st.caption(f"Bugün: {gosterim(g)}")

# --- Bugün ve kasa ---------------------------------------------------------------
ozet = rapor.gunluk_ozet(R, g)
kasa = rapor.kasa_bakiyeleri(R)
c1, c2 = st.columns(2)
metrik(c1, "Bugünkü satış", tl(ozet.satis_toplami), f"{ozet.satis_sayisi} işlem")
metrik(c2, "Bugünkü tahsilat", tl(ozet.tahsilat_toplami), f"{ozet.tahsilat_sayisi} işlem")
k1, k2, k3, k4 = st.columns(4)
k1.metric("Nakit", tl(kasa["NAKIT"]))
k2.metric("Banka", tl(kasa["BANKA"]))
k3.metric("POS", tl(kasa["POS"]))
k4.metric("Kasa toplamı", tl(sum(kasa.values())))

st.divider()

# --- Taksitler ---------------------------------------------------------------------
tum = taksit.taksitler(R)
gec = taksit.filtrele(tum, "GECIKEN", g)
bugunku = taksit.filtrele(tum, "BUGUN", g)
hafta = taksit.filtrele(tum, "BU_HAFTA", g)

st.subheader("📅 Taksitler")
t1, t2, t3 = st.columns(3)
metrik(t1, "Geciken", tl(sum((t.kalan for t in gec), 0)), f"{len(gec)} taksit")
metrik(t2, "Bugün vadesi gelen", tl(sum((t.kalan for t in bugunku), 0)), f"{len(bugunku)} taksit")
metrik(t3, "7 gün içinde", tl(sum((t.kalan for t in hafta), 0)), f"{len(hafta)} taksit")


def taksit_tablosu(liste):
    st.dataframe(pd.DataFrame([{
        "Müşteri": cari.cari_etiketi(t.cari_ad, t.telefon), "Taksit": f"{t.sira}/{t.taksit_sayisi}",
        "Vade": gosterim(t.vade), "Kalan": tl(t.kalan),
        "Durum": f"{t.gecikme_gunu(g)} gün gecikti" if t.gecikmis(g) else
                 ("Bugün" if t.vade == g else ""),
    } for t in liste]), hide_index=True)


if gec:
    with st.expander(f"⚠️ Geciken taksitler ({len(gec)})", expanded=True):
        taksit_tablosu(gec)
if hafta:
    with st.expander(f"Bugün ve bu hafta vadesi gelenler ({len(hafta)})", expanded=True):
        taksit_tablosu(hafta)
if not gec and not hafta:
    st.success("Geciken veya bu hafta vadesi gelen taksit yok.")
st.page_link("views/taksitler.py", label="Taksitler ekranına git →", icon="📅")

st.divider()

# --- Kritik stok ve teslimatlar -------------------------------------------------
s1, s2 = st.columns(2)
with s1:
    st.subheader("📦 Kritik stok")
    kritik = stok.kritik_varyantlar(R)
    if not kritik:
        st.success("Kritik seviyede ürün yok.")
    else:
        st.dataframe(pd.DataFrame([{
            "Ürün": " – ".join(p for p in (v.urun_ad, v.renk, v.ebat) if p),
            "Stok": v.stok, "Kritik sv.": v.kritik_seviye,
        } for v in kritik]), hide_index=True)
with s2:
    st.subheader("🚚 Bu haftaki teslimatlar")
    tes = teslimat.bu_haftaki_teslimatlar(R, g)
    if not tes:
        st.success("Bu hafta bekleyen teslimat yok.")
    else:
        st.dataframe(pd.DataFrame([{
            "Tarih": gosterim(t.planlanan_tarih) + (" ⚠️" if t.gecikmis(g) else ""),
            "Müşteri": t.cari_ad, "Telefon": telefon.gosterim(t.telefon),
            "Montaj": "Evet" if t.montaj else "",
        } for t in tes]), hide_index=True)
        st.page_link("views/teslimat.py", label="Teslimat ekranına git →", icon="🚚")
