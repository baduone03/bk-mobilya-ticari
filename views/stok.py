import pandas as pd
import streamlit as st

from services import stok
from services.ortak import aktif_mi
from utils.para import tl
from utils.tarih import gosterim
from views.ortak import (
    adet_girisi, bekleyen_bildirimi_goster, islem_kutusu, kaydet, kullanici, repo,
    secimi_temizle, secimli_tablo, silinebilir_tablo, tutar_girisi,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

st.title("📦 Stok")

# Silinmiş ürünlerin varyantları hiçbir listede gösterilmez
varyantlar = [v for v in stok.varyant_listesi(R) if not v.silindi]
urun_kayitlari = stok.urunler(R)
aktif_urunler = [u for u in urun_kayitlari if aktif_mi(u["aktif"])]
kategoriler = sorted({str(u["kategori"]).strip() for u in urun_kayitlari if str(u["kategori"]).strip()})

SEKMELER = ["Liste", "Yeni ürün", "Düzenle", "Varyant/Fiyat", "Hareketler"]


def sekmeye_git(sekme: str, degerler: dict) -> None:
    """Listede seçilen ürünle başka sekmeye geçer (düğme geri çağrısı)."""
    st.session_state["stok_sekme"] = sekme
    st.session_state.update(degerler)


@st.dialog("🗑 Ürünü sil")
def urun_sil_penceresi(uidler: list[str]) -> None:
    for uid in uidler:
        u = next(u for u in urun_kayitlari if str(u["urun_id"]) == uid)
        u_var = [v for v in varyantlar if v.urun_id == uid]
        st.markdown(f"**{u['ad']}** · {len(u_var)} varyant · stokta {sum(v.stok for v in u_var)} adet")
    st.caption("Ürün ve varyantları listelerden kalkar. Geçmiş satış/alış kayıtları, fişler ve "
               "cari ekstreleri bozulmaz. Silinen ürün geri getirilemez; geçici gizlemek için "
               "'Pasifleştir'i kullanın.")
    c1, c2 = st.columns(2)
    if c1.button(f"Evet, sil ({len(uidler)})", type="primary", key="urun_sil_evet"):
        def sil():
            for uid in uidler:
                stok.urun_sil(R, K, uid)
            secimi_temizle()
        st.session_state.pop("urun_duzenle_sec", None)
        kaydet("urun_sil", sil, basari=f"{len(uidler)} ürün silindi.")
    if c2.button("Vazgeç", key="urun_sil_vazgec"):
        st.rerun()


tab_liste, tab_yeni, tab_duzenle, tab_varyant, tab_hareket = st.tabs(
    SEKMELER, key="stok_sekme", on_change="rerun")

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

        st.caption("☑️ Ürünün başındaki kutucuğu işaretleyin: altta ne yapılacağını seçeceğiniz "
                   "kutu açılır.")
        ssec = secimli_tablo(df.style.apply(_renk, axis=1), "stok_liste")
        if ssec:
            secilen = [gosterilen[n] for n in ssec]
            v0 = secilen[0]
            with islem_kutusu("stok_liste", f"**{len(secilen)} ürün seçildi**" if len(secilen) > 1
                              else f"**{v0.etiket}** seçildi"):
                if len(secilen) == 1:
                    d1, d2 = st.columns(2)
                    d1.button("💲 Fiyat / kritik seviye", key="stok_kutu_fiyat", width="stretch",
                              on_click=sekmeye_git, args=(SEKMELER[3], {
                                  "vf_urun": v0.urun_id, f"vf_varyant_{v0.urun_id}": v0.varyant_id}))
                    d2.button("📜 Hareketler", key="stok_kutu_hareket", width="stretch",
                              on_click=sekmeye_git, args=(SEKMELER[4], {
                                  "hareket_varyant": v0.varyant_id}))
                    st.button("✏️ Ürünü düzenle", key="stok_kutu_duzenle", width="stretch",
                              on_click=sekmeye_git, args=(SEKMELER[2], {
                                  "urun_duzenle_sec": v0.urun_id}))
                aktifler_ = [v for v in secilen if v.aktif]
                d3, d4 = st.columns(2)
                if aktifler_:
                    if d3.button(f"⏸ Pasifleştir ({len(aktifler_)})", key="stok_kutu_pasif",
                                 width="stretch", help="Satış listelerinde görünmez. Kayıt silinmez."):
                        def pasif():
                            for v in aktifler_:
                                stok.varyant_aktiflik(R, K, v.varyant_id, False)
                            secimi_temizle()
                        kaydet("varyant_aktif", pasif, basari=f"{len(aktifler_)} varyant pasifleştirildi.")
                else:
                    if d3.button(f"▶ Aktifleştir ({len(secilen)})", key="stok_kutu_aktif",
                                 width="stretch"):
                        def aktif():
                            for v in secilen:
                                stok.varyant_aktiflik(R, K, v.varyant_id, True)
                            secimi_temizle()
                        kaydet("varyant_aktif", aktif, basari=f"{len(secilen)} varyant aktifleştirildi.")
                if d4.button("🗑 Ürünü sil", type="primary", key="stok_kutu_sil", width="stretch"):
                    urun_sil_penceresi(list(dict.fromkeys(v.urun_id for v in secilen)))

# ---------------------------------------------------------------------------
# Yeni ürün
# ---------------------------------------------------------------------------
with tab_yeni:
    with st.form("urun_ekle", clear_on_submit=True):
        ad = st.text_input("Ürün adı *", placeholder="ör. Gardırop 3 Kapılı")
        kat = st.text_input("Kategori", placeholder="ör. Yatak Odası",
                            help="Mevcut: " + (", ".join(kategoriler) or "—"))
        acik = st.text_area("Açıklama", height=80)
        if st.form_submit_button("Ürünü kaydet", type="primary"):
            kaydet("urun_ekle",
                   lambda: stok.urun_ekle(R, K, ad=ad, kategori=kat, aciklama=acik),
                   basari=f"Ürün eklendi: {ad.strip()}", imza=(ad.strip().casefold(),))


# ---------------------------------------------------------------------------
# Ürün düzenle / pasifleştir / sil
# ---------------------------------------------------------------------------
with tab_duzenle:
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
        u_var = [v for v in varyantlar if v.urun_id == uid]
        try:   # ürün başına ayrı kutu: silince kapanır, sonraki ürün için açık kalmaz
            sil_kutu = st.popover("🗑 Ürünü sil", key=f"urun_sil_kutu_{uid}")
        except TypeError:  # eski sürüm: key yok
            sil_kutu = st.popover(f"🗑 {u['ad']} ürününü sil")
        with sil_kutu:
            st.markdown(f"**{u['ad']}** silinsin mi?")
            stokta = sum(v.stok for v in u_var)
            st.caption(f"{len(u_var)} varyantı ve stoktaki {stokta} adedi listelerden kalkar. "
                       "Geçmiş satış/alış kayıtları, fişler ve cari ekstreleri bozulmaz. "
                       "Silinen ürün geri getirilemez; geçici gizlemek için "
                       "'Ürünü pasifleştir'i kullanın.")
            if st.button("Evet, sil", type="primary", key=f"urun_sil_{uid}"):
                st.session_state.pop("urun_duzenle_sec", None)
                kaydet("urun_sil", lambda: stok.urun_sil(R, K, uid),
                       basari=f"Ürün silindi: {u['ad']}")


# ---------------------------------------------------------------------------
# Varyant / Fiyat: ürün seç → yeni varyant ekle ya da mevcut varyantın fiyatını/durumunu değiştir
# ---------------------------------------------------------------------------
YENI_VARYANT = "__yeni__"

with tab_varyant:
    if not urun_kayitlari:
        st.info("Önce 'Yeni ürün' sekmesinden bir ürün ekleyin.")
    else:
        urun_ad = {str(u["urun_id"]): f"{u['ad']}{'' if aktif_mi(u['aktif']) else ' (pasif)'}"
                   for u in urun_kayitlari}
        vu = st.selectbox("Ürün", list(urun_ad), key="vf_urun", format_func=urun_ad.get)
        urun_aktif = aktif_mi(next(u["aktif"] for u in urun_kayitlari if str(u["urun_id"]) == vu))
        u_var = {v.varyant_id: v for v in varyantlar if v.urun_id == vu}
        secenekler = ([YENI_VARYANT] if urun_aktif else []) + list(u_var)
        def _varyant_adi(i):
            if i == YENI_VARYANT:
                return "➕ Yeni varyant ekle"
            v = u_var[i]
            ad = " – ".join(x for x in (v.renk, v.ebat) if x) or "(renk/ebat yok)"
            return f"{ad} · Stok: {v.stok}" + ("" if v.aktif else " (pasif)")

        vid = (st.selectbox("Varyant", secenekler, key=f"vf_varyant_{vu}", format_func=_varyant_adi)
               if secenekler else None)

        if vid is None:
            st.info("Bu ürün pasif ve varyantı yok. Varyant eklemek için önce ürünü aktifleştirin.")
        elif vid == YENI_VARYANT:
            st.subheader("Yeni varyant (renk / ebat)")
            with st.form(f"varyant_ekle_{vu}", clear_on_submit=True):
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
        else:
            v = u_var[vid]
            st.subheader("Fiyat / Durum")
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
            iptal_goster = st.toggle(
                "İptal edilenleri göster", key="stok_hareket_iptal",
                help="Kapalıyken iptal edilen işlemin hareketi ve iptal (geri alma) hareketi "
                     "listede görünmez. Kayıtlar silinmez; 'Kalan' değişmez.")
            gecmis = stok.hareket_gecmisi(R, hid, iptaller=iptal_goster)
            if not gecmis:
                st.caption("Bu ürünün hareketi yok.")
            else:
                silinebilir_tablo(pd.DataFrame([{
                    "Tarih": gosterim(h.tarih), "Hareket": h.hareket,
                    "Adet": f"+{h.miktar}" if h.miktar > 0 else f"−{-h.miktar}",
                    "Kalan": h.kalan, "Açıklama": h.aciklama, "İşlem no": h.islem_id,
                } for h in gecmis]), f"stok_hareket_{hid}", [h.islem_id for h in gecmis])
                st.caption("En yeni en üstte. Adet: + depoya girdi, − depodan çıktı. "
                           "'Kalan', o hareketten sonra depoda kalan adettir. "
                           "Silmek için satır başındaki kutucuğu işaretleyin; tablonun altında işlem kutusu açılır.")
