import pandas as pd
import streamlit as st

from services import teslimat
from utils import telefon
from utils.tarih import bugun, gosterim
from views.ortak import bekleyen_bildirimi_goster, genis_dugme, kaydet, kullanici, repo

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
            durum = (f":red[**{(g - t.planlanan_tarih).days} gün gecikti**]" if t.gecikmis(g)
                     else ("**Bugün**" if t.planlanan_tarih == g else "Bekliyor"))
            # İlk bakışta: müşteri, tarih, durum
            st.markdown(f"**{t.cari_ad}**  \n{gosterim(t.planlanan_tarih)} · {durum}"
                        + (" · 🔧 Montaj" if t.montaj else ""))
            if genis_dugme("✔ Teslim edildi", key=f"tes_{t.teslimat_id}", type="primary"):
                kaydet(f"teslim_{t.teslimat_id}", lambda t=t: teslimat.teslim_edildi(R, K, t.teslimat_id),
                       basari=f"Teslim edildi: {t.cari_ad} ({gosterim(t.planlanan_tarih)})")
            with st.expander("Ayrıntılar (adres, telefon, not)"):
                tel = telefon.gosterim(t.telefon)
                st.markdown(f"Adres: {t.adres or '—'}  \nTelefon: {tel or '—'}  \n"
                            f"İşlem no: `{t.islem_id}`" + (f"  \nNot: _{t.notlar}_" if t.notlar else ""))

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
