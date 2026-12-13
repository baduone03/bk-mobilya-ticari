from datetime import timedelta

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from services import cari, cari_virman, dokum, taksit
from services.ortak import IsKuraliHatasi
from utils import telefon
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import (
    bekleyen_bildirimi_goster, kaydet, kayit_dugmesi, kayit_sonucu_goster, kullanici, metrik,
    islem_kutusu, repo, secimi_temizle, secimli_tablo, silinebilir_tablo, tutar_girisi,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

TIP_AD = {"MUSTERI": "Müşteri", "TEDARIKCI": "Tedarikçi"}


def durum(bakiye, tip: str = "") -> str:
    """Müşteri de tedarikçi de aynı dil: pozitif bize borçlu, negatif biz borçluyuz."""
    if bakiye > 0:
        return "Bize borçlu"
    if bakiye < 0:
        return "Biz borçluyuz"
    return "—"


def fis_goster(d, i, anahtar: str) -> None:
    fis = dokum.fis_html(d, i)
    yukseklik = 300 + 50 * len(i.urunler) + (40 if i.indirim else 0)
    components.html(fis, height=min(yukseklik, 800), scrolling=True)
    st.download_button("🖨 Yazdır / gönder", data=fis.encode("utf-8"),
                       file_name=dokum.fis_dosya_adi(d, i), mime="text/html", key=anahtar,
                       help="Açınca Paylaş → Yazdır ile PDF kaydedebilir veya WhatsApp'tan "
                            "gönderebilirsiniz. Fatura yerine geçmez.")


def sekmeye_git(sekme: str, alan: str, cari_id: str) -> None:
    """Seçili cariyle Düzenle / Ekstre sekmesine geçer (düğme geri çağrısı)."""
    st.session_state["cari_sekme"] = sekme
    st.session_state[alan] = cari_id


@st.dialog("🗑 Cariyi sil")
def cari_sil_penceresi(sc) -> None:
    st.markdown(f"**{sc.ad}** · {TIP_AD.get(sc.tip, sc.tip)}")
    engel = cari.silme_engeli(R, sc.cari_id)
    if engel:
        st.error(engel)
        if st.button("Kapat", key="cari_sil_kapat"):
            st.rerun()
        return
    st.caption("Cari listelerden ve seçim kutularından kalkar; yeni işlem girilemez. "
               "Geçmiş işlemler, fişler ve kasa kayıtları bozulmaz. Kayıt tablodan silinmez.")
    c1, c2 = st.columns(2)
    if c1.button("Evet, sil", type="primary", key="cari_sil_evet"):
        def sil():
            cari.cari_sil(R, K, sc.cari_id)
            secimi_temizle()
            # silinen cari seçili kalan kutulardan çıkarılır (Düzenle, Ekstre, Virman…)
            for anahtar in [k for k, d in st.session_state.items() if d == sc.cari_id]:
                st.session_state.pop(anahtar)
        kaydet("cari_sil", sil, basari=f"Cari silindi: {sc.ad}")
    if c2.button("Vazgeç", key="cari_sil_vazgec"):
        st.rerun()


SEKMELER = ["📋 Liste", "➕ Yeni", "✏️ Düzenle", "📄 Ekstre", "🔁 Virman"]
st.title("👥 Cariler")
cariler = cari.cari_listesi(R)
tab_liste, tab_ekle, tab_duzenle, tab_ekstre, tab_virman = st.tabs(
    SEKMELER, key="cari_sekme", on_change="rerun"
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
    metrik(m1, "Müşterilerin bize borcu", tl(oz.musteri_alacagimiz),
           f"Biz müşterilere borçluyuz: {tl(oz.musteri_avanslari)}")
    metrik(m2, "Tedarikçilere borcumuz", tl(oz.tedarikci_borcumuz),
           f"Tedarikçiler bize borçlu: {tl(oz.tedarikci_avanslari)}")

    if not gosterilen:
        st.info("Kayıt yok.")
    else:
        st.caption("☑️ Carinin başındaki kutucuğu işaretleyin: altta ne yapılacağını seçeceğiniz "
                   "kutu ve geçmiş alışverişleri açılır.")
        lsec = secimli_tablo(pd.DataFrame([{
            "Ad": c.ad, "Tip": TIP_AD.get(c.tip, c.tip), "Bakiye": tl(abs(c.bakiye)),
            "Durum": durum(c.bakiye), "Telefon": telefon.gosterim(c.telefon), "Adres": c.adres,
        } for c in gosterilen]), f"cari_liste_{tip_sec}_{arama}", tek=True)
        if lsec:
            sc = gosterilen[lsec[0]]
            with islem_kutusu(f"cari_liste_{tip_sec}_{arama}", f"**{sc.ad}** seçildi"):
                d1, d2 = st.columns(2)
                d1.button("📄 Hesap ekstresi", key="cari_kutu_ekstre", width="stretch",
                          on_click=sekmeye_git, args=(SEKMELER[3], "ekstre_cari", sc.cari_id))
                d2.button("✏️ Düzenle", key="cari_kutu_duzenle", width="stretch",
                          disabled=cari.sabit_mi(sc.cari_id),
                          on_click=sekmeye_git, args=(SEKMELER[2], "cari_duzenle_sec", sc.cari_id))
                if wa := taksit.whatsapp_linki(sc.telefon, ""):
                    st.link_button("💬 WhatsApp'tan yaz", wa, width="stretch")
                if not cari.sabit_mi(sc.cari_id):
                    if st.button("🗑 Cariyi sil", type="primary", key="cari_kutu_sil",
                                 width="stretch"):
                        cari_sil_penceresi(sc)
            ad_ = "satışlar" if sc.tip == "MUSTERI" else "alışlar"
            st.markdown(f"#### 🛒 {sc.ad} · geçmiş alışverişler")
            try:
                ld, gecmis = dokum.alisverisler(R, sc.cari_id)
            except IsKuraliHatasi as hata:
                st.warning(str(hata))
            else:
                if not gecmis:
                    st.info(f"Bu cariyle henüz alışveriş yok ({ad_}).")
                else:
                    st.caption(f"{len(gecmis)} alışveriş · toplam "
                               f"{tl(sum((i.toplam for i in gecmis), 0))} · "
                               f"güncel durum: {durum(sc.bakiye)} {tl(abs(sc.bakiye))}. "
                               "Satırın kutucuğunu işaretleyin: fişi ve işlem kutusu açılır.")
                    gsec = silinebilir_tablo(pd.DataFrame([{
                        "Tarih": gosterim(i.tarih), "İşlem": i.tip_ad,
                        "Ürünler": dokum.urun_ozeti(i), "Tutar": tl(i.toplam),
                    } for i in gecmis]), f"cari_gecmis_{sc.cari_id}",
                        [i.islem_id for i in gecmis],
                        column_config={"Ürünler": st.column_config.TextColumn(
                            "Ürünler", width="large")})
                    if len(gsec) == 1:
                        gno = gsec[0]
                        fis_goster(ld, gecmis[gno], f"gecmis_fis_{gecmis[gno].islem_id}")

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
    t1, t2 = st.columns(2)
    tum_gecmis = t1.toggle("Tüm geçmiş", value=True, key="ekstre_tum",
                           help="Kapatınca tarih aralığı seçebilirsiniz.")
    iptal_goster = t2.toggle("İptal edilenleri göster", value=False, key="ekstre_iptal")
    bas = bit = None
    if not tum_gecmis:
        c1, c2 = st.columns(2)
        bas = c1.date_input("Başlangıç", value=bugun() - timedelta(days=90), format="DD.MM.YYYY",
                            key="ekstre_bas")
        bit = c2.date_input("Bitiş", value=bugun(), format="DD.MM.YYYY", key="ekstre_bit")
    try:
        e = dokum.hesap_hareketleri(R, eid, bas, bit, iptaller=iptal_goster)
    except (ValueError, IsKuraliHatasi) as hata:
        st.error(str(hata))
    else:
        musteri = e.cari_tip == "MUSTERI"
        with st.container(border=True):
            m1, m2 = st.columns(2)
            m1.metric("Sattığımız" if musteri else "Aldığımız mal", tl(e.toplam_sol))
            m2.metric("Aldığımız para" if musteri else "Ödediğimiz para", tl(e.toplam_sag))
            st.markdown(f"**Kalan: {dokum.kalan_metni(e.kalan)}**"
                        + (f"  \n:gray[Dönem başında: {dokum.kalan_metni(e.devir)}]"
                           if e.donem_var else ""))
        if not e.satirlar:
            st.info("Bu cariyle henüz alışveriş ya da ödeme yok." if tum_gecmis
                    else "Bu tarih aralığında hareket yok.")
        else:
            st.caption("☑️ Satırın başındaki kutucuğu işaretleyin: tablonun altında işlem "
                       "kutusu (sil) ve o işlemin fişi (ne, ne zaman, ne kadar) açılır.")
            esec = silinebilir_tablo(
                pd.DataFrame([{
                    "Tarih": gosterim(s.tarih), "İşlem": s.islem, "Ne": s.icerik,
                    e.sol_baslik: tl(s.sol) if s.sol else "",
                    e.sag_baslik: tl(s.sag) if s.sag else "",
                    "Kalan": "" if s.iptal else dokum.kalan_metni(s.kalan),
                    "Nasıl": s.nasil, "İşlem no": s.islem_id,
                } for s in e.satirlar]),
                f"ekstre_tablo_{eid}",
                [("" if s.iptal else s.islem_id) for s in e.satirlar],
                column_config={
                    "Ne": st.column_config.TextColumn(
                        "Ne", width="medium", help="Alınan/satılan ürünler ve adetleri"),
                },
            )
            if len(esec) == 1:
                secilen = e.satirlar[esec[0]]
                try:
                    od, oi = dokum.islem_ozeti(R, eid, secilen.islem_id)
                except IsKuraliHatasi as hata:
                    st.warning(str(hata))
                else:
                    st.markdown(f"#### 🧾 {dokum.fis_basligi(oi)} · {gosterim(oi.tarih)}")
                    fis_goster(od, oi, f"islem_ozet_{oi.islem_id}")
        st.caption(("Satış / borç: sattığımız mal (peşin satışta aynı satırda parası da "
                    "görünür). Aldığımız para: tahsilatlar ve peşinatlar.") if musteri else
                   ("Aldığımız mal: alışlar (peşin alışta aynı satırda ödemesi de görünür). "
                    "Ödediğimiz para: tedarikçiye yaptığımız ödemeler."))

    # ---- Son alışveriş: yalnızca ne alınıp satıldı, ne zaman, bedeli ----
    st.divider()
    st.subheader("🧾 Son alışveriş")
    try:
        sd, son = dokum.son_alisveris(R, eid)
    except IsKuraliHatasi as hata:
        st.error(str(hata))
    else:
        if son is None:
            st.info("Bu cariyle henüz alışveriş yok.")
        else:
            st.caption("Bu cariyle yapılan en son alışveriş. Tüm geçmiş: Liste sekmesinde "
                       "cariye dokunun. Fatura yerine geçmez.")
            fis_goster(sd, son, f"son_fis_{son.islem_id}")

# ---------------------------------------------------------------------------
# Cari virman: iki cari arasında bakiye aktarımı (kasaya dokunmaz)
# ---------------------------------------------------------------------------
with tab_virman:
    kayit_sonucu_goster("cari_virman")
    st.caption("Kasaya para girmeden/çıkmadan bir carinin bakiyesini başka bir cariye aktarır. "
               "Örnek: Mağaza bize 10.000 ₺ borçlu, biz de tedarikçiye 10.000 ₺ borçluyuz → "
               "Nereden = mağaza, Nereye = tedarikçi; ikisinin hesabı da kapanır.")
    secilebilir = {c.cari_id: c for c in cariler if not cari.sabit_mi(c.cari_id)}
    if len(secilebilir) < 2:
        st.info("Virman için en az iki cari gerekir.")
    else:
        vv = st.session_state.get("_surum_cari_virman", 0)

        def _etiket(i):
            c = secilebilir[i]
            tip = "Müşteri" if c.tip == "MUSTERI" else "Tedarikçi"
            return f"{c.ad} — {tip} · {dokum.kalan_metni(c.bakiye)}"

        kaynak = st.selectbox("Nereden", list(secilebilir), index=None,
                              key=f"cv_kaynak_{vv}", format_func=_etiket,
                              placeholder="Cari seçin…")
        hedef = st.selectbox("Nereye",
                             [i for i in secilebilir if i != kaynak], index=None,
                             key=f"cv_hedef_{vv}", format_func=_etiket, placeholder="Cari seçin…")
        cv_tutar = tutar_girisi("Tutar", key=f"cv_tutar_{vv}")
        cv_acik = st.text_input("Açıklama", key=f"cv_acik_{vv}",
                                placeholder="ör. Mağaza A borcu Kayseri borcundan mahsup")
        if kaynak and hedef and cv_tutar > 0:
            on = cari_virman.onizleme(R, kaynak, hedef, cv_tutar)
            with st.container(border=True):
                st.markdown("**Kayıttan sonra:**")
                for cid in (kaynak, hedef):
                    once, sonra = on[cid]
                    st.markdown(f"**{secilebilir[cid].ad}**  \n"
                                f"{dokum.kalan_metni(once)} → **{dokum.kalan_metni(sonra)}**")

        def temizle_cv():
            st.session_state["_surum_cari_virman"] = vv + 1

        kayit_dugmesi(
            "cari_virman", f"✔ Virmanı kaydet ({tl(cv_tutar)})",
            lambda kimlik: cari_virman.cari_virman(
                R, K, kaynak_id=kaynak, hedef_id=hedef, tutar=cv_tutar, aciklama=cv_acik,
                islem_id=kimlik),
            tur="CARI_VIRMAN", hazir=bool(kaynak and hedef and cv_tutar > 0),
            temizle=temizle_cv,
            basari=lambda iid: (f"Cari virman kaydedildi — {secilebilir[kaynak].ad} → "
                                f"{secilebilir[hedef].ad}, {tl(cv_tutar)} — İşlem no: {iid}"))
