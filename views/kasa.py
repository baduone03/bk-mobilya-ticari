from datetime import timedelta

import pandas as pd
import streamlit as st

from services import ayarlar, banka, gider, kasa, rapor
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.hesap import (
    alt_cubuk, banka_degeri, cikis_hesabi_sec, surum, surum_artir, yer_metni,
)
from views.ortak import (
    bekleyen_bildirimi_goster, kayit_dugmesi, silinebilir_tablo, kayit_sonucu_goster, kullanici, repo, tutar_girisi,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()
g = bugun()

# Başlık ve yanında takvim simgesi: Hareketler ve Giderler bu tarih aralığını kullanır.
# Kasa yalnızca nakittir (kullanıcı isteği); banka ve QNBpay Banka ekranındadır.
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
st.metric("Kasa bakiyesi", tl(bakiye["NAKIT"]))
st.caption("Kasa yalnızca nakit paradır (elden alınan ve verilen para). Banka ve QNBpay hareketleri Banka ekranındadır.")

# Emojisiz kısa etiketler: telefonda (390 px) tek satıra sığsın
tab_hareket, tab_gider, tab_gunsonu, tab_aktar, tab_acilis = st.tabs(
    ["Hareketler", "Giderler", "Gün sonu", "Bankaya aktar", "Açılış"], key="kasa_sekme")

with tab_hareket:
    try:
        d = rapor.kasa_dokumu(R, hesap="NAKIT", baslangic=bas, bitis=bit, iptaller=False)
    except ValueError as e:
        st.error(str(e))
    else:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Devreden", tl(d.devir))
        m2.metric("Giriş", tl(d.giris))
        m3.metric("Çıkış", tl(-d.cikis))
        m4.metric("Dönem sonu", tl(d.kapanis))
        if not d.hareketler:
            st.info("Bu aralıkta kasa hareketi yok.")
        else:
            sirali = list(reversed(d.hareketler))
            satirlar = [{
                "Tarih": gosterim(h.tarih), "Saat": h.tarih[11:16],
                "İşlem": h.islem_tipi, "Cari": h.cari_ad, "Açıklama": h.aciklama,
                "Giriş": tl(h.tutar) if h.tutar >= 0 else "",
                "Çıkış": tl(-h.tutar) if h.tutar < 0 else "",
                "Bakiye": tl(h.bakiye),
            } for h in sirali]
            st.caption("☑️ Yanlış girdiğiniz satırın başındaki kutucuğu işaretleyin; tablonun altında ne yapılacağını seçeceğiniz kutu açılır.")
            silinebilir_tablo(pd.DataFrame(satirlar), "kasa_hareket",
                              [h.islem_id for h in sirali])

with tab_gider:
    # Gider girişi (İşlem Gir'den buraya taşındı, kullanıcı isteği)
    kayit_sonucu_goster("gider")
    gv = surum("gider")
    kategori = st.selectbox("Kategori *", ayarlar.oku(R).gider_kategorileri, key=f"gid_kat_{gv}",
                            help="Kategoriler Ayarlar ekranından düzenlenir.")
    g_tutar = tutar_girisi("Tutar *", key=f"gid_tutar_{gv}")
    g_hesap, g_engel, _ = cikis_hesabi_sec("Ödeme hesabı *", f"gid_hesap_{gv}", g_tutar, kart=True)
    g_aciklama = st.text_input("Açıklama", key=f"gid_aciklama_{gv}")
    with alt_cubuk("gider"):
        kayit_dugmesi(
            "gider", f"✔ Gideri kaydet ({tl(g_tutar)})",
            lambda kimlik: gider.gider(R, K, kategori=kategori, tutar=g_tutar, odeme_hesabi=g_hesap,
                                       banka_id=banka_degeri(f"gid_hesap_{gv}_banka", g_hesap),
                                       aciklama=g_aciklama, islem_id=kimlik),
            tur="GIDER", hazir=g_tutar > 0 and not g_engel,
            basari=lambda iid: (f"Gider kaydedildi — İşlem no: {iid} — {kategori} {tl(g_tutar)} "
                                f"{yer_metni(g_hesap, None)}"),
            temizle=lambda: surum_artir("gider"))

    st.subheader("Girilen giderler")
    st.caption("Kasa, banka ve kredi kartından ödenen giderler ile QNBpay komisyonları "
               f"({gosterim(bas)} – {gosterim(bit)}).")
    try:
        giderler = rapor.gider_listesi(R, bas, bit)
    except ValueError as e:
        st.error(str(e))
    else:
        kategoriler = sorted({x.kategori for x in giderler})
        g_kat = st.selectbox("Listede göster", ["", *kategoriler], key="gider_kat",
                             format_func=lambda k: k or "Tüm kategoriler")
        gosterilen = [x for x in giderler if not g_kat or x.kategori == g_kat]
        st.metric("Toplam gider", tl(sum((x.tutar for x in gosterilen), 0)))
        yerler: dict[str, object] = {}
        for x in gosterilen:
            yerler[x.nasil] = yerler.get(x.nasil, 0) + x.tutar
        if len(yerler) > 1:
            st.caption(" · ".join(f"{y}: **{tl(t)}**" for y, t in
                                  sorted(yerler.items(), key=lambda a: -a[1])))
        if not gosterilen:
            st.info("Bu aralıkta gider yok.")
        else:
            if not g_kat and len(kategoriler) > 1:
                kirilim: dict[str, object] = {}
                for x in gosterilen:
                    kirilim[x.kategori] = kirilim.get(x.kategori, 0) + x.tutar
                st.dataframe(pd.DataFrame([{"Kategori": k, "Toplam": tl(t)} for k, t in
                                           sorted(kirilim.items(), key=lambda a: -a[1])]),
                             hide_index=True)
            st.caption("☑️ Yanlış girdiğiniz satırın başındaki kutucuğu işaretleyin; tablonun altında ne yapılacağını seçeceğiniz kutu açılır.")
            gmap = {x.islem_id: x for x in gosterilen}

            def gider_ekstre_dugmesi(idler: list[str]) -> None:
                """Seçilen giderlerin fişini tablonun altında açar/kapatır (PDF yok)."""
                acik = st.session_state.get("kasa_gider_fis") == idler
                if st.button("📄 Ekstreyi kapat" if acik else "📄 Ekstre", key="kasa_gider_ekstre",
                             width="stretch", disabled=not idler):
                    st.session_state["kasa_gider_fis"] = None if acik else list(idler)
                    st.rerun()

            secili = silinebilir_tablo(pd.DataFrame([{
                "Tarih": gosterim(x.tarih), "Kategori": x.kategori, "Tutar": tl(x.tutar),
                "Nereden": x.nasil,
            } for x in gosterilen]), "kasa_gider", [x.islem_id for x in gosterilen],
                ek=gider_ekstre_dugmesi)
            secili_idler = [gosterilen[n].islem_id for n in secili if n < len(gosterilen)]
            if secili_idler and st.session_state.get("kasa_gider_fis") == secili_idler:
                for iid in secili_idler:
                    x = gmap[iid]
                    with st.container(border=True, key=f"gider_fis_{iid}"):
                        st.markdown("#### 🧾 Gider fişi")
                        st.markdown(f":gray[Tarih:] **{gosterim(x.tarih)}** {x.tarih[11:16]}  \n"
                                    f":gray[Kategori:] **{x.kategori}**  \n"
                                    f":gray[Nereden ödendi:] **{x.nasil}**  \n"
                                    f":gray[Tutar:] **{tl(x.tutar)}**")
                        if x.aciklama:
                            st.caption(f"Açıklama: {x.aciklama}")

with tab_gunsonu:
    gun = st.date_input("Gün", value=g, format="DD.MM.YYYY", key="gunsonu_gun")
    gd = rapor.kasa_dokumu(R, hesap="NAKIT", baslangic=gun, bitis=gun)
    st.dataframe(pd.DataFrame([{
        "Hesap": "Kasa", "Açılış": tl(gd.devir), "Giriş": tl(gd.giris),
        "Çıkış": tl(-gd.cikis), "Kapanış": tl(gd.kapanis)}]), hide_index=True)
    tip: dict[str, object] = {}
    for h in gd.hareketler:
        tip[h.islem_tipi or "Diğer"] = tip.get(h.islem_tipi or "Diğer", 0) + h.tutar
    if tip:
        st.markdown("**İşlem tipine göre net**")
        st.dataframe(pd.DataFrame([{"İşlem": k, "Net": tl(v)} for k, v in sorted(tip.items())]),
                     hide_index=True)
    else:
        st.info(f"{gosterim(gun)} günü kasa hareketi yok.")

with tab_aktar:
    kayit_sonucu_goster("bankaya_aktar")
    aktif = banka.bankalar(R, pasifler=False)
    if not aktif:
        st.info("Önce Banka > Bankalar'dan banka ekleyin.")
    else:
        st.caption("Kasadaki nakdi bankaya yatırın. Gelir veya gider sayılmaz.")
        bmap = {b.banka_id: b.ad for b in aktif}
        vno = st.session_state.get("bankaya_aktar_no", 0)
        hedef = st.segmented_control("Hangi bankaya? *", list(bmap), format_func=bmap.get,
                                     default=next(iter(bmap)) if len(bmap) == 1 else None,
                                     key=f"bankaya_aktar_banka_{vno}")
        tutar = tutar_girisi("Tutar *", key=f"bankaya_aktar_tutar_{vno}")
        aciklama = st.text_input("Açıklama", key=f"bankaya_aktar_aciklama_{vno}")
        uyari = kasa.bakiye_uyarisi(R, "NAKIT", tutar) if tutar > 0 else None
        if uyari:
            st.warning(uyari)
        kayit_dugmesi(
            "bankaya_aktar", "Bankaya aktar",
            lambda kimlik: kasa.virman(R, K, kaynak="NAKIT", hedef="BANKA", tutar=tutar,
                                       hedef_banka_id=hedef, aciklama=aciklama,
                                       islem_id=kimlik),
            tur="VIRMAN", hazir=tutar > 0 and hedef in bmap,
            basari=lambda iid: (f"Bankaya aktarıldı — İşlem no: {iid} — "
                                f"Kasa → {bmap.get(hedef, '')} {tl(tutar)}"),
            temizle=lambda: st.session_state.__setitem__("bankaya_aktar_no", vno + 1))

with tab_acilis:
    st.caption("Programa geçmeden önce kasada bulunan para. Bir kez girilir; yanlış girildiyse "
               "satırın kutucuğunu işaretleyip silin ve yeniden girin. Bankaların açılışı "
               "Banka > Açılış'tadır.")
    acilislar = kasa.gecerli_acilislar(R)
    a = acilislar.get("NAKIT")
    silinebilir_tablo(pd.DataFrame([{
        "Hesap": "Kasa",
        "Açılış bakiyesi": tl(a["toplam"]) if a else "—",
        "Tarih": gosterim(a["tarih"]) if a else "",
        "Kayıt": str(a["islem_id"]) if a else "",
    }]), "kasa_acilis", [str(a["islem_id"]) if a else ""])
    if a:
        st.info("Kasanın açılış bakiyesi girilmiş.")
    else:
        kayit_sonucu_goster("acilis")
        ano = st.session_state.get("acilis_no", 0)
        c1, c2 = st.columns(2)
        with c1:
            a_tutar = tutar_girisi("Açılış bakiyesi *", key=f"acilis_tutar_{ano}")
        a_tarih = c2.date_input("Tarih *", value=g, max_value=g, format="DD.MM.YYYY",
                                key=f"acilis_tarih_{ano}",
                                help="Bakiyenin geçerli olduğu gün (o günün başına yazılır).")
        a_aciklama = st.text_input("Açıklama", key=f"acilis_aciklama_{ano}")
        kayit_dugmesi(
            "acilis", "Açılış bakiyesini kaydet",
            lambda kimlik: kasa.acilis_bakiyesi(R, K, hesap="NAKIT", tutar=a_tutar, tarih=a_tarih,
                                                aciklama=a_aciklama, islem_id=kimlik),
            tur="ACILIS", hazir=a_tutar > 0,
            basari=lambda iid: f"Açılış bakiyesi kaydedildi — İşlem no: {iid} — Kasa {tl(a_tutar)}",
            temizle=lambda: st.session_state.__setitem__("acilis_no", ano + 1))
