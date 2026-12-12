import pandas as pd
import streamlit as st

from services import stok
from services.ortak import aktif_mi
from utils.para import tl
from utils.tarih import gosterim
from views.ortak import (
    adet_girisi, bekleyen_bildirimi_goster, kaydet, kayit_dugmesi, kayit_sonucu_goster,
    kullanici, repo, tutar_girisi,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

st.title("📦 Stok")

varyantlar = stok.varyant_listesi(R)
urun_kayitlari = stok.urunler(R)
aktif_urunler = [u for u in urun_kayitlari if aktif_mi(u["aktif"])]
kategoriler = sorted({str(u["kategori"]).strip() for u in urun_kayitlari if str(u["kategori"]).strip()})



def surum(ad: str) -> int:
    return st.session_state.get(f"_surum_{ad}", 0)


def surum_artir(ad: str) -> None:
    st.session_state[f"_surum_{ad}"] = surum(ad) + 1


(tab_liste, tab_depo, tab_sayim, tab_hareket, tab_urun, tab_varyant, tab_fiyat) = st.tabs(
    ["📋 Liste", "🔄 Depo giriş/çıkış", "🔢 Sayım", "📜 Hareketler",
     "🪑 Ürün", "🎨 Varyant ekle", "💲 Fiyat / Durum"]
)

# ---------------------------------------------------------------------------
# Liste
# ---------------------------------------------------------------------------
with tab_liste:
    c1, c2, c3, c4 = st.columns([3, 2, 1, 1])
    arama = c1.text_input("Ara", placeholder="Ürün, renk, ebat…", key="stok_ara")
    kategori = c2.selectbox("Kategori", ["Tümü"] + kategoriler, key="stok_kat")
    sadece_kritik = c3.checkbox("Sadece kritik", key="stok_kritik")
    pasif_goster = c4.checkbox("Pasifleri göster", key="stok_pasif")

    a = arama.strip().casefold()
    gosterilen = [
        v for v in varyantlar
        if (pasif_goster or v.aktif)
        and (kategori == "Tümü" or v.kategori == kategori)
        and (not sadece_kritik or (v.aktif and v.kritik))
        and (not a or a in f"{v.urun_ad} {v.renk} {v.ebat} {v.kategori}".casefold())
    ]

    aktifler = [v for v in varyantlar if v.aktif]
    m1, m2, m3 = st.columns(3)
    m1.metric("Aktif varyant", len(aktifler))
    m2.metric("Kritik seviyede", sum(v.kritik for v in aktifler))
    m3.metric("Stok değeri (alış)", tl(sum((v.alis_fiyat * max(v.stok, 0) for v in aktifler), 0)))

    if not gosterilen:
        st.info("Gösterilecek kayıt yok. Ürün ve varyant eklemek için diğer sekmeleri kullanın.")
    else:
        df = pd.DataFrame([{
            "Ürün": v.urun_ad, "Kategori": v.kategori, "Renk": v.renk, "Ebat": v.ebat,
            "Stok": v.stok, "Kritik sv.": v.kritik_seviye,
            "Alış": tl(v.alis_fiyat), "Satış": tl(v.satis_fiyat),
            "Durum": ("Pasif" if not v.aktif else "⚠️ Kritik" if v.kritik else "Normal"),
        } for v in gosterilen])

        def _renk(satir):
            if satir["Durum"] == "Pasif":
                stil = "color: #999"
            elif satir["Stok"] < 0:
                stil = "background-color: #f8c9c4"
            elif satir["Durum"] == "⚠️ Kritik":
                stil = "background-color: #fde2c4"
            else:
                stil = ""
            return [stil] * len(satir)

        st.dataframe(df.style.apply(_renk, axis=1), hide_index=True)

# ---------------------------------------------------------------------------
# Ürün ekle / düzenle
# ---------------------------------------------------------------------------
with tab_urun:
    sol, sag = st.columns(2)
    with sol:
        st.subheader("Yeni ürün")
        with st.form("urun_ekle", clear_on_submit=True):
            ad = st.text_input("Ürün adı *", placeholder="ör. Gardırop 3 Kapılı")
            kat = st.text_input("Kategori", placeholder="ör. Yatak Odası",
                                help="Mevcut: " + (", ".join(kategoriler) or "—"))
            acik = st.text_area("Açıklama", height=80)
            if st.form_submit_button("Ürünü kaydet", type="primary"):
                kaydet("urun_ekle",
                       lambda: stok.urun_ekle(R, K, ad=ad, kategori=kat, aciklama=acik),
                       basari=f"Ürün eklendi: {ad.strip()}", imza=(ad.strip().casefold(),))

    with sag:
        st.subheader("Ürün düzenle")
        if not urun_kayitlari:
            st.caption("Henüz ürün yok.")
        else:
            uid = st.selectbox(
                "Ürün", [str(u["urun_id"]) for u in urun_kayitlari], key="urun_duzenle_sec",
                format_func=lambda i: next(
                    f"{u['ad']}{'' if aktif_mi(u['aktif']) else ' (pasif)'}"
                    for u in urun_kayitlari if str(u["urun_id"]) == i),
            )
            u = next(u for u in urun_kayitlari if str(u["urun_id"]) == uid)
            with st.form(f"urun_duzenle_{uid}"):
                yeni_ad = st.text_input("Ürün adı *", value=str(u["ad"]))
                yeni_kat = st.text_input("Kategori", value=str(u["kategori"]))
                yeni_acik = st.text_area("Açıklama", value=str(u["aciklama"]), height=80)
                if st.form_submit_button("Değişiklikleri kaydet"):
                    kaydet("urun_guncelle",
                           lambda: stok.urun_guncelle(R, K, uid, ad=yeni_ad,
                                                      kategori=yeni_kat, aciklama=yeni_acik),
                           basari="Ürün güncellendi.")
            aktif = aktif_mi(u["aktif"])
            if st.button("Ürünü pasifleştir" if aktif else "Ürünü aktifleştir",
                         key=f"urun_aktif_{uid}",
                         help="Pasif ürün ve varyantları satış listelerinde görünmez. Kayıt silinmez."):
                kaydet("urun_aktif", lambda: stok.urun_aktiflik(R, K, uid, not aktif),
                       basari="Ürün pasifleştirildi." if aktif else "Ürün aktifleştirildi.")

# ---------------------------------------------------------------------------
# Varyant ekle
# ---------------------------------------------------------------------------
with tab_varyant:
    if not aktif_urunler:
        st.info("Önce 'Ürün' sekmesinden bir ürün ekleyin.")
    else:
        with st.form("varyant_ekle", clear_on_submit=True):
            urun_ad = {str(u["urun_id"]): str(u["ad"]) for u in aktif_urunler}
            vu = st.selectbox("Ürün *", list(urun_ad), format_func=urun_ad.get)
            c1, c2 = st.columns(2)
            renk = c1.text_input("Renk", placeholder="ör. Ceviz")
            ebat = c2.text_input("Ebat", placeholder="ör. 180x60x210")
            c3, c4 = st.columns(2)
            with c3:
                alis = tutar_girisi("Alış fiyatı", key="v_alis")
            with c4:
                satis = tutar_girisi("Satış fiyatı", key="v_satis")
            c5, c6 = st.columns(2)
            with c5:
                kritik = adet_girisi("Kritik seviye", key="v_kritik",
                                     yardim="Stok bu sayıya veya altına düşünce uyarı verilir. 0 = uyarı yok.")
            with c6:
                acilis = adet_girisi("Açılış stoğu", key="v_acilis",
                                     yardim="Elde mevcut adet. Sayım kaydı olarak girilir.")
            if st.form_submit_button("Varyantı kaydet", type="primary"):
                kaydet("varyant_ekle",
                       lambda: stok.varyant_ekle(R, K, urun_id=vu, renk=renk, ebat=ebat,
                                                 alis_fiyat=alis, satis_fiyat=satis,
                                                 kritik_seviye=kritik, acilis_stogu=acilis),
                       basari="Varyant eklendi.",
                       imza=(vu, renk.strip().casefold(), ebat.strip().casefold()))

# ---------------------------------------------------------------------------
# Fiyat güncelle / pasifleştir
# ---------------------------------------------------------------------------
with tab_fiyat:
    if not varyantlar:
        st.info("Henüz varyant yok.")
    else:
        vmap = {v.varyant_id: v for v in varyantlar}
        vid = st.selectbox(
            "Varyant", list(vmap), key="fiyat_varyant",
            format_func=lambda i: vmap[i].etiket + ("" if vmap[i].aktif else " (pasif)"),
        )
        v = vmap[vid]
        with st.form(f"fiyat_{vid}"):
            c1, c2, c3 = st.columns(3)
            with c1:
                yeni_alis = tutar_girisi("Alış fiyatı", key=f"f_alis_{vid}", deger=v.alis_fiyat)
            with c2:
                yeni_satis = tutar_girisi("Satış fiyatı", key=f"f_satis_{vid}", deger=v.satis_fiyat)
            with c3:
                yeni_kritik = adet_girisi("Kritik seviye", key=f"f_kritik_{vid}",
                                          deger=v.kritik_seviye)
            if st.form_submit_button("Fiyatı güncelle", type="primary"):
                kaydet("fiyat",
                       lambda: stok.varyant_fiyat_guncelle(R, K, vid, alis_fiyat=yeni_alis,
                                                           satis_fiyat=yeni_satis,
                                                           kritik_seviye=yeni_kritik),
                       basari="Fiyat güncellendi.")
        varyant_kaydi_aktif = aktif_mi(R.find("varyantlar", vid)["aktif"])
        if st.button("Varyantı pasifleştir" if varyant_kaydi_aktif else "Varyantı aktifleştir",
                     key=f"varyant_aktif_{vid}", help="Kayıt silinmez, yalnızca listelerden gizlenir."):
            kaydet("varyant_aktif", lambda: stok.varyant_aktiflik(R, K, vid, not varyant_kaydi_aktif),
                   basari="Varyant güncellendi.")

# ---------------------------------------------------------------------------
# Depo giriş / çıkış (montajda kullanılan malzeme, fire, montajdan çıkan hazır ürün)
# ---------------------------------------------------------------------------
with tab_depo:
    kayit_sonucu_goster("depo")
    aktif_vmap = {v.varyant_id: v for v in varyantlar if v.aktif}
    if not aktif_vmap:
        st.info("Aktif ürün yok. Önce 'Ürün' ve 'Varyant ekle' sekmelerinden ekleyin.")
    else:
        dv = surum("depo")
        yon = st.radio("Ne oldu?", ["Depodan çıktı", "Depoya girdi"], horizontal=True,
                       key=f"depo_yon_{dv}",
                       captions=["Montajda kullanıldı, fire…", "Montajdan çıkan hazır ürün…"])
        cikis = yon == "Depodan çıktı"
        sebep = st.selectbox("Sebep", stok.CIKIS_SEBEPLERI if cikis else stok.GIRIS_SEBEPLERI,
                             key=f"depo_sebep_{dv}_{cikis}")
        dsepet: list[dict] = st.session_state.setdefault("depo_sepet", [])
        dvid = st.selectbox("Ürün / malzeme ekle", list(aktif_vmap), index=None,
                            key=f"depo_var_{dv}", placeholder="Ürün – Renk – Ebat seçin…",
                            format_func=lambda i: aktif_vmap[i].etiket)
        if dvid:
            with st.form(f"depo_ekle_{dvid}_{dv}", clear_on_submit=True, border=False):
                dadet = adet_girisi("Adet", key=f"depo_adet_{dvid}_{dv}", deger=1, en_az=1)
                try:
                    ekle = st.form_submit_button("➕ Listeye ekle", width="stretch")
                except TypeError:
                    ekle = st.form_submit_button("➕ Listeye ekle", use_container_width=True)
                if ekle:
                    dsepet.append({"varyant_id": dvid, "adet": dadet})
                    st.session_state.pop(f"depo_var_{dv}", None)
                    st.rerun()
        if not dsepet:
            st.caption("Henüz ürün eklenmedi.")
        yetmeyen = []
        for i, k in enumerate(dsepet):
            v = aktif_vmap.get(k["varyant_id"])
            stokta = v.stok if v else 0
            toplam_adet = sum(x["adet"] for x in dsepet if x["varyant_id"] == k["varyant_id"])
            sonra = stokta - toplam_adet if cikis else stokta + toplam_adet
            if cikis and sonra < 0 and k["varyant_id"] not in yetmeyen:
                yetmeyen.append(k["varyant_id"])
            with st.container(border=True):
                c1, c2 = st.columns([5, 1], vertical_alignment="center")
                c1.markdown(f"**{v.etiket if v else '(ürün yok)'}**  \n"
                            f"{'−' if cikis else '+'}{k['adet']} adet · depoda {stokta} → **{sonra}**")
                if c2.button("🗑", key=f"depo_sil_{i}", help="Listeden çıkar"):
                    dsepet.pop(i)
                    st.rerun()
        if yetmeyen:
            st.warning("Depoda yeterli yok: " + ", ".join(aktif_vmap[x].etiket for x in yetmeyen)
                       + ". Sayım yanlışsa önce 'Sayım' sekmesinden düzeltin.", icon="⚠️")
        d_acik = st.text_input("Açıklama (isteğe bağlı)", key=f"depo_acik_{dv}",
                               placeholder="ör. 10 sandalye montajı")

        def temizle_depo():
            st.session_state["depo_sepet"] = []
            surum_artir("depo")

        adet_top = sum(k["adet"] for k in dsepet)
        kayit_dugmesi(
            "depo", f"✔ {'Çıkışı' if cikis else 'Girişi'} kaydet ({adet_top} adet)",
            lambda kimlik: (stok.depodan_cikis if cikis else stok.depoya_giris)(
                R, K, sebep=sebep, satirlar=list(dsepet), aciklama=d_acik, islem_id=kimlik),
            tur="DEPO_CIKIS" if cikis else "DEPO_GIRIS", hazir=bool(dsepet),
            temizle=temizle_depo,
            basari=lambda iid: (f"{'Depodan çıkış' if cikis else 'Depoya giriş'} kaydedildi — "
                                f"{sebep}, {adet_top} adet — İşlem no: {iid}"))

# ---------------------------------------------------------------------------
# Sayım: toplu (ilk sayım / dönem sayımı) veya tek ürün
# ---------------------------------------------------------------------------
with tab_sayim:
    kayit_sonucu_goster("toplu_sayim")
    aktif_varyantlar = [v for v in varyantlar if v.aktif]
    if not aktif_varyantlar:
        st.info("Aktif varyant yok.")
    else:
        mod = st.radio("Sayım", ["Toplu sayım", "Tek ürün"], horizontal=True, key="sayim_mod")
        if mod == "Toplu sayım":
            st.caption("Depoda saydığınız adetleri 'Sayılan' sütununa yazın. Yalnızca değişenler "
                       "kaydedilir; tek kayıt olur.")
            sv = surum("toplu_sayim")
            c1, c2 = st.columns(2)
            s_kat = c1.selectbox("Kategori", ["Tümü"] + kategoriler, key=f"ts_kat_{sv}")
            s_ara = c2.text_input("Ara", key=f"ts_ara_{sv}", placeholder="ör. sünger, lila")
            sa = s_ara.strip().casefold()
            liste = [v for v in aktif_varyantlar
                     if (s_kat == "Tümü" or v.kategori == s_kat)
                     and (not sa or sa in f"{v.urun_ad} {v.renk} {v.ebat}".casefold())]
            if not liste:
                st.info("Bu filtrede ürün yok.")
            else:
                df_s = pd.DataFrame({"Ürün": [" – ".join(x for x in (v.urun_ad, v.renk, v.ebat) if x)
                                              for v in liste],
                                     "Sayılan": [v.stok for v in liste],
                                     "Sistemde": [v.stok for v in liste]},
                                    index=[v.varyant_id for v in liste])
                duz = st.data_editor(
                    df_s, hide_index=True, key=f"ts_tablo_{sv}_{s_kat}_{sa}",
                    disabled=["Ürün", "Sistemde"],
                    column_config={
                        "Ürün": st.column_config.TextColumn("Ürün", width="medium"),
                        "Sayılan": st.column_config.NumberColumn(
                            "Sayılan ✏️", min_value=0, step=1, format="%d", required=True,
                            width="small"),
                        "Sistemde": st.column_config.NumberColumn("Sistemde", width="small")})
                sayimlar = {vid: int(n) for vid, n in duz["Sayılan"].items() if pd.notna(n)}
                degisen = [(v, sayimlar[v.varyant_id]) for v in liste
                           if v.varyant_id in sayimlar and sayimlar[v.varyant_id] != v.stok]
                if degisen:
                    st.markdown("**Değişecek:**  \n" + "  \n".join(
                        f"{v.etiket}: {v.stok} → **{n}** ({n - v.stok:+d})" for v, n in degisen))
                else:
                    st.caption("Henüz değişen adet yok.")
                ts_acik = st.text_input("Açıklama *", key=f"ts_acik_{sv}",
                                        placeholder="ör. Aralık depo sayımı")

                def temizle_ts():
                    surum_artir("toplu_sayim")

                kayit_dugmesi(
                    "toplu_sayim", f"✔ Sayımı kaydet ({len(degisen)} ürün değişti)",
                    lambda kimlik: stok.toplu_sayim(
                        R, K, sayimlar={v.varyant_id: n for v, n in degisen},
                        aciklama=ts_acik, islem_id=kimlik),
                    tur="STOK_DUZELTME", hazir=bool(degisen and ts_acik.strip()),
                    temizle=temizle_ts,
                    basari=lambda d: f"Sayım kaydedildi — {len(d)} ürünün stoğu düzeltildi.")
        else:
            smap = {v.varyant_id: v for v in aktif_varyantlar}
            sid = st.selectbox("Varyant", list(smap), key="sayim_varyant",
                               format_func=lambda i: smap[i].etiket)
            mevcut = smap[sid].stok
            st.metric("Sistemdeki stok", mevcut)
            with st.form(f"sayim_{sid}", clear_on_submit=True):
                sayilan = adet_girisi("Sayılan adet *", key=f"sayilan_{sid}", deger=max(mevcut, 0))
                aciklama = st.text_input("Açıklama *", placeholder="ör. Aralık ayı sayımı")
                if st.form_submit_button("Düzeltmeyi kaydet", type="primary"):
                    fark = sayilan - mevcut
                    kaydet("sayim",
                           lambda: stok.sayim_duzelt(R, K, varyant_id=sid, sayilan=sayilan,
                                                     aciklama=aciklama),
                           basari=f"Stok düzeltildi: {mevcut} → {sayilan} (fark {fark:+d})",
                           imza=(sid, sayilan, mevcut))

# ---------------------------------------------------------------------------
# Hareketler: bir ürünün giriş/çıkış geçmişi
# ---------------------------------------------------------------------------
with tab_hareket:
    if not varyantlar:
        st.info("Henüz ürün yok.")
    else:
        hmap = {v.varyant_id: v for v in varyantlar}
        hid = st.selectbox("Ürün", list(hmap), index=None, key="hareket_varyant",
                           placeholder="Geçmişini görmek istediğiniz ürünü seçin…",
                           format_func=lambda i: hmap[i].etiket + ("" if hmap[i].aktif else " (pasif)"))
        if hid:
            st.metric("Şu an depoda", hmap[hid].stok)
            gecmis = stok.hareket_gecmisi(R, hid)
            if not gecmis:
                st.caption("Bu ürünün hareketi yok.")
            else:
                st.dataframe(pd.DataFrame([{
                    "Tarih": gosterim(h.tarih), "Hareket": h.hareket,
                    "Adet": f"+{h.miktar}" if h.miktar > 0 else f"−{-h.miktar}",
                    "Kalan": h.kalan, "Açıklama": h.aciklama, "İşlem no": h.islem_id,
                } for h in gecmis]), hide_index=True)
                st.caption("En yeni en üstte. Adet: + depoya girdi, − depodan çıktı. "
                           "'Kalan', o hareketten sonra depoda kalan adettir.")
