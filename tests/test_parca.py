"""Birlikte düşen parça (sandalye → bacak): stoktan düşer, fişte/ekstrede görünmez."""
from datetime import date

import pytest

from core import schema
from services import cari, dokum, fatura_iade, iptal, parca, satis, stok
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, musteri


@pytest.fixture
def ortam(repo):
    sandalye = stok.urun_ekle_tam(repo, K, ad="Sandalye", alis_fiyat=500, satis_fiyat=900,
                                  acilis_stogu=20)
    stok.urun_ekle_tam(repo, K, ad="Bacak", renkler=[("Siyah", 30), ("Krom", 8)])
    v = {x.renk or x.urun_ad: x for x in stok.varyant_listesi(repo)}
    parca.parca_bagla(repo, K, urun_id=v["Sandalye"].urun_id,
                      parca_urun_id=v["Siyah"].urun_id, adet=4)
    return repo, sandalye, v, musteri(repo)


def _sat(repo, m, vid, adet, parca_id=""):
    return satis.acik_hesap_satis(repo, K, cari_id=m, vade=date(2027, 1, 1), satirlar=[
        {"varyant_id": vid, "adet": adet, "birim_fiyat": 900, "parca_id": parca_id}])


def test_parca_duser_fiste_gorunmez_iptalde_doner(ortam):
    repo, s, v, m = ortam
    siyah = v["Siyah"].varyant_id
    iid = _sat(repo, m, s, 6, siyah)
    assert stok.stok_adedi(repo, s) == 14 and stok.stok_adedi(repo, siyah) == 6
    assert cari.bakiye(repo, m) == 5400
    _, i = dokum.islem_ozeti(repo, m, iid)
    assert [(u.urun, u.adet) for u in i.urunler] == [("Sandalye", 6)]
    e = stok.urun_ekstresi(repo, siyah).satirlar[-1]
    assert (e.islem, e.cikan, e.kalan) == ("Satış", 24, 6) and "ürünle birlikte" in e.aciklama
    iptal.iptal_et(repo, K, iid, "")
    assert stok.stok_adedi(repo, s) == 20 and stok.stok_adedi(repo, siyah) == 30


def test_parca_yetmezse_engellenmez_iade_ve_iptali(ortam):
    repo, s, v, m = ortam
    krom = v["Krom"].varyant_id
    _sat(repo, m, s, 5, krom)
    assert stok.stok_adedi(repo, krom) == -12
    iade = fatura_iade.satis_iade(repo, K, cari_id=m, satirlar=[
        {"varyant_id": s, "adet": 2, "birim_fiyat": 900, "parca_id": krom}])
    assert stok.stok_adedi(repo, krom) == -4
    iptal.iptal_et(repo, K, iade, "")          # parça eksiye düşse de iade silinebilir
    assert stok.stok_adedi(repo, krom) == -12
    with pytest.raises(IsKuraliHatasi, match="Yetersiz stok"):   # ürünün kendisi engellenir
        _sat(repo, m, s, 99, krom)


def test_parcasiz_satis_ve_bag_yonetimi(ortam):
    repo, s, v, m = ortam
    uid, puid = v["Sandalye"].urun_id, v["Siyah"].urun_id
    _sat(repo, m, s, 1)
    assert stok.stok_adedi(repo, v["Siyah"].varyant_id) == 30
    parca.parca_bagla(repo, K, urun_id=uid, parca_urun_id=puid, adet=1)   # adet güncellenir
    [b] = parca.baglar(repo, uid)
    assert b.adet == 1
    with pytest.raises(IsKuraliHatasi):
        parca.parca_bagla(repo, K, urun_id=uid, parca_urun_id=uid, adet=1)
    with pytest.raises(IsKuraliHatasi, match="bağlı değil"):
        _sat(repo, m, s, 1, s)
    parca.parca_kaldir(repo, K, b.parca_id)
    assert parca.baglar(repo) == [] and len(repo.read(schema.URUN_PARCALARI)) == 1
    with pytest.raises(IsKuraliHatasi, match="bağlı değil"):
        _sat(repo, m, s, 1, v["Siyah"].varyant_id)
