from datetime import timedelta

import pandas as pd
import streamlit as st

from core import schema
from services import ayarlar, iptal
from utils.para import tl
from utils.tarih import bugun, gosterim, tarih_coz
from services.ortak import aktif_mi, islem_durumu
from views.ortak import (
    bekleyen_bildirimi_goster, kaydet, kayit_dugmesi, kayit_sonucu_goster, kullanici, repo,
    silinebilir_tablo,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()
g = bugun()
A = ayarlar.oku(R)

st.title("⚙️ Ayarlar")
tab_genel, tab_iptal, tab_log = st.tabs(["🛠️ Genel", "↩️ İşlem iptali", "📜 İşlem geçmişi"])

# ---------------------------------------------------------------------------
# Genel ayarlar
# ---------------------------------------------------------------------------
with tab_genel:
    st.subheader("Stok")
    with st.form("ayar_stok"):
        izin = st.toggle("Eksi stoğa izin ver", value=A.eksi_stok_izni,
                         help="Açıkken stokta olmayan ürün de satılabilir; stok eksiye düşer.")
        if st.form_submit_button("Kaydet"):
            kaydet("ayar_stok", lambda: ayarlar.eksi_stok_izni_ayarla(R, K, izin),
                   basari="Eksi stok izni " + ("açıldı." if izin else "kapatıldı."))

    st.subheader("Gider kategorileri")
    with st.form("ayar_gider"):
        kat = st.text_area("Her satıra bir kategori", value="\n".join(A.gider_kategorileri),
                           height=160)
        st.caption("Bir kategoriyi silmek geçmiş gider kayıtlarını değiştirmez.")
        if st.form_submit_button("Kaydet"):
            kaydet("ayar_gider", lambda: ayarlar.gider_kategorileri_ayarla(R, K, kat),
                   basari="Gider kategorileri kaydedildi.")

    st.subheader("WhatsApp hatırlatma mesajı")
    st.caption("Kullanılabilecek alanlar: `{ad}` `{sira}` `{taksit_sayisi}` `{vade}` `{kalan}`. "
               "Mesaj otomatik gönderilmez; Taksitler ekranında WhatsApp'ı hazır mesajla açar.")
    with st.form("ayar_wa"):
        sablon = st.text_area("Şablon", value=A.whatsapp_sablonu, height=110)
        c1, c2 = st.columns(2)
        onizle = c1.form_submit_button("Önizle")
        kaydet_btn = c2.form_submit_button("Kaydet", type="primary")
        if onizle:
            try:
                st.info(ayarlar.sablon_dogrula(sablon))
            except ValueError as e:
                st.error(str(e))
        if kaydet_btn:
            kaydet("ayar_wa", lambda: ayarlar.whatsapp_sablonu_ayarla(R, K, sablon),
                   basari="WhatsApp şablonu kaydedildi.")
    if st.button("Varsayılan şablona dön", key="wa_varsayilan"):
        kaydet("ayar_wa_varsayilan",
               lambda: ayarlar.whatsapp_sablonu_ayarla(R, K, schema.VARSAYILAN_WHATSAPP_SABLONU),
               basari="Varsayılan şablon geri yüklendi.")

# ---------------------------------------------------------------------------
# İşlem iptali
# ---------------------------------------------------------------------------
with tab_iptal:
    st.caption("Kayıtlar silinmez: iptal, işlemin tüm stok/kasa/cari hareketlerini ters kayıtla "
               "geri alır ve işlemi 'iptal' olarak işaretler. Bu işlem geri alınamaz.")
    kayit_sonucu_goster("iptal")
    islemler = iptal.iptal_edilebilir_islemler(R)
    cariler = {str(c["cari_id"]): str(c["ad"]) for c in R.read(schema.CARILER)}
    c1, c2, c3 = st.columns([1, 1, 2])
    tip_sec = c1.selectbox("Tip", ["", *iptal.IPTAL_EDILEBILIR], key="iptal_tip",
                           format_func=lambda t: iptal.TIP_AD.get(t, "Tümü"))
    gun_sec = c2.date_input("Tarihten itibaren", value=g - timedelta(days=30),
                            format="DD.MM.YYYY", key="iptal_gun")
    ara = c3.text_input("Ara (işlem no, cari, açıklama)", key="iptal_ara").strip().casefold()

    def _etiket(i: dict) -> str:
        cari = cariler.get(str(i["cari_id"]), "")
        parca = [gosterim(i["tarih"]), str(i["islem_id"]), iptal.TIP_AD.get(i["tip"], i["tip"])]
        if cari:
            parca.append(cari)
        if i["tip"] == "GIDER":
            parca.append(str(i["gider_kategori"]))
        parca.append(tl(i["toplam"]))
        return " · ".join(parca)

    aday = [i for i in islemler
            if (not tip_sec or i["tip"] == tip_sec)
            and tarih_coz(i["tarih"]) >= gun_sec
            and (not ara or ara in f"{_etiket(i)} {i['aciklama']}".casefold())]
    if not aday:
        st.info("Bu filtreyle iptal edilebilecek işlem yok.")
    else:
        imap = {str(i["islem_id"]): i for i in aday}
        secili = st.selectbox(f"İşlem ({len(aday)})", list(imap), index=None, key="iptal_secim",
                              placeholder="İptal edilecek işlemi seçin…",
                              format_func=lambda k: _etiket(imap[k]))
        if secili:
            try:
                o = iptal.onizleme(R, secili)
            except ValueError as e:
                st.error(str(e))
            else:
                i = o.islem
                st.markdown(
                    f"**{iptal.TIP_AD.get(i['tip'], i['tip'])}** · {gosterim(i['tarih'])} · "
                    f"{tl(i['toplam'])}" + (f" · _{i['aciklama']}_" if i["aciklama"] else ""))
                geri = []
                if o.stok_hareketi:
                    geri.append(f"{o.stok_hareketi} stok hareketi")
                if o.kasa_hareketi:
                    geri.append(f"{o.kasa_hareketi} kasa hareketi")
                if o.cari_hareketi:
                    geri.append(f"{o.cari_hareketi} cari hareketi")
                if o.taksit:
                    geri.append(f"{o.taksit} taksit iptal")
                if o.teslimat:
                    geri.append(f"{o.teslimat} bekleyen teslimat iptal")
                st.write("Geri alınacak: " + (", ".join(geri) or "—"))
                for u in o.uyarilar:
                    st.warning(u)
                if o.engel:
                    st.error(o.engel)
                else:
                    sebep = st.text_input("İptal sebebi", key=f"iptal_sebep_{secili}")
                    onay = st.checkbox("Bu işlemi iptal etmek istediğimi onaylıyorum",
                                       key=f"iptal_onay_{secili}")

                    def _iptal(_kimlik, secili=secili, sebep=sebep):
                        return iptal.iptal_et(R, K, secili, sebep)

                    def _iptal_durumu(_kimlik, secili=secili):
                        i = islem_durumu(R, secili)
                        return (f"İşlem iptal edilmiş: {secili} ({i['iptal_ref']})"
                                if i and aktif_mi(i["iptal"]) else None)

                    kayit_dugmesi(
                        "iptal", "İşlemi iptal et", _iptal, hazir=onay,
                        basari=lambda ref, secili=secili: f"İşlem iptal edildi: {secili} — İptal no: {ref}",
                        durum_sorgu=_iptal_durumu,
                        temizle=lambda: st.session_state.pop("iptal_secim", None))
                    if not onay:
                        st.caption("İptal için onay kutusunu işaretleyin.")

# ---------------------------------------------------------------------------
# İşlem geçmişi (log)
# ---------------------------------------------------------------------------
with tab_log:
    kayitlar = list(reversed(R.read(schema.LOG)))
    if not kayitlar:
        st.info("Henüz kayıt yok.")
    else:
        c1, c2, c3, c4 = st.columns([1, 1, 1, 2])
        bas = c1.date_input("Başlangıç", value=g - timedelta(days=7), format="DD.MM.YYYY",
                            key="log_bas")
        bit = c2.date_input("Bitiş", value=g, format="DD.MM.YYYY", key="log_bit")
        eylemler = sorted({str(k["eylem"]) for k in kayitlar})
        eylem = c3.selectbox("Eylem", ["", *eylemler], key="log_eylem",
                             format_func=lambda e: e or "Tümü")
        ara_l = c4.text_input("Ara", key="log_ara").strip().casefold()
        kullanicilar = sorted({str(k["kullanici"]) for k in kayitlar})
        kul = st.multiselect("Kullanıcı", kullanicilar, key="log_kul", placeholder="Tümü")
        sonuc = [k for k in kayitlar
                 if bas <= tarih_coz(k["zaman"]) <= bit
                 and (not eylem or k["eylem"] == eylem)
                 and (not kul or k["kullanici"] in kul)
                 and (not ara_l or ara_l in f"{k['kayit_id']} {k['detay']}".casefold())]
        st.caption(f"{len(sonuc)} kayıt (en yeni üstte)")
        # Satır bir işleme (satış, tahsilat, gider…) aitse kutucukla silinebilir: silme = iptal +
        # ters kayıt; stok, kasa, banka, cari ve taksit etkileri birlikte geri alınır.
        islem_map = {str(i["islem_id"]): i for i in R.read(schema.ISLEMLER)}
        gosterilen = sonuc[:1000]

        def _durum(k):
            i = islem_map.get(str(k["kayit_id"]))
            if i is None:
                return ""
            return "❌ İptal edildi" if aktif_mi(i["iptal"]) else "Geçerli"

        st.caption("☑️ İşlem satırının başındaki kutucuğu işaretleyin; tablonun altında açılan "
                   "kutudan 🗑 Sil ile işlemi silebilirsiniz (stok, kasa, cari ve taksit etkileri "
                   "geri alınır). Ayar/ürün/cari kayıtlarında silinecek işlem yoktur.")
        silinebilir_tablo(pd.DataFrame([{
            "Zaman": f"{gosterim(k['zaman'])} {str(k['zaman'])[11:16]}", "Kullanıcı": k["kullanici"],
            "Eylem": k["eylem"], "Durum": _durum(k), "Kayıt": k["kayit_id"], "Detay": k["detay"],
        } for k in gosterilen]), "log_tablo",
            [str(k["kayit_id"]) if str(k["kayit_id"]) in islem_map else "" for k in gosterilen])
        if len(sonuc) > 1000:
            st.caption("İlk 1000 kayıt gösteriliyor; aralığı daraltın.")
