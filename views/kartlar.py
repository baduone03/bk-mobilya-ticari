"""Kredi Kartları: işletmenin ticari kartları, limit/borç durumu, hareketler, kart borcu ödemesi."""
from datetime import timedelta

import pandas as pd
import streamlit as st

from services import kart, kasa
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import (
    bekleyen_bildirimi_goster, kayit_dugmesi, kayit_sonucu_goster, kaydet, kullanici, metrik,
    repo, silinebilir_tablo, tutar_girisi,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()
KASA_AD = kart.KASA_AD

st.title("💳 Kredi Kartları")
kartlar = kart.kartlar(R)
aktifler = [k for k in kartlar if k.aktif]
g = bugun()


def kart_karti(k: kart.KartOzeti) -> None:
    with st.container(border=True):
        st.markdown(f"#### 💳 {k.ad}" + ("" if k.aktif else " · _pasif_"))
        metrik(st, "Kalan limit", tl(k.kalan_limit),
               "Limit aşılmış!" if k.kalan_limit < 0 else None)
        st.markdown(f"Kart borcu **{tl(k.borc)}** · Limit {tl(k.limit)}")
        st.progress(k.kullanim_orani, text=f"Limitin %{k.kullanim_orani * 100:.0f}'i kullanılıyor")
        if k.son_kesim:
            satir = f"Son hesap kesimi **{gosterim(k.son_kesim)}** · Ekstre borcu **{tl(k.donem_borcu)}**"
            if k.son_odeme_tarihi:
                satir += f" · Son ödeme **{gosterim(k.son_odeme_tarihi)}**"
            satir += f" · Sonraki ekstreye: {tl(k.donem_harcamasi)}"
            if k.gecikmis:
                st.error(f"Son ödeme tarihi geçti, ekstre borcu {tl(k.donem_borcu)} ödenmemiş. " + satir)
            elif k.donem_borcu > 0 and k.son_odeme_tarihi and k.son_odeme_tarihi <= g + timedelta(days=5):
                st.warning(satir)
            else:
                st.caption(satir)
        else:
            st.caption("Hesap kesim ve son ödeme günü girilmemiş (Kart ekle / düzenle sekmesinden "
                       "girilirse ekstre borcu ve son ödeme tarihi de gösterilir).")


if not kartlar:
    st.info("Henüz kart yok. Aşağıdaki **Kart ekle / düzenle** sekmesinden kartlarınızı ekleyin. "
            "Kart numarası yazmayın; ad ve limit yeterli.")
else:
    toplam_limit = sum((k.limit for k in aktifler), 0)
    toplam_borc = sum((k.borc for k in aktifler), 0)
    if len(aktifler) > 1:
        st.markdown(f"Toplam kalan limit **{tl(toplam_limit - toplam_borc)}** · "
                    f"Toplam kart borcu **{tl(toplam_borc)}**")
    for k in kartlar:
        kart_karti(k)

tab_har, tab_ode, tab_tanim, tab_acilis = st.tabs(
    ["📋 Hareketler", "💸 Kart borcu öde", "✏️ Kart ekle / düzenle", "🏁 Başlangıç borcu"])

kmap = {k.kart_id: k for k in kartlar}

# ---------------------------------------------------------------------------
with tab_har:
    if not kartlar:
        st.info("Kart yok.")
    else:
        hid = st.selectbox("Kart", list(kmap), format_func=lambda i: kmap[i].etiket, key="kart_har")
        c1, c2 = st.columns(2)
        bas = c1.date_input("Başlangıç", value=g - timedelta(days=60), format="DD.MM.YYYY",
                            key="kart_har_bas")
        bit = c2.date_input("Bitiş", value=g, format="DD.MM.YYYY", key="kart_har_bit")
        devir, hs = kart.hareketler(R, hid, bas, bit)
        if devir:
            st.caption(f"Dönem başı kart borcu: {tl(devir)}")
        if not hs:
            st.info("Bu tarih aralığında hareket yok.")
        else:
            st.caption("☑️ Yanlış girdiğiniz satırın başındaki kutucuğu işaretleyin; tablonun altında ne yapılacağını seçeceğiniz kutu açılır.")
            silinebilir_tablo(pd.DataFrame([{
                "Tarih": gosterim(h.tarih), "İşlem": h.tur, "Kime / Kategori": h.kime,
                "Harcama": tl(h.tutar) if h.tutar > 0 else "",
                "Ödeme": tl(-h.tutar) if h.tutar < 0 else "",
                "Kart borcu": tl(h.borc), "Açıklama": h.aciklama, "İşlem no": h.islem_id,
            } for h in hs]), f"kart_hareket_{hid}", [h.islem_id for h in hs])
            st.caption("Harcama: kartla yapılan ödeme/gider/alış (kart borcu artar). "
                       "Ödeme: kart borcunun bankadan/nakitten ödenmesi veya iptal.")

# ---------------------------------------------------------------------------
with tab_ode:
    kayit_sonucu_goster("kart_odeme")
    if not aktifler:
        st.info("Aktif kart yok.")
    else:
        amap = {k.kart_id: k for k in aktifler}
        v = st.session_state.get("kart_odeme_no", 0)
        oid = st.selectbox("Kart *", list(amap), format_func=lambda i: amap[i].etiket,
                           key=f"kart_ode_kart_{v}")
        k = amap[oid]
        c1, c2 = st.columns(2)
        metrik(c1, "Toplam kart borcu", tl(k.borc))
        if k.son_kesim:
            metrik(c2, "Ekstre borcu", tl(k.donem_borcu),
                   f"Son ödeme {gosterim(k.son_odeme_tarihi)}" if k.son_odeme_tarihi else None)
        varsayilan = k.donem_borcu if k.son_kesim and k.donem_borcu > 0 else max(k.borc, 0)
        o_tutar = tutar_girisi("Ödenen tutar *", key=f"kart_ode_tutar_{oid}_{v}", deger=varsayilan)
        o_hesap = st.radio("Hangi hesaptan ödendi? *", list(KASA_AD), format_func=KASA_AD.get,
                           index=1, horizontal=True, key=f"kart_ode_hesap_{v}")
        o_aciklama = st.text_input("Açıklama", key=f"kart_ode_aciklama_{v}")
        if o_tutar > max(k.borc, 0):
            st.info(f"Ödeme kart borcundan {tl(o_tutar - max(k.borc, 0))} fazla; fark kartta "
                    "artı bakiye (kalan limit limitin üstünde) olarak görünür.")
        if o_tutar > 0 and (u := kasa.bakiye_uyarisi(R, o_hesap, o_tutar)):
            st.warning(u)
        st.caption("Kart borcu ödemesi gider sayılmaz (harcamalar kartla yapıldığı gün zaten "
                   "gider/ödeme olarak kaydedildi); yalnızca kasadan çıkış ve kart borcunda azalıştır.")
        kayit_dugmesi(
            "kart_odeme", f"✔ Kart borcu ödemesini kaydet ({tl(o_tutar)})",
            lambda kimlik: kart.kart_borcu_ode(R, K, kart_id=oid, tutar=o_tutar,
                                               odeme_hesabi=o_hesap, aciklama=o_aciklama,
                                               islem_id=kimlik),
            tur="KART_ODEME", hazir=o_tutar > 0,
            basari=lambda iid: (f"Kart borcu ödemesi kaydedildi — İşlem no: {iid} — {k.ad} "
                                f"{tl(o_tutar)} ({KASA_AD[o_hesap]})"),
            temizle=lambda: st.session_state.__setitem__("kart_odeme_no", v + 1))

# ---------------------------------------------------------------------------
with tab_tanim:
    st.caption("Kart numarası, CVV veya şifre YAZMAYIN; programda yalnızca kartın adı ve limiti "
               "tutulur. Ad için ör. 'Ziraat Ticari' veya 'Garanti …1234' yeterli.")
    secenekler = ["YENI", *kmap]
    sid = st.selectbox("Kart", secenekler, key="kart_tanim_sec",
                       format_func=lambda i: "➕ Yeni kart ekle" if i == "YENI" else kmap[i].etiket)
    mevcut = kmap.get(sid)
    with st.form(f"kart_form_{sid}"):
        ad = st.text_input("Kart adı *", value=mevcut.ad if mevcut else "", max_chars=40)
        limit = tutar_girisi("Kart limiti *", key=f"kart_limit_{sid}",
                             deger=mevcut.limit if mevcut else 0)
        c1, c2 = st.columns(2)
        kesim = c1.number_input("Hesap kesim günü", min_value=0, max_value=31, step=1,
                                value=(mevcut.kesim_gunu or 0) if mevcut else 0,
                                help="Ayın kaçında ekstre kesiliyor? Bilmiyorsanız 0 bırakın.")
        son_odeme = c2.number_input("Son ödeme günü", min_value=0, max_value=31, step=1,
                                    value=(mevcut.son_odeme_gunu or 0) if mevcut else 0,
                                    help="Ekstrenin son ödeme günü. Bilmiyorsanız 0 bırakın.")
        aktif = st.toggle("Aktif (ödeme seçeneklerinde görünsün)",
                          value=mevcut.aktif if mevcut else True) if mevcut else True
        if st.form_submit_button("Kartı kaydet" if not mevcut else "Değişiklikleri kaydet",
                                 type="primary"):
            if mevcut:
                kaydet("kart_guncelle",
                       lambda: kart.kart_guncelle(R, K, sid, ad=ad, limit=limit, kesim_gunu=kesim,
                                                  son_odeme_gunu=son_odeme, aktif=aktif),
                       basari="Kart güncellendi.")
            else:
                kaydet("kart_ekle",
                       lambda: kart.kart_ekle(R, K, ad=ad, limit=limit, kesim_gunu=kesim,
                                              son_odeme_gunu=son_odeme),
                       basari=f"Kart eklendi: {ad}")

# ---------------------------------------------------------------------------
with tab_acilis:
    st.caption("Programa geçmeden önce kartta birikmiş borç (bir kez girilir). Kasaya dokunmaz, "
               "gider sayılmaz; yalnızca kart borcunu ve kalan limiti doğru başlatır. Yanlış "
               "girildiyse satırın kutucuğunu işaretleyip silin ve yeniden girin.")
    if not aktifler:
        st.info("Aktif kart yok.")
    else:
        acilislar = {k.kart_id: kart.gecerli_acilis(R, k.kart_id) for k in aktifler}
        silinebilir_tablo(pd.DataFrame([{
            "Kart": k.ad,
            "Başlangıç borcu": tl(a["toplam"]) if (a := acilislar[k.kart_id]) else "—",
            "Tarih": gosterim(a["tarih"]) if a else "",
        } for k in aktifler]), "kart_acilis",
            [str(a["islem_id"]) if (a := acilislar[k.kart_id]) else "" for k in aktifler])
        girilmemis = {k.kart_id: k for k in aktifler if kart.gecerli_acilis(R, k.kart_id) is None}
        if not girilmemis:
            st.info("Tüm kartların başlangıç borcu girilmiş.")
        else:
            kayit_sonucu_goster("kart_acilis")
            ano = st.session_state.get("kart_acilis_no", 0)
            aid = st.selectbox("Kart *", list(girilmemis), format_func=lambda i: girilmemis[i].etiket,
                               key=f"kart_acilis_kart_{ano}")
            a_tutar = tutar_girisi("Bugünkü kart borcu *", key=f"kart_acilis_tutar_{ano}",
                                   yardim="Banka uygulamasındaki güncel toplam borç "
                                          "(ekstre + dönem içi harcamalar).")
            a_tarih = st.date_input("Tarih *", value=g, max_value=g, format="DD.MM.YYYY",
                                    key=f"kart_acilis_tarih_{ano}")
            kayit_dugmesi(
                "kart_acilis", "Başlangıç borcunu kaydet",
                lambda kimlik: kart.kart_acilis_borcu(R, K, kart_id=aid, tutar=a_tutar,
                                                      tarih=a_tarih, islem_id=kimlik),
                tur="ACILIS", hazir=a_tutar > 0,
                basari=lambda iid: (f"Başlangıç borcu kaydedildi — İşlem no: {iid} — "
                                    f"{girilmemis[aid].ad} {tl(a_tutar)}"),
                temizle=lambda: st.session_state.__setitem__("kart_acilis_no", ano + 1))
