"""Hız iyileştirmeleri: kayıttan sonra önbelleğe işlenen veri tablodakiyle birebir aynı olmalı,
kayıt başına Google isteği sayısı artmamalı, eski veri yeninin üstüne yazılmamalı."""
import threading
from datetime import date

import pytest

from core import repo as repo_mod
from core import schema
from core.repo import BelirsizKayitHatasi, SheetsRepo, semayi_hazirla
from services import (
    alis, ayarlar, banka, cari, cari_virman, fatura_iade, gider, iptal, kart, kasa, odeme, satis,
    stok, tahsilat,
)
from tests.fakes import FakeSpreadsheet
from tests.yardimci import K


@pytest.fixture
def tablo():
    ss = FakeSpreadsheet()
    r = SheetsRepo(ss, onbellek=True, bekle=lambda s: None)
    semayi_hazirla(r)
    r.read(schema.ISLEMLER)
    return r, ss


def _ham(ss):
    """Tablonun önbelleksiz, yeni bir bağlantıyla okunmuş hali."""
    r = SheetsRepo(ss)
    return {s: r.read(s) for s in schema.SEKMELER}


def _ayni(r, ss):
    gercek = _ham(ss)
    for s in schema.SEKMELER:
        assert r.read(s) == gercek[s], s
        for a, b in zip(r.read(s), gercek[s]):
            assert {k: type(v) for k, v in a.items()} == {k: type(v) for k, v in b.items()}, s


def test_her_kayittan_sonra_onbellek_tabloyla_birebir_ayni(tablo):
    r, ss = tablo

    def yap(fn, *a, **kw):
        sonuc = fn(r, K, *a, **kw)
        _ayni(r, ss)
        return sonuc

    b = yap(banka.banka_ekle, ad="Garanti")
    kk = yap(kart.kart_ekle, ad="Ticari", limit=1000)
    m = yap(cari.cari_ekle, tip="MUSTERI", ad="Ayşe", telefon="05321234567")
    t = yap(cari.cari_ekle, tip="TEDARIKCI", ad="Anka", telefon="")
    v = yap(stok.urun_ekle_tam, ad="Masa", alis_fiyat="1250,5", satis_fiyat=2000, acilis_stogu=9)
    s = [{"varyant_id": v, "adet": 2, "birim_fiyat": "1999,99"}]
    yap(alis.alis, cari_id=t, satirlar=s, pesin=False)
    st = yap(satis.acik_hesap_satis, cari_id=m, satirlar=s, vade=date(2027, 1, 5))
    th = yap(tahsilat.tahsilat, cari_id=m, tutar="1000,75", odeme_hesabi="POS", banka_id=b,
             komisyon_orani="7,98", pos_taksit=3)
    yap(odeme.odeme, cari_id=t, tutar=100, odeme_hesabi=kk)
    yap(gider.gider, kategori="Kira", tutar=50, odeme_hesabi="NAKIT", aciklama=" =1+1 ")
    yap(kasa.virman, kaynak="NAKIT", hedef="BANKA", tutar=5, hedef_banka_id=b)
    yap(cari_virman.cari_virman, kaynak_id=m, hedef_id=t, tutar=10, aciklama="")
    yap(fatura_iade.satis_iade, cari_id=m, satirlar=[{**s[0], "adet": 1}])
    yap(stok.urun_duzenle, v, ad="Masa büyük", alis_fiyat=1300, satis_fiyat=2100,
        kritik_seviye=3)
    yap(ayarlar.eksi_stok_izni_ayarla, True)
    yap(iptal.iptal_et, th.islem_id, "")
    yap(iptal.iptal_et, st, "yanlış")


def test_kayit_basina_iki_google_istegi(tablo, monkeypatch):
    """Bir taze okuma + bir yazım; kayıttan sonra ekran için tablo yeniden indirilmez."""
    r, ss = tablo
    m = cari.cari_ekle(r, K, tip="MUSTERI", ad="Ali", telefon="")
    v = stok.urun_ekle_tam(r, K, ad="Masa", satis_fiyat=100, acilis_stogu=5)
    satis.acik_hesap_satis(r, K, cari_id=m, vade=date(2027, 1, 5),
                           satirlar=[{"varyant_id": v, "adet": 1, "birim_fiyat": 100}])
    for ws in ss.sayfalar.values():
        monkeypatch.setattr(ws, "col_values", lambda *a, **k: pytest.fail("ek istek"))
    okuma, yazma = ss.cagri["values_batch_get"], ss.batch_cagri
    tahsilat.tahsilat(r, K, cari_id=m, tutar=40, odeme_hesabi="NAKIT")   # taksiti de günceller
    assert cari.bakiye(r, m) == 60
    r.read(schema.TAKSITLER)
    assert (ss.cagri["values_batch_get"] - okuma, ss.batch_cagri - yazma) == (1, 1)


def test_bos_satirli_sekmede_dogru_satir_guncellenir(tablo):
    r, ss = tablo
    a = cari.cari_ekle(r, K, tip="MUSTERI", ad="Bir", telefon="")
    ss.sayfalar[schema.CARILER].satirlar.append([])          # elle bırakılmış boş satırlar
    ss.sayfalar[schema.CARILER].satirlar.append(["", ""])
    b = cari.cari_ekle(r, K, tip="MUSTERI", ad="İki", telefon="")
    cari.cari_guncelle(r, K, b, ad="İki yeni", telefon="", adres="", notlar="")
    assert {c["cari_id"]: c["ad"] for c in _ham(ss)[schema.CARILER]} == {a: "Bir", b: "İki yeni"}
    _ayni(r, ss)


def test_elle_yapilan_degisiklik_kayit_aninda_dikkate_alinir(tablo):
    """Önbellek eski olsa da kayıt taze veriyle doğrulanır ve doğru satıra yazılır."""
    r, ss = tablo
    b = cari.cari_ekle(r, K, tip="MUSTERI", ad="İki", telefon="")
    ss.sayfalar[schema.CARILER].satirlar.insert(1, ["CAR-ELLE", "MUSTERI", "Elle"])
    cari.cari_guncelle(r, K, b, ad="Yeni", telefon="", adres="", notlar="")
    assert {c["cari_id"]: c["ad"] for c in _ham(ss)[schema.CARILER]} == {"CAR-ELLE": "Elle", b: "Yeni"}
    _ayni(r, ss)


@pytest.mark.parametrize("ariza", [["sonra"], ["once"], ["once", "once"], ["once", "sonra"]])
def test_kesintiden_sonra_onbellek_tabloyla_ayni(tablo, ariza):
    r, ss = tablo
    ss.arizalar = list(ariza)
    try:
        gider.gider(r, K, kategori="Kira", tutar=50, odeme_hesabi="NAKIT")
    except BelirsizKayitHatasi:
        pass
    assert len(r.read(schema.ISLEMLER)) == (0 if ariza == ["once", "once"] else 1)
    _ayni(r, ss)


def test_okuma_surerken_yazilirsa_eski_veri_onbellege_giremez(tablo, monkeypatch):
    r, ss = tablo
    r._onbellegi_temizle()
    asil, basladi, devam = ss.values_batch_get, threading.Event(), threading.Event()

    def yavas(*a, **k):
        yanit = asil(*a, **k)
        if threading.current_thread().name == "yavas":
            basladi.set()
            devam.wait(5)
        return yanit

    monkeypatch.setattr(ss, "values_batch_get", yavas)
    th = threading.Thread(target=lambda: r.read(schema.ISLEMLER), name="yavas")
    th.start()
    assert basladi.wait(5)
    gider.gider(r, K, kategori="Kira", tutar=50, odeme_hesabi="NAKIT")
    devam.set()
    th.join()
    assert len(r.read(schema.ISLEMLER)) == 1
    _ayni(r, ss)


def test_eskiyen_onbellek_hemen_verilir_arkada_yenilenir(tablo):
    r, ss = tablo
    assert r.read(schema.CARILER) == []
    ss.sayfalar[schema.CARILER].satirlar.append(["CAR-ELLE", "MUSTERI", "Elle"])
    assert r.read(schema.CARILER) == []                      # taze sayılır: Google'a gidilmez
    r._bellek_zamani -= repo_mod.ONBELLEK_TAZE + 1
    r.read(schema.CARILER)
    r._yenileme.join(5)
    assert [c["ad"] for c in r.read(schema.CARILER)] == ["Elle"]
    r._bellek_zamani -= repo_mod.ONBELLEK_EN_COK + 1         # çok eski: beklenerek okunur
    ss.sayfalar[schema.CARILER].satirlar.append(["CAR-2", "MUSTERI", "Yeni"])
    assert len(r.read(schema.CARILER)) == 2


def test_pdf_ayni_icerikte_yeniden_uretilmez_degisince_uretilir(repo, monkeypatch):
    from services import dokum, fis_pdf
    m = cari.cari_ekle(repo, K, tip="MUSTERI", ad="Ali", telefon="")
    v = stok.urun_ekle_tam(repo, K, ad="Masa", satis_fiyat=100, acilis_stogu=5)
    s = [{"varyant_id": v, "adet": 1, "birim_fiyat": 100}]
    satis.acik_hesap_satis(repo, K, cari_id=m, vade=date(2027, 1, 5), satirlar=s)
    sayac, asil = [], fis_pdf._yeni_pdf
    monkeypatch.setattr(fis_pdf, "_yeni_pdf", lambda b: sayac.append(1) or asil(b))
    ilk = fis_pdf.ekstre_pdf(dokum.hesap_hareketleri(repo, m))
    assert fis_pdf.ekstre_pdf(dokum.hesap_hareketleri(repo, m)) == ilk and len(sayac) == 1
    satis.acik_hesap_satis(repo, K, cari_id=m, vade=date(2027, 1, 5), satirlar=s)
    fis_pdf.ekstre_pdf(dokum.hesap_hareketleri(repo, m))
    assert len(sayac) == 2
