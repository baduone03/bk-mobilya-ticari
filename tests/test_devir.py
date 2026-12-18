"""DEVİR: programdan önceki cari bakiyelerinin aktarılması (+ taksit planı, tahsilat, iptal)."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from core import schema
from services import cari, devir, iptal, rapor, tahsilat, taksit
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, eski_perakende, kasa, musteri, tedarikci
from utils.tarih import bugun

D = Decimal


def _hareketler(repo, sekme, iid):
    return [h for h in repo.read(sekme) if h["islem_id"] == iid]


def test_musteri_borc_devri_yalniz_cari_hareketi(repo):
    m = musteri(repo)
    iid = devir.devir(repo, K, cari_id=m, tutar="12500", bize_borclu=True,
                      tarih=date(2026, 11, 30))
    assert iid.startswith("DVR-")
    i = repo.find(schema.ISLEMLER, iid)
    assert (i["tip"], i["toplam"], i["odeme_hesabi"]) == ("DEVIR", D("12500"), "YOK")
    assert i["tarih"] == "2026-11-30 00:00:00"
    assert cari.bakiye(repo, m) == D("12500")
    assert not _hareketler(repo, schema.KASA_HAREKETLERI, iid)
    assert not _hareketler(repo, schema.STOK_HAREKETLERI, iid)
    assert not _hareketler(repo, schema.TAKSITLER, iid)
    assert kasa(repo) == {}
    # Satış / kâr raporlarına girmez
    assert rapor.gunluk_ozet(repo, date(2026, 11, 30)).satis_toplami == 0
    assert repo.read(schema.LOG)[-1]["eylem"] == "DEVIR"


@pytest.mark.parametrize("tip,bize_borclu,beklenen", [
    ("MUSTERI", False, D("-300")),     # müşteri avansı
    ("TEDARIKCI", False, D("-8000")),  # tedarikçiye borcumuz
    ("TEDARIKCI", True, D("500")),     # tedarikçide avansımız
])
def test_dort_yon(repo, tip, bize_borclu, beklenen):
    c = musteri(repo) if tip == "MUSTERI" else tedarikci(repo)
    devir.devir(repo, K, cari_id=c, tutar=abs(beklenen), bize_borclu=bize_borclu)
    assert cari.bakiye(repo, c) == beklenen


def test_tedarikci_borc_devri_cari_toplamlarinda_dogru_yerde(repo):
    m, t = musteri(repo), tedarikci(repo)
    devir.devir(repo, K, cari_id=t, tutar=8000, bize_borclu=False)
    devir.devir(repo, K, cari_id=m, tutar=110, bize_borclu=False)
    oz = cari.bakiye_ozeti(cari.cari_listesi(repo))
    assert oz.tedarikci_borcumuz == D("8000")
    assert oz.musteri_avanslari == D("110")


def test_taksitli_devir_gecmis_vadeler_geciken_olur(repo):
    m = musteri(repo)
    ilk = bugun() - timedelta(days=70)
    iid = devir.devir(repo, K, cari_id=m, tutar="1000", bize_borclu=True,
                      taksit_sayisi=3, ilk_vade=ilk)
    ts = [t for t in taksit.taksitler(repo, cari_id=m) if t.islem_id == iid]
    assert [t.tutar for t in ts] == [D("333.33"), D("333.33"), D("333.34")]
    assert [t.vade for t in ts] == [ilk, taksit.ay_ekle(ilk, 1), taksit.ay_ekle(ilk, 2)]
    assert len(taksit.filtrele(ts, "GECIKEN")) >= 2


def test_tahsilat_devir_taksitlerine_dagitilir_ve_iptal_eder(repo):
    m = musteri(repo)
    iid = devir.devir(repo, K, cari_id=m, tutar=900, bize_borclu=True,
                      taksit_sayisi=3, ilk_vade=bugun() - timedelta(days=40))
    tahsilat.tahsilat(repo, K, cari_id=m, tutar=400, odeme_hesabi="NAKIT")
    ts = [t for t in taksit.taksitler(repo, cari_id=m) if t.islem_id == iid]
    assert [(t.odenen, t.durum) for t in ts] == [
        (D("300"), "ODENDI"), (D("100"), "KISMI"), (D("0"), "BEKLIYOR")]
    assert cari.bakiye(repo, m) == D("500")

    o = iptal.onizleme(repo, iid)
    assert any("ödeme alınmış" in u for u in o.uyarilar)
    iptal.iptal_et(repo, K, iid, "Yanlış tutar")
    assert all(t["durum"] == "IPTAL" for t in _hareketler(repo, schema.TAKSITLER, iid))
    # Devir geri alındı; alınan 400 TL müşterinin avansı olarak kalır
    assert cari.bakiye(repo, m) == D("-400")
    assert kasa(repo) == {"NAKIT": D("400")}


def test_iptal_bakiyeyi_sifirlar(repo):
    t = tedarikci(repo)
    iid = devir.devir(repo, K, cari_id=t, tutar=2500, bize_borclu=False)
    iptal.iptal_et(repo, K, iid, "Test")
    assert cari.bakiye(repo, t) == 0
    assert repo.find(schema.ISLEMLER, iid)["iptal"] == 1


def test_ayni_kimlikle_tekrar_kopya_olusturmaz(repo):
    m = musteri(repo)
    kimlik = "DVR-20261210-0000ABCD"
    a = devir.devir(repo, K, cari_id=m, tutar=100, bize_borclu=True, islem_id=kimlik)
    b = devir.devir(repo, K, cari_id=m, tutar=100, bize_borclu=True, islem_id=kimlik)
    assert a == b == kimlik
    assert cari.bakiye(repo, m) == D("100")
    assert len(devir.onceki_devirler(repo, m)) == 1


@pytest.mark.parametrize("kwargs,mesaj", [
    ({"tutar": 0}, "Devir tutarı"),
    ({"tarih": bugun() + timedelta(days=1)}, "ileri"),
    ({"taksit_sayisi": 2, "ilk_vade": None}, "İlk vade"),
    ({"taksit_sayisi": 2, "ilk_vade": bugun(), "bize_borclu": False}, "yalnızca bize borçlu"),
])
def test_dogrulamalar(repo, kwargs, mesaj):
    m = musteri(repo)
    girdi = {"cari_id": m, "tutar": 100, "bize_borclu": True, **kwargs}
    with pytest.raises(IsKuraliHatasi, match=mesaj):
        devir.devir(repo, K, **girdi)
    assert not devir.onceki_devirler(repo, m)


def test_tedarikciye_taksit_acilamaz_ve_perakende_reddedilir(repo):
    t = tedarikci(repo)
    with pytest.raises(IsKuraliHatasi, match="yalnızca bize borçlu müşteri"):
        devir.devir(repo, K, cari_id=t, tutar=100, bize_borclu=True,
                    taksit_sayisi=2, ilk_vade=bugun())
    eski_perakende(repo)
    with pytest.raises(IsKuraliHatasi, match="Perakende"):
        devir.devir(repo, K, cari_id=schema.PERAKENDE_CARI_ID, tutar=100, bize_borclu=True)
