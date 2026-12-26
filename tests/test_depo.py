"""Depo giriş/çıkış, toplu sayım ve stok hareket geçmişi."""
import pytest

from core import schema
from services import ayarlar, iptal, stok
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, katalog


def adet(repo, vid):
    return stok.stok_adedi(repo, vid)


@pytest.fixture
def depo(repo):
    sunger = stok.urun_ekle(repo, K, ad="Sünger", kategori="Malzeme")
    iskelet = stok.urun_ekle(repo, K, ad="Demir İskelet", kategori="Malzeme")
    sandalye = stok.urun_ekle(repo, K, ad="Sandalye", kategori="Sandalye")
    return {
        "lila": stok.varyant_ekle(repo, K, urun_id=sunger, renk="Lila", alis_fiyat=85,
                                  acilis_stogu=40),
        "iskelet": stok.varyant_ekle(repo, K, urun_id=iskelet, renk="Siyah", alis_fiyat=420,
                                     acilis_stogu=20),
        "sandalye": stok.varyant_ekle(repo, K, urun_id=sandalye, renk="Lila"),
    }


def test_depodan_cikis_ve_giris(repo, depo):
    iid = stok.depodan_cikis(repo, K, sebep="Montajda kullanıldı", aciklama="10 sandalye",
                             satirlar=[{"varyant_id": depo["lila"], "adet": 10},
                                       {"varyant_id": depo["iskelet"], "adet": 10}])
    assert iid.startswith("DCK-")
    stok.depoya_giris(repo, K, sebep="Montajdan çıktı (hazır ürün)",
                      satirlar=[{"varyant_id": depo["sandalye"], "adet": 10}])
    assert (adet(repo, depo["lila"]), adet(repo, depo["iskelet"]),
            adet(repo, depo["sandalye"])) == (30, 10, 10)
    i = repo.find(schema.ISLEMLER, iid)
    assert i["aciklama"] == "Montajda kullanıldı: 10 sandalye" and float(i["toplam"]) == 5050
    assert not repo.read(schema.KASA_HAREKETLERI) and not repo.read(schema.CARI_HAREKETLERI)
    # aynı kimlikle tekrar: çift kayıt yok
    stok.depodan_cikis(repo, K, sebep="Montajda kullanıldı", islem_id=iid,
                       satirlar=[{"varyant_id": depo["lila"], "adet": 10}])
    assert adet(repo, depo["lila"]) == 30


def test_cikis_stok_yetmezse_engellenir(repo, depo):
    with pytest.raises(IsKuraliHatasi, match="Stok yetmiyor"):
        stok.depodan_cikis(repo, K, sebep="Fire / hasarlı",
                           satirlar=[{"varyant_id": depo["iskelet"], "adet": 21}])
    with pytest.raises(IsKuraliHatasi, match="Sebep"):
        stok.depodan_cikis(repo, K, sebep="", satirlar=[{"varyant_id": depo["lila"], "adet": 1}])
    with pytest.raises(IsKuraliHatasi, match="En az bir"):
        stok.depodan_cikis(repo, K, sebep="Diğer", satirlar=[])
    ayarlar.eksi_stok_izni_ayarla(repo, K, True)
    stok.depodan_cikis(repo, K, sebep="Diğer", satirlar=[{"varyant_id": depo["iskelet"], "adet": 21}])
    assert adet(repo, depo["iskelet"]) == -1


def test_cikis_iptali_stogu_geri_verir(repo, depo):
    iid = stok.depodan_cikis(repo, K, sebep="Fire / hasarlı",
                             satirlar=[{"varyant_id": depo["lila"], "adet": 5}])
    iptal.iptal_et(repo, K, iid, "yanlış giriş")
    assert adet(repo, depo["lila"]) == 40


def test_toplu_sayim(repo, depo):
    degisen = stok.toplu_sayim(repo, K, aciklama="Aralık sayımı", sayimlar={
        depo["lila"]: 37, depo["iskelet"]: 20, depo["sandalye"]: 4})
    assert sorted((a, b) for _, a, b in degisen) == [(0, 4), (40, 37)]
    assert (adet(repo, depo["lila"]), adet(repo, depo["sandalye"])) == (37, 4)
    sayim = [i for i in repo.read(schema.ISLEMLER) if i["aciklama"] == "Aralık sayımı"]
    assert len(sayim) == 1                                   # tek kayıt
    with pytest.raises(IsKuraliHatasi, match="Değişen sayım yok"):
        stok.toplu_sayim(repo, K, aciklama="tekrar", sayimlar={depo["lila"]: 37})
    stok.toplu_sayim(repo, K, aciklama="", sayimlar={depo["lila"]: 1})   # açıklama isteğe bağlı


def test_hareket_gecmisi(repo, depo):
    stok.depodan_cikis(repo, K, sebep="Montajda kullanıldı",
                       satirlar=[{"varyant_id": depo["lila"], "adet": 6}])
    stok.toplu_sayim(repo, K, aciklama="Sayım", sayimlar={depo["lila"]: 33})
    g = stok.hareket_gecmisi(repo, depo["lila"])
    assert [(h.hareket, h.miktar, h.kalan) for h in g] == [
        ("Sayım düzeltme", -1, 33), ("Depodan çıkış", -6, 34), ("Sayım düzeltme", 40, 40)]
    assert g[1].aciklama == "Montajda kullanıldı"


def test_hareket_gecmisi_iptalleri_gizler(repo, depo):
    iid = stok.depodan_cikis(repo, K, sebep="Fire / hasarlı",
                             satirlar=[{"varyant_id": depo["lila"], "adet": 5}])
    iptal.iptal_et(repo, K, iid, "yanlış giriş")
    stok.depodan_cikis(repo, K, sebep="Numune / hediye",
                       satirlar=[{"varyant_id": depo["lila"], "adet": 2}])
    tumu = stok.hareket_gecmisi(repo, depo["lila"])
    assert [h.miktar for h in tumu] == [-2, 5, -5, 40]
    gizli = stok.hareket_gecmisi(repo, depo["lila"], iptaller=False)
    assert [(h.miktar, h.kalan) for h in gizli] == [(-2, 38), (40, 40)]
    assert gizli[0].kalan == adet(repo, depo["lila"])


def test_acik_giris_cikis_listelenir_ekstrede_adi_yazar(repo):
    _, a, _ = katalog(repo)
    onceki = stok.stok_adedi(repo, a)
    g = stok.depoya_giris(repo, K, sebep=stok.ACIK_GIRIS, aciklama="Ayşe iade",
                          satirlar=[{"varyant_id": a, "adet": 2}])
    stok.depodan_cikis(repo, K, sebep=stok.ACIK_CIKIS, satirlar=[{"varyant_id": a, "adet": 1}])
    assert stok.stok_adedi(repo, a) == onceki + 1
    assert [(x.giris, x.aciklama) for x in stok.acik_hareketler(repo)] == [
        (False, ""), (True, "Ayşe iade")]
    son = stok.urun_ekstresi(repo, a).satirlar[-2:]
    assert [(s.islem, s.aciklama) for s in son] == [
        ("Açıktan giriş", "Ayşe iade"), ("Açıktan çıkış", "")]
    assert repo.read(schema.CARI_HAREKETLERI) == [] and repo.read(schema.KASA_HAREKETLERI) == []
    iptal.iptal_et(repo, K, g, "")
    assert stok.stok_adedi(repo, a) == onceki - 1
    assert len(stok.acik_hareketler(repo)) == 1
