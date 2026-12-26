import pandas as pd
import streamlit as st

from core import schema
from services import ayarlar, dokum, iptal
from utils.para import tl
from utils.tarih import bugun, gosterim, tarih_coz
from services.ortak import aktif_mi, islem_durumu
from views.ortak import (
    bekleyen_bildirimi_goster, kaydet, kayit_dugmesi, kayit_sonucu_goster, kullanici, repo,
    silinebilir_tablo, takvim,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()
g = bugun()
A = ayarlar.oku(R)
AYAR_POS = A.pos_secenekleri()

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

    st.subheader("POS komisyon oranları (%)")
    st.caption("Tahsilatta POS seçilince çekim şekline göre bu oran kesilir ve "
               "'POS komisyonu' gideri yazılır. Değişiklik eski kayıtları etkilemez.")
    with st.form("ayar_pos"):
        sutunlar = st.columns(3)
        yeni_oranlar = []
        for n, o in AYAR_POS:
            with sutunlar[(n - 1) % 3]:
                yeni_oranlar.append(st.text_input(
                    ayarlar.taksit_adi(n), value=str(o).replace(".", ","), key=f"pos_oran_{n}"))
        if st.form_submit_button("Kaydet"):
            kaydet("ayar_pos", lambda: ayarlar.pos_oranlari_ayarla(R, K, yeni_oranlar),
                   basari="POS komisyon oranları kaydedildi.")

    st.subheader("Satış fişinde ödeme vadesi")
    st.caption("Yeni satışların fişinde \"Ödeme vadesi\" ve \"Son ödeme tarihi\" olarak yazar. "
               "0 yazılırsa fişte vade görünmez. Kayıtlı satışların vadesi değişmez.")
    with st.form("ayar_vade"):
        vade_gun = st.number_input("Vade (gün)", min_value=0, max_value=365, step=1,
                                   value=A.satis_vade_gun, key="satis_vade_gun")
        if st.form_submit_button("Kaydet"):
            kaydet("ayar_vade", lambda: ayarlar.satis_vade_gun_ayarla(R, K, vade_gun),
                   basari=f"Satış vadesi {vade_gun} gün." if vade_gun
                   else "Satış fişinde vade yazmayacak.")

    st.subheader("Fiş numaraları")
    st.caption("Sıfırlanınca sıradaki fiş 0001 olur. Eski işlemler silinmez; numaraları "
               "karışmasın diye \"Eski-0012\" gibi görünür. Satış ve alış ayrı sıfırlanır.")
    for tip, ad in (("SATIS", "Satış"), ("ALIS", "Alış")):
        with st.container(border=True):
            siradaki = dokum.siradaki_fis_no(R, tip)
            st.markdown(f"Sıradaki {ad.lower()} fişi: **{siradaki}**")
            if siradaki == "0001":
                continue
            onay = st.checkbox(f"{ad} fişi numarasını sıfırlamak istiyorum",
                               key=f"fis_no_onay_{tip}")
            if st.button("🔄 0001'den başlat", key=f"fis_no_sifirla_{tip}", disabled=not onay):
                kaydet(f"fis_no_sifirla_{tip}",
                       lambda tip=tip: ayarlar.fis_no_sifirla(R, K, tip),
                       basari=f"Sıradaki {ad.lower()} fişi 0001 olacak.")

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
    i_bas, i_bit = takvim("iptal", gun=30)
    c1, c3 = st.columns([1, 2])
    tip_sec = c1.selectbox("Tip", ["", *iptal.IPTAL_EDILEBILIR], key="iptal_tip",
                           format_func=lambda t: iptal.TIP_AD.get(t, "Tümü"))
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
            and (i_bas is None or i_bas <= tarih_coz(i["tarih"]) <= i_bit)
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
        bas, bit = takvim("log", gun=7, tum_gecmis=True)
        islem_map = {str(i["islem_id"]): i for i in R.read(schema.ISLEMLER)}
        # Silinen (iptal edilen) işlemler geçmişte gösterilmez: hem işlemin kendi satırı hem
        # onu silen IPTAL satırı gizlenir (kullanıcı isteği). Log kaydı tabloda durur.
        iptal_edilen = {iid for iid, i in islem_map.items() if aktif_mi(i["iptal"])}
        sonuc = [k for k in kayitlar
                 if str(k["kayit_id"]) not in iptal_edilen
                 and (bas is None or bas <= tarih_coz(k["zaman"]) <= bit)]
        st.caption(f"{len(sonuc)} kayıt (en yeni üstte) · silinen işlemler gösterilmez")
        # Satır bir işleme (satış, tahsilat, gider…) aitse kutucukla silinebilir: silme = iptal +
        # ters kayıt; stok, kasa, banka, cari ve taksit etkileri birlikte geri alınır.
        gosterilen = sonuc[:1000]

        st.caption("☑️ İşlem satırının başındaki kutucuğu işaretleyin; tablonun altında açılan "
                   "kutudan 🗑 Sil ile işlemi silebilirsiniz (stok, kasa, cari ve taksit etkileri "
                   "geri alınır, satır listeden kalkar). Ayar/ürün/cari kayıtlarında silinecek "
                   "işlem yoktur.")
        silinebilir_tablo(pd.DataFrame([{
            "Zaman": f"{gosterim(k['zaman'])} {str(k['zaman'])[11:16]}", "Eylem": k["eylem"],
            "Detay": k["detay"], "Kullanıcı": k["kullanici"], "Kayıt": k["kayit_id"],
        } for k in gosterilen], columns=["Zaman", "Eylem", "Detay", "Kullanıcı", "Kayıt"]),
            "log_tablo",
            [str(k["kayit_id"]) if str(k["kayit_id"]) in islem_map else "" for k in gosterilen])
        if len(sonuc) > 1000:
            st.caption("İlk 1000 kayıt gösteriliyor; aralığı daraltın.")
