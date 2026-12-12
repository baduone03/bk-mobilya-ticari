"""Montaj: reçeteye göre malzeme stoktan düşer, ürün stoğa girer; maliyet hesaplanır."""
from decimal import Decimal as D

import pytest

from core import schema
from services import ayarlar, iptal, montaj, rapor, satis, stok
from services.ortak import IsKuraliHatasi
from tests.yardimci import K
from utils.tarih import bugun


def adet(repo, vid):
    return next(v.stok for v in stok.varyant_listesi(repo) if v.varyant_id == vid)


@pytest.fixture
def atolye(repo):
    iskelet = stok.urun_ekle(repo, K, ad="Demir İskelet", kategori="Malzeme")
    sunger = stok.urun_ekle(repo, K, ad="Sünger", kategori="Malzeme")
    sandalye = stok.urun_ekle(repo, K, ad="Sandalye", kategori="Sandalye")
    v = {
        "iskelet": stok.varyant_ekle(repo, K, urun_id=iskelet, renk="Siyah", alis_fiyat=300,
                                     satis_fiyat=0, acilis_stogu=10),
        "lila": stok.varyant_ekle(repo, K, urun_id=sunger, renk="Lila", alis_fiyat=50,
                                  satis_fiyat=0, acilis_stogu=7),
        "sandalye": stok.varyant_ekle(repo, K, urun_id=sandalye, renk="Lila", alis_fiyat=0,
                                      satis_fiyat=900, acilis_stogu=0),
    }
    # 1 sandalye = 1 iskelet + 2 lila sünger
    montaj.recete_kaydet(repo, K, varyant_id=v["sandalye"], iscilik=60, bilesenler=[
        {"varyant_id": v["iskelet"], "miktar": 1}, {"varyant_id": v["lila"], "miktar": 2}])
    return v


def test_recete_maliyet_ve_yapilabilir(repo, atolye):
    r = montaj.recete(repo, atolye["sandalye"])
    assert [(b.ad, b.miktar) for b in r.bilesenler] == [("Demir İskelet – Siyah", 1),
                                                        ("Sünger – Lila", 2)]
    assert r.malzeme_maliyeti == D("400") and r.tam_maliyet == D("460")
    assert r.yapilabilir == 3                     # 7 sünger / 2 = 3


def test_montaj_stoklari_ve_maliyeti_gunceller(repo, atolye):
    iid = montaj.montaj(repo, K, varyant_id=atolye["sandalye"], adet=3)
    assert iid.startswith("MNT-")
    assert (adet(repo, atolye["iskelet"]), adet(repo, atolye["lila"]),
            adet(repo, atolye["sandalye"])) == (7, 1, 3)
    v = next(x for x in stok.varyant_listesi(repo) if x.varyant_id == atolye["sandalye"])
    assert v.alis_fiyat == D("400")               # işçilik stok maliyetine girmez
    assert not repo.read(schema.KASA_HAREKETLERI) and not repo.read(schema.CARI_HAREKETLERI)
    m = montaj.montajlar(repo)[0]
    assert (m.adet, m.birim_maliyet, m.toplam, m.iptal) == (3, D("400"), D("1200"), False)
    # aynı kimlikle tekrar: çift kayıt yok
    montaj.montaj(repo, K, varyant_id=atolye["sandalye"], adet=3, islem_id=iid)
    assert adet(repo, atolye["sandalye"]) == 3


def test_malzeme_yetmezse_engellenir(repo, atolye):
    with pytest.raises(IsKuraliHatasi, match="en fazla 3 adet"):
        montaj.montaj(repo, K, varyant_id=atolye["sandalye"], adet=4)
    assert adet(repo, atolye["sandalye"]) == 0
    ayarlar.eksi_stok_izni_ayarla(repo, K, True)
    montaj.montaj(repo, K, varyant_id=atolye["sandalye"], adet=4)
    assert adet(repo, atolye["lila"]) == -1


def test_receteli_urunun_satis_kari_malzeme_maliyetiyle(repo, atolye):
    montaj.montaj(repo, K, varyant_id=atolye["sandalye"], adet=2)
    satis.pesin_satis(repo, K, odeme_hesabi="NAKIT",
                      satirlar=[{"varyant_id": atolye["sandalye"], "adet": 2, "birim_fiyat": 900}])
    g = bugun()
    oz = rapor.donem_ozeti(repo, g, g)
    assert (oz.satis, oz.maliyet, oz.brut_kar) == (D("1800"), D("800"), D("1000"))


def test_montaj_iptali_malzemeyi_geri_verir(repo, atolye):
    iid = montaj.montaj(repo, K, varyant_id=atolye["sandalye"], adet=2)
    iptal.iptal_et(repo, K, iid, "yanlış adet")
    assert (adet(repo, atolye["iskelet"]), adet(repo, atolye["lila"]),
            adet(repo, atolye["sandalye"])) == (10, 7, 0)
    assert montaj.montajlar(repo)[0].iptal


def test_montaj_iptali_satilmis_urunde_engellenir(repo, atolye):
    iid = montaj.montaj(repo, K, varyant_id=atolye["sandalye"], adet=1)
    satis.pesin_satis(repo, K, odeme_hesabi="NAKIT",
                      satirlar=[{"varyant_id": atolye["sandalye"], "adet": 1, "birim_fiyat": 900}])
    with pytest.raises(IsKuraliHatasi):
        iptal.iptal_et(repo, K, iid, "deneme")


def test_recete_degistirme_ve_dogrulama(repo, atolye):
    montaj.recete_kaydet(repo, K, varyant_id=atolye["sandalye"], bilesenler=[
        {"varyant_id": atolye["iskelet"], "miktar": 1}, {"varyant_id": atolye["lila"], "miktar": 1},
        {"varyant_id": atolye["lila"], "miktar": 1}])            # aynı malzeme birleştirilir
    r = montaj.recete(repo, atolye["sandalye"])
    assert [(b.ad, b.miktar) for b in r.bilesenler] == [("Demir İskelet – Siyah", 1),
                                                        ("Sünger – Lila", 2)]
    assert r.iscilik == 0
    # eski kalemler silinmez, pasifleşir
    assert len(repo.read(schema.RECETE_SATIRLARI)) == 4
    with pytest.raises(IsKuraliHatasi, match="kendi reçetesinde"):
        montaj.recete_kaydet(repo, K, varyant_id=atolye["sandalye"],
                             bilesenler=[{"varyant_id": atolye["sandalye"], "miktar": 1}])
    with pytest.raises(IsKuraliHatasi, match="miktar"):
        montaj.recete_kaydet(repo, K, varyant_id=atolye["sandalye"],
                             bilesenler=[{"varyant_id": atolye["lila"], "miktar": 0}])
    montaj.recete_kaydet(repo, K, varyant_id=atolye["sandalye"], bilesenler=[])
    assert montaj.recete(repo, atolye["sandalye"]) is None
    with pytest.raises(IsKuraliHatasi, match="reçetesi yok"):
        montaj.montaj(repo, K, varyant_id=atolye["sandalye"], adet=1)
