import pandas as pd
import streamlit as st

from services import stok
from utils.para import tl
from utils.tarih import gosterim
from views.ortak import (
    adet_girisi, bekleyen_bildirimi_goster, islem_kutusu, kaydet, kullanici, repo,
    secimi_temizle, secimli_tablo, silinebilir_tablo, takvim, tutar_girisi,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

st.title("📦 Stok")

# Arayüzde "varyant" yoktur: her renk/ebat ayrı bir üründür (kimliği varyant_id).
# Silinmiş ürünler hiçbir listede gösterilmez.
kalemler = [v for v in stok.varyant_listesi(R) if not v.silindi]
kalem = {v.varyant_id: v for v in kalemler}
urun_kayitlari = {str(u["urun_id"]): u for u in stok.urunler(R)}
kategoriler = sorted({v.kategori.strip() for v in kalemler if v.kategori.strip()})

SEKMELER = ["Liste", "Yeni ürün", "Düzenle", "Hareketler", "Ekstre"]


def ad_yaz(v) -> str:
    """'Ürün – Renk – Ebat' (stok adedi olmadan)."""
    return " – ".join([v.urun_ad] + [p for p in (v.renk, v.ebat) if p])


def sekmeye_git(sekme: str, degerler: dict) -> None:
    """Listede seçilen ürünle başka sekmeye geçer (düğme geri çağrısı)."""
    st.session_state["stok_sekme"] = sekme
    st.session_state.update(degerler)


def _sil(vidler: list[str]) -> None:
    for vid in vidler:
        stok.kalem_sil(R, K, vid)
    secimi_temizle()
    if st.session_state.get("urun_duzenle_sec") in vidler:
        st.session_state.pop("urun_duzenle_sec", None)


SIL_NOTU = ("Listelerden ve seçim kutularından kalkar. Geçmiş satış/alış kayıtları, fişler ve "
            "cari ekstreleri bozulmaz. Silinen ürün geri getirilemez; geçici gizlemek için "
            "'Pasifleştir'i kullanın.")


@st.dialog("🗑 Ürünü sil")
def urun_sil_penceresi(vidler: list[str]) -> None:
    for vid in vidler:
        st.markdown(f"**{ad_yaz(kalem[vid])}** · stokta {kalem[vid].stok} adet")
    st.caption(SIL_NOTU)
    c1, c2 = st.columns(2)
    if c1.button(f"Evet, sil ({len(vidler)})", type="primary", key="urun_sil_evet"):
        kaydet("urun_sil", lambda: _sil(vidler), basari=f"{len(vidler)} ürün silindi.")
    if c2.button("Vazgeç", key="urun_sil_vazgec"):
        st.rerun()


tab_liste, tab_yeni, tab_duzenle, tab_hareket, tab_ekstre = st.tabs(
    SEKMELER, key="stok_sekme", on_change="rerun")

# ---------------------------------------------------------------------------
# Liste
# ---------------------------------------------------------------------------
with tab_liste:
    c1, c2 = st.columns([3, 2])
    arama = c1.text_input("Ara", placeholder="Ürün, renk, ebat…", key="stok_ara")
    kategori = c2.selectbox("Kategori", ["Tümü"] + kategoriler, key="stok_kat")

    a = arama.strip().casefold()
    gosterilen = [
        v for v in kalemler
        if (kategori == "Tümü" or v.kategori == kategori)
        and (not a or a in f"{v.urun_ad} {v.renk} {v.ebat} {v.kategori}".casefold())
    ]
    # aktifler önce, pasifler en altta (gri)
    gosterilen.sort(key=lambda v: not v.aktif)

    aktifler = [v for v in kalemler if v.aktif]
    m1, m2, m3 = st.columns(3)
    m1.metric("Aktif ürün", len(aktifler))
    m2.metric("Kritik seviyede", sum(v.kritik for v in aktifler))
    m3.metric("Stok değeri (alış)", tl(sum((v.alis_fiyat * max(v.stok, 0) for v in aktifler), 0)))

    if not gosterilen:
        st.info("Gösterilecek ürün yok. Eklemek için 'Yeni ürün' sekmesini kullanın.")
    else:
        df = pd.DataFrame([{
            "Ürün": v.urun_ad, "Stok": v.stok, "Kritik sv.": v.kritik_seviye,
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
                              else f"**{ad_yaz(v0)}** seçildi"):
                if len(secilen) == 1:
                    d1, d2 = st.columns(2)
                    d1.button("✏️ Düzenle", key="stok_kutu_duzenle", width="stretch",
                              help="Ad, renk, ebat, fiyat, kritik seviye",
                              on_click=sekmeye_git, args=(SEKMELER[2], {
                                  "urun_duzenle_sec": v0.varyant_id}))
                    d2.button("📜 Hareketler", key="stok_kutu_hareket", width="stretch",
                              on_click=sekmeye_git, args=(SEKMELER[3], {
                                  "hareket_varyant": v0.varyant_id}))
                aktifler_ = [v for v in secilen if v.aktif]
                d3, d4 = st.columns(2)
                if aktifler_:
                    if d3.button(f"⏸ Pasifleştir ({len(aktifler_)})", key="stok_kutu_pasif",
                                 width="stretch", help="Satış listelerinde görünmez. Kayıt silinmez."):
                        def pasif():
                            for v in aktifler_:
                                stok.kalem_aktiflik(R, K, v.varyant_id, False)
                            secimi_temizle()
                        kaydet("urun_aktif", pasif, basari=f"{len(aktifler_)} ürün pasifleştirildi.")
                else:
                    if d3.button(f"▶ Aktifleştir ({len(secilen)})", key="stok_kutu_aktif",
                                 width="stretch"):
                        def aktif():
                            for v in secilen:
                                stok.kalem_aktiflik(R, K, v.varyant_id, True)
                            secimi_temizle()
                        kaydet("urun_aktif", aktif, basari=f"{len(secilen)} ürün aktifleştirildi.")
                if d4.button("🗑 Sil", type="primary", key="stok_kutu_sil", width="stretch"):
                    urun_sil_penceresi([v.varyant_id for v in secilen])

# ---------------------------------------------------------------------------
# Yeni ürün: ad + fiyatlar + açılış stoğu → satışa hazır
# Form KULLANILMAZ: fiyat kutusundan çıkınca "3.000,00" biçimine girsin (form içinde
# kutular yalnızca kaydette yenilenir). Kayıttan sonra sürüm artar, kutular boşalır.
# ---------------------------------------------------------------------------
with tab_yeni:
    yv = st.session_state.setdefault("yu_surum", 0)
    st.caption("Renk veya ebat farklıysa ürün adına yazın (ör. Gardırop 3 Kapılı Ceviz).")
    ad = st.text_input("Ürün adı *", placeholder="ör. Gardırop 3 Kapılı", key=f"yu_ad_{yv}")
    c3, c4 = st.columns(2)
    with c3:
        alis = tutar_girisi("Alış fiyatı", key=f"yu_alis_{yv}")
    with c4:
        satis = tutar_girisi("Satış fiyatı", key=f"yu_satis_{yv}")
    c5, c6 = st.columns(2)
    with c5:
        acilis = adet_girisi("Açılış stoğu", key=f"yu_acilis_{yv}",
                             yardim="Elde mevcut adet. Sayım kaydı olarak girilir.")
    with c6:
        kritik = adet_girisi("Kritik seviye", key=f"yu_kritik_{yv}",
                             yardim="Stok bu sayıya veya altına düşünce uyarı verilir. 0 = uyarı yok.")
    if st.button("Ürünü kaydet", type="primary", key=f"yu_kaydet_{yv}"):
        def _ekle():
            vid = stok.urun_ekle_tam(R, K, ad=ad, alis_fiyat=alis, satis_fiyat=satis,
                                     kritik_seviye=kritik, acilis_stogu=acilis)
            st.session_state["yu_surum"] = yv + 1   # başarıda kutular boşalır
            return vid
        kaydet("urun_ekle", _ekle, basari=f"Ürün eklendi: {ad.strip()}",
               imza=(ad.strip().casefold(),))


# ---------------------------------------------------------------------------
# Düzenle: ad, renk, ebat, fiyat, kritik seviye / pasifleştir / sil
# ---------------------------------------------------------------------------
with tab_duzenle:
    if not kalemler:
        st.caption("Henüz ürün yok.")
    else:
        if st.session_state.get("urun_duzenle_sec") not in kalem:
            st.session_state.pop("urun_duzenle_sec", None)
        vid = st.selectbox(
            "Ürün", list(kalem), key="urun_duzenle_sec",
            format_func=lambda i: ad_yaz(kalem[i]) + ("" if kalem[i].aktif else " (pasif)"))
        v = kalem[vid]
        u = urun_kayitlari.get(v.urun_id, {})
        with st.form(f"urun_duzenle_{vid}"):
            yeni_ad = st.text_input("Ürün adı *", value=v.urun_ad)
            c1, c2 = st.columns(2)
            yeni_renk = c1.text_input("Renk", value=v.renk)
            yeni_ebat = c2.text_input("Ebat", value=v.ebat)
            c3, c4 = st.columns(2)
            with c3:
                yeni_alis = tutar_girisi("Alış fiyatı", key=f"d_alis_{vid}", deger=v.alis_fiyat)
            with c4:
                yeni_satis = tutar_girisi("Satış fiyatı", key=f"d_satis_{vid}", deger=v.satis_fiyat)
            yeni_kritik = adet_girisi("Kritik seviye", key=f"d_kritik_{vid}", deger=v.kritik_seviye)
            yeni_kat = st.text_input("Kategori", value=v.kategori)
            yeni_acik = st.text_area("Açıklama", value=str(u.get("aciklama", "")), height=80)
            if st.form_submit_button("Değişiklikleri kaydet", type="primary"):
                kaydet("urun_guncelle",
                       lambda: stok.urun_duzenle(R, K, vid, ad=yeni_ad, kategori=yeni_kat,
                                                 aciklama=yeni_acik, renk=yeni_renk,
                                                 ebat=yeni_ebat, alis_fiyat=yeni_alis,
                                                 satis_fiyat=yeni_satis,
                                                 kritik_seviye=yeni_kritik),
                       basari="Ürün güncellendi.")
        st.caption(f"Depoda: {v.stok} adet. Stok satış, alış ve devirle değişir.")
        b1, b2 = st.columns(2)
        if b1.button("⏸ Pasifleştir" if v.aktif else "▶ Aktifleştir", key=f"urun_aktif_{vid}",
                     width="stretch",
                     help="Pasif ürün satış listelerinde görünmez. Kayıt silinmez."):
            kaydet("urun_aktif", lambda: stok.kalem_aktiflik(R, K, vid, not v.aktif),
                   basari="Ürün pasifleştirildi." if v.aktif else "Ürün aktifleştirildi.")
        with b2:
            with st.popover("🗑 Ürünü sil", key=f"urun_sil_kutu_{vid}", width="stretch"):
                st.markdown(f"**{ad_yaz(v)}** silinsin mi?")
                st.caption(f"Stoktaki {v.stok} adet de listeden kalkar. " + SIL_NOTU)
                if st.button("Evet, sil", type="primary", key=f"urun_sil_{vid}"):
                    kaydet("urun_sil", lambda: _sil([vid]), basari=f"Ürün silindi: {ad_yaz(v)}")

# ---------------------------------------------------------------------------
# Hareketler: bir ürünün giriş/çıkış geçmişi
# ---------------------------------------------------------------------------
with tab_hareket:
    if not kalemler:
        st.info("Henüz ürün yok.")
    else:
        hmap = kalem
        hid = st.selectbox("Ürün", list(hmap), index=None, key="hareket_varyant",
                           placeholder="Geçmişini görmek istediğiniz ürünü seçin…",
                           format_func=lambda i: hmap[i].etiket + ("" if hmap[i].aktif else " (pasif)"))
        if hid:
            st.metric("Şu an depoda", hmap[hid].stok)
            gecmis = stok.hareket_gecmisi(R, hid, iptaller=False)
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

# ---------------------------------------------------------------------------
# Ekstre: seçilen dönemde her ürünün başı, girişi, çıkışı ve sonu
# ---------------------------------------------------------------------------
with tab_ekstre:
    e_bas, e_bit = takvim("stok_ekstre", gun=30)
    try:
        ekstre = stok.stok_ekstresi(R, e_bas, e_bit)
    except Exception as e:  # tarih hatası
        st.error(str(e))
        ekstre = []
    e_ara = st.text_input("Ara", placeholder="Ürün adı…", key="stok_ekstre_ara").strip().casefold()
    satirlar_e = [r for r in ekstre if not e_ara or e_ara in r.urun.casefold()]
    if not satirlar_e:
        st.info("Ürün yok.")
    else:
        m1, m2, m3 = st.columns(3)
        m1.metric("Alınan", sum(r.alis for r in satirlar_e))
        m2.metric("Satılan", sum(r.satis for r in satirlar_e))
        m3.metric("Dönem sonu stok", sum(r.kalan for r in satirlar_e))
        st.metric("Stok değeri (alış fiyatıyla)", tl(sum((r.deger for r in satirlar_e), 0)))
        diger_var = any(r.diger for r in satirlar_e)
        tablo_e = pd.DataFrame([{
            "Ürün": r.urun + ("" if r.aktif else " (pasif)"),
            **({"Devreden": r.devreden} if e_bas else {}),
            "Alış": r.alis, "Satış": r.satis,
            **({"Diğer": r.diger} if diger_var else {}),
            "Kalan": r.kalan, "Değer": tl(r.deger),
        } for r in satirlar_e])
        st.dataframe(tablo_e, hide_index=True, width="stretch")
        st.caption(("Devreden: dönem başındaki stok. " if e_bas else "")
                   + "Alış: alışla giren, Satış: satışla çıkan adet. "
                   + ("Diğer: açılış stoğu, stok devri ve eski sayım/depo kayıtları (±). "
                      if diger_var else "")
                   + "Kalan: dönem sonunda depoda kalan. Değer: kalan × alış fiyatı. "
                   "Silinen (iptal edilen) işlemler sayılmaz. Bir ürünün tek tek hareketleri "
                   "için Hareketler sekmesine bakın.")
