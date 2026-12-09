import pandas as pd
import streamlit as st

from services import ayarlar, cari, tahsilat, taksit
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import bekleyen_bildirimi_goster, kaydet, kullanici, repo, tutar_girisi, metrik

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

HESAP_AD = {"NAKIT": "Nakit", "BANKA": "Banka", "POS": "POS"}
FILTRE_AD = {"GECIKEN": "Geciken", "BUGUN": "Bugün", "BU_HAFTA": "Bu hafta (7 gün)", "TUMU": "Tümü"}
DURUM_AD = {"BEKLIYOR": "Bekliyor", "KISMI": "Kısmi", "ODENDI": "Ödendi", "IPTAL": "İptal"}

st.title("📅 Taksitler")
SABLON = ayarlar.oku(R).whatsapp_sablonu
try:
    ayarlar.sablon_dogrula(SABLON)
except ValueError:
    st.warning("Kayıtlı WhatsApp şablonu geçersiz; varsayılan şablon kullanılıyor. Ayarlar'dan düzeltin.")
    SABLON = taksit.VARSAYILAN_WHATSAPP_SABLONU
g = bugun()
tum = taksit.taksitler(R)
sayilar = {f: len(taksit.filtrele(tum, f, g)) for f in taksit.FILTRELER}

gec = taksit.filtrele(tum, "GECIKEN", g)
m1, m2, m3, m4 = st.columns(4)
m1.metric("Geciken taksit", sayilar["GECIKEN"])
m2.metric("Geciken tutar", tl(sum((t.kalan for t in gec), 0)))
m3.metric("Bugün vadesi gelen", sayilar["BUGUN"])
m4.metric("7 gün içinde", sayilar["BU_HAFTA"])

tab_liste, tab_plan = st.tabs(["📋 Taksit listesi", "👤 Müşteri ödeme planı"])

# ---------------------------------------------------------------------------
with tab_liste:
    filtre = st.radio("Göster", list(FILTRE_AD), horizontal=True, key="taksit_filtre",
                      format_func=lambda f: f"{FILTRE_AD[f]} ({sayilar[f]})")
    arama = st.text_input("Müşteri ara", key="taksit_ara").strip().casefold()
    liste = [t for t in taksit.filtrele(tum, filtre, g)
             if not arama or arama in t.cari_ad.casefold()]
    if filtre == "GECIKEN":
        liste.sort(key=lambda t: t.vade)  # en çok geciken üstte

    if not liste:
        st.info("Bu filtrede taksit yok.")
    for t in liste:
        with st.container(border=True):
            c1, c2, c3, c4, c5 = st.columns([3, 2, 2, 1.3, 1.3], vertical_alignment="center")
            c1.markdown(f"**{cari.cari_etiketi(t.cari_ad, t.telefon)}**  \n"
                        f"Taksit {t.sira}/{t.taksit_sayisi} · {t.islem_id}")
            gecikme = t.gecikme_gunu(g)
            c2.markdown(f"Vade: **{gosterim(t.vade)}**  \n"
                        + (f":red[{gecikme} gün gecikti]" if gecikme
                           else ("Bugün" if t.acik and t.vade == g else DURUM_AD.get(t.durum, t.durum))))
            c3.markdown(f"Kalan: **{tl(t.kalan)}**  \n"
                        f"Tutar {tl(t.tutar)}" + (f" · ödenen {tl(t.odenen)}" if t.odenen else ""))
            if t.acik:
                with c4.popover("Tahsil et"):
                    with st.form(f"tahsil_{t.taksit_id}"):
                        tt = tutar_girisi("Tutar", key=f"tt_{t.taksit_id}", deger=t.kalan)
                        th = st.radio("Hesap", list(HESAP_AD), format_func=HESAP_AD.get,
                                      horizontal=True, key=f"th_{t.taksit_id}")
                        st.caption("Önce bu taksite uygulanır; artan kısım en eski açık taksitlere geçer.")
                        if st.form_submit_button("Kaydet", type="primary"):
                            d = tahsilat.onizleme(R, t.cari_id, tt, t.taksit_id) if tt > 0 else None
                            kaydet("taksit_tahsil",
                                   lambda: tahsilat.tahsilat(R, K, cari_id=t.cari_id, tutar=tt,
                                                             odeme_hesabi=th, taksit_id=t.taksit_id),
                                   basari=f"Tahsilat kaydedildi: {t.cari_ad} {tl(tt)} ({HESAP_AD[th]})",
                                   imza=(t.taksit_id, str(tt), th),
                                   uyari=(f"{tl(d.dagitilmayan)} hiçbir taksite dağıtılamadı; "
                                          "müşteri avansı olarak cari hesaba yazıldı.")
                                   if d and d.dagitilmayan > 0 else None)
                link = taksit.hatirlatma_linki(t, SABLON)
                if link:
                    c5.link_button("WhatsApp", link,
                                   help="WhatsApp'ta hazır mesajı açar; otomatik gönderilmez.")
                else:
                    c5.button("WhatsApp", disabled=True, key=f"wa_{t.taksit_id}",
                              help="Müşterinin geçerli telefonu yok.")

# ---------------------------------------------------------------------------
with tab_plan:
    plan_cariler = {}
    for t in tum:
        plan_cariler.setdefault(t.cari_id, cari.cari_etiketi(t.cari_ad, t.telefon))
    if not plan_cariler:
        st.info("Henüz taksitli satış yok.")
    else:
        pcid = st.selectbox("Müşteri", list(plan_cariler), key="plan_musteri",
                            format_func=plan_cariler.get)
        ptaksitler = [t for t in tum if t.cari_id == pcid]
        acik = [t for t in ptaksitler if t.acik]
        b = cari.bakiye(R, pcid)
        k1, k2, k3 = st.columns(3)
        k1.metric("Kalan taksit toplamı", tl(sum((t.kalan for t in acik), 0)))
        k2.metric("Geciken", tl(sum((t.kalan for t in acik if t.gecikmis(g)), 0)))
        metrik(k3, "Cari bakiye", tl(abs(b)), "Bize borçlu" if b > 0 else ("Avans" if b < 0 else None))
        islemler = []
        for t in ptaksitler:
            if t.islem_id not in islemler:
                islemler.append(t.islem_id)
        for iid in islemler:
            grup = [t for t in ptaksitler if t.islem_id == iid]
            odenen = sum((t.odenen for t in grup), 0)
            toplam = sum((t.tutar for t in grup), 0)
            st.markdown(f"**{iid}** — {len(grup)} taksit, toplam {tl(toplam)}, ödenen {tl(odenen)}")
            st.dataframe(pd.DataFrame([{
                "Taksit": f"{t.sira}/{t.taksit_sayisi}", "Vade": gosterim(t.vade),
                "Tutar": tl(t.tutar), "Ödenen": tl(t.odenen), "Kalan": tl(t.kalan),
                "Durum": (f"⚠️ {t.gecikme_gunu(g)} gün gecikmiş" if t.gecikmis(g)
                          else DURUM_AD.get(t.durum, t.durum)),
                "Son ödeme": gosterim(t.son_odeme_tarihi),
            } for t in grup]), hide_index=True)
