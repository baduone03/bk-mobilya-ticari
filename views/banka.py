"""Banka: bankaların tanımı (Bankalar) ve banka hareketleri (giriş, çıkış, yürüyen bakiye).

Burada eklenen bankalar Tahsilat, Gider, Ödeme, Alış, Kasa virman/açılış ve Devir
ekranlarında "hangi banka" seçimi olarak çıkar.
"""
from datetime import timedelta

import pandas as pd
import streamlit as st

from services import banka, dokum, rapor
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import bekleyen_bildirimi_goster, kaydet, kullanici, repo, silinebilir_tablo

bekleyen_bildirimi_goster()
R = repo()
K = kullanici()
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

bankalar = banka.bankalar(R)
bakiyeler = banka.banka_bakiyeleri(R)
def ekstre_dugmesi(idler: list[str]) -> None:
    """Seçilen işlemin carisinin hesap ekstresini (Cariler > Ekstre) açar."""
    hedef, neden = dokum.islem_carisi(R, idler)
    if st.button("📄 Hesap ekstresi", key="banka_ekstre", width="stretch",
                 disabled=hedef is None):
        st.session_state["_git_ekstre"] = hedef
        st.switch_page("views/cariler.py")
    if neden:
        st.caption(neden)


tab_hareket, tab_bankalar = st.tabs(["Hareketler", "Bankalar"], key="banka_sekme")

# ---------------------------------------------------------------------------
with tab_hareket:
    # Banka süzgeci: Tümü + her banka (+ banka seçilmemiş eski kayıtlar varsa)
    secenek = {"*": "Tümü", **{b.banka_id: b.ad for b in bankalar}}
    if "" in bakiyeler:
        secenek[""] = banka.SECILMEMIS_AD
    secilen = "*"
    if len(secenek) > 1:
        secilen = st.segmented_control("Banka", list(secenek), format_func=secenek.get,
                                       default="*", key="banka_filtre",
                                       label_visibility="collapsed") or "*"
    filtre = None if secilen == "*" else secilen

    d = rapor.kasa_dokumu(R, hesap="BANKA", baslangic=bas, bitis=bit, iptaller=False,
                          banka=filtre)
    bakiye = (rapor.kasa_bakiyeleri(R)["BANKA"] if filtre is None
              else bakiyeler.get(filtre, 0))
    m1, m2, m3 = st.columns(3)
    m1.metric("Banka bakiyesi" if filtre is None else f"{secenek[filtre]} bakiyesi", tl(bakiye))
    m2.metric("Giriş", tl(d.giris))
    m3.metric("Çıkış", tl(-d.cikis))
    if bas:
        st.caption(f"Devreden {tl(d.devir)} · dönem sonu {tl(d.kapanis)}")
    if filtre is None and len(secenek) > 2:
        st.caption(" · ".join(f"{ad}: {tl(bakiyeler.get(bid, 0))}"
                              for bid, ad in secenek.items() if bid != "*"))

    if not d.hareketler:
        st.info("Banka hareketi yok." if tum else "Bu aralıkta banka hareketi yok.")
    else:
        sirali = list(reversed(d.hareketler))
        st.caption("☑️ Yanlış girdiğiniz satırın başındaki kutucuğu işaretleyin; tablonun "
                   "altında ne yapılacağını seçeceğiniz kutu açılır.")
        satirlar = []
        for h in sirali:
            s = {"Tarih": gosterim(h.tarih), "Saat": h.tarih[11:16]}
            if filtre is None and bankalar:
                s["Banka"] = h.banka_ad
            s.update({
                "İşlem": h.islem_tipi, "Cari": h.cari_ad, "Açıklama": h.aciklama,
                "Giriş": tl(h.tutar) if h.tutar >= 0 else "",
                "Çıkış": tl(-h.tutar) if h.tutar < 0 else "",
                "Bakiye": tl(h.bakiye),
            })
            satirlar.append(s)
        silinebilir_tablo(pd.DataFrame(satirlar), "banka_hareket", [h.islem_id for h in sirali],
                          ek=ekstre_dugmesi)
        st.caption("Bankaya giren ve çıkan tüm para: tahsilat, QNBpay aktarımı, ödeme, gider, "
                   "virman, açılış. Nakit ve POS için Kasa ekranına bakın.")

# ---------------------------------------------------------------------------
with tab_bankalar:
    if bankalar:
        st.dataframe(pd.DataFrame([{
            "Banka": b.ad, "Bakiye": tl(b.bakiye), "Not": b.aciklama,
            "Durum": "Aktif" if b.aktif else "Pasif",
        } for b in bankalar]), hide_index=True, width="stretch")
    else:
        st.info("Henüz banka eklenmedi. Eklediğiniz bankalar tahsilat, ödeme, gider ve "
                "virmanda seçilir.")

    with st.expander("➕ Banka ekle", expanded=not bankalar):
        with st.form("banka_ekle_form", clear_on_submit=True, border=False):
            ad = st.text_input("Banka adı *", placeholder="ör. Ziraat, Garanti ticari",
                               max_chars=40)
            not_ = st.text_input("Not", placeholder="ör. maaş hesabı", max_chars=80)
            st.caption("IBAN veya hesap numarası yazmayın; ad yeterli.")
            if st.form_submit_button("Bankayı ekle", type="primary", width="stretch"):
                kaydet("banka_ekle", lambda: banka.banka_ekle(R, K, ad=ad, aciklama=not_),
                       basari=f"Banka eklendi: {ad.strip()}", imza=ad.strip().casefold())

    if bankalar:
        with st.expander("✏️ Bankayı düzenle"):
            ad_map = {b.banka_id: b for b in bankalar}
            bid = st.selectbox("Banka", list(ad_map),
                               format_func=lambda x: ad_map[x].ad
                               + ("" if ad_map[x].aktif else " (pasif)"),
                               key="banka_duzenle_sec")
            b = ad_map[bid]
            yeni_ad = st.text_input("Banka adı *", value=b.ad, max_chars=40,
                                    key=f"banka_d_ad_{bid}")
            yeni_not = st.text_input("Not", value=b.aciklama, max_chars=80,
                                     key=f"banka_d_not_{bid}")
            aktif = st.toggle("Aktif (seçim listelerinde görünür)", value=b.aktif,
                              key=f"banka_d_aktif_{bid}")
            if st.button("Kaydet", type="primary", width="stretch", key="banka_d_kaydet"):
                kaydet("banka_guncelle",
                       lambda: banka.banka_guncelle(R, K, bid, ad=yeni_ad, aciklama=yeni_not,
                                                    aktif=aktif),
                       basari="Banka güncellendi.")
            st.caption("Banka silinmez; kullanmadığınız bankayı pasifleştirin. Geçmiş "
                       "kayıtlarda adı görünmeye devam eder.")
