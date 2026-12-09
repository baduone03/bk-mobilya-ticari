from datetime import date
from decimal import Decimal

import pytest

from core import schema
from services import cari, satis, stok, taksit
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, kasa, katalog, musteri

D = Decimal


def _taksitler(repo, iid):
    return sorted((t for t in repo.read(schema.TAKSITLER) if t["islem_id"] == iid),
                  key=lambda t: t["sira"])


def test_taksitli_satis_pesinatli(repo):
    _, a, _ = katalog(repo)
    m = musteri(repo)
    iid = satis.taksitli_satis(
        repo, K, cari_id=m, satirlar=[{"varyant_id": a, "adet": 2, "birim_fiyat": 1500}],
        indirim=100, pesinat=900, pesinat_hesabi="POS", taksit_sayisi=3,
        ilk_vade=date(2027, 1, 31))
    # toplam 2900, peşinat 900 → kalan 2000 / 3
    assert kasa(repo) == {"POS": D("900")}
    assert cari.bakiye(repo, m) == D("2000.00")
    ts = _taksitler(repo, iid)
    assert [t["tutar"] for t in ts] == [666.66, 666.66, 666.68]
    assert [t["vade"] for t in ts] == ["2027-01-31", "2027-02-28", "2027-03-31"]
    assert all((t["odenen"], t["durum"], t["cari_id"]) == (0, "BEKLIYOR", m) for t in ts)
    i = repo.find(schema.ISLEMLER, iid)
    assert (i["toplam"], i["pesinat"], i["odeme_hesabi"]) == (2900, 900, "POS")
    hareketler = [h for h in repo.read(schema.CARI_HAREKETLERI) if h["islem_id"] == iid]
    assert sorted((h["borc"], h["alacak"]) for h in hareketler) == [(0, 900), (2900, 0)]
    assert stok.stok_adedi(repo, a) == 3


def test_taksitli_pesinatsiz(repo):
    _, a, _ = katalog(repo)
    m = musteri(repo)
    iid = satis.taksitli_satis(repo, K, cari_id=m, taksit_sayisi=2, ilk_vade=date(2027, 1, 10),
                               satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    assert kasa(repo) == {}
    assert cari.bakiye(repo, m) == D("1500.00")
    assert repo.find(schema.ISLEMLER, iid)["odeme_hesabi"] == "YOK"
    assert [t["tutar"] for t in _taksitler(repo, iid)] == [750, 750]


def test_acik_hesap_tek_taksit(repo):
    _, a, _ = katalog(repo)
    m = musteri(repo)
    iid = satis.acik_hesap_satis(repo, K, cari_id=m, vade=date(2027, 1, 9),
                                 satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    [t] = _taksitler(repo, iid)
    assert (t["sira"], t["tutar"], t["vade"]) == (1, 1500, "2027-01-09")
    assert cari.bakiye(repo, m) == D("1500.00")
    assert "Açık hesap" in repo.read(schema.LOG)[-1]["detay"]


@pytest.mark.parametrize("kw,mesaj", [
    ({"cari_id": ""}, "müşteri seçmek zorunlu"),
    ({"cari_id": schema.PERAKENDE_CARI_ID}, "müşteri seçmek zorunlu"),
    ({"pesinat": 1500}, "Peşinat"),
    ({"pesinat": 100, "pesinat_hesabi": None}, "Ödeme hesabı"),
    ({"taksit_sayisi": 0}, "Taksit sayısı"),
    ({"ilk_vade": None}, "vade"),
    ({"adet": 9}, "Yetersiz stok"),
])
def test_taksitli_dogrulamalar_hicbir_sey_yazmaz(repo, kw, mesaj):
    _, a, _ = katalog(repo)
    m = musteri(repo)
    once = {s: len(repo.read(s)) for s in schema.SEKMELER}
    args = {"cari_id": m, "taksit_sayisi": 3, "ilk_vade": date(2027, 1, 1),
            "satirlar": [{"varyant_id": a, "adet": kw.pop("adet", 1), "birim_fiyat": 1500}]}
    args.update(kw)
    with pytest.raises(IsKuraliHatasi, match=mesaj):
        satis.taksitli_satis(repo, K, **args)
    assert {s: len(repo.read(s)) for s in schema.SEKMELER} == once


def test_onizleme_kayitla_ayni(repo):
    _, a, _ = katalog(repo)
    m = musteri(repo)
    satirlar = [{"varyant_id": a, "adet": 1, "birim_fiyat": 1000}]
    plan = satis.odeme_plani_onizleme(satirlar, indirim=0.01, pesinat=99.99,
                                      taksit_sayisi=7, ilk_vade=date(2027, 1, 31))
    assert repo.read(schema.TAKSITLER) == []  # önizleme yazmaz
    iid = satis.taksitli_satis(repo, K, cari_id=m, satirlar=satirlar, indirim=0.01,
                               pesinat=99.99, pesinat_hesabi="NAKIT", taksit_sayisi=7,
                               ilk_vade=date(2027, 1, 31))
    kayit = [(t["sira"], t["vade"], D(str(t["tutar"]))) for t in _taksitler(repo, iid)]
    assert kayit == [(p.sira, p.vade.isoformat(), p.tutar) for p in plan]
    assert sum(p.tutar for p in plan) == D("900.00")


def test_taksit_listesi_okuma(repo):
    _, a, _ = katalog(repo)
    m = musteri(repo)
    satis.taksitli_satis(repo, K, cari_id=m, taksit_sayisi=3, ilk_vade=date(2026, 11, 30),
                         satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    liste = taksit.taksitler(repo)
    assert [(t.sira, t.taksit_sayisi, t.cari_ad) for t in liste] == [
        (1, 3, "Ayşe Yılmaz"), (2, 3, "Ayşe Yılmaz"), (3, 3, "Ayşe Yılmaz")]
    oz = taksit.gecikme_ozeti(repo, date(2026, 12, 9))
    assert (oz.sayi, oz.toplam) == (1, D("500.00"))
