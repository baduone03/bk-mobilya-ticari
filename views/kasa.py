from datetime import timedelta

import pandas as pd
import streamlit as st

from core import schema
from services import rapor
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import bekleyen_bildirimi_goster, repo

bekleyen_bildirimi_goster()
R = repo()
g = bugun()

HESAP_AD = {"NAKIT": "Nakit", "BANKA": "Banka", "POS": "POS"}

st.title("💰 Kasa")
bakiye = rapor.kasa_bakiyeleri(R)
c = st.columns(4)
for i, h in enumerate(schema.KASA_HESAPLARI):
    c[i].metric(HESAP_AD[h], tl(bakiye[h]))
c[3].metric("Toplam", tl(sum(bakiye.values())))

tab_hareket, tab_gunsonu = st.tabs(["📋 Hareketler", "🧮 Gün sonu"])

with tab_hareket:
    f1, f2, f3 = st.columns([2, 1, 1])
    hesap = f1.radio("Hesap", ["", *schema.KASA_HESAPLARI], horizontal=True, key="kasa_hesap",
                     format_func=lambda h: HESAP_AD.get(h, "Tümü"))
    bas = f2.date_input("Başlangıç", value=g - timedelta(days=30), format="DD.MM.YYYY",
                        key="kasa_bas")
    bit = f3.date_input("Bitiş", value=g, format="DD.MM.YYYY", key="kasa_bit")
    try:
        d = rapor.kasa_dokumu(R, hesap=hesap or None, baslangic=bas, bitis=bit)
    except ValueError as e:
        st.error(str(e))
    else:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Devreden", tl(d.devir))
        m2.metric("Giriş", tl(d.giris))
        m3.metric("Çıkış", tl(-d.cikis))
        m4.metric("Dönem sonu", tl(d.kapanis))
        if not d.hareketler:
            st.info("Bu aralıkta hareket yok.")
        else:
            satirlar = [{
                "Tarih": gosterim(h.tarih), "Saat": h.tarih[11:16], "Hesap": HESAP_AD.get(h.hesap, h.hesap),
                "İşlem": h.islem_tipi, "Cari": h.cari_ad, "Açıklama": h.aciklama,
                "Giriş": tl(h.tutar) if h.tutar >= 0 else "",
                "Çıkış": tl(-h.tutar) if h.tutar < 0 else "",
                **({"Bakiye": tl(h.bakiye)} if hesap else {}),
            } for h in reversed(d.hareketler)]
            st.dataframe(pd.DataFrame(satirlar), hide_index=True)
            if not hesap:
                st.caption("Yürüyen bakiye için tek bir hesap seçin.")

with tab_gunsonu:
    gun = st.date_input("Gün", value=g, format="DD.MM.YYYY", key="gunsonu_gun")
    gs = rapor.gun_sonu(R, gun)
    st.dataframe(pd.DataFrame([{
        "Hesap": HESAP_AD[h.hesap], "Açılış": tl(h.acilis), "Giriş": tl(h.giris),
        "Çıkış": tl(-h.cikis), "Kapanış": tl(h.kapanis),
    } for h in gs.hesaplar] + [{
        "Hesap": "TOPLAM", "Açılış": tl(sum((h.acilis for h in gs.hesaplar), 0)),
        "Giriş": tl(sum((h.giris for h in gs.hesaplar), 0)),
        "Çıkış": tl(-sum((h.cikis for h in gs.hesaplar), 0)), "Kapanış": tl(gs.toplam_kapanis),
    }]), hide_index=True)
    if gs.tip_bazinda:
        st.markdown("**İşlem tipine göre net**")
        st.dataframe(pd.DataFrame([{"İşlem": k, "Net": tl(v)}
                                   for k, v in sorted(gs.tip_bazinda.items())]), hide_index=True)
    else:
        st.info(f"{gosterim(gun)} günü kasa hareketi yok.")
