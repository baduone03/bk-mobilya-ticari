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
from services import cari, stok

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
    assert "Geciken taksitler" in etiketler[2]
    assert any(e.label.startswith("💰 Kasa toplamı") for e in at.expander)
    at.button(key="hizli_tahsil").click().run()
    _hatasiz(at)
    assert at.session_state["islem_secim"] == "💵 Tahsilat"


def test_satis_adimlari_degerleri_korur_ve_kaydeder(at):
    R = at.session_state["repo"]
    at.switch_page("views/islem_gir.py").run()
    _sepete_ekle(at, R)
    at.number_input(key="sat_indirim").set_value(100).run()
    at.button(key="satbtn_ileri_1").click().run()
    m = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id))
    at.radio(key="sat_sekil").set_value("TAKSITLI").run()
    at.selectbox(key="sat_musteri").set_value(m).run()
    at.number_input(key="sat_pesinat").set_value(500).run()
    at.number_input(key="sat_taksit_sayisi").set_value(5).run()
    at.button(key="satbtn_geri_2").click().run()            # geri: sepet adımı
    assert at.number_input(key="sat_indirim").value == 100
    at.switch_page("views/stok.py").run()                   # başka sayfaya git, dön
    at.switch_page("views/islem_gir.py").run()
    at.button(key="satbtn_ileri_1").click().run()
    _hatasiz(at)
    assert (at.radio(key="sat_sekil").value, at.selectbox(key="sat_musteri").value,
            at.number_input(key="sat_pesinat").value, at.number_input(key="sat_taksit_sayisi").value) \
        == ("TAKSITLI", m, 500, 5)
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
    at.number_input(key="gid_tutar_0").set_value(123).run()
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
    at.number_input(key="gid_tutar_1").set_value(77).run()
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
    at.number_input(key=f"dvr_tutar_{m}_0").set_value(3000).run()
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
