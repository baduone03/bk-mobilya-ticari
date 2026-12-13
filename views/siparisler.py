"""Siparişler: tedarikçiye kime ne sipariş edildiği, kalem kalem; teslim alma ve iptal."""
from decimal import Decimal

import pandas as pd
import streamlit as st

from core import schema
from services import cari, stok
from services import kart as kart_srv
from services import siparis as srv
from utils.para import tl
from utils.tarih import gosterim
from views.ortak import (
    adet_girisi, bekleyen_bildirimi_goster, islem_kutusu, kaydet, kayit_dugmesi, kayit_sonucu_goster,
    kullanici, repo, secimi_temizle, secimli_tablo, tutar_girisi, tutar_hatasi_var,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

cariler = cari.cari_listesi(R)
tedarikciler = {c.cari_id: c for c in cariler if c.tip == "TEDARIKCI"}
musteriler = {c.cari_id: c for c in cariler if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id)}
varyantlar = {v.varyant_id: v for v in stok.varyant_listesi(R, sadece_aktif=True)}
KARTLAR = {k.kart_id: k for k in kart_srv.kartlar(R, yalniz_aktif=True)}
ODEME_AD = {"VERESIYE": "Veresiye (tedarikçiye borç)", "NAKIT": "Nakit", "BANKA": "Banka",
            "POS": "POS", **{kid: k.etiket for kid, k in KARTLAR.items()}}
tum = srv.siparisler(R)
acik = [s for s in tum if s.acik]


def surum(ad: str) -> int:
    return st.session_state.get(f"_surum_{ad}", 0)


def surum_artir(ad: str) -> None:
    st.session_state[f"_surum_{ad}"] = surum(ad) + 1


def durum_metni(s, k) -> str:
    # Beklenen teslim tarihi ekranda kullanılmaz (kullanıcı isteği); gecikme gösterilmez
    return srv.DURUM_AD.get(k.durum, k.durum)


def teslime_git(siparis_id: str) -> None:
    st.session_state["sip_sekme"] = SEKMELER[2]
    st.session_state["sip_teslim_sec"] = siparis_id


@st.dialog("✖️ Kalemi iptal et")
def kalem_iptal_penceresi(kalemler: list) -> None:
    for k in kalemler:
        st.markdown(f"**{k.urun}** · bekleyen {k.kalan} adet")
    st.caption("Gelmiş adetler olduğu gibi kalır; yalnızca bekleyen kısım iptal olur. "
               "Kayıt silinmez.")
    sebep = st.text_input("İptal sebebi", key="sip_kutu_sebep", placeholder="İsteğe bağlı")
    c1, c2 = st.columns(2)
    if c1.button(f"Evet, iptal et ({len(kalemler)})", type="primary", key="sip_kutu_evet"):
        def iptal():
            for k in kalemler:
                srv.kalem_iptal(R, K, satir_id=k.satir_id, sebep=sebep)
            secimi_temizle()
        kaydet("sip_iptal", iptal, basari=f"{len(kalemler)} kalem iptal edildi.")
    if c2.button("Vazgeç", key="sip_kutu_vazgec"):
        st.rerun()


st.title("📦 Siparişler")
SEKMELER = ["📋 Kalemler", "➕ Yeni sipariş", "📥 Teslim al", "✖️ İptal"]
tab_liste, tab_yeni, tab_teslim, tab_iptal = st.tabs(SEKMELER, key="sip_sekme", on_change="rerun")

# ---------------------------------------------------------------------------
with tab_liste:
    st.markdown(f"**{len(acik)}** açık sipariş · **{sum(k.kalan for s in acik for k in s.kalemler)}**"
                f" adet ürün bekliyor")
    c1, c2 = st.columns([1, 1])
    filtre = c1.radio("Göster", ["Bekleyenler", "Tümü"], horizontal=True, key="sip_filtre")
    ted_sec = c2.selectbox("Tedarikçi", ["*"] + sorted({s.tedarikci_id for s in tum}),
                           key="sip_ted", format_func=lambda i: "Tümü" if i == "*" else
                           (tedarikciler[i].ad if i in tedarikciler else i))
    arama = st.text_input("Ara", placeholder="Ürün veya müşteri…", key="sip_ara").strip().casefold()
    tablo = st.toggle("Tablo olarak göster", key="sip_tablo",
                      help="Bilgisayarda tüm kalemleri tek tabloda görmek için.")
    gosterilen = []
    for s in tum:
        if ted_sec != "*" and s.tedarikci_id != ted_sec:
            continue
        kalemler = [k for k in s.kalemler
                    if (filtre == "Tümü" or k.kalan > 0)
                    and (not arama or arama in k.urun.casefold() or arama in s.musteri_ad.casefold())]
        if kalemler:
            gosterilen.append((s, kalemler))
    if not gosterilen:
        st.info("Bekleyen sipariş kalemi yok." if filtre == "Bekleyenler" else "Sipariş yok.")
    elif tablo:
        satirlar_ = [(s, k) for s, kalemler in gosterilen for k in kalemler]
        st.caption("☑️ Kalemin başındaki kutucuğu işaretleyin: altta ne yapılacağını seçeceğiniz "
                   "kutu açılır.")
        ksec = secimli_tablo(pd.DataFrame([{
            "Tedarikçi": s.tedarikci_ad, "Ürün": k.urun, "Adet": k.adet, "Gelen": k.gelen,
            "Kalan": k.kalan, "Durum": durum_metni(s, k), "Müşteri": s.musteri_ad,
            "Sipariş tarihi": gosterim(s.tarih),
            "Birim fiyat": tl(k.birim_fiyat) if k.birim_fiyat else "",
            "Not": k.notlar, "Sipariş no": s.siparis_id,
        } for s, k in satirlar_]), "sip_tablo")
        if ksec:
            secilen = [satirlar_[n] for n in ksec]
            bekleyen = [k for s, k in secilen if k.kalan > 0 and s.acik]
            with islem_kutusu("sip_tablo", f"**{len(secilen)} kalem seçildi**"):
                d1, d2 = st.columns(2)
                siparis_idleri = {s.siparis_id for s, _ in secilen}
                acik_secili = len(siparis_idleri) == 1 and secilen[0][0].acik
                d1.button("📥 Teslim al", key="sip_kutu_teslim", width="stretch",
                          disabled=not acik_secili, on_click=teslime_git,
                          args=(secilen[0][0].siparis_id,),
                          help="Tek siparişin kalemlerini seçin.")
                if d2.button(f"✖️ Kalemi iptal et ({len(bekleyen)})", type="primary",
                             key="sip_kutu_iptal", width="stretch", disabled=not bekleyen):
                    kalem_iptal_penceresi(bekleyen)
                if not bekleyen:
                    st.caption("Seçilen kalemlerde bekleyen adet yok.")
    else:
        for s, kalemler in gosterilen:
            with st.container(border=True):
                ust = f"**{s.tedarikci_ad}**" + (f" · Müşteri: {s.musteri_ad}" if s.musteri_ad else "")
                alt = [f"Sipariş {gosterim(s.tarih)}"]
                alt.append(srv.DURUM_AD.get(s.durum, s.durum))
                st.markdown(f"{ust}  \n:gray[{' · '.join(alt)}]")
                for k in kalemler:
                    ek = []
                    if k.gelen:
                        ek.append(f"gelen {k.gelen}")
                    if k.kalan and k.gelen:
                        ek.append(f"kalan {k.kalan}")
                    simge = {"GELDI": "✅", "IPTAL": "✖️", "KISMI": "🟡"}.get(k.durum, "⏳")
                    st.markdown(f"{simge} {k.urun} — **{k.adet} adet**"
                                + (f" ({', '.join(ek)})" if ek else "")
                                + (f"  \n:gray[_{k.notlar}_]" if k.notlar else ""))
                with st.expander("Ayrıntı"):
                    st.markdown(f"Sipariş no: `{s.siparis_id}`"
                                + (f"  \nAçıklama: {s.aciklama}" if s.aciklama else "")
                                + (f"  \nİptal sebebi: {s.iptal_sebebi}" if s.iptal_sebebi else "")
                                + (f"  \nTahmini tutar: {tl(s.toplam)}" if s.toplam else ""))
    st.caption("Sipariş stok, kasa ve cari bakiyesini etkilemez. Mal gelince "
               "“Teslim al” sekmesinden alış olarak kaydedin.")

# ---------------------------------------------------------------------------
with tab_yeni:
    kayit_sonucu_goster("siparis")
    if not tedarikciler:
        st.info("Sipariş için önce Cariler ekranından bir tedarikçi ekleyin.")
    elif not varyantlar:
        st.info("Aktif ürün yok. Önce Stok ekranından ürün ve varyant ekleyin "
                "(sipariş edilecek ürün henüz stokta yoksa da varyantını açabilirsiniz).")
    else:
        v = surum("siparis")
        ted_id = st.selectbox("Tedarikçi *", list(tedarikciler), index=None,
                              placeholder="Tedarikçi seçin…", key=f"sip_yeni_ted_{v}",
                              format_func=lambda i: tedarikciler[i].etiket)
        mus_id = st.selectbox("Müşteri", list(musteriler), index=None,
                              placeholder="Müşteri seçin (isteğe bağlı)…", key=f"sip_yeni_mus_{v}",
                              format_func=lambda i: musteriler[i].etiket)

        sepet: list[dict] = st.session_state.setdefault("sip_sepet", [])
        vid = st.selectbox("Kalem ekle", list(varyantlar), index=None, key=f"sip_yeni_var_{v}",
                           placeholder="Ürün – Renk – Ebat seçin…",
                           format_func=lambda i: varyantlar[i].etiket)
        if vid:
            with st.form(f"sip_ekle_{vid}_{v}", clear_on_submit=True, border=False):
                c1, c2 = st.columns(2)
                with c1:
                    adet = adet_girisi("Adet", key=f"sip_adet_{vid}_{v}", deger=1, en_az=1)
                with c2:
                    fiyat = tutar_girisi("Birim fiyat", key=f"sip_fiyat_{vid}_{v}",
                                         deger=varyantlar[vid].alis_fiyat,
                                         yardim="Bilinmiyorsa 0 bırakın; teslim alırken girilir.")
                notlar = st.text_input("Not (isteğe bağlı)", key=f"sip_not_{vid}_{v}",
                                       placeholder="ör. kumaş kodu, özel ölçü")
                try:
                    ekle = st.form_submit_button("➕ Kalemi ekle", width="stretch")
                except TypeError:
                    ekle = st.form_submit_button("➕ Kalemi ekle", use_container_width=True)
                if ekle and not tutar_hatasi_var():
                    sepet.append({"varyant_id": vid, "adet": adet, "birim_fiyat": str(fiyat),
                                  "notlar": notlar.strip()})
                    st.session_state.pop(f"sip_yeni_var_{v}", None)
                    st.rerun()
        if not sepet:
            st.caption("Henüz kalem yok.")
        for i, k in enumerate(sepet):
            ad = varyantlar[k["varyant_id"]].etiket if k["varyant_id"] in varyantlar else "(ürün yok)"
            with st.container(border=True):
                c1, c2 = st.columns([5, 1], vertical_alignment="center")
                fiyat_m = (f" × {tl(k['birim_fiyat'])}" if Decimal(k["birim_fiyat"]) else
                           " · fiyat sonra")
                c1.markdown(f"**{ad}**  \n{k['adet']} adet{fiyat_m}"
                            + (f"  \n_{k['notlar']}_" if k["notlar"] else ""))
                if c2.button("🗑", key=f"sip_sil_{i}", help="Kalemi çıkar"):
                    sepet.pop(i)
                    st.rerun()
        aciklama = st.text_input("Açıklama", key=f"sip_yeni_acik_{v}",
                                 placeholder="ör. telefonla verildi, kapora ödendi")
        if sepet:
            st.caption(f"{len(sepet)} kalem · tahmini tutar {tl(srv.tahmini_tutar(sepet))}")

        def temizle():
            st.session_state["sip_sepet"] = []
            surum_artir("siparis")

        def sorgu(kimlik):
            with R.kilit():
                return f"Sipariş kaydedildi — {kimlik}" if R.find(schema.SIPARISLER, kimlik) else None

        kayit_dugmesi(
            "siparis", "✔ Siparişi kaydet",
            lambda kimlik: srv.siparis_ver(R, K, tedarikci_id=ted_id, musteri_id=mus_id,
                                           beklenen_tarih=None, kalemler=list(sepet),
                                           aciklama=aciklama, siparis_id=kimlik),
            tur="siparis", hazir=bool(ted_id and sepet), durum_sorgu=sorgu, temizle=temizle,
            basari=lambda sid: (f"Sipariş kaydedildi — {tedarikciler[ted_id].ad}, "
                                f"{len(sepet)} kalem — Sipariş no: {sid}"))

# ---------------------------------------------------------------------------
with tab_teslim:
    kayit_sonucu_goster("sip_teslim")
    if not acik:
        st.info("Teslim bekleyen sipariş yok.")
    else:
        smap = {s.siparis_id: s for s in acik}
        sid = st.selectbox("Sipariş", list(smap), key="sip_teslim_sec",
                           format_func=lambda i: smap[i].etiket)
        s = smap[sid]
        v = surum(f"teslim_{sid}")
        alisla = st.toggle("Alış olarak kaydet (stoğa ekle, tedarikçiye borç/ödeme yaz)",
                           value=True, key=f"sip_alisla_{sid}_{v}",
                           help="Kapatırsanız kalemler yalnızca “geldi” işaretlenir; stok "
                                "değişmez (alışı İşlem Gir'den ayrıca girdiyseniz kapatın).")
        st.caption("Gelen adetleri girin; gelmeyenleri 0 bırakın.")
        gelenler, fiyatlar = {}, {}
        for k in s.bekleyen_kalemler:
            with st.container(border=True):
                st.markdown(f"**{k.urun}**  \nSipariş {k.adet} · gelen {k.gelen} · "
                            f"bekleyen **{k.kalan}**" + (f"  \n_{k.notlar}_" if k.notlar else ""))
                c1, c2 = st.columns(2)
                gelenler[k.satir_id] = int(c1.number_input(
                    "Gelen adet", min_value=0, max_value=k.kalan, value=k.kalan, step=1,
                    format="%d", key=f"sip_gelen_{k.satir_id}_{v}"))
                if alisla:
                    with c2:
                        fiyatlar[k.satir_id] = tutar_girisi(
                            "Birim fiyat", key=f"sip_tfiyat_{k.satir_id}_{v}", deger=k.birim_fiyat)
        toplam = sum((Decimal(fiyatlar.get(i, 0)) * a for i, a in gelenler.items()), Decimal(0))
        adet_top = sum(gelenler.values())
        eksik_fiyat = alisla and any(a and not fiyatlar.get(i) for i, a in gelenler.items())
        if eksik_fiyat:
            st.warning("Gelen kalemlerin birim fiyatını girin (alış için gerekli).")

        def temizle_t():
            surum_artir(f"teslim_{sid}")

        if alisla:
            odeme = st.radio("Ödeme", list(ODEME_AD), format_func=ODEME_AD.get, horizontal=True,
                             key=f"sip_odeme_{sid}_{v}")
            limit_hatasi = None
            if odeme in KARTLAR and toplam > 0:
                limit_hatasi = kart_srv.limit_uyarisi(R, odeme, toplam)
                st.caption(f"💳 Kalan limit {tl(KARTLAR[odeme].kalan_limit)}")
                if limit_hatasi:
                    st.error(limit_hatasi)
            kayit_dugmesi(
                "sip_teslim", f"✔ Teslim al ve alışı kaydet ({adet_top} adet · {tl(toplam)})",
                lambda kimlik: srv.teslim_al_alisla(
                    R, K, siparis_id=sid, gelenler=dict(gelenler),
                    fiyatlar={i: str(f) for i, f in fiyatlar.items()},
                    pesin=odeme != "VERESIYE",
                    odeme_hesabi=None if odeme == "VERESIYE" else odeme, islem_id=kimlik),
                tur="ALIS", hazir=adet_top > 0 and not eksik_fiyat and not limit_hatasi,
                temizle=temizle_t,
                basari=lambda iid: (f"Teslim alındı — {s.tedarikci_ad}, {adet_top} adet stoğa "
                                    f"girdi — Alış no: {iid} — {tl(toplam)}"))
        elif st.button(f"✔ Geldi olarak işaretle ({adet_top} adet)", type="primary",
                       disabled=adet_top == 0, key=f"sip_geldi_{sid}_{v}"):
            kaydet("sip_geldi",
                   lambda: srv.teslim_al(R, K, siparis_id=sid, gelenler=dict(gelenler)),
                   basari=f"{adet_top} adet geldi olarak işaretlendi (stok değişmedi).",
                   imza=(sid, tuple(sorted(gelenler.items()))))

# ---------------------------------------------------------------------------
with tab_iptal:
    if not acik:
        st.info("İptal edilecek açık sipariş yok.")
    else:
        smap = {s.siparis_id: s for s in acik}
        sid = st.selectbox("Sipariş", list(smap), key="sip_iptal_sec",
                           format_func=lambda i: smap[i].etiket)
        s = smap[sid]
        ne = st.radio("Ne iptal edilecek?", ["KALEM", "SIPARIS"], horizontal=True,
                      key=f"sip_iptal_ne_{sid}",
                      format_func={"KALEM": "Tek kalem", "SIPARIS": "Siparişin tamamı"}.get)
        kmap = {k.satir_id: k for k in s.bekleyen_kalemler}
        kid = None
        if ne == "KALEM":
            kid = st.selectbox("Kalem", list(kmap), key=f"sip_iptal_kalem_{sid}",
                               format_func=lambda i: f"{kmap[i].urun} · bekleyen {kmap[i].kalan}")
        else:
            st.caption("Bekleyen tüm kalemler iptal olur; gelmiş olanlar olduğu gibi kalır.")
        sebep = st.text_input("İptal sebebi", key=f"sip_iptal_sebep_{sid}")
        if st.button("✖ İptal et", type="primary",
                     key=f"sip_iptal_dugme_{sid}"):
            if ne == "KALEM":
                kaydet("sip_iptal", lambda: srv.kalem_iptal(R, K, satir_id=kid, sebep=sebep),
                       basari="Kalem iptal edildi.")
            else:
                kaydet("sip_iptal", lambda: srv.siparis_iptal(R, K, siparis_id=sid, sebep=sebep),
                       basari="Sipariş iptal edildi.")
