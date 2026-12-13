"""Banka: banka hesabının tüm hareketleri (giriş, çıkış, yürüyen bakiye)."""
from datetime import timedelta

import pandas as pd
import streamlit as st

from services import rapor
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import bekleyen_bildirimi_goster, repo, silinebilir_tablo

bekleyen_bildirimi_goster()
R = repo()
g = bugun()

# Başlık ve yanında takvim: varsayılan tüm geçmiş, istenirse tarih aralığı
with st.container(horizontal=True, vertical_alignment="center"):
    st.title("🏦 Banka", width="content")
    with st.popover("📅", help="Tarih aralığı", key="banka_takvim"):
        tum = st.toggle("Tüm geçmiş", value=True, key="banka_tum")
        secim = st.date_input("Tarih aralığı", value=(g - timedelta(days=30), g),
                              format="DD.MM.YYYY", key="banka_aralik", disabled=tum)
        st.caption("Tüm geçmişi kapatıp önce başlangıç, sonra bitiş gününe dokunun.")
bas = bit = None
if not tum:
    secim = tuple(secim) if isinstance(secim, (tuple, list)) else (secim,)
    bas = secim[0] if secim else g - timedelta(days=30)
    bit = secim[1] if len(secim) > 1 else g
    st.caption(f"📅 {gosterim(bas)} – {gosterim(bit)}")
else:
    st.caption("📅 Tüm geçmiş")

iptal_goster = st.toggle("İptal edilenleri göster", key="banka_iptal",
                         help="Kapalıyken iptal edilen işlem ve iptal kaydı listede görünmez; "
                              "bakiye değişmez.")
d = rapor.kasa_dokumu(R, hesap="BANKA", baslangic=bas, bitis=bit, iptaller=iptal_goster)
m1, m2, m3 = st.columns(3)
m1.metric("Banka bakiyesi", tl(rapor.kasa_bakiyeleri(R)["BANKA"]))
m2.metric("Giriş", tl(d.giris))
m3.metric("Çıkış", tl(-d.cikis))
if bas:
    st.caption(f"Devreden {tl(d.devir)} · dönem sonu {tl(d.kapanis)}")

if not d.hareketler:
    st.info("Banka hareketi yok." if tum else "Bu aralıkta banka hareketi yok.")
else:
    sirali = list(reversed(d.hareketler))
    st.caption("☑️ Yanlış girdiğiniz satırın başındaki kutucuğu işaretleyin; tablonun altında "
               "ne yapılacağını seçeceğiniz kutu açılır.")
    silinebilir_tablo(pd.DataFrame([{
        "Tarih": gosterim(h.tarih), "Saat": h.tarih[11:16], "İşlem": h.islem_tipi,
        "Cari": h.cari_ad, "Açıklama": h.aciklama,
        "Giriş": tl(h.tutar) if h.tutar >= 0 else "",
        "Çıkış": tl(-h.tutar) if h.tutar < 0 else "",
        "Bakiye": tl(h.bakiye),
    } for h in sirali]), "banka_hareket", [h.islem_id for h in sirali])
    st.caption("Bankaya giren ve çıkan tüm para: satış, tahsilat, ödeme, gider, virman, açılış. "
               "Nakit ve POS için Kasa ekranına bakın.")
