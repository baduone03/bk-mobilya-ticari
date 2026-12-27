"""Birlikte düşen parça (sandalye → bacak): stoktan düşer, fişte/ekstrede görünmez."""
from datetime import date

import pytest

from core import schema
from services import cari, dokum, fatura_iade, iptal, parca, rapor, satis, stok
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


def test_parca_maliyeti_kara_girer_iadede_duser(ortam):
    repo, s, v, m = ortam
    siyah = v["Siyah"]
    stok.urun_duzenle(repo, K, siyah.varyant_id, ad="Bacak", renk="Siyah", alis_fiyat="50.25")
    donem = (date(2020, 1, 1), date(2099, 1, 1))
    _sat(repo, m, s, 6, siyah.varyant_id)            # maliyet 500 + 4 × 50,25 = 701
    assert rapor.donem_ozeti(repo, *donem).maliyet == 6 * 701
    _sat(repo, m, s, 1)                              # parçasız: yalnızca ürün
    _sat(repo, m, s, 1, v["Krom"].varyant_id)        # alış fiyatı boş parça maliyet eklemez
    assert rapor.donem_ozeti(repo, *donem).maliyet == 6 * 701 + 1000
    fatura_iade.satis_iade(repo, K, cari_id=m, satirlar=[
        {"varyant_id": s, "adet": 2, "birim_fiyat": 900, "parca_id": siyah.varyant_id}])
    assert rapor.donem_ozeti(repo, *donem).maliyet == 4 * 701 + 1000
    assert [u.ad for u in rapor.favoriler(repo, *donem).urunler] == ["Sandalye"]


def test_bagli_olmayan_ayak_satista_secilir_ve_hatirlanir(ortam):
    repo, s, v, m = ortam
    masa = stok.urun_ekle_tam(repo, K, ad="Tabure", alis_fiyat=3000, acilis_stogu=5)
    ayak = stok.urun_ekle_tam(repo, K, ad="Tabure ayağı", alis_fiyat=100, acilis_stogu=20)
    stok.urun_ekle_tam(repo, K, ad="Demir ayaklı masa")
    assert {o.varyant.urun_ad: o.adet for o in parca.ayaklar(repo)} == {"Bacak": 4, "Tabure ayağı": 1}

    def sat(n):
        return satis.acik_hesap_satis(repo, K, cari_id=m, vade=date(2027, 1, 1), satirlar=[
            {"varyant_id": masa, "adet": 2, "birim_fiyat": 6000, "parca_id": ayak, "parca_adet": n}])
    iid = sat(3)
    assert stok.stok_adedi(repo, ayak) == 14
    [satir] = [x for x in repo.read(schema.ISLEM_SATIRLARI) if x["islem_id"] == iid]
    assert (satir["varyant_id"], satir["birim_maliyet"]) == (masa, 3300)
    uid = next(x.urun_id for x in stok.varyant_listesi(repo) if x.varyant_id == masa)
    assert [b.adet for b in parca.baglar(repo, uid)] == [3]
    sat(4)                                                    # adet değişince bağ güncellenir
    assert [b.adet for b in parca.baglar(repo, uid)] == [4]
    assert len(repo.read(schema.URUN_PARCALARI)) == 2
    iptal.iptal_et(repo, K, iid, "")
    assert stok.stok_adedi(repo, ayak) == 12


def test_masa_ayagi_takim_sayilir(ortam):
    """1 masa = 1 takım ayak; sandalye ayağı tane sayılmaya devam eder."""
    repo, s, v, m = ortam
    masa = stok.urun_ekle_tam(repo, K, ad="80x130 klb mdf", alis_fiyat=3000, acilis_stogu=9)
    ayak = stok.urun_ekle_tam(repo, K, ad="Masa ayağı", alis_fiyat=700, acilis_stogu=10)
    demir = stok.urun_ekle_tam(repo, K, ad="Demir ayak", acilis_stogu=6)
    assert parca.takim_mi("Yuvarlak masa ayağı") and parca.takim_mi("Demir ayak", "80x130 klb mdf")
    assert not parca.takim_mi("Sandalye ayağı", "Masa") and not parca.takim_mi("Demir ayak", "Sandalye")
    u = {x.varyant_id: x.urun_id for x in stok.varyant_listesi(repo)}
    parca.parca_bagla(repo, K, urun_id=u[masa], parca_urun_id=u[ayak], adet=4)
    # Takımdan önce 4 yazılmış eski bağ da 1 takım okunur
    [b] = repo.read(schema.URUN_PARCALARI)[-1:]
    repo.update(schema.URUN_PARCALARI, b["parca_id"], {"adet": 4})
    assert [(x.adet, x.takim) for x in parca.baglar(repo, u[masa])] == [(1, True)]
    iid = _sat(repo, m, masa, 3, ayak)
    assert stok.stok_adedi(repo, ayak) == 7
    [satir] = [x for x in repo.read(schema.ISLEM_SATIRLARI) if x["islem_id"] == iid]
    assert satir["birim_maliyet"] == 3700
    satis.acik_hesap_satis(repo, K, cari_id=m, vade=date(2027, 1, 1), satirlar=[
        {"varyant_id": masa, "adet": 2, "birim_fiyat": 9, "parca_id": demir, "parca_adet": 4}])
    assert stok.stok_adedi(repo, demir) == 4
    assert {x.ad: x.takim for x in rapor.stok_raporu(repo)} == {
        "80x130 klb mdf": False, "Masa ayağı": True, "Demir ayak": True, "Bacak": False,
        "Sandalye": False}
