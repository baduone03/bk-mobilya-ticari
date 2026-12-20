"""Banka: bankaların tanımı (Bankalar) ve banka hareketleri (giriş, çıkış, yürüyen bakiye).

Burada eklenen bankalar Tahsilat (QNBpay dahil), Gider, Ödeme, Alış, Kasa > Bankaya aktar
ve Devir ekranlarında "hangi banka" seçimi olarak çıkar. Kasaya aktar ve bankaların açılış
bakiyesi de buradadır (Kasa yalnızca nakittir).
"""
from datetime import timedelta

import pandas as pd
import streamlit as st

from services import banka, dokum, kasa, rapor
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import (
    bekleyen_bildirimi_goster, kaydet, kayit_dugmesi, kayit_sonucu_goster, kullanici, repo,
    silinebilir_tablo, tutar_girisi,
)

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
pos_bakiye = rapor.kasa_bakiyeleri(R)["POS"]
ESKI_POS = "__POS__"   # süzgeçte eski POS hesabı (banka kimliğiyle karışmaz)
def ekstre_dugmesi(idler: list[str]) -> None:
    """Seçilen işlemin carisinin hesap ekstresini (Cariler > Ekstre) açar."""
    hedef, neden = dokum.islem_carisi(R, idler)
    if st.button("📄 Hesap ekstresi", key="banka_ekstre", width="stretch",
                 disabled=hedef is None):
        st.session_state["_git_ekstre"] = hedef
        st.switch_page("views/cariler.py")
    if neden:
        st.caption(neden)


tab_hareket, tab_aktar, tab_acilis, tab_bankalar = st.tabs(
    ["Hareketler", "Kasaya aktar", "Açılış", "Bankalar"], key="banka_sekme")
aktif_bankalar = banka.bankalar(R, pasifler=False)

# ---------------------------------------------------------------------------
with tab_hareket:
    # Banka süzgeci: Tümü + her banka (+ banka seçilmemiş eski kayıtlar varsa)
    secenek = {"*": "Tümü", **{b.banka_id: b.ad for b in bankalar}}
    if "" in bakiyeler:
        secenek[""] = banka.SECILMEMIS_AD
    # Eski POS hesabı (banka seçilmeden alınan QNBpay tahsilatları): hareketi ya da bakiyesi
    # varsa ayrı süzgeç; bakiyenin nereden geldiği görülsün, yanlışsa silinsin.
    pos_var = bool(pos_bakiye) or bool(
        rapor.kasa_dokumu(R, hesap="POS", iptaller=False).hareketler)
    if pos_var:
        secenek[ESKI_POS] = "QNBpay (eski)"
    secilen = "*"
    if len(secenek) > 1:
        secilen = st.segmented_control("Banka", list(secenek), format_func=secenek.get,
                                       default="*", key="banka_filtre",
                                       label_visibility="collapsed") or "*"
    filtre = None if secilen == "*" else secilen

    if filtre == ESKI_POS:
        d = rapor.kasa_dokumu(R, hesap="POS", baslangic=bas, bitis=bit, iptaller=False)
        bakiye = pos_bakiye
        st.caption("Eskiden QNBpay ile banka seçilmeden alınan tahsilatlar ve POS'a girilen "
                   "kayıtlar. Yeni kayıt buraya yazılmaz. Para hangi bankaya geçtiyse Kasaya "
                   "aktar sekmesinden o bankaya aktarın; yanlış girilen kaydı silin.")
    else:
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
                              for bid, ad in secenek.items() if bid not in ("*", ESKI_POS)))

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
        st.caption("Bankaya giren ve çıkan tüm para: tahsilat, QNBpay, ödeme, gider, "
                   "kasa aktarımı, açılış. Kasa için Kasa ekranına bakın.")
    if pos_bakiye and filtre != ESKI_POS:
        st.info(f"QNBpay (eski) hesabında {tl(pos_bakiye)} kaldı: eskiden banka seçilmeden "
                "alınan QNBpay tahsilatları. Nereden geldiğini görmek için yukarıdan "
                "QNBpay (eski)'yi seçin; para hangi bankaya geçtiyse Kasaya aktar "
                "sekmesinden o bankaya aktarın.")

# ---------------------------------------------------------------------------
with tab_aktar:
    kayit_sonucu_goster("kasaya_aktar")
    # Nereden: aktif bankalar (+ eski POS bakiyesi kaldıysa QNBpay).
    # Nereye: Kasa (nakit) ya da başka bir banka. Anahtar "BANKA:<id>" / "NAKIT" / "POS".
    kaynaklar = {f"BANKA:{b.banka_id}": b.ad for b in aktif_bankalar}
    if pos_bakiye:
        kaynaklar["POS"] = "QNBpay (eski)"
    if not kaynaklar:
        st.info("Önce Bankalar sekmesinden banka ekleyin.")
    else:
        st.caption("Bankadan çekilen parayı kasaya aktarın. Gelir veya gider sayılmaz.")
        ano = st.session_state.get("kasaya_aktar_no", 0)
        kaynak = st.segmented_control(
            "Hangi bankadan? *", list(kaynaklar), format_func=kaynaklar.get,
            default=next(iter(kaynaklar)) if len(kaynaklar) == 1 else None,
            key=f"kasaya_aktar_kaynak_{ano}")
        hedefler = {"NAKIT": "Kasa",
                    **{k: ad for k, ad in kaynaklar.items() if k.startswith("BANKA") and k != kaynak}}
        hedef = "NAKIT"
        if len(hedefler) > 1:
            hedef = st.segmented_control("Nereye? *", list(hedefler), format_func=hedefler.get,
                                         default="NAKIT", key=f"kasaya_aktar_hedef_{ano}") or "NAKIT"
        kh, _, kb = (kaynak or "").partition(":")
        hh, _, hb = hedef.partition(":")
        if kaynak:
            st.caption(f"🏦 {kaynaklar[kaynak]} bakiyesi: "
                       f"{tl(pos_bakiye if kh == 'POS' else bakiyeler.get(kb, 0))}")
        tutar = tutar_girisi("Tutar *", key=f"kasaya_aktar_tutar_{ano}")
        aciklama = st.text_input("Açıklama", key=f"kasaya_aktar_aciklama_{ano}")
        uyari = kasa.bakiye_uyarisi(R, kh, tutar, kb) if kaynak and tutar > 0 else None
        if uyari:
            st.warning(uyari)
        kayit_dugmesi(
            "kasaya_aktar", "Kasaya aktar" if hedef == "NAKIT" else "Bankaya aktar",
            lambda kimlik: kasa.virman(R, K, kaynak=kh, hedef=hh, tutar=tutar,
                                       kaynak_banka_id=kb, hedef_banka_id=hb,
                                       aciklama=aciklama, islem_id=kimlik),
            tur="VIRMAN", hazir=tutar > 0 and bool(kaynak),
            basari=lambda iid: (f"Aktarıldı — İşlem no: {iid} — {kaynaklar.get(kaynak, '')} → "
                                f"{hedefler.get(hedef, '')} {tl(tutar)}"),
            temizle=lambda: st.session_state.__setitem__("kasaya_aktar_no", ano + 1))

# ---------------------------------------------------------------------------
with tab_acilis:
    st.caption("Programa geçmeden önce bankalarda bulunan para. Her banka için bir kez girilir; "
               "yanlış girildiyse satırın kutucuğunu işaretleyip silin ve yeniden girin. "
               "Kasanın açılışı Kasa > Açılış'tadır.")
    acilislar = kasa.gecerli_acilislar(R)
    banka_adi = banka.banka_adlari(R)
    hesaplar = ({f"BANKA:{b.banka_id}": b.ad for b in aktif_bankalar} if aktif_bankalar
                else {"BANKA": "Banka"})
    satir_ad = dict(hesaplar)
    for h in acilislar:   # açılışı girilmiş diğerleri: pasif banka, eski "Banka", eski POS
        if h not in satir_ad and h != "NAKIT":
            satir_ad[h] = ("QNBpay (eski)" if h == "POS"
                           else banka_adi.get(h.partition(":")[2], "Banka"))
    silinebilir_tablo(pd.DataFrame([{
        "Hesap": ad,
        "Açılış bakiyesi": tl(acilislar[h]["toplam"]) if h in acilislar else "—",
        "Tarih": gosterim(acilislar[h]["tarih"]) if h in acilislar else "",
        "Kayıt": str(acilislar[h]["islem_id"]) if h in acilislar else "",
    } for h, ad in satir_ad.items()]), "banka_acilis",
        [str(acilislar[h]["islem_id"]) if h in acilislar else "" for h in satir_ad])
    girilmemis = [h for h in hesaplar if h not in acilislar]
    if not girilmemis:
        st.info("Tüm bankaların açılış bakiyesi girilmiş.")
    else:
        kayit_sonucu_goster("banka_acilis")
        bno = st.session_state.get("banka_acilis_no", 0)
        a_hesap = st.selectbox("Banka *", girilmemis, format_func=hesaplar.get,
                               key=f"banka_acilis_hesap_{bno}")
        ah, _, ab = a_hesap.partition(":")
        c1, c2 = st.columns(2)
        with c1:
            a_tutar = tutar_girisi("Açılış bakiyesi *", key=f"banka_acilis_tutar_{bno}")
        a_tarih = c2.date_input("Tarih *", value=g, max_value=g, format="DD.MM.YYYY",
                                key=f"banka_acilis_tarih_{bno}",
                                help="Bakiyenin geçerli olduğu gün (o günün başına yazılır).")
        a_aciklama = st.text_input("Açıklama", key=f"banka_acilis_aciklama_{bno}")
        kayit_dugmesi(
            "banka_acilis", "Açılış bakiyesini kaydet",
            lambda kimlik: kasa.acilis_bakiyesi(R, K, hesap=ah, tutar=a_tutar, tarih=a_tarih,
                                                aciklama=a_aciklama, banka_id=ab,
                                                islem_id=kimlik),
            tur="ACILIS", hazir=a_tutar > 0,
            basari=lambda iid: (f"Açılış bakiyesi kaydedildi — İşlem no: {iid} — "
                                f"{hesaplar[a_hesap]} {tl(a_tutar)}"),
            temizle=lambda: st.session_state.__setitem__("banka_acilis_no", bno + 1))

# ---------------------------------------------------------------------------
with tab_bankalar:
    if bankalar:
        st.dataframe(pd.DataFrame([{
            "Banka": b.ad, "Bakiye": tl(b.bakiye), "Not": b.aciklama,
            "Durum": "Aktif" if b.aktif else "Pasif",
        } for b in bankalar]), hide_index=True, width="stretch")
    else:
        st.info("Henüz banka eklenmedi. Eklediğiniz bankalar tahsilat (QNBpay dahil), ödeme, "
                "gider ve kasa aktarımında seçilir.")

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
