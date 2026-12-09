from decimal import Decimal

import pytest

from core import schema
from services import alis, cari, gider, stok
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, kasa, katalog, musteri, tedarikci


def test_pesin_alis_stok_artar_kasa_azalir_fiyat_guncellenir(repo):
    _, a, b = katalog(repo)
    t = tedarikci(repo)
    iid = alis.alis(repo, K, cari_id=t, pesin=True, odeme_hesabi="BANKA", satirlar=[
        {"varyant_id": a, "adet": 4, "birim_fiyat": 1050},
        {"varyant_id": b, "adet": 2, "birim_fiyat": 400},
    ])
    assert stok.stok_adedi(repo, a) == 9 and stok.stok_adedi(repo, b) == 3
    assert kasa(repo) == {"BANKA": Decimal("-5000")}
    assert cari.bakiye(repo, t) == 0
    islem = repo.find(schema.ISLEMLER, iid)
    assert (islem["tip"], islem["toplam"], islem["odeme_hesabi"]) == ("ALIS", 5000, "BANKA")
    assert repo.find(schema.VARYANTLAR, a)["alis_fiyat"] == 1050
    assert repo.find(schema.VARYANTLAR, b)["alis_fiyat"] == 400
    hareketler = [h for h in repo.read(schema.STOK_HAREKETLERI) if h["islem_id"] == iid]
    assert sorted(h["miktar"] for h in hareketler) == [2, 4]


def test_veresiye_alis_cari_alacak(repo):
    _, a, _ = katalog(repo)
    t = tedarikci(repo)
    iid = alis.alis(repo, K, cari_id=t, pesin=False,
                    satirlar=[{"varyant_id": a, "adet": 3, "birim_fiyat": 999.99}])
    assert kasa(repo) == {}
    assert cari.bakiye(repo, t) == Decimal("-2999.97")  # tedarikçiye borçlandık
    [h] = repo.read(schema.CARI_HAREKETLERI)
    assert (h["borc"], h["alacak"], h["islem_id"]) == (0, 2999.97, iid)
    assert repo.find(schema.ISLEMLER, iid)["odeme_hesabi"] == "YOK"


def test_ayni_varyant_son_satir_fiyati_kullanilir(repo):
    _, a, _ = katalog(repo)
    t = tedarikci(repo)
    alis.alis(repo, K, cari_id=t, pesin=False, satirlar=[
        {"varyant_id": a, "adet": 1, "birim_fiyat": 900},
        {"varyant_id": a, "adet": 1, "birim_fiyat": 950},
    ])
    assert repo.find(schema.VARYANTLAR, a)["alis_fiyat"] == 950


@pytest.mark.parametrize("kw,mesaj", [
    ({"cari_id": ""}, "tedarikçi seçmek zorunlu"),
    ({"cari_id": "YOK"}, "bulunamadı"),
    ({"pesin": True, "odeme_hesabi": None}, "Ödeme hesabı"),
    ({"birim_fiyat": 0}, "birim fiyatı"),
])
def test_alis_dogrulamalari(repo, kw, mesaj):
    _, a, _ = katalog(repo)
    t = tedarikci(repo)
    args = {"cari_id": t, "pesin": False,
            "satirlar": [{"varyant_id": a, "adet": 1, "birim_fiyat": kw.pop("birim_fiyat", 10)}]}
    args.update(kw)
    stok_once = stok.stok_adedi(repo, a)
    with pytest.raises(IsKuraliHatasi, match=mesaj):
        alis.alis(repo, K, **args)
    assert stok.stok_adedi(repo, a) == stok_once
    assert repo.read(schema.CARI_HAREKETLERI) == []


def test_musteriden_alis_yapilamaz(repo):
    _, a, _ = katalog(repo)
    with pytest.raises(IsKuraliHatasi, match="tedarikçi"):
        alis.alis(repo, K, cari_id=musteri(repo), pesin=False,
                  satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 10}])


def test_gider_kasadan_duser(repo):
    iid = gider.gider(repo, K, kategori="Kira", tutar=Decimal("12500"), odeme_hesabi="BANKA",
                      aciklama="Aralık kirası")
    gider.gider(repo, K, kategori="Nakliye", tutar=350.5, odeme_hesabi="NAKIT")
    assert kasa(repo) == {"BANKA": Decimal("-12500"), "NAKIT": Decimal("-350.5")}
    i = repo.find(schema.ISLEMLER, iid)
    assert (i["tip"], i["gider_kategori"], i["cari_id"], i["toplam"]) == ("GIDER", "Kira", "", 12500)
    assert repo.read(schema.CARI_HAREKETLERI) == []
    assert [l["eylem"] for l in repo.read(schema.LOG)][-2:] == ["GIDER", "GIDER"]


@pytest.mark.parametrize("kw,mesaj", [
    ({"kategori": " "}, "kategorisi"),
    ({"tutar": 0}, "Tutar"),
    ({"tutar": -5}, "Tutar"),
    ({"odeme_hesabi": "KART"}, "Ödeme hesabı"),
])
def test_gider_dogrulamalari(repo, kw, mesaj):
    args = {"kategori": "Elektrik", "tutar": 100, "odeme_hesabi": "NAKIT", **kw}
    with pytest.raises(IsKuraliHatasi, match=mesaj):
        gider.gider(repo, K, **args)
    assert repo.read(schema.KASA_HAREKETLERI) == []


def test_kasa_toplam_senaryo(repo):
    """Alış + satış + gider sonrası hesap bazında kasa doğru."""
    _, a, _ = katalog(repo, stoklar=(0, 0))
    t = tedarikci(repo)
    alis.alis(repo, K, cari_id=t, pesin=True, odeme_hesabi="NAKIT",
              satirlar=[{"varyant_id": a, "adet": 2, "birim_fiyat": 1000}])
    from services import satis
    satis.pesin_satis(repo, K, odeme_hesabi="NAKIT",
                      satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    satis.pesin_satis(repo, K, odeme_hesabi="POS",
                      satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1600}])
    gider.gider(repo, K, kategori="Elektrik", tutar=450, odeme_hesabi="NAKIT")
    assert kasa(repo) == {"NAKIT": Decimal("-950"), "POS": Decimal("1600")}
    assert stok.stok_adedi(repo, a) == 0
