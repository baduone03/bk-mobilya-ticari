import pandas as pd
import streamlit as st

from services import cari, kart, rapor, stok, taksit, teslimat
from utils import telefon
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import bekleyen_bildirimi_goster, genis_dugme, metrik, repo

bekleyen_bildirimi_goster()
R = repo()
g = bugun()

tum = taksit.taksitler(R)
gec = taksit.filtrele(tum, "GECIKEN", g)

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
    h1, h2, h3 = st.columns(3)
    with h1:
        if genis_dugme("🛒 Satış gir", key="hizli_satis", type="primary"):
            _git("views/islem_gir.py", islem_secim="🛒 Satış")
    with h2:
        if genis_dugme("💵 Tahsil et", key="hizli_tahsil", type="primary"):
            _git("views/islem_gir.py", islem_secim="💵 Tahsilat")
    with h3:
        etiket = (f"⚠️ Geciken taksitler ({len(gec)} · {tl(sum((t.kalan for t in gec), 0))})"
                  if gec else "✅ Geciken taksit yok")
        if genis_dugme(etiket, key="hizli_geciken"):
            _git("views/taksitler.py", taksit_filtre="GECIKEN")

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

# --- Taksitler ---------------------------------------------------------------------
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
    with st.expander(f"⚠️ Geciken taksitler ({len(gec)})", expanded=False):
        taksit_tablosu(gec)
if hafta:
    with st.expander(f"Bugün ve bu hafta vadesi gelenler ({len(hafta)})", expanded=False):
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
