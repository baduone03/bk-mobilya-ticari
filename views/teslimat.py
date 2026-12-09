import pandas as pd
import streamlit as st

from services import teslimat
from utils import telefon
from utils.tarih import bugun, gosterim
from views.ortak import bekleyen_bildirimi_goster, kaydet, kullanici, repo

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()
g = bugun()

st.title("🚚 Teslimat")
bekleyen = teslimat.bekleyenler(R)
gecikmis = [t for t in bekleyen if t.gecikmis(g)]
m1, m2, m3 = st.columns(3)
m1.metric("Bekleyen", len(bekleyen))
m2.metric("Tarihi geçmiş", len(gecikmis))
m3.metric("Montajlı", sum(t.montaj for t in bekleyen))

tab_bekleyen, tab_gecmis = st.tabs(["⏳ Bekleyenler", "✅ Tamamlanan / iptal"])

with tab_bekleyen:
    sadece_hafta = st.checkbox("Yalnızca bu hafta (7 gün) ve gecikenler", key="tes_hafta")
    liste = teslimat.bu_haftaki_teslimatlar(R, g) if sadece_hafta else bekleyen
    if not liste:
        st.info("Bekleyen teslimat yok.")
    for t in liste:
        with st.container(border=True):
            c1, c2, c3 = st.columns([2, 4, 1.5], vertical_alignment="center")
            durum = (f":red[{(g - t.planlanan_tarih).days} gün gecikti]" if t.gecikmis(g)
                     else ("**Bugün**" if t.planlanan_tarih == g else ""))
            c1.markdown(f"**{gosterim(t.planlanan_tarih)}**  \n{durum}")
            ek = " · 🔧 Montaj" if t.montaj else ""
            tel = telefon.gosterim(t.telefon)
            c2.markdown(f"**{t.cari_ad}**{(' · ' + tel) if tel else ''}{ek}  \n{t.adres}"
                        + (f"  \n_{t.notlar}_" if t.notlar else ""))
            if c3.button("Teslim edildi", key=f"tes_{t.teslimat_id}", type="primary"):
                kaydet(f"teslim_{t.teslimat_id}", lambda t=t: teslimat.teslim_edildi(R, K, t.teslimat_id),
                       basari=f"Teslim edildi: {t.cari_ad} ({gosterim(t.planlanan_tarih)})")

with tab_gecmis:
    diger = [t for t in teslimat.teslimatlar(R) if not t.bekliyor]
    if not diger:
        st.info("Henüz tamamlanan teslimat yok.")
    else:
        st.dataframe(pd.DataFrame([{
            "Tarih": gosterim(t.planlanan_tarih), "Müşteri": t.cari_ad,
            "Montaj": "Evet" if t.montaj else "", "Durum": teslimat.DURUM_AD.get(t.durum, t.durum),
            "İşlem": t.islem_id,
        } for t in reversed(diger)]), hide_index=True)
