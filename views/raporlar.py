from datetime import date

import pandas as pd
import streamlit as st

from core.repo import RepoHatasi
from services import rapor
from utils.para import tl
from utils.tarih import bugun, gosterim, simdi
from views.ortak import bekleyen_bildirimi_goster, metrik, repo

bekleyen_bildirimi_goster()
R = repo()
g = bugun()

AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos",
         "Eylül", "Ekim", "Kasım", "Aralık"]

st.title("📊 Raporlar")

c1, c2, _ = st.columns([1, 1, 2])
yil = c1.selectbox("Yıl", list(range(g.year, g.year - 6, -1)), key="rapor_yil")
ay = c2.selectbox("Ay", list(range(1, 13)), index=g.month - 1, key="rapor_ay",
                  format_func=lambda a: AYLAR[a - 1])
bas, bit = rapor.ay_araligi(yil, ay)
o = rapor.donem_ozeti(R, bas, bit)

st.subheader(f"{AYLAR[ay - 1]} {yil}")
m1, m2, m3, m4 = st.columns(4)
metrik(m1, "Satış", tl(o.satis), f"{o.satis_sayisi} satış · indirim sonrası")
metrik(m2, "Brüt kâr", tl(o.brut_kar), f"Maliyet {tl(o.maliyet)}")
metrik(m3, "Giderler", tl(o.gider))
metrik(m4, "Net", tl(o.net), "Brüt kâr − giderler")

oran = rapor.taksit_tahsilat_orani(R, bas, bit)
oran_tum = rapor.taksit_tahsilat_orani(R)
t1, t2 = st.columns(2)
metrik(t1, "Taksit tahsilat oranı (bu ay vadeli)",
       f"%{str(oran.oran).replace('.', ',')}" if oran.oran is not None else "—",
       f"{tl(oran.tahsil_edilen)} / {tl(oran.vadesi_gelen)} · {oran.taksit_sayisi} taksit"
       if oran.taksit_sayisi else "Bu ay vadesi gelmiş taksit yok")
metrik(t2, "Taksit tahsilat oranı (tüm zamanlar)",
       f"%{str(oran_tum.oran).replace('.', ',')}" if oran_tum.oran is not None else "—",
       f"{tl(oran_tum.tahsil_edilen)} / {tl(oran_tum.vadesi_gelen)} · vadesi bugüne kadar gelenler")

k1, k2 = st.columns(2)
with k1:
    st.markdown("**En çok satanlar (bu ay)**")
    cok = rapor.en_cok_satanlar(R, bas, bit)
    if cok:
        st.dataframe(pd.DataFrame([{
            "Ürün": c.etiket, "Adet": c.adet, "Ciro": tl(c.ciro), "Brüt kâr": tl(c.brut_kar),
        } for c in cok]), hide_index=True)
        st.caption("Ciro satır fiyatlarından hesaplanır; işlem indirimi ürünlere dağıtılmaz.")
    else:
        st.info("Bu ay satış yok.")
with k2:
    st.markdown("**Giderler (kategoriye göre)**")
    kirilim = rapor.gider_kirilimi(R, bas, bit)
    if kirilim:
        st.dataframe(pd.DataFrame([{"Kategori": k, "Tutar": tl(v)} for k, v in kirilim.items()]),
                     hide_index=True)
    else:
        st.info("Bu ay gider yok.")

st.divider()
st.subheader(f"{yil} yılı aylık özet")
aylar = rapor.aylik_ozet(R, yil)
satirlar = [{
    "Ay": AYLAR[i], "Satış adedi": a.satis_sayisi, "Satış": tl(a.satis), "Maliyet": tl(a.maliyet),
    "Brüt kâr": tl(a.brut_kar), "Gider": tl(a.gider), "Net": tl(a.net),
} for i, a in enumerate(aylar) if yil < g.year or i < g.month]
toplam = rapor.donem_ozeti(R, date(yil, 1, 1), date(yil, 12, 31))
satirlar.append({"Ay": "TOPLAM", "Satış adedi": toplam.satis_sayisi, "Satış": tl(toplam.satis),
                 "Maliyet": tl(toplam.maliyet), "Brüt kâr": tl(toplam.brut_kar),
                 "Gider": tl(toplam.gider), "Net": tl(toplam.net)})
st.dataframe(pd.DataFrame(satirlar), hide_index=True)
st.caption("İptal edilen işlemler raporlara dahil edilmez. Brüt kâr = satış − (satış anındaki "
           "alış fiyatı × adet).")

st.divider()
st.subheader("⬇️ Excel olarak indir")
st.caption("Tüm sekmeler tek dosyada (yedek olarak da saklayabilirsiniz).")
if st.button("Excel dosyasını hazırla", key="excel_hazirla"):
    try:
        st.session_state["_excel"] = (rapor.excel_disa_aktar(R), simdi())
    except RepoHatasi as e:
        st.error(f"Dosya hazırlanamadı: {e}")
if "_excel" in st.session_state:
    veri, zaman = st.session_state["_excel"]
    st.download_button(
        f"bk-mobilya-{zaman:%Y%m%d-%H%M}.xlsx dosyasını indir", data=veri,
        file_name=f"bk-mobilya-{zaman:%Y%m%d-%H%M}.xlsx", type="primary",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.caption(f"Hazırlanma: {gosterim(zaman)} {zaman:%H:%M}")
