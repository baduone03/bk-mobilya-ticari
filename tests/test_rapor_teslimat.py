from datetime import date, datetime
from decimal import Decimal

import pytest

from core import schema
from services import alis, gider, odeme, rapor, satis, tahsilat, teslimat
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, katalog, musteri, tedarikci
from utils.tarih import TZ

D = Decimal


def z(gun, saat=10):
    return datetime(2026, 12, gun, saat, 0, tzinfo=TZ)


@pytest.fixture
def hareketli(repo):
    """3 güne yayılmış alış/satış/tahsilat/ödeme/gider."""
    _, a, _ = katalog(repo, stoklar=(10, 0))
    m = musteri(repo)
    t = tedarikci(repo)
    satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", zaman=z(7),
                      satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    satis.taksitli_satis(repo, K, cari_id=m, taksit_sayisi=2, ilk_vade=date(2027, 1, 8),
                         pesinat=500, pesinat_hesabi="POS", zaman=z(8),
                         satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    alis.alis(repo, K, cari_id=t, pesin=True, odeme_hesabi="BANKA", zaman=z(8),
              satirlar=[{"varyant_id": a, "adet": 2, "birim_fiyat": 1000}])
    tahsilat.tahsilat(repo, K, cari_id=m, tutar=300, odeme_hesabi="NAKIT", zaman=z(9, 9))
    satis.pesin_satis(repo, K, odeme_hesabi="BANKA", indirim=100, zaman=z(9, 11),
                      satirlar=[{"varyant_id": a, "adet": 2, "birim_fiyat": 1500}])
    gider.gider(repo, K, kategori="Elektrik", tutar=200, odeme_hesabi="NAKIT", zaman=z(9, 12))
    odeme.odeme(repo, K, cari_id=t, tutar=50, odeme_hesabi="NAKIT", zaman=z(9, 13))
    return {"a": a, "m": m, "t": t}


def test_kasa_bakiyeleri(repo, hareketli):
    assert rapor.kasa_bakiyeleri(repo) == {
        "NAKIT": D("1550.00"), "BANKA": D("900.00"), "POS": D("500.00")}
    assert rapor.kasa_bakiyeleri(repo, tarihe_kadar=date(2026, 12, 8)) == {
        "NAKIT": D("1500.00"), "BANKA": D("-2000.00"), "POS": D("500.00")}


def test_bos_kasa_uc_hesap_doner(repo):
    assert rapor.kasa_bakiyeleri(repo) == {"NAKIT": 0, "BANKA": 0, "POS": 0}


def test_kasa_dokumu_devir_ve_yuruyen_bakiye(repo, hareketli):
    d = rapor.kasa_dokumu(repo, hesap="NAKIT", baslangic=date(2026, 12, 9),
                          bitis=date(2026, 12, 9))
    assert d.devir == D("1500.00")
    assert [(h.tutar, h.bakiye, h.islem_tipi) for h in d.hareketler] == [
        (D("300.00"), D("1800.00"), "Tahsilat"),
        (D("-200.00"), D("1600.00"), "Gider"),
        (D("-50.00"), D("1550.00"), "Ödeme"),
    ]
    assert (d.giris, d.cikis, d.net, d.kapanis) == (D("300.00"), D("-250.00"), D("50.00"), D("1550.00"))
    assert d.hareketler[0].cari_ad == "Ayşe Yılmaz"
    tum = rapor.kasa_dokumu(repo)
    assert tum.devir == 0 and tum.hareketler[0].bakiye is None and len(tum.hareketler) == 7
    with pytest.raises(IsKuraliHatasi):
        rapor.kasa_dokumu(repo, baslangic=date(2026, 12, 9), bitis=date(2026, 12, 1))


def test_gun_sonu(repo, hareketli):
    gs = rapor.gun_sonu(repo, date(2026, 12, 9))
    h = {x.hesap: x for x in gs.hesaplar}
    assert (h["NAKIT"].acilis, h["NAKIT"].giris, h["NAKIT"].cikis, h["NAKIT"].kapanis) == (
        D("1500.00"), D("300.00"), D("-250.00"), D("1550.00"))
    assert (h["BANKA"].acilis, h["BANKA"].giris, h["BANKA"].kapanis) == (
        D("-2000.00"), D("2900.00"), D("900.00"))
    assert (h["POS"].giris, h["POS"].cikis, h["POS"].kapanis) == (0, 0, D("500.00"))
    assert gs.tip_bazinda == {"Tahsilat": D("300.00"), "Satış": D("2900.00"),
                              "Gider": D("-200.00"), "Ödeme": D("-50.00")}
    assert gs.toplam_kapanis == sum(rapor.kasa_bakiyeleri(repo).values())


def test_gunluk_ozet_iptal_haric(repo, hareketli):
    o = rapor.gunluk_ozet(repo, date(2026, 12, 9))
    assert (o.satis_sayisi, o.satis_toplami) == (1, D("2900.00"))
    assert (o.tahsilat_sayisi, o.tahsilat_toplami) == (1, D("300.00"))
    o8 = rapor.gunluk_ozet(repo, date(2026, 12, 8))
    assert (o8.satis_sayisi, o8.satis_toplami) == (1, D("1500.00"))  # taksitli satış da dahil
    sat = [i for i in repo.read(schema.ISLEMLER) if i["tip"] == "SATIS"][-1]
    repo.update(schema.ISLEMLER, sat["islem_id"], {"iptal": 1})
    assert rapor.gunluk_ozet(repo, date(2026, 12, 9)).satis_sayisi == 0


# --- Teslimat ---------------------------------------------------------------------
@pytest.fixture
def teslimatli(repo):
    _, a, _ = katalog(repo, stoklar=(10, 0))
    m = musteri(repo)
    ids = []
    for gun, montaj in [(20, False), (5, True), (12, False), (15, True)]:
        satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", cari_id=m,
                          satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}],
                          teslimat=satis.TeslimatGirdisi(planlanan_tarih=date(2026, 12, gun),
                                                         montaj=montaj))
        ids.append(repo.read(schema.TESLIMATLAR)[-1]["teslimat_id"])
    return ids


def test_teslimat_listesi_tarih_sirali(repo, teslimatli):
    liste = teslimat.bekleyenler(repo)
    assert [t.planlanan_tarih.day for t in liste] == [5, 12, 15, 20]
    assert liste[0].montaj and liste[0].cari_ad == "Ayşe Yılmaz" and liste[0].adres
    assert liste[0].gecikmis(date(2026, 12, 9)) and not liste[1].gecikmis(date(2026, 12, 9))


def test_bu_haftaki_teslimatlar_gecikenler_dahil(repo, teslimatli):
    hafta = teslimat.bu_haftaki_teslimatlar(repo, date(2026, 12, 9))
    assert [t.planlanan_tarih.day for t in hafta] == [5, 12, 15]


def test_teslim_edildi(repo, teslimatli):
    tid = teslimatli[1]
    teslimat.teslim_edildi(repo, K, tid)
    assert repo.find(schema.TESLIMATLAR, tid)["durum"] == "TESLIM_EDILDI"
    assert tid not in [t.teslimat_id for t in teslimat.bekleyenler(repo)]
    log = repo.read(schema.LOG)[-1]
    assert (log["eylem"], log["kayit_id"]) == ("TESLIM_EDILDI", tid)
    assert "Atakum" not in log["detay"]  # adres log'a yazılmaz
    with pytest.raises(IsKuraliHatasi, match="zaten"):
        teslimat.teslim_edildi(repo, K, tid)
    with pytest.raises(IsKuraliHatasi, match="bulunamadı"):
        teslimat.teslim_edildi(repo, K, "TSL-YOK")
    assert len(teslimat.teslimatlar(repo)) == 4
