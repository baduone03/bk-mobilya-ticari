"""POS tahsilatını cariye aktarma: tahsilat + komisyon gideri + bağlı ödeme tek kayıtta;
silince üçü birlikte geri alınır."""
from datetime import date
from decimal import Decimal

import pytest

from core import schema
from services import alis, cari, dokum, iptal, satis, tahsilat, taksit
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, kasa, katalog, musteri, tedarikci

D = Decimal


@pytest.fixture
def ortam(repo):
    _, a, _ = katalog(repo)
    m = musteri(repo)
    t = tedarikci(repo)
    satis.acik_hesap_satis(repo, K, cari_id=m, vade=date(2026, 12, 31),
                           satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    alis.alis(repo, K, cari_id=t, pesin=False,
              satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 2000}])
    return {"m": m, "t": t}


def test_tamami_cariye_aktarilir_komisyon_bizden(repo, ortam):
    m, t = ortam["m"], ortam["t"]
    tb = cari.bakiye(repo, t)
    s = tahsilat.tahsilat(repo, K, cari_id=m, tutar=1000, odeme_hesabi="POS",
                          komisyon_orani="2,99", pos_taksit=1, pos_aktarim_cari_id=t)
    assert s.komisyon == D("29.90") and s.aktarilan == D("1000.00")
    assert s.aktarim_cari_ad == "Kaya Mobilya"
    assert cari.bakiye(repo, m) == D("500.00")               # müşteri borcu −1000
    assert cari.bakiye(repo, t) == tb + D("1000.00")         # tedarikçiye borcumuz −1000
    assert kasa(repo) == {"POS": D("-29.90")}                 # komisyon bizden
    odm = repo.find(schema.ISLEMLER, tahsilat.pos_aktarim_id(s.islem_id))
    assert odm["tip"] == "ODEME" and odm["odeme_hesabi"] == "POS" and odm["cari_id"] == t
    assert D(str(odm["toplam"])) == D("1000.00")
    # POS hareketlerinde giriş ve çıkış görünür
    pos = sorted(D(str(h["tutar"])) for h in repo.read(schema.KASA_HAREKETLERI)
                 if h["hesap"] == "POS")
    assert pos == [D("-1000.00"), D("-29.90"), D("1000.00")]
    assert taksit.acik_taksitler(repo, m)[0].odenen == D("1000.00")
    # tedarikçi ekstresinde ödeme görünür
    e = dokum.hesap_hareketleri(repo, t)
    assert any(x.islem == "Para ödedik" and x.sag == D("1000.00") for x in e.satirlar)
    # aynı kimlikle tekrar: çift kayıt yok
    s2 = tahsilat.tahsilat(repo, K, cari_id=m, tutar=1000, odeme_hesabi="POS",
                           komisyon_orani="2,99", pos_aktarim_cari_id=t, islem_id=s.islem_id)
    assert s2.zaten_kayitli and s2.aktarilan == D("1000.00")
    assert len([i for i in repo.read(schema.ISLEMLER) if i["tip"] == "ODEME"]) == 1


def test_tahsilat_silinince_uc_kayit_birlikte_geri_alinir(repo, ortam):
    m, t = ortam["m"], ortam["t"]
    mb, tb, kb = cari.bakiye(repo, m), cari.bakiye(repo, t), kasa(repo)
    s = tahsilat.tahsilat(repo, K, cari_id=m, tutar=1000, odeme_hesabi="POS",
                          komisyon_orani="2,99", pos_aktarim_cari_id=t)
    o = iptal.onizleme(repo, s.islem_id)
    assert any("cariye aktarılan ödemesi" in u for u in o.uyarilar)
    assert any("POS komisyonu gideri" in u for u in o.uyarilar)
    ref = iptal.iptal_et(repo, K, s.islem_id, "Yanlış")
    for kimlik in (s.islem_id, tahsilat.komisyon_gider_id(s.islem_id),
                   tahsilat.pos_aktarim_id(s.islem_id)):
        i = repo.find(schema.ISLEMLER, kimlik)
        assert int(i["iptal"]) == 1 and i["iptal_ref"] == ref
    assert cari.bakiye(repo, m) == mb and cari.bakiye(repo, t) == tb
    assert {k: v for k, v in kasa(repo).items() if v} == {k: v for k, v in kb.items() if v}
    assert taksit.acik_taksitler(repo, m)[0].odenen == D("0")


def test_bagli_odeme_tek_basina_silinebilir(repo, ortam):
    m, t = ortam["m"], ortam["t"]
    tb = cari.bakiye(repo, t)
    s = tahsilat.tahsilat(repo, K, cari_id=m, tutar=1000, odeme_hesabi="POS",
                          komisyon_orani=0, pos_aktarim_cari_id=t)
    assert kasa(repo).get("POS") == D("0.00")
    iptal.iptal_et(repo, K, tahsilat.pos_aktarim_id(s.islem_id), "")
    assert cari.bakiye(repo, t) == tb and kasa(repo) == {"POS": D("1000.00")}
    assert int(repo.find(schema.ISLEMLER, s.islem_id)["iptal"]) == 0


def test_kurallar(repo, ortam):
    m, t = ortam["m"], ortam["t"]
    with pytest.raises(IsKuraliHatasi, match="yalnızca POS"):
        tahsilat.tahsilat(repo, K, cari_id=m, tutar=100, odeme_hesabi="NAKIT",
                          pos_aktarim_cari_id=t)
    with pytest.raises(IsKuraliHatasi, match="aynı cariye"):
        tahsilat.tahsilat(repo, K, cari_id=m, tutar=100, odeme_hesabi="POS",
                          pos_aktarim_cari_id=m)
    with pytest.raises(IsKuraliHatasi):
        tahsilat.tahsilat(repo, K, cari_id=m, tutar=100, odeme_hesabi="POS",
                          pos_aktarim_cari_id=schema.PERAKENDE_CARI_ID)
    assert not [i for i in repo.read(schema.ISLEMLER) if i["tip"] == "TAHSILAT"]
