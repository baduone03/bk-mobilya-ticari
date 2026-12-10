from datetime import date
from decimal import Decimal

import pytest

from core import schema
from services import satis, stok
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, kasa, katalog, musteri


def test_pesin_satis_stok_azalir_kasa_artar(repo):
    _, a, b = katalog(repo)
    iid = satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", indirim=200, satirlar=[
        {"varyant_id": a, "adet": 2, "birim_fiyat": 1500},
        {"varyant_id": b, "adet": 1, "birim_fiyat": 650},
    ])
    assert stok.stok_adedi(repo, a) == 3 and stok.stok_adedi(repo, b) == 0
    assert kasa(repo) == {"NAKIT": Decimal("3450")}

    islem = repo.find(schema.ISLEMLER, iid)
    assert islem["tip"] == "SATIS" and islem["iptal"] == 0
    assert (islem["ara_toplam"], islem["indirim"], islem["toplam"]) == (3650, 200, 3450)
    assert islem["cari_id"] == schema.PERAKENDE_CARI_ID  # müşteri seçilmedi
    assert islem["odeme_hesabi"] == "NAKIT" and islem["kullanici"] == K

    satirlar = [s for s in repo.read(schema.ISLEM_SATIRLARI) if s["islem_id"] == iid]
    assert sorted((s["adet"], s["birim_maliyet"]) for s in satirlar) == [(1, 400), (2, 1000)]
    hareketler = [h for h in repo.read(schema.STOK_HAREKETLERI) if h["islem_id"] == iid]
    assert sorted(h["miktar"] for h in hareketler) == [-2, -1]
    assert all(h["tip"] == "SATIS" for h in hareketler)
    # peşin satış cari hareketi oluşturmaz
    assert repo.read(schema.CARI_HAREKETLERI) == []
    assert repo.read(schema.LOG)[-1]["eylem"] == "SATIS"


def test_birim_maliyet_satis_anindaki_alis_fiyati(repo):
    _, a, _ = katalog(repo)
    stok.varyant_fiyat_guncelle(repo, K, a, alis_fiyat=1100, satis_fiyat=1500)
    satis.pesin_satis(repo, K, odeme_hesabi="POS",
                      satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1450}])
    stok.varyant_fiyat_guncelle(repo, K, a, alis_fiyat=1300, satis_fiyat=1600)
    [s] = repo.read(schema.ISLEM_SATIRLARI)
    assert (s["birim_fiyat"], s["birim_maliyet"]) == (1450, 1100)


def test_yetersiz_stokta_satis_engellenir_ve_hicbir_sey_yazilmaz(repo):
    _, a, b = katalog(repo, stoklar=(5, 1))
    once = {s: len(repo.read(s)) for s in schema.SEKMELER}
    with pytest.raises(IsKuraliHatasi, match="Yetersiz stok"):
        satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", satirlar=[
            {"varyant_id": a, "adet": 1, "birim_fiyat": 1500},
            {"varyant_id": b, "adet": 2, "birim_fiyat": 650},
        ])
    assert {s: len(repo.read(s)) for s in schema.SEKMELER} == once


def test_ayni_varyant_iki_satirda_toplanarak_kontrol_edilir(repo):
    _, a, _ = katalog(repo, stoklar=(3, 0))
    with pytest.raises(IsKuraliHatasi, match="istenen 4, stokta 3"):
        satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", satirlar=[
            {"varyant_id": a, "adet": 2, "birim_fiyat": 1500},
            {"varyant_id": a, "adet": 2, "birim_fiyat": 1500},
        ])


def test_eksi_stok_izni(repo):
    _, _, b = katalog(repo, stoklar=(0, 0))
    satis.pesin_satis(repo, K, odeme_hesabi="BANKA", eksi_stok_izni=True,
                      satirlar=[{"varyant_id": b, "adet": 2, "birim_fiyat": 650}])
    assert stok.stok_adedi(repo, b) == -2


def test_musteri_secilirse_islemde_gorunur(repo):
    _, a, _ = katalog(repo)
    m = musteri(repo)
    iid = satis.pesin_satis(repo, K, odeme_hesabi="POS", cari_id=m,
                            satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    assert repo.find(schema.ISLEMLER, iid)["cari_id"] == m
    assert kasa(repo) == {"POS": Decimal("1500")}


@pytest.mark.parametrize("kw,mesaj", [
    ({"satirlar": []}, "En az bir"),
    ({"satirlar": [{"varyant_id": "", "adet": 1, "birim_fiyat": 1}]}, "seçilmedi"),
    ({"satirlar": [{"varyant_id": "YOK", "adet": 1, "birim_fiyat": 1}]}, "bulunamadı"),
    ({"adet": 0}, "adedi"),
    ({"birim_fiyat": -1}, "birim fiyatı"),
    ({"indirim": 5000}, "İndirim"),
    ({"odeme_hesabi": "YOK"}, "Ödeme hesabı"),
    ({"cari_id": "YOK"}, "Müşteri bulunamadı"),
])
def test_dogrulamalar(repo, kw, mesaj):
    _, a, _ = katalog(repo)
    satir = {"varyant_id": a, "adet": kw.pop("adet", 1), "birim_fiyat": kw.pop("birim_fiyat", 1500)}
    args = {"odeme_hesabi": "NAKIT", "satirlar": [satir], **kw}
    with pytest.raises(IsKuraliHatasi, match=mesaj):
        satis.pesin_satis(repo, K, **args)
    assert repo.read(schema.KASA_HAREKETLERI) == []


def test_tedarikciye_satis_yapilamaz(repo):
    _, a, _ = katalog(repo)
    from tests.yardimci import tedarikci
    t = tedarikci(repo)
    with pytest.raises(IsKuraliHatasi, match="müşteri"):
        satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", cari_id=t,
                          satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1}])


def test_pasif_varyant_satilamaz(repo):
    _, a, _ = katalog(repo)
    stok.varyant_aktiflik(repo, K, a, False)
    with pytest.raises(IsKuraliHatasi, match="pasif"):
        satis.pesin_satis(repo, K, odeme_hesabi="NAKIT",
                          satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1}])


def test_kurus_yuvarlama_ve_tam_indirim(repo):
    _, a, _ = katalog(repo)
    satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", indirim=Decimal("0.005"),
                      satirlar=[{"varyant_id": a, "adet": 3, "birim_fiyat": Decimal("333.335")}])
    # birim 333,34 × 3 = 1000,02; indirim 0,01 → 1000,01
    assert kasa(repo) == {"NAKIT": Decimal("1000.01")}
    # %100 indirim: kasa hareketi yazılmaz ama stok düşer
    satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", indirim=1500,
                      satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    assert len(repo.read(schema.KASA_HAREKETLERI)) == 1
    assert stok.stok_adedi(repo, a) == 1


def test_teslimat_kaydi(repo):
    _, a, _ = katalog(repo)
    m = musteri(repo)
    iid = satis.pesin_satis(
        repo, K, odeme_hesabi="NAKIT", cari_id=m,
        satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}],
        teslimat=satis.TeslimatGirdisi(planlanan_tarih=date(2026, 12, 12), montaj=True))
    [t] = repo.read(schema.TESLIMATLAR)
    assert (t["islem_id"], t["cari_id"], t["planlanan_tarih"]) == (iid, m, "2026-12-12")
    assert (t["adres"], t["montaj"], t["durum"]) == ("Atakum, Samsun", 1, "BEKLIYOR")


def test_perakende_teslimatta_adres_zorunlu(repo):
    _, a, _ = katalog(repo)
    with pytest.raises(IsKuraliHatasi, match="adres"):
        satis.pesin_satis(
            repo, K, odeme_hesabi="NAKIT",
            satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}],
            teslimat=satis.TeslimatGirdisi(planlanan_tarih=date(2026, 12, 12)))
    assert repo.read(schema.ISLEMLER)[-1]["tip"] != "SATIS"  # hiçbir şey yazılmadı


def test_tek_atomik_yazim(repo, monkeypatch):
    """Satışın tüm satırları tek `uygula` çağrısında, sekme başına bir listeyle gider."""
    _, a, b = katalog(repo)
    cagrilar = []
    asil = repo.uygula
    monkeypatch.setattr(repo, "uygula", lambda e, g=(), **kw: (cagrilar.append((list(e), g)), asil(e, g, **kw)))
    satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", satirlar=[
        {"varyant_id": a, "adet": 1, "birim_fiyat": 1500},
        {"varyant_id": b, "adet": 1, "birim_fiyat": 650},
    ])
    assert cagrilar == [([schema.ISLEMLER, schema.ISLEM_SATIRLARI, schema.STOK_HAREKETLERI,
                          schema.KASA_HAREKETLERI, schema.LOG], [])]
