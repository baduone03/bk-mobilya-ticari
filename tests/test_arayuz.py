"""Arayüz akışları (Streamlit AppTest, demo modu, sahte veri).

- Satış adımları arasında ve sayfa değişiminde girilen değerler korunur.
- Kayıt sonucu işlem numarasıyla ekranda kalır.
- Bağlantı koparsa "İşlemin durumunu kontrol et" aynı kimlikle sorgular; tekrar kaydetmek
  çift kayıt üretmez.
"""
from pathlib import Path

import pytest

from core import schema
from core.repo import BelirsizKayitHatasi
from services import cari, iptal, stok

st_testing = pytest.importorskip("streamlit.testing.v1")
UYGULAMA = Path(__file__).resolve().parent.parent / "app.py"


@pytest.fixture
def at(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    monkeypatch.setenv("DEMO_VERI", "1")
    from core import repo as repo_mod
    monkeypatch.setattr(repo_mod, "_repo_onbellegi", None)  # her test temiz demo verisi
    import streamlit as st
    st.cache_resource.clear()
    a = st_testing.AppTest.from_file(str(UYGULAMA), default_timeout=60).run()
    assert not a.exception
    return a


def _hatasiz(a):
    assert not a.exception, [e.value for e in a.exception]
    assert not a.error, [e.value for e in a.error]


def _dugme(a, metin):
    return next(b for b in a.button if metin in b.label)


def _sepete_ekle(a, R):
    vid = stok.varyant_listesi(R, sadece_aktif=True)[0].varyant_id
    a.selectbox(key="sepet_satis_varyant").set_value(vid).run()
    _dugme(a, "Sepete ekle").click().run()
    _hatasiz(a)


def test_ana_sayfa_hizli_dugmeler_ve_kasa_ozeti(at):
    etiketler = [b.label for b in at.button]
    assert etiketler[:2] == ["🛒 Satış gir", "💵 Tahsil et"]
    assert not any("taksit" in e.casefold() for e in etiketler)   # Taksitler kaldırıldı
    assert any(e.label.startswith("💰 Kasa toplamı") for e in at.expander)
    at.button(key="hizli_tahsil").click().run()
    _hatasiz(at)
    assert at.session_state["islem_secim"] == "💵 Tahsilat"


def test_satis_adimlari_degerleri_korur_ve_kaydeder(at):
    R = at.session_state["repo"]
    at.switch_page("views/islem_gir.py").run()
    _sepete_ekle(at, R)
    at.text_input(key="sat_indirim").input("100").run()
    at.button(key="satbtn_ileri_1").click().run()
    m = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id))
    at.radio(key="sat_sekil").set_value("TAKSITLI").run()
    at.selectbox(key="sat_musteri").set_value(m).run()
    at.text_input(key="sat_pesinat").input("500").run()
    at.number_input(key="sat_taksit_sayisi").set_value(5).run()
    at.button(key="satbtn_geri_2").click().run()            # geri: sepet adımı
    assert at.text_input(key="sat_indirim").value == "100,00"
    at.switch_page("views/stok.py").run()                   # başka sayfaya git, dön
    at.switch_page("views/islem_gir.py").run()
    at.button(key="satbtn_ileri_1").click().run()
    _hatasiz(at)
    assert (at.radio(key="sat_sekil").value, at.selectbox(key="sat_musteri").value,
            at.text_input(key="sat_pesinat").value, at.number_input(key="sat_taksit_sayisi").value) \
        == ("TAKSITLI", m, "500,00", 5)
    at.button(key="satbtn_ileri_2").click().run()
    n = len(R.read(schema.ISLEMLER))
    _dugme(at, "Satışı kaydet").click().run()
    _hatasiz(at)
    assert len(R.read(schema.ISLEMLER)) == n + 1
    iid = R.read(schema.ISLEMLER)[-1]["islem_id"]
    assert any(iid in s.value for s in at.success)          # işlem no ekranda kalır
    assert at.session_state["sat_adim"] == 1 and at.session_state["sepet_satis"] == []
    assert len([t for t in R.read(schema.TAKSITLER) if t["islem_id"] == iid]) == 5


def test_baglanti_koparsa_durum_sorgusu_ve_cift_kayit_yok(at, monkeypatch):
    R = at.session_state["repo"]
    asil = R.uygula
    durum = {"ilk": True}

    def kopan(e, g=(), **kw):
        asil(e, g, **kw)                      # yazım gerçekleşti...
        if durum["ilk"]:
            durum["ilk"] = False
            raise BelirsizKayitHatasi("koptu", kw.get("kimlik", ""))   # ...yanıt kayboldu

    monkeypatch.setattr(R, "uygula", kopan)
    at.switch_page("views/islem_gir.py").run()
    at.segmented_control(key="islem_secim").set_value("🧾 Gider").run()
    at.text_input(key="gid_tutar_0").input("123").run()
    _dugme(at, "Gideri kaydet").click().run()
    assert any("Bağlantı koptu" in w.value for w in at.warning)
    giderler = [i for i in R.read(schema.ISLEMLER) if i["tip"] == "GIDER"]
    kimlik = giderler[-1]["islem_id"]
    # Kullanıcı tekrar kaydet'e basarsa aynı kimlik gider: çift kayıt yok
    _dugme(at, "Gideri kaydet").click().run()
    assert len([i for i in R.read(schema.ISLEMLER) if i["tip"] == "GIDER"]) == len(giderler)
    assert any(kimlik in s.value for s in at.success)
    # Durum sorgusu yolu (ayrı senaryo)
    durum["ilk"] = True
    at.text_input(key="gid_tutar_1").input("77").run()
    _dugme(at, "Gideri kaydet").click().run()
    _dugme(at, "İşlemin durumunu kontrol et").click().run()
    _hatasiz(at)
    yeni = [i for i in R.read(schema.ISLEMLER) if i["tip"] == "GIDER"][-1]["islem_id"]
    assert any(f"Kayıt bulundu: {yeni}" in s.value for s in at.success)
    assert len([i for i in R.read(schema.ISLEMLER) if i["islem_id"] == yeni]) == 1


def test_devir_ekrani_taksitli_devir_kaydeder(at):
    R = at.session_state["repo"]
    at.switch_page("views/islem_gir.py").run()
    at.segmented_control(key="islem_secim").set_value("📒 Devir").run()
    _hatasiz(at)
    m = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id))
    onceki = cari.bakiye(R, m)
    at.selectbox(key="dvr_cari_0").set_value(m).run()
    at.text_input(key=f"dvr_tutar_{m}_0").input("3000").run()
    at.toggle(key=f"dvr_taksitli_{m}_0").set_value(True).run()
    at.number_input(key=f"dvr_ts_{m}_0").set_value(3).run()
    _hatasiz(at)
    assert at.dataframe                                    # plan önizlemesi görünür
    _dugme(at, "Devri kaydet").click().run()
    _hatasiz(at)
    iid = R.read(schema.ISLEMLER)[-1]["islem_id"]
    assert iid.startswith("DVR-") and any(iid in s.value for s in at.success)
    assert cari.bakiye(R, m) == onceki + 3000
    assert len([t for t in R.read(schema.TAKSITLER) if t["islem_id"] == iid]) == 3


def test_tutar_kutusu_binlik_ayiraci_gosterir_ve_hatayi_engeller(at):
    R = at.session_state["repo"]
    at.switch_page("views/islem_gir.py").run()
    at.segmented_control(key="islem_secim").set_value("🧾 Gider").run()
    at.text_input(key="gid_tutar_0").input("10000").run()
    assert at.text_input(key="gid_tutar_0").value == "10.000,00"
    at.text_input(key="gid_tutar_0").input("1.5000").run()     # hatalı yazım
    assert any("ayırac" in e.value or "biçim" in e.value for e in at.error)
    assert _dugme(at, "Gideri kaydet").disabled                # kaydedilemez
    at.text_input(key="gid_tutar_0").input("1.250,5").run()
    assert at.text_input(key="gid_tutar_0").value == "1.250,50"
    _dugme(at, "Gideri kaydet").click().run()
    _hatasiz(at)
    assert str(R.read(schema.ISLEMLER)[-1]["toplam"]) in ("1250.5", "1250.50")


def test_form_icinde_hatali_tutar_kaydi_engeller(at):
    """Sepet formunda hatalı fiyat 0 TL'lik satır eklemez; düzeltince eklenir."""
    R = at.session_state["repo"]
    at.switch_page("views/islem_gir.py").run()
    vid = stok.varyant_listesi(R, sadece_aktif=True)[0].varyant_id
    at.selectbox(key="sepet_satis_varyant").set_value(vid).run()
    kutu = f"sepet_satis_fiyat_{vid}"
    assert "," in at.text_input(key=kutu).value              # varsayılan fiyat biçimli
    at.text_input(key=kutu).set_value("1.5000")
    _dugme(at, "Sepete ekle").click().run()
    assert any("Düzeltmeden kaydedilmez" in e.value for e in at.error)
    assert at.session_state["sepet_satis"] == []
    at.selectbox(key="sepet_satis_varyant").set_value(vid).run()
    at.text_input(key=kutu).set_value("22.500")
    _dugme(at, "Sepete ekle").click().run()
    _hatasiz(at)
    assert [s["birim_fiyat"] for s in at.session_state["sepet_satis"]] == ["22500.00"]


def test_cari_duzenle_islemsiz_carinin_tipini_degistirir(at):
    R = at.session_state["repo"]
    cid = cari.cari_ekle(R, "test", tip="MUSTERI", ad="Yanlış Tip Toptancı")
    at.switch_page("views/cariler.py").run()
    at.selectbox(key="cari_duzenle_sec").set_value(cid).run()
    tip = [r for r in at.radio if r.label == "Tip *"][-1]   # Yeni cari formundaki de "Tip *"
    assert not tip.disabled
    tip.set_value("TEDARIKCI")
    _dugme(at, "Değişiklikleri kaydet").click().run()
    _hatasiz(at)
    assert R.find(schema.CARILER, cid)["tip"] == "TEDARIKCI"
    # İşlemi olan carinin tip seçimi kapalıdır
    m = next(c.cari_id for c in cari.cari_listesi(R)
             if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id) and cari.islemi_var_mi(R, c.cari_id))
    at.selectbox(key="cari_duzenle_sec").set_value(m).run()
    assert [r.disabled for r in at.radio if r.label == "Tip *"][-1] is True


def test_tahsilat_cariye_aktar(at):
    """Müşterinin ödemesi doğrudan tedarikçiye: kasa değişmez, iki bakiye değişir."""
    R = at.session_state["repo"]
    from tests.yardimci import kasa as kasa_bakiye
    m = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id))
    t = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "TEDARIKCI")
    mb, tb, kb = cari.bakiye(R, m), cari.bakiye(R, t), kasa_bakiye(R)
    at.switch_page("views/islem_gir.py").run()
    at.segmented_control(key="islem_secim").set_value("💵 Tahsilat").run()
    at.selectbox(key="tah_musteri_0").set_value(m).run()
    at.text_input(key=f"tah_tutar_{m}_0").input("1000").run()
    at.radio(key="tah_hesap_0").set_value("CARI").run()
    assert _dugme(at, "Tahsilatı kaydet").disabled            # hedef seçilmeden kaydedilmez
    at.selectbox(key=f"tah_hedef_{m}_0").set_value(t).run()
    _hatasiz(at)
    _dugme(at, "Tahsilatı kaydet").click().run()
    _hatasiz(at)
    assert cari.bakiye(R, m) == mb - 1000 and cari.bakiye(R, t) == tb + 1000
    assert kasa_bakiye(R) == kb
    assert any("hesabına aktarıldı" in s.value for s in at.success)


def test_tahsilat_pos_komisyonu(at):
    """POS seçilince komisyon oranı sorulur; kesinti gider, kalanı POS'a gelir. Taksit seçimi yok."""
    R = at.session_state["repo"]
    from tests.yardimci import kasa as kasa_bakiye
    m = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id))
    mb, pos = cari.bakiye(R, m), kasa_bakiye(R).get("POS", 0)
    at.switch_page("views/islem_gir.py").run()
    at.segmented_control(key="islem_secim").set_value("💵 Tahsilat").run()
    at.selectbox(key="tah_musteri_0").set_value(m).run()
    assert not [s for s in at.selectbox if s.label == "Uygulanacak taksit"]
    assert not [x for x in at.metric if x.label == "Açık taksit"]
    at.text_input(key=f"tah_tutar_{m}_0").input("1000").run()
    assert not [t for t in at.text_input if t.key == "tah_pos_oran"]   # yalnızca POS'ta
    at.radio(key="tah_hesap_0").set_value("POS").run()
    at.text_input(key="tah_pos_oran").input("2,5").run()
    _hatasiz(at)
    assert any("gelir" in x.value and "975,00" in x.value for x in at.info)
    _dugme(at, "Tahsilatı kaydet").click().run()
    _hatasiz(at)
    assert cari.bakiye(R, m) == mb - 1000
    assert kasa_bakiye(R)["POS"] == pos + 975
    assert any("POS komisyonu 25,00" in s.value for s in at.success)
    # Kasa > Giderler: komisyon listede
    at.switch_page("views/kasa.py").run()
    _hatasiz(at)
    assert [t.label for t in at.tabs] == ["Hareketler", "Giderler", "Gün sonu", "Virman", "Açılış"]
    tablolar = [d.value for d in at.dataframe if "Kategori" in d.value.columns and "Nasıl" in d.value.columns]
    assert tablolar and "POS komisyonu" in set(tablolar[0]["Kategori"])
    # Tarih aralığı yalnızca başlıktaki takvimde; ayrı Başlangıç/Bitiş kutusu yok
    assert [d.label for d in at.date_input if d.label in ("Başlangıç", "Bitiş")] == []
    from datetime import date
    at.date_input(key="kasa_aralik").set_value((date(2020, 1, 1), date(2020, 1, 31))).run()
    _hatasiz(at)
    assert any("01.01.2020 – 31.01.2020" in c.value for c in at.caption)
    assert any("Bu aralıkta gider yok" in i.value for i in at.info)


def test_kartla_gider_ve_kart_borcu_odemesi(at):
    """Gider ödeme hesabında kart seçilir; kasa değişmez, kart borcu artar; kart ekranından ödenir."""
    from services import kart
    from tests.yardimci import kasa as kasa_bakiye
    R = at.session_state["repo"]
    kid = kart.kart_ekle(R, "test@example.com", ad="Deneme Kart", limit=5000)
    kb = kasa_bakiye(R)
    at.switch_page("views/islem_gir.py").run()
    at.segmented_control(key="islem_secim").set_value("🧾 Gider").run()
    at.text_input(key="gid_tutar_0").input("6000").run()
    at.radio(key="gid_hesap_0").set_value(kid).run()
    assert any("limiti aşıyor" in e.value for e in at.error)
    assert _dugme(at, "Gideri kaydet").disabled                 # limit aşımı kaydedilmez
    at.text_input(key="gid_tutar_0").input("1500").run()
    _hatasiz(at)
    assert any("Kalan limit" in c.value for c in at.caption)
    _dugme(at, "Gideri kaydet").click().run()
    _hatasiz(at)
    assert kasa_bakiye(R) == kb and kart.kart(R, kid).borc == 1500

    at.switch_page("views/kartlar.py").run()
    _hatasiz(at)
    assert any("Deneme Kart" in m.value for m in at.markdown)
    at.text_input(key=f"kart_ode_tutar_{kid}_0").input("1500").run()
    _dugme(at, "Kart borcu ödemesini kaydet").click().run()
    _hatasiz(at)
    assert kart.kart(R, kid).borc == 0
    assert kasa_bakiye(R).get("BANKA") == kb.get("BANKA", 0) - 1500


def test_kart_ekle_formu(at):
    from services import kart
    R = at.session_state["repo"]
    at.switch_page("views/kartlar.py").run()
    _hatasiz(at)
    form_ad = next(t for t in at.text_input if t.label == "Kart adı *")
    form_ad.input("Garanti Ticari")
    at.text_input(key="kart_limit_YENI").input("80.000")
    at.number_input[0].set_value(5)
    at.number_input[1].set_value(15)
    _dugme(at, "Kartı kaydet").click().run()
    _hatasiz(at)
    k = kart.kartlar(R)[0]
    assert (k.ad, k.limit, k.kesim_gunu, k.son_odeme_gunu) == ("Garanti Ticari", 80000, 5, 15)


def test_gider_ve_pesin_satis_cariye_aktar(at):
    """Gider ve peşin satışta "Cariye aktar": kasa değişmez, seçilen carinin bakiyesi değişir."""
    from tests.yardimci import kasa as kasa_bakiye
    R = at.session_state["repo"]
    t = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "TEDARIKCI")
    tb, kb = cari.bakiye(R, t), kasa_bakiye(R)
    at.switch_page("views/islem_gir.py").run()
    at.segmented_control(key="islem_secim").set_value("🧾 Gider").run()
    at.text_input(key="gid_tutar_0").input("300").run()
    at.radio(key="gid_hesap_0").set_value("CARI").run()
    assert _dugme(at, "Gideri kaydet").disabled              # cari seçilmeden kaydedilmez
    at.selectbox(key="gid_aktar_0").set_value(t).run()
    _hatasiz(at)
    _dugme(at, "Gideri kaydet").click().run()
    _hatasiz(at)
    assert cari.bakiye(R, t) == tb - 300 and kasa_bakiye(R) == kb
    assert any("hesabına aktarıldı" in s.value for s in at.success)

    at.segmented_control(key="islem_secim").set_value("🛒 Satış").run()
    _sepete_ekle(at, R)
    at.button(key="satbtn_ileri_1").click().run()
    at.radio(key="sat_hesap").set_value("CARI").run()
    assert at.button(key="satbtn_ileri_2").disabled           # cari seçilmeden ilerlemez
    at.selectbox(key="sat_aktar").set_value(t).run()
    _hatasiz(at)
    at.button(key="satbtn_ileri_2").click().run()
    _dugme(at, "Satışı kaydet").click().run()
    _hatasiz(at)
    toplam = R.read(schema.ISLEMLER)[-1]["toplam"]
    assert R.read(schema.ISLEMLER)[-1]["odeme_hesabi"] == "CARI"
    assert cari.bakiye(R, t) == tb - 300 + toplam and kasa_bakiye(R) == kb


def test_siparis_ver_ve_teslim_al(at):
    """Siparişler: kalem ekle → kaydet → listede kalem kalem → teslim al (alışla stoğa girer)."""
    from services import siparis
    R = at.session_state["repo"]
    t = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "TEDARIKCI")
    v = stok.varyant_listesi(R, sadece_aktif=True)[0]
    stok_once = v.stok
    at.switch_page("views/siparisler.py").run()
    _hatasiz(at)
    assert _dugme(at, "Siparişi kaydet").disabled
    assert not [x for x in at.toggle if "Beklenen" in x.label]   # beklenen tarih sorulmaz
    at.selectbox(key="sip_yeni_ted_0").set_value(t).run()
    at.selectbox(key="sip_yeni_var_0").set_value(v.varyant_id).run()
    at.number_input(key=f"sip_adet_{v.varyant_id}_0").set_value(2)
    _dugme(at, "Kalemi ekle").click().run()
    _hatasiz(at)
    _dugme(at, "Siparişi kaydet").click().run()
    _hatasiz(at)
    s = siparis.siparisler(R, yalniz_acik=True)[0]
    assert s.tedarikci_id == t and [(k.varyant_id, k.adet) for k in s.kalemler] == [(v.varyant_id, 2)]
    ad = " – ".join([v.urun_ad] + [x for x in (v.renk, v.ebat) if x])
    assert any(ad in m.value and "2 adet" in m.value for m in at.markdown)   # kalem listede
    at.toggle(key="sip_tablo").set_value(True).run()   # tablo görünümü (kutucuklu)
    _hatasiz(at)
    assert s.siparis_id in set(at.dataframe[-1].value["Sipariş no"])
    at.toggle(key="sip_tablo").set_value(False).run()
    at.selectbox(key="sip_teslim_sec").set_value(s.siparis_id).run()
    _hatasiz(at)
    _dugme(at, "Teslim al ve alışı kaydet").click().run()
    _hatasiz(at)
    assert not siparis.siparis(R, s.siparis_id).acik
    assert next(x.stok for x in stok.varyant_listesi(R) if x.varyant_id == v.varyant_id) == stok_once + 2


def test_stok_sekmeleri_ve_hareketler(at):
    R = at.session_state["repo"]
    v = next(x for x in stok.varyant_listesi(R, sadece_aktif=True) if x.stok > 0)
    at.switch_page("views/stok.py").run()
    _hatasiz(at)
    assert [t.label for t in at.tabs] == [
        "Liste", "Yeni ürün", "Düzenle", "Varyant/Fiyat", "Hareketler"]
    # Varyant / Fiyat: ürün seçilince ilk seçenek yeni varyant formu
    at.selectbox(key="vf_urun").set_value(v.urun_id).run()
    _hatasiz(at)
    assert "Yeni varyant (renk / ebat)" in [h.value for h in at.subheader]
    # mevcut varyant seçilince fiyat formu
    at.selectbox(key=f"vf_varyant_{v.urun_id}").set_value(v.varyant_id).run()
    _hatasiz(at)
    assert "Fiyat / Durum" in [h.value for h in at.subheader]
    at.text_input(key=f"f_satis_{v.varyant_id}").input("9999")
    _dugme(at, "Fiyatı güncelle").click().run()
    _hatasiz(at)
    assert next(x for x in stok.varyant_listesi(R) if x.varyant_id == v.varyant_id).satis_fiyat == 9999
    # Hareketler: iptal edilen işlem varsayılan olarak gizli
    iid = stok.depodan_cikis(R, "test", sebep="Diğer",
                             satirlar=[{"varyant_id": v.varyant_id, "adet": 1}])
    iptal.iptal_et(R, "test", iid, "deneme")
    at.selectbox(key="hareket_varyant").set_value(v.varyant_id).run()
    _hatasiz(at)
    tablo = at.dataframe[-1].value
    assert tablo.iloc[0]["Kalan"] == v.stok and iid not in set(tablo["İşlem no"])
    at.toggle(key="stok_hareket_iptal").set_value(True).run()
    assert iid in set(at.dataframe[-1].value["İşlem no"])


def test_cari_virman_ekrani(at):
    R = at.session_state["repo"]
    m = next(c for c in cari.cari_listesi(R) if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id))
    t = next(c for c in cari.cari_listesi(R) if c.tip == "TEDARIKCI")
    at.switch_page("views/cariler.py").run()
    _hatasiz(at)
    at.selectbox(key="cv_kaynak_0").set_value(m.cari_id).run()
    at.selectbox(key="cv_hedef_0").set_value(t.cari_id).run()
    at.text_input(key="cv_tutar_0").input("1000").run()
    at.text_input(key="cv_acik_0").input("mahsup").run()
    _hatasiz(at)
    assert any("Kayıttan sonra" in x.value for x in at.markdown)
    _dugme(at, "Virmanı kaydet").click().run()
    _hatasiz(at)
    assert cari.bakiye(R, m.cari_id) == m.bakiye - 1000
    assert cari.bakiye(R, t.cari_id) == t.bakiye + 1000
    assert any("Cari virman kaydedildi" in s.value for s in at.success)


def test_acik_hesap_satista_vade_sorulmaz(at):
    R = at.session_state["repo"]
    at.switch_page("views/islem_gir.py").run()
    _sepete_ekle(at, R)
    at.button(key="satbtn_ileri_1").click().run()
    m = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id))
    onceki = cari.bakiye(R, m)
    at.radio(key="sat_sekil").set_value("ACIK").run()
    at.selectbox(key="sat_musteri").set_value(m).run()
    _hatasiz(at)
    assert not any("Vade" in d.label for d in at.date_input)
    assert any("hesabına borç yazılır" in x.value for x in at.markdown)
    at.button(key="satbtn_ileri_2").click().run()
    _dugme(at, "Satışı kaydet").click().run()
    _hatasiz(at)
    assert cari.bakiye(R, m) > onceki


def test_urun_silme_ekrani(at):
    R = at.session_state["repo"]
    u = stok.urunler(R)[0]
    at.switch_page("views/stok.py").run()
    at.selectbox(key="urun_duzenle_sec").set_value(str(u["urun_id"])).run()
    at.button(key=f"urun_sil_{u['urun_id']}").click().run()
    _hatasiz(at)
    assert str(u["urun_id"]) not in {str(x["urun_id"]) for x in stok.urunler(R)}
    assert str(u["urun_id"]) not in at.selectbox(key="urun_duzenle_sec").options
    liste = at.dataframe[0].value
    assert u["ad"] not in set(liste["Ürün"])


def _sil_penceresi_ekrani():
    """Onay penceresinin içi doğrudan çizilir (AppTest tablo kutucuğunu ve araç çubuğu
    simgesini taklit edemez; tetik düğmesi ayrıca test edilir)."""
    import streamlit as st
    from views.ortak import _sil_penceresi_govde
    _sil_penceresi_govde(st.session_state["sil_idler"], "test")


def test_sil_penceresi_birden_fazla_islemi_iptal_eder():
    from core.repo import MemoryRepo
    from services import gider
    from tests.yardimci import kasa as kasa_bakiye
    R = MemoryRepo()
    g1 = gider.gider(R, "test@example.com", kategori="Kira", tutar=500, odeme_hesabi="NAKIT")
    g2 = gider.gider(R, "test@example.com", kategori="Yakıt", tutar=200, odeme_hesabi="NAKIT")
    a = st_testing.AppTest.from_function(_sil_penceresi_ekrani)
    a.session_state["repo"] = R
    a.session_state["kullanici"] = "test@example.com"
    a.session_state["sil_idler"] = [g1, g2]
    a.run()
    _hatasiz(a)
    _dugme(a, "Evet, sil (2)").click().run()
    _hatasiz(a)
    assert {str(R.find(schema.ISLEMLER, g)["iptal"]) for g in (g1, g2)} == {"1"}
    assert kasa_bakiye(R).get("NAKIT", 0) == 0
    assert a.session_state["_tablo_surum"] == 1          # tablo seçimleri temizlenir
    assert "2 işlem silindi" in a.session_state["_bildirim"]
    a.run()
    assert any("zaten silinmiş" in m.value for m in a.markdown)
    a.session_state["sil_idler"] = []
    a.run()
    assert any("kutucuğu işaretleyin" in i.value for i in a.info)


def test_silinebilir_tablo_kutucuklu(at):
    """Kasa hareketleri: satır kutucuklu (çoklu seçim) tablo; seçim yokken işlem kutusu yok."""
    at.switch_page("views/kasa.py").run()
    _hatasiz(at)
    assert not [b for b in at.button if "Sil" in b.label]
