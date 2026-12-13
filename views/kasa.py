from datetime import timedelta

import pandas as pd
import streamlit as st

from core import schema
from services import kasa, rapor
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import (
    bekleyen_bildirimi_goster, kayit_dugmesi, silinebilir_tablo, kayit_sonucu_goster, kullanici, repo, tutar_girisi,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()
g = bugun()

HESAP_AD = kasa.HESAP_AD

# Başlık ve yanında takvim simgesi: Hareketler ve Giderler bu tarih aralığını kullanır
with st.container(horizontal=True, vertical_alignment="center"):
    st.title("💰 Kasa", width="content")
    with st.popover("📅", help="Tarih aralığı", key="kasa_takvim"):
        secim = st.date_input("Tarih aralığı", value=(g - timedelta(days=30), g),
                              format="DD.MM.YYYY", key="kasa_aralik")
        st.caption("Önce başlangıç, sonra bitiş gününe dokunun.")
secim = tuple(secim) if isinstance(secim, (tuple, list)) else (secim,)
bas = secim[0] if secim else g - timedelta(days=30)
bit = secim[1] if len(secim) > 1 else g   # yalnızca başlangıç seçiliyken bugüne kadar
st.caption(f"📅 {gosterim(bas)} – {gosterim(bit)}")
bakiye = rapor.kasa_bakiyeleri(R)
c = st.columns(4)
for i, h in enumerate(schema.KASA_HESAPLARI):
    c[i].metric(HESAP_AD[h], tl(bakiye[h]))
c[3].metric("Toplam", tl(sum(bakiye.values())))

# Emojisiz kısa etiketler: telefonda (390 px) beşi tek satıra sığsın
tab_hareket, tab_gider, tab_gunsonu, tab_virman, tab_acilis = st.tabs(
    ["Hareketler", "Giderler", "Gün sonu", "Virman", "Açılış"])

with tab_hareket:
    hesap = st.radio("Hesap", ["", *schema.KASA_HESAPLARI], horizontal=True, key="kasa_hesap",
                     format_func=lambda h: HESAP_AD.get(h, "Tümü"))
    iptal_goster = st.toggle("İptal edilenleri göster", key="kasa_iptal",
                             help="Kapalıyken iptal edilen işlem ve iptal kaydı listede görünmez; "
                                  "bakiyeler değişmez.")
    try:
        d = rapor.kasa_dokumu(R, hesap=hesap or None, baslangic=bas, bitis=bit,
                              iptaller=iptal_goster)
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
            sirali = list(reversed(d.hareketler))
            satirlar = [{
                "Tarih": gosterim(h.tarih), "Saat": h.tarih[11:16], "Hesap": HESAP_AD.get(h.hesap, h.hesap),
                "İşlem": h.islem_tipi, "Cari": h.cari_ad, "Açıklama": h.aciklama,
                "Giriş": tl(h.tutar) if h.tutar >= 0 else "",
                "Çıkış": tl(-h.tutar) if h.tutar < 0 else "",
                **({"Bakiye": tl(h.bakiye)} if hesap else {}),
            } for h in sirali]
            st.caption("☑️ Yanlış girdiğiniz satırın başındaki kutucuğu işaretleyin; tablonun altında ne yapılacağını seçeceğiniz kutu açılır.")
            silinebilir_tablo(pd.DataFrame(satirlar), "kasa_hareket",
                              [h.islem_id for h in sirali])
            if not hesap:
                st.caption("Yürüyen bakiye için tek bir hesap seçin. Tüm hesaplar birlikte "
                           "gösterilirken virmanlar giriş/çıkış toplamına katılmaz.")

with tab_gider:
    st.caption("Tüm giderler: İşlem Gir > Gider ile girilenler ve tahsilattaki POS kesintileri "
               "(kategori 'POS komisyonu'). Kartla veya cariye aktarımla ödenenler de listelenir. "
               "İptal edilenler gösterilmez.")
    g_bas, g_bit = bas, bit
    try:
        giderler = rapor.gider_listesi(R, g_bas, g_bit)
    except ValueError as e:
        st.error(str(e))
    else:
        kategoriler = sorted({x.kategori for x in giderler})
        g_kat = st.selectbox("Kategori", ["", *kategoriler], key="gider_kat",
                             format_func=lambda k: k or "Tümü")
        gosterilen = [x for x in giderler if not g_kat or x.kategori == g_kat]
        st.metric("Toplam gider", tl(sum((x.tutar for x in gosterilen), 0)))
        if not gosterilen:
            st.info("Bu aralıkta gider yok.")
        else:
            if not g_kat and len(kategoriler) > 1:
                kirilim = rapor.gider_kirilimi(R, g_bas, g_bit)
                st.dataframe(pd.DataFrame([{"Kategori": k, "Toplam": tl(t)}
                                           for k, t in kirilim.items()]), hide_index=True)
            st.caption("☑️ Yanlış girdiğiniz satırın başındaki kutucuğu işaretleyin; tablonun altında ne yapılacağını seçeceğiniz kutu açılır.")
            silinebilir_tablo(pd.DataFrame([{
                "Tarih": gosterim(x.tarih), "Kategori": x.kategori, "Tutar": tl(x.tutar),
                "Nasıl": x.nasil, "Açıklama": x.aciklama, "İşlem no": x.islem_id,
            } for x in gosterilen]), "kasa_gider", [x.islem_id for x in gosterilen])

with tab_gunsonu:
    gun = st.date_input("Gün", value=g, format="DD.MM.YYYY", key="gunsonu_gun")
    gs = rapor.gun_sonu(R, gun)
    st.dataframe(pd.DataFrame([{
        "Hesap": HESAP_AD[h.hesap], "Açılış": tl(h.acilis), "Giriş": tl(h.giris),
        "Çıkış": tl(-h.cikis), "Kapanış": tl(h.kapanis),
    } for h in gs.hesaplar] + [{
        "Hesap": "TOPLAM", "Açılış": tl(sum((h.acilis for h in gs.hesaplar), 0)),
        "Giriş": tl(gs.toplam_giris), "Çıkış": tl(-gs.toplam_cikis),
        "Kapanış": tl(gs.toplam_kapanis),
    }]), hide_index=True)
    st.caption("TOPLAM satırında hesaplar arası virmanlar giriş/çıkış sayılmaz.")
    if gs.tip_bazinda:
        st.markdown("**İşlem tipine göre net**")
        st.dataframe(pd.DataFrame([{"İşlem": k, "Net": tl(v)}
                                   for k, v in sorted(gs.tip_bazinda.items())]), hide_index=True)
    else:
        st.info(f"{gosterim(gun)} günü kasa hareketi yok.")

with tab_virman:
    kayit_sonucu_goster("virman")
    st.caption("Hesaplar arası aktarım (ör. POS → Banka, Nakit → Banka). Toplam kasa değişmez; "
               "raporlarda gelir veya gider sayılmaz.")
    c1, c2, c3 = st.columns(3)
    v_kaynak = c1.selectbox("Kaynak hesap *", list(HESAP_AD), format_func=HESAP_AD.get,
                            key="virman_kaynak")
    hedefler = [h for h in HESAP_AD if h != v_kaynak]
    v_hedef = c2.selectbox("Hedef hesap *", hedefler, format_func=HESAP_AD.get,
                           key=f"virman_hedef_{v_kaynak}")
    vno = st.session_state.get("virman_no", 0)  # kayıttan sonra girişleri sıfırlamak için
    with c3:
        v_tutar = tutar_girisi("Tutar *", key=f"virman_tutar_{vno}")
    v_aciklama = st.text_input("Açıklama", key=f"virman_aciklama_{vno}")
    v_uyari = kasa.bakiye_uyarisi(R, v_kaynak, v_tutar) if v_tutar > 0 else None
    if v_uyari:
        st.warning(v_uyari)
    kayit_dugmesi(
        "virman", "Virmanı kaydet",
        lambda kimlik: kasa.virman(R, K, kaynak=v_kaynak, hedef=v_hedef, tutar=v_tutar,
                                   aciklama=v_aciklama, islem_id=kimlik),
        tur="VIRMAN", hazir=v_tutar > 0,
        basari=lambda iid: (f"Virman kaydedildi — İşlem no: {iid} — "
                            f"{HESAP_AD[v_kaynak]} → {HESAP_AD[v_hedef]} {tl(v_tutar)}"),
        temizle=lambda: st.session_state.__setitem__("virman_no", vno + 1))

with tab_acilis:
    st.caption("Programa geçmeden önce hesaplarda bulunan para. Her hesap için bir kez girilir; "
               "yanlış girildiyse satırın kutucuğunu işaretleyip silin ve yeniden girin.")
    acilislar = kasa.gecerli_acilislar(R)
    silinebilir_tablo(pd.DataFrame([{
        "Hesap": HESAP_AD[h],
        "Açılış bakiyesi": tl(acilislar[h]["toplam"]) if h in acilislar else "—",
        "Tarih": gosterim(acilislar[h]["tarih"]) if h in acilislar else "",
        "Kayıt": str(acilislar[h]["islem_id"]) if h in acilislar else "",
    } for h in HESAP_AD]), "kasa_acilis",
        [str(acilislar[h]["islem_id"]) if h in acilislar else "" for h in HESAP_AD])
    girilmemis = [h for h in HESAP_AD if h not in acilislar]
    if not girilmemis:
        st.info("Tüm hesapların açılış bakiyesi girilmiş.")
    else:
        kayit_sonucu_goster("acilis")
        ano = st.session_state.get("acilis_no", 0)
        c1, c2, c3 = st.columns(3)
        a_hesap = c1.selectbox("Hesap *", girilmemis, format_func=HESAP_AD.get, key=f"acilis_hesap_{ano}")
        with c2:
            a_tutar = tutar_girisi("Açılış bakiyesi *", key=f"acilis_tutar_{ano}")
        a_tarih = c3.date_input("Tarih *", value=g, max_value=g, format="DD.MM.YYYY",
                                key=f"acilis_tarih_{ano}",
                                help="Bakiyenin geçerli olduğu gün (o günün başına yazılır).")
        a_aciklama = st.text_input("Açıklama", key=f"acilis_aciklama_{ano}")
        kayit_dugmesi(
            "acilis", "Açılış bakiyesini kaydet",
            lambda kimlik: kasa.acilis_bakiyesi(R, K, hesap=a_hesap, tutar=a_tutar, tarih=a_tarih,
                                                aciklama=a_aciklama, islem_id=kimlik),
            tur="ACILIS", hazir=a_tutar > 0,
            basari=lambda iid: f"Açılış bakiyesi kaydedildi — İşlem no: {iid} — {HESAP_AD[a_hesap]} {tl(a_tutar)}",
            temizle=lambda: st.session_state.__setitem__("acilis_no", ano + 1))
