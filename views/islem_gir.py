from datetime import timedelta
from decimal import Decimal

import pandas as pd
import streamlit as st

from core import schema
from services import alis, ayarlar, cari, gider, iade, kasa, satis, stok, tahsilat, taksit
from services import odeme as odeme_srv
from services.ortak import IsKuraliHatasi, satirlari_coz
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import (
    metrik,
    adet_girisi, bekleyen_bildirimi_goster, kaydet, kullanici, repo, tutar_girisi,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

HESAP_AD = {"NAKIT": "Nakit", "BANKA": "Banka", "POS": "POS"}
ODEME_SEKLI = {"PESIN": "Peşin", "TAKSITLI": "Taksitli", "ACIK": "Açık hesap (veresiye)"}
AYAR = ayarlar.oku(R)
EKSI_STOK_IZNI = AYAR.eksi_stok_izni

st.title("➕ İşlem Gir")

aktif_varyantlar = stok.varyant_listesi(R, sadece_aktif=True)
cariler = cari.cari_listesi(R)
musteriler = [c for c in cariler if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id)]
tedarikciler = [c for c in cariler if c.tip == "TEDARIKCI"]


# ---------------------------------------------------------------------------
# Sepet (satış ve alış satırları)
# ---------------------------------------------------------------------------
def sepet(anahtar: str, fiyat_alani: str, *, stok_uyarisi: bool) -> list[dict]:
    """Ürün satırlarını oturumda tutar; satır listesini döner."""
    skey = f"sepet_{anahtar}"
    satirlar: list[dict] = st.session_state.setdefault(skey, [])
    vmap = {v.varyant_id: v for v in aktif_varyantlar}
    if not vmap:
        st.info("Aktif ürün yok. Önce Stok ekranından ürün ve varyant ekleyin.")
        return []

    vid = st.selectbox("Ürün ekle", list(vmap), index=None, key=f"{skey}_varyant",
                       placeholder="Ürün – Renk – Ebat seçin…",
                       format_func=lambda i: vmap[i].etiket)
    if vid:
        v = vmap[vid]
        with st.form(f"{skey}_ekle_{vid}", clear_on_submit=True, border=False):
            c1, c2, c3 = st.columns([1, 2, 1], vertical_alignment="bottom")
            with c1:
                adet = adet_girisi("Adet", key=f"{skey}_adet_{vid}", deger=1, en_az=1)
            with c2:
                fiyat = tutar_girisi("Birim fiyat", key=f"{skey}_fiyat_{vid}",
                                     deger=getattr(v, fiyat_alani))
            if c3.form_submit_button("Sepete ekle"):
                satirlar.append({"varyant_id": vid, "adet": adet, "birim_fiyat": str(fiyat)})

    if not satirlar:
        st.caption("Sepet boş.")
        return []

    istenen: dict[str, int] = {}
    for s in satirlar:
        istenen[s["varyant_id"]] = istenen.get(s["varyant_id"], 0) + int(s["adet"])
    for i, s in enumerate(satirlar):
        v = vmap.get(s["varyant_id"])
        ad = v.etiket if v else "(pasif/bulunamadı)"
        c1, c2, c3 = st.columns([6, 3, 1], vertical_alignment="center")
        c1.write(ad)
        c2.write(f"{s['adet']} × {tl(s['birim_fiyat'])} = **{tl(Decimal(s['birim_fiyat']) * int(s['adet']))}**")
        if c3.button("🗑", key=f"{skey}_sil_{i}", help="Satırı çıkar"):
            satirlar.pop(i)
            st.rerun()
        if stok_uyarisi and v and istenen[s["varyant_id"]] > v.stok and not EKSI_STOK_IZNI:
            ad_kisa = " ".join(p for p in (v.urun_ad, v.renk, v.ebat) if p)
            st.warning(f"Yetersiz stok: {ad_kisa} için stokta {v.stok} adet var.")
    return satirlar


def sepeti_bosalt(anahtar: str, *ek_anahtarlar: str) -> None:
    st.session_state[f"sepet_{anahtar}"] = []
    for k in ek_anahtarlar:
        st.session_state.pop(k, None)


def ara_toplam(satirlar: list[dict]):
    try:
        return satis.ozet_hesapla(satirlari_coz(satirlar, fiyat_sifir_olabilir=True), 0).ara_toplam
    except IsKuraliHatasi:
        return None


tab_satis, tab_alis, tab_tahsilat, tab_odeme, tab_gider, tab_iade = st.tabs(
    ["🛒 Satış", "📥 Alış", "💵 Tahsilat", "📤 Ödeme", "🧾 Gider", "↩️ Müşteriye iade"]
)

# ---------------------------------------------------------------------------
# SATIŞ (peşin)
# ---------------------------------------------------------------------------
with tab_satis:
    satirlar = sepet("satis", "satis_fiyat", stok_uyarisi=True)
    if satirlar:
        ara = ara_toplam(satirlar)
        c1, c2, c3 = st.columns(3)
        with c1:
            indirim = tutar_girisi("İndirim", key="satis_indirim")
        c2.metric("Ara toplam", tl(ara))
        toplam = ara - indirim if indirim <= ara else None
        c3.metric("Toplam", tl(toplam) if toplam is not None else "—")
        if toplam is None:
            st.error("İndirim ara toplamdan büyük olamaz.")

        sekil = st.radio("Ödeme şekli", list(ODEME_SEKLI), format_func=ODEME_SEKLI.get,
                         horizontal=True, key="satis_sekli")
        mmap = {c.cari_id: c for c in musteriler}
        pesinat, pesinat_hesabi, taksit_sayisi, ilk_vade = Decimal("0"), None, 1, None
        kredili_musteri = None

        if sekil != "PESIN":
            kredili_musteri = st.selectbox("Müşteri *", list(mmap), index=None, key="satis_musteri",
                                           placeholder="Müşteri seçin (zorunlu)…",
                                           format_func=lambda i: mmap[i].etiket)
            if not mmap:
                st.info("Önce Cariler ekranından müşteri ekleyin.")
            k1, k2, k3 = st.columns(3)
            with k1:
                pesinat = tutar_girisi("Peşinat", key="satis_pesinat")
            if pesinat > 0:
                pesinat_hesabi = k1.radio("Peşinat hesabı *", list(HESAP_AD),
                                          format_func=HESAP_AD.get, horizontal=True,
                                          key="satis_pesinat_hesabi")
            if sekil == "TAKSITLI":
                with k2:
                    taksit_sayisi = adet_girisi("Taksit sayısı *", key="satis_taksit_sayisi",
                                                deger=3, en_az=1)
                ilk_vade = k3.date_input("İlk vade *", value=taksit.ay_ekle(bugun(), 1),
                                         format="DD.MM.YYYY", key="satis_ilk_vade")
            else:
                ilk_vade = k2.date_input("Vade *", value=bugun() + timedelta(days=30),
                                         format="DD.MM.YYYY", key="satis_vade")

            st.markdown("**Ödeme planı önizlemesi**")
            try:
                plan = satis.odeme_plani_onizleme(satirlar, indirim=indirim, pesinat=pesinat,
                                                  taksit_sayisi=taksit_sayisi, ilk_vade=ilk_vade)
            except IsKuraliHatasi as e:
                st.warning(str(e))
            else:
                st.dataframe(pd.DataFrame([{
                    "Taksit": f"{p.sira}/{len(plan)}", "Vade": gosterim(p.vade), "Tutar": tl(p.tutar),
                } for p in plan]), hide_index=True)
                st.caption(f"Peşinat {tl(pesinat)} + {len(plan)} taksit toplamı "
                           f"{tl(sum(p.tutar for p in plan))}. Kuruş farkı son taksite eklenir.")

        with st.form("satis_kaydet"):
            pesin_musteri, hesap = "", None
            if sekil == "PESIN":
                pesin_musteri = st.selectbox(
                    "Müşteri (isteğe bağlı)", [""] + list(mmap),
                    format_func=lambda i: mmap[i].etiket if i else f"— {schema.PERAKENDE_CARI_AD} —",
                )
                hesap = st.radio("Ödeme hesabı *", list(HESAP_AD), format_func=HESAP_AD.get,
                                 horizontal=True)
            aciklama = st.text_input("Açıklama")
            with st.expander("🚚 Teslimat / montaj"):
                teslimat_var = st.checkbox("Teslimat kaydı aç")
                t1, t2 = st.columns(2)
                t_tarih = t1.date_input("Planlanan tarih", value=bugun() + timedelta(days=1),
                                        format="DD.MM.YYYY")
                t_montaj = t2.checkbox("Montaj yapılacak")
                t_adres = st.text_area("Teslimat adresi", height=70,
                                       placeholder="Boş bırakılırsa müşterinin kayıtlı adresi kullanılır.")
                t_not = st.text_input("Teslimat notu")
            if st.form_submit_button("Satışı kaydet", type="primary"):
                teslimat = (satis.TeslimatGirdisi(planlanan_tarih=t_tarih, adres=t_adres,
                                                  montaj=t_montaj, notlar=t_not)
                            if teslimat_var else None)
                ortak = dict(satirlar=list(satirlar), indirim=indirim, aciklama=aciklama,
                             teslimat=teslimat, eksi_stok_izni=EKSI_STOK_IZNI)

                def _satis_kaydet():
                    if sekil == "PESIN":
                        iid = satis.pesin_satis(R, K, odeme_hesabi=hesap,
                                                cari_id=pesin_musteri or None, **ortak)
                    elif sekil == "TAKSITLI":
                        iid = satis.taksitli_satis(R, K, cari_id=kredili_musteri,
                                                   taksit_sayisi=taksit_sayisi, ilk_vade=ilk_vade,
                                                   pesinat=pesinat, pesinat_hesabi=pesinat_hesabi,
                                                   **ortak)
                    else:
                        iid = satis.acik_hesap_satis(R, K, cari_id=kredili_musteri, vade=ilk_vade,
                                                     pesinat=pesinat, pesinat_hesabi=pesinat_hesabi,
                                                     **ortak)
                    sepeti_bosalt("satis", "satis_indirim", "satis_pesinat", "satis_musteri")
                    return iid

                kaydet("satis", _satis_kaydet,
                       basari=lambda iid: (f"{ODEME_SEKLI[sekil]} satış kaydedildi: "
                                           f"{tl(toplam or 0)} — {iid}"),
                       imza=(tuple(tuple(sorted(s.items())) for s in satirlar), str(indirim),
                             sekil, pesin_musteri, kredili_musteri, hesap, str(pesinat),
                             taksit_sayisi, str(ilk_vade)))

# ---------------------------------------------------------------------------
# ALIŞ
# ---------------------------------------------------------------------------
with tab_alis:
    if not tedarikciler:
        st.info("Alış için önce Cariler ekranından bir tedarikçi ekleyin.")
    else:
        tmap = {c.cari_id: c for c in tedarikciler}
        tedarikci_id = st.selectbox("Tedarikçi *", list(tmap), index=None,
                                    placeholder="Tedarikçi seçin…", key="alis_tedarikci",
                                    format_func=lambda i: tmap[i].etiket)
        satirlar_a = sepet("alis", "alis_fiyat", stok_uyarisi=False)
        if satirlar_a:
            ara_a = ara_toplam(satirlar_a)
            st.metric("Toplam", tl(ara_a))
            c1, c2 = st.columns(2)
            odeme = c1.radio("Ödeme", ["VERESIYE", "PESIN"], horizontal=True, key="alis_odeme",
                             format_func={"VERESIYE": "Veresiye (tedarikçiye borç)",
                                          "PESIN": "Peşin ödendi"}.get)
            hesap_a = None
            if odeme == "PESIN":
                hesap_a = c2.radio("Ödeme hesabı *", list(HESAP_AD), format_func=HESAP_AD.get,
                                   horizontal=True, key="alis_hesap")
            with st.form("alis_kaydet"):
                aciklama_a = st.text_input("Açıklama", placeholder="ör. fatura no")
                st.caption("Kaydedilince varyantların alış fiyatı bu alıştaki birim fiyatla güncellenir.")
                if st.form_submit_button("Alışı kaydet", type="primary"):
                    def _alis_kaydet():
                        iid = alis.alis(R, K, cari_id=tedarikci_id, satirlar=list(satirlar_a),
                                        pesin=odeme == "PESIN", odeme_hesabi=hesap_a,
                                        aciklama=aciklama_a)
                        sepeti_bosalt("alis")
                        return iid

                    kaydet("alis", _alis_kaydet,
                           basari=lambda iid: f"Alış kaydedildi: {tl(ara_a)} — {iid}",
                           imza=(tuple(tuple(sorted(s.items())) for s in satirlar_a),
                                 tedarikci_id, odeme, hesap_a))

# ---------------------------------------------------------------------------
# TAHSİLAT / ÖDEME
# ---------------------------------------------------------------------------
with tab_tahsilat:
    tmmap = {c.cari_id: c for c in musteriler}
    if not tmmap:
        st.info("Kayıtlı müşteri yok.")
    else:
        tcid = st.selectbox("Müşteri *", list(tmmap), index=None, key="tah_musteri",
                            placeholder="Müşteri seçin…", format_func=lambda i: tmmap[i].etiket)
        if tcid:
            acik = taksit.acik_taksitler(R, tcid)
            b = cari.bakiye(R, tcid)
            m1, m2 = st.columns(2)
            metrik(m1, "Cari bakiye", tl(abs(b)),
                   "Bize borçlu" if b > 0 else ("Avans (biz borçluyuz)" if b < 0 else None))
            metrik(m2, "Açık taksit", tl(sum((t.kalan for t in acik), 0)), f"{len(acik)} adet")
            g = bugun()
            if acik:
                st.dataframe(pd.DataFrame([{
                    "Taksit": f"{t.sira}/{t.taksit_sayisi}", "Vade": gosterim(t.vade),
                    "Tutar": tl(t.tutar), "Ödenen": tl(t.odenen), "Kalan": tl(t.kalan),
                    "Durum": f"⚠️ {t.gecikme_gunu(g)} gün gecikmiş" if t.gecikmis(g) else t.durum.title(),
                } for t in acik]), hide_index=True)

            c1, c2 = st.columns(2)
            with c1:
                t_tutar = tutar_girisi("Tutar *", key=f"tah_tutar_{tcid}",
                                       deger=acik[0].kalan if acik else 0)
            amap = {t.taksit_id: t for t in acik}
            secili = c2.selectbox(
                "Uygulanacak taksit", [""] + list(amap), key=f"tah_taksit_{tcid}",
                format_func=lambda i: ("Otomatik: en eski vadeden başla" if not i else
                                       f"{amap[i].sira}/{amap[i].taksit_sayisi} — {gosterim(amap[i].vade)}"
                                       f" — kalan {tl(amap[i].kalan)}"))
            dagitim = None
            if t_tutar > 0:
                dagitim = tahsilat.dagitim_hesapla(acik, t_tutar, secili or None)
                if dagitim.uygulamalar:
                    st.caption("Dağıtım önizlemesi")
                    st.dataframe(pd.DataFrame([{
                        "Taksit": f"{u.taksit.sira}/{u.taksit.taksit_sayisi}",
                        "Vade": gosterim(u.taksit.vade), "Uygulanacak": tl(u.tutar),
                        "Yeni durum": {"ODENDI": "Ödendi", "KISMI": "Kısmi"}.get(u.yeni_durum, u.yeni_durum),
                    } for u in dagitim.uygulamalar]), hide_index=True)
                if dagitim.dagitilmayan > 0:
                    st.warning(f"{tl(dagitim.dagitilmayan)} hiçbir taksite dağıtılamıyor; "
                               "müşteri avansı olarak cari hesaba alacak yazılacak.")
            with st.form("tahsilat_kaydet"):
                t_hesap = st.radio("Ödeme hesabı *", list(HESAP_AD), format_func=HESAP_AD.get,
                                   horizontal=True)
                t_aciklama = st.text_input("Açıklama")
                if st.form_submit_button("Tahsilatı kaydet", type="primary"):
                    kaydet("tahsilat",
                           lambda: tahsilat.tahsilat(R, K, cari_id=tcid, tutar=t_tutar,
                                                     odeme_hesabi=t_hesap, taksit_id=secili or None,
                                                     aciklama=t_aciklama),
                           basari=lambda s: (f"Tahsilat kaydedildi: {tl(t_tutar)} "
                                             f"({HESAP_AD[t_hesap]}), {len(s.dagitim.uygulamalar)} taksite işlendi."),
                           imza=(tcid, str(t_tutar), secili, t_hesap))

with tab_odeme:
    omap = {c.cari_id: c for c in tedarikciler}
    if not omap:
        st.info("Kayıtlı tedarikçi yok.")
    else:
        ocid = st.selectbox("Tedarikçi *", list(omap), index=None, key="odm_tedarikci",
                            placeholder="Tedarikçi seçin…", format_func=lambda i: omap[i].etiket)
        if ocid:
            borc = -cari.bakiye(R, ocid)
            metrik(st, "Tedarikçiye borcumuz", tl(max(borc, 0)),
                   None if borc >= 0 else f"Avans: {tl(-borc)}")
            with st.form(f"odeme_kaydet_{ocid}"):
                c1, c2 = st.columns(2)
                with c1:
                    o_tutar = tutar_girisi("Tutar *", key=f"odm_tutar_{ocid}", deger=max(borc, 0))
                o_hesap = c2.radio("Ödeme hesabı *", list(HESAP_AD), format_func=HESAP_AD.get,
                                   horizontal=True)
                o_aciklama = st.text_input("Açıklama")
                if st.form_submit_button("Ödemeyi kaydet", type="primary"):
                    kaydet("odeme",
                           lambda: odeme_srv.odeme(R, K, cari_id=ocid, tutar=o_tutar,
                                                   odeme_hesabi=o_hesap, aciklama=o_aciklama),
                           basari=f"Ödeme kaydedildi: {omap[ocid].ad} {tl(o_tutar)} ({HESAP_AD[o_hesap]})",
                           imza=(ocid, str(o_tutar), o_hesap),
                           uyari=(f"Ödeme borçtan {tl(o_tutar - max(borc, 0))} fazla; "
                                  "fark tedarikçide avans olarak görünür.")
                           if o_tutar > max(borc, 0) else None)

# ---------------------------------------------------------------------------
# GİDER
# ---------------------------------------------------------------------------
with tab_gider:
    with st.form("gider_kaydet", clear_on_submit=True):
        c1, c2 = st.columns(2)
        kategori = c1.selectbox("Kategori *", AYAR.gider_kategorileri,
                                help="Kategoriler Ayarlar ekranından düzenlenir.")
        with c2:
            tutar_g = tutar_girisi("Tutar *", key="gider_tutar")
        hesap_g = st.radio("Ödeme hesabı *", list(HESAP_AD), format_func=HESAP_AD.get,
                           horizontal=True)
        aciklama_g = st.text_input("Açıklama")
        if st.form_submit_button("Gideri kaydet", type="primary"):
            kaydet("gider",
                   lambda: gider.gider(R, K, kategori=kategori, tutar=tutar_g,
                                       odeme_hesabi=hesap_g, aciklama=aciklama_g),
                   basari=f"Gider kaydedildi: {kategori} {tl(tutar_g)} ({HESAP_AD[hesap_g]})",
                   imza=(kategori, str(tutar_g), hesap_g, aciklama_g))

    son = [i for i in R.read(schema.ISLEMLER) if i["tip"] == "GIDER"][-5:]
    if son:
        st.caption("Son giderler")
        st.dataframe(pd.DataFrame([{
            "Tarih": gosterim(i["tarih"]), "Kategori": i["gider_kategori"],
            "Tutar": tl(i["toplam"]), "Hesap": HESAP_AD.get(i["odeme_hesabi"], ""),
            "Açıklama": i["aciklama"],
        } for i in reversed(son)]), hide_index=True)

# ---------------------------------------------------------------------------
# MÜŞTERİYE İADE
# ---------------------------------------------------------------------------
with tab_iade:
    st.caption("Alacaklı müşteriye (fazla ödeme, iptal edilen satışın avansı vb.) para iadesi. "
               "Kasadan çıkar, müşterinin alacağı azalır. Hesap virmanı için Kasa ekranını kullanın.")
    alacaklar = {c.cari_id: iade.iade_edilebilir(R, c.cari_id) for c in musteriler}
    imap = {c.cari_id: c for c in musteriler if alacaklar[c.cari_id] > 0}
    if not imap:
        st.info("Alacağı olan (bakiyesi eksi) müşteri yok.")
    else:
        icid = st.selectbox("Müşteri *", list(imap), index=None, key="iade_musteri",
                            placeholder="Müşteri seçin…",
                            format_func=lambda i: f"{imap[i].etiket} — alacak {tl(alacaklar[i])}")
        if icid:
            alacak = alacaklar[icid]
            ino = st.session_state.get("iade_no", 0)  # kayıttan sonra girişleri sıfırlamak için
            metrik(st, "Müşterinin alacağı", tl(alacak), "En fazla bu kadar iade edilebilir.")
            c1, c2 = st.columns(2)
            with c1:
                i_tutar = tutar_girisi("İade tutarı *", key=f"iade_tutar_{icid}_{ino}", deger=alacak)
            i_hesap = c2.radio("Ödeme hesabı *", list(HESAP_AD), format_func=HESAP_AD.get,
                               horizontal=True, key=f"iade_hesap_{icid}")
            i_aciklama = st.text_input("Açıklama", key=f"iade_aciklama_{icid}_{ino}")
            asim = iade.asim_uyarisi(R, icid, i_tutar) if i_tutar > 0 else None
            if asim:
                st.warning(asim)
            elif i_tutar > 0 and (b_uyari := kasa.bakiye_uyarisi(R, i_hesap, i_tutar)):
                st.warning(b_uyari)
            if st.button("İadeyi kaydet", type="primary", key=f"iade_kaydet_{icid}",
                         disabled=bool(asim) or i_tutar <= 0):
                def _iade():
                    sonuc = iade.iade(R, K, cari_id=icid, tutar=i_tutar, odeme_hesabi=i_hesap,
                                      aciklama=i_aciklama)
                    st.session_state["iade_no"] = ino + 1
                    st.session_state.pop("iade_musteri", None)
                    return sonuc

                kaydet("iade", _iade,
                       basari=f"İade kaydedildi: {imap[icid].ad} {tl(i_tutar)} ({HESAP_AD[i_hesap]})",
                       imza=(icid, str(i_tutar), i_hesap))
