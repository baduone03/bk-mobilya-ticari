"""Tahsilatta POS komisyonu: komisyon gider, kalan gelir; iptal ikisini birlikte geri alır."""
from datetime import date
from decimal import Decimal

import pytest

from core import schema
from services import cari, iptal, rapor, satis, tahsilat, taksit
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, kasa, katalog, musteri
from utils.tarih import bugun as bugun_ist

D = Decimal


@pytest.fixture
def borclu(repo):
    _, a, _ = katalog(repo)
    m = musteri(repo)
    satis.acik_hesap_satis(repo, K, cari_id=m, vade=date(2026, 12, 31),
                           satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    return m


def test_komisyon_gidere_kalan_kasaya(repo, borclu):
    s = tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=1000, odeme_hesabi="POS",
                          komisyon_orani="2,5")
    assert s.komisyon == D("25.00")
    assert kasa(repo) == {"POS": D("975.00")}               # gelir: 1000 − 25
    assert cari.bakiye(repo, borclu) == D("500.00")         # müşteriden tamamı düşer
    gid = tahsilat.komisyon_gider_id(s.islem_id)
    g = repo.find(schema.ISLEMLER, gid)
    assert g["tip"] == "GIDER" and g["gider_kategori"] == "POS komisyonu"
    assert D(str(g["toplam"])) == D("25.00") and "%2,5" in g["aciklama"]
    bugun = bugun_ist()
    assert rapor.gider_kirilimi(repo, bugun.replace(day=1), bugun)["POS komisyonu"] == D("25.00")
    assert taksit.acik_taksitler(repo, borclu)[0].odenen == D("1000.00")
    # aynı kimlikle tekrar: çift kayıt yok
    s2 = tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=1000, odeme_hesabi="POS",
                           komisyon_orani="2,5", islem_id=s.islem_id)
    assert s2.zaten_kayitli and s2.komisyon == D("25.00")
    assert kasa(repo) == {"POS": D("975.00")}


def test_tahsilat_iptali_komisyonu_da_iptal_eder(repo, borclu):
    s = tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=1000, odeme_hesabi="POS",
                          komisyon_orani=3)
    o = iptal.onizleme(repo, s.islem_id)
    assert any("POS komisyonu" in u for u in o.uyarilar)
    ref = iptal.iptal_et(repo, K, s.islem_id, "yanlış giriş")
    g = repo.find(schema.ISLEMLER, tahsilat.komisyon_gider_id(s.islem_id))
    assert str(g["iptal"]) == "1" and g["iptal_ref"] == ref
    assert kasa(repo).get("POS", 0) == 0
    assert cari.bakiye(repo, borclu) == D("1500.00")


def test_yalniz_komisyon_iptal_edilebilir(repo, borclu):
    s = tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=1000, odeme_hesabi="POS",
                          komisyon_orani=2)
    iptal.iptal_et(repo, K, tahsilat.komisyon_gider_id(s.islem_id), "komisyon yokmuş")
    assert kasa(repo) == {"POS": D("1000.00")}
    iptal.iptal_et(repo, K, s.islem_id, "tümü")             # komisyon zaten iptal: sorun yok
    assert kasa(repo).get("POS", 0) == 0


def test_komisyon_kurallari(repo, borclu):
    with pytest.raises(IsKuraliHatasi, match="yalnızca POS"):
        tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=100, odeme_hesabi="NAKIT",
                          komisyon_orani=2)
    with pytest.raises(IsKuraliHatasi, match="0 ile 100"):
        tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=100, odeme_hesabi="POS",
                          komisyon_orani=100)
    assert tahsilat.komisyon_hesapla(D("333.33"), "1,75") == D("5.83")
    assert tahsilat.oran_metni("2.50") == "%2,5" and tahsilat.oran_metni(3) == "%3"
    tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=100, odeme_hesabi="POS")  # oran yok
    assert len([i for i in repo.read(schema.ISLEMLER) if i["tip"] == "GIDER"]) == 0


def test_gider_listesi_komisyon_ve_giderler(repo, borclu):
    from services import gider
    s = tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=1000, odeme_hesabi="POS",
                          komisyon_orani=2)
    gider.gider(repo, K, kategori="Kira", tutar=500, odeme_hesabi="NAKIT", aciklama="Aralık")
    iptal_edilen = gider.gider(repo, K, kategori="Yakıt", tutar=100, odeme_hesabi="NAKIT")
    iptal.iptal_et(repo, K, iptal_edilen, "")
    liste = rapor.gider_listesi(repo)
    assert {(x.kategori, x.tutar, x.nasil) for x in liste} == {
        ("POS komisyonu", D("20.00"), "POS"), ("Kira", D("500.00"), "Nakit")}
    assert any(x.islem_id == tahsilat.komisyon_gider_id(s.islem_id) for x in liste)
    with pytest.raises(IsKuraliHatasi):
        rapor.gider_listesi(repo, date(2026, 12, 2), date(2026, 12, 1))
