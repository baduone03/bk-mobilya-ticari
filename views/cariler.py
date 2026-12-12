from datetime import timedelta

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from services import cari, dokum
from services.ortak import IsKuraliHatasi
from utils import telefon
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import bekleyen_bildirimi_goster, kaydet, kullanici, repo, metrik

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

TIP_AD = {"MUSTERI": "Müşteri", "TEDARIKCI": "Tedarikçi"}


def durum(bakiye, tip: str) -> str:
    if bakiye > 0:
        return "Bize borçlu" if tip == "MUSTERI" else "Tedarikçide avansımız"
    if bakiye < 0:
        return "Müşteri avansı (biz borçluyuz)" if tip == "MUSTERI" else "Biz borçluyuz"
    return "—"


st.title("👥 Cariler")
cariler = cari.cari_listesi(R)
tab_liste, tab_ekle, tab_duzenle, tab_ekstre = st.tabs(
    ["📋 Liste", "➕ Yeni cari", "✏️ Düzenle", "📄 Hesap ekstresi"]
)

# ---------------------------------------------------------------------------
with tab_liste:
    c1, c2 = st.columns([1, 2])
    tip_sec = c1.radio("Tip", ["Tümü", "Müşteri", "Tedarikçi"], horizontal=True, key="cari_tip")
    arama = c2.text_input("Ara", placeholder="Ad…", key="cari_ara").strip().casefold()
    tip_kod = {"Müşteri": "MUSTERI", "Tedarikçi": "TEDARIKCI"}.get(tip_sec)
    gosterilen = [c for c in cariler
                  if (tip_kod is None or c.tip == tip_kod) and (not arama or arama in c.ad.casefold())]

    oz = cari.bakiye_ozeti(cariler)
    m1, m2 = st.columns(2)
    metrik(m1, "Müşterilerden alacağımız", tl(oz.musteri_alacagimiz),
           f"Müşteri avansları (bizim borcumuz): {tl(oz.musteri_avanslari)}")
    metrik(m2, "Tedarikçilere borcumuz", tl(oz.tedarikci_borcumuz),
           f"Tedarikçideki avanslarımız: {tl(oz.tedarikci_avanslari)}")

    if not gosterilen:
        st.info("Kayıt yok.")
    else:
        st.dataframe(pd.DataFrame([{
            "Ad": c.ad, "Tip": TIP_AD.get(c.tip, c.tip), "Telefon": telefon.gosterim(c.telefon),
            "Adres": c.adres, "Bakiye": tl(abs(c.bakiye)), "Durum": durum(c.bakiye, c.tip),
        } for c in gosterilen]), hide_index=True)

# ---------------------------------------------------------------------------
with tab_ekle:
    with st.form("cari_ekle", clear_on_submit=True):
        tip = st.radio("Tip *", list(TIP_AD), format_func=TIP_AD.get, horizontal=True)
        ad = st.text_input("Ad / Unvan *")
        tel = st.text_input("Telefon", placeholder="0532 123 45 67")
        adres = st.text_area("Adres", height=80)
        notlar = st.text_area("Notlar", height=60)
        st.caption("Yalnızca ad, telefon ve adres tutulur. TC kimlik, kart veya IBAN bilgisi girmeyin.")
        if st.form_submit_button("Cariyi kaydet", type="primary"):
            kaydet("cari_ekle",
                   lambda: cari.cari_ekle(R, K, tip=tip, ad=ad, telefon=tel, adres=adres, notlar=notlar),
                   basari=f"Cari eklendi: {ad.strip()}",
                   imza=(tip, ad.strip().casefold(), tel.strip()),
                   uyari=cari.ayni_ad_uyarisi(R, tip, ad))

# ---------------------------------------------------------------------------
with tab_duzenle:
    duzenlenebilir = [c for c in cariler if not cari.sabit_mi(c.cari_id)]
    if not duzenlenebilir:
        st.info("Düzenlenecek cari yok.")
    else:
        cmap = {c.cari_id: c for c in duzenlenebilir}
        cid = st.selectbox("Cari", list(cmap), key="cari_duzenle_sec",
                           format_func=lambda i: f"{cmap[i].etiket} — {TIP_AD.get(cmap[i].tip, '')}")
        c = cmap[cid]
        tip_serbest = cari.tip_degisebilir_mi(R, cid)
        with st.form(f"cari_duzenle_{cid}"):
            tipler = list(TIP_AD)
            yeni_tip = st.radio(
                "Tip *", tipler, index=tipler.index(c.tip) if c.tip in tipler else 0,
                format_func=TIP_AD.get, horizontal=True, disabled=not tip_serbest,
                help=("Cariye henüz işlem girilmediği için tip değiştirilebilir."
                      if tip_serbest else
                      "Bu cariye işlem girildiği için tip değiştirilemez."))
            if not tip_serbest:
                st.caption("Tip değiştirilemez: bu cariye işlem girilmiş. "
                           "Yanlış tipte açıldıysa yeni tipte ayrı bir cari ekleyin.")
            yeni_ad = st.text_input("Ad / Unvan *", value=c.ad)
            yeni_tel = st.text_input("Telefon", value=telefon.gosterim(c.telefon))
            yeni_adres = st.text_area("Adres", value=c.adres, height=80)
            yeni_not = st.text_area("Notlar", value=c.notlar, height=60)
            if st.form_submit_button("Değişiklikleri kaydet", type="primary"):
                kaydet("cari_guncelle",
                       lambda: cari.cari_guncelle(R, K, cid, ad=yeni_ad, telefon=yeni_tel,
                                                  adres=yeni_adres, notlar=yeni_not,
                                                  tip=yeni_tip if tip_serbest else None),
                       basari="Cari güncellendi.",
                       uyari=cari.ayni_ad_uyarisi(R, yeni_tip, yeni_ad, haric=cid))

# ---------------------------------------------------------------------------
with tab_ekstre:
    emap = {c.cari_id: c for c in cariler}
    eid = st.selectbox("Cari", list(emap), key="ekstre_cari",
                       format_func=lambda i: f"{emap[i].etiket} — {TIP_AD.get(emap[i].tip, '')}")
    c1, c2 = st.columns(2)
    bas = c1.date_input("Başlangıç", value=bugun() - timedelta(days=90), format="DD.MM.YYYY",
                        key="ekstre_bas")
    bit = c2.date_input("Bitiş", value=bugun(), format="DD.MM.YYYY", key="ekstre_bit")
    try:
        e = cari.ekstre(R, eid, bas, bit)
    except ValueError as hata:
        st.error(str(hata))
    else:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Devreden", tl(e.devir))
        m2.metric("Borç", tl(e.toplam_borc))
        m3.metric("Alacak", tl(e.toplam_alacak))
        metrik(m4, "Bakiye", tl(abs(e.son_bakiye)), durum(e.son_bakiye, emap[eid].tip))
        if not e.satirlar:
            st.info("Bu tarih aralığında hareket yok.")
        else:
            st.caption("👆 Bir satıra dokunun: o işlemin özeti (ürünler, ödeme, taksitler) "
                       "tablonun altında açılır.")
            olay = st.dataframe(
                pd.DataFrame([{
                    "Tarih": gosterim(s.tarih), "İşlem": s.tur, "İçerik": s.icerik,
                    "Borç": tl(s.borc) if s.borc else "",
                    "Alacak": tl(s.alacak) if s.alacak else "",
                    "Bakiye": tl(s.bakiye), "Açıklama": s.aciklama, "İşlem no": s.islem_id,
                } for s in e.satirlar]),
                hide_index=True, on_select="rerun", selection_mode=["single-row", "single-cell"],
                key=f"ekstre_tablo_{eid}",
                column_config={
                    "İçerik": st.column_config.TextColumn(
                        "İçerik", width="medium", help="Alınan/satılan ürünler ve adetleri"),
                    "Açıklama": st.column_config.TextColumn("Açıklama", width="medium"),
                },
            )
            secim = olay.selection
            satir_no = (secim.rows[0] if secim.rows
                        else secim.cells[0][0] if getattr(secim, "cells", None) else None)
            if satir_no is not None and 0 <= satir_no < len(e.satirlar):
                secilen = e.satirlar[satir_no]
                try:
                    od, oi = dokum.islem_ozeti(R, eid, secilen.islem_id)
                except IsKuraliHatasi as hata:
                    st.warning(str(hata))
                else:
                    st.markdown(f"#### 🧾 {oi.tip_ad} özeti · {gosterim(oi.tarih)}")
                    ozet = dokum.islem_ozet_html(od, oi)
                    yukseklik = 330 + 34 * (len(oi.urunler) + len(oi.taksitler)) \
                        + (60 if oi.urunler else 0) + (50 if oi.taksitler else 0)
                    components.html(ozet, height=min(yukseklik, 900), scrolling=True)
                    st.download_button("🖨 Bu işlemi yazdır / gönder", data=ozet.encode("utf-8"),
                                       file_name=dokum.islem_dosya_adi(oi), mime="text/html",
                                       key=f"islem_ozet_{oi.islem_id}",
                                       help="Açınca Paylaş → Yazdır ile PDF kaydedebilir veya "
                                            "WhatsApp'tan gönderebilirsiniz. Fatura yerine geçmez.")
        st.caption("Bakiye = borç − alacak. Pozitif: cari bize borçlu; negatif: biz cariye borçluyuz.")

    # ---- Detaylı hesap dökümü (ürünler, ödeme hesapları, taksitler; yazdırılabilir) ----
    st.divider()
    st.subheader("🧾 Detaylı hesap dökümü")
    st.caption("Bu cariyle yapılan tüm işlemler: ürünler, adet ve fiyatlar, Nakit/Banka/POS "
               "ödemeleri, taksitler ve bakiye. Peşin satışlar da dahildir. Fatura yerine geçmez.")
    d1, d2, d3 = st.columns(3)
    tum = d1.toggle("Tüm geçmiş", value=True, key="dokum_tum",
                    help="Kapatılırsa yukarıdaki tarih aralığı kullanılır.")
    iptaller = d2.toggle("İptal edilenleri göster", value=True, key="dokum_iptal")
    iletisim = d3.toggle("Telefon/adres yazılsın", value=False, key="dokum_iletisim")
    try:
        d = dokum.cari_dokumu(R, eid, None if tum else bas, None if tum else bit,
                              iptalleri_goster=iptaller)
    except IsKuraliHatasi as hata:
        st.error(str(hata))
    else:
        st.markdown(f"**{d.cari_ad}** · {len(d.islemler)} işlem · {d.bakiye_metni}")
        sayfa = dokum.dokum_html(d, iletisim=iletisim)
        b1, b2 = st.columns(2)
        b1.download_button("📄 Yazdırılabilir döküm", data=sayfa.encode("utf-8"),
                           file_name=dokum.dosya_adi(d, "html"), mime="text/html",
                           key="dokum_html", type="primary",
                           help="Telefonda açınca Paylaş → Yazdır ile PDF olarak kaydedebilir "
                                "veya WhatsApp'tan gönderebilirsiniz.")
        b2.download_button("📊 Excel", data=dokum.dokum_excel(d),
                           file_name=dokum.dosya_adi(d, "xlsx"), key="dokum_xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        with st.expander("Önizleme"):
            components.html(sayfa, height=640, scrolling=True)
