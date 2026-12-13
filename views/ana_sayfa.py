import pandas as pd
import streamlit as st

from services import kart, rapor, stok
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import bekleyen_bildirimi_goster, genis_dugme, metrik, repo

bekleyen_bildirimi_goster()
R = repo()
g = bugun()

st.title("🏠 BK Mobilya")
st.caption(f"Bugün: {gosterim(g)}")


# --- Hızlı işlemler: telefonda ilk ekranda -------------------------------------------
def _git(sayfa: str, **durum) -> None:
    for k, v in durum.items():
        st.session_state[k] = v
    st.switch_page(sayfa)


try:
    hizli = st.container(key="hizli_islemler")
except TypeError:
    hizli = st.container()
with hizli:
    h1, h2 = st.columns(2)
    with h1:
        if genis_dugme("🛒 Satış gir", key="hizli_satis", type="primary"):
            _git("views/islem_gir.py", islem_secim="🛒 Satış")
    with h2:
        if genis_dugme("💵 Tahsil et", key="hizli_tahsil", type="primary"):
            _git("views/islem_gir.py", islem_secim="💵 Tahsilat")

# --- Bugün ve kasa (tek açılır özet) ------------------------------------------------
ozet = rapor.gunluk_ozet(R, g)
kasa = rapor.kasa_bakiyeleri(R)
c1, c2 = st.columns(2)
metrik(c1, "Bugünkü satış", tl(ozet.satis_toplami), f"{ozet.satis_sayisi} işlem")
metrik(c2, "Bugünkü tahsilat", tl(ozet.tahsilat_toplami), f"{ozet.tahsilat_sayisi} işlem")
with st.expander(f"💰 Kasa toplamı: {tl(sum(kasa.values()))}"):
    st.markdown("  \n".join(f"{ad}: **{tl(kasa[h])}**"
                            for h, ad in (("NAKIT", "Nakit"), ("BANKA", "Banka"), ("POS", "POS"))))
    st.page_link("views/kasa.py", label="Kasa ekranına git →", icon="💰")

# --- Kredi kartları: kalan limit, yaklaşan/geciken son ödeme --------------------------
kartlar = kart.kartlar(R, yalniz_aktif=True)
if kartlar:
    for k in kartlar:
        if k.gecikmis:
            st.error(f"💳 {k.ad}: son ödeme ({gosterim(k.son_odeme_tarihi)}) geçti, "
                     f"ekstre borcu {tl(k.donem_borcu)}.")
        elif (k.donem_borcu > 0 and k.son_odeme_tarihi
              and (k.son_odeme_tarihi - g).days <= 5):
            st.warning(f"💳 {k.ad}: son ödeme {gosterim(k.son_odeme_tarihi)}, "
                       f"ekstre borcu {tl(k.donem_borcu)}.")
    with st.expander(f"💳 Kartlarda kalan limit: {tl(sum((k.kalan_limit for k in kartlar), 0))}"):
        st.markdown("  \n".join(f"{k.ad}: kalan **{tl(k.kalan_limit)}** · borç {tl(k.borc)}"
                                for k in kartlar))
        st.page_link("views/kartlar.py", label="Kredi Kartları ekranına git →", icon="💳")

st.divider()

# --- Kritik stok -----------------------------------------------------------------
st.subheader("📦 Kritik stok")
kritik = stok.kritik_varyantlar(R)
if not kritik:
    st.success("Kritik seviyede ürün yok.")
else:
    st.dataframe(pd.DataFrame([{
        "Ürün": " – ".join(p for p in (v.urun_ad, v.renk, v.ebat) if p),
        "Stok": v.stok, "Kritik sv.": v.kritik_seviye,
    } for v in kritik]), hide_index=True)
