from datetime import date
from decimal import Decimal

import pytest

from core import schema
from services import cari, odeme, satis, tahsilat, taksit
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, kasa, katalog, musteri, tedarikci

D = Decimal


def _durumlar(repo, cari_id):
    return [(t.sira, t.odenen, t.durum) for t in taksit.taksitler(repo, cari_id=cari_id)]


@pytest.fixture
def borclu(repo):
    """Ayşe: 3 × 500 taksit (31.10, 30.11, 31.12.2026)."""
    _, a, _ = katalog(repo)
    m = musteri(repo)
    satis.taksitli_satis(repo, K, cari_id=m, taksit_sayisi=3, ilk_vade=date(2026, 10, 31),
                         satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    return m


def test_en_eski_taksitten_dagitim(repo, borclu):
    sonuc = tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=700, odeme_hesabi="NAKIT")
    assert _durumlar(repo, borclu) == [
        (1, D("500.00"), "ODENDI"), (2, D("200.00"), "KISMI"), (3, D("0.00"), "BEKLIYOR")]
    assert kasa(repo) == {"NAKIT": D("700")}
    assert cari.bakiye(repo, borclu) == D("800.00")
    assert sonuc.dagitim.dagitilmayan == 0
    t1 = taksit.taksitler(repo, cari_id=borclu)[0]
    assert t1.son_odeme_tarihi != ""
    # ikinci tahsilat kısmi olandan devam eder
    tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=350, odeme_hesabi="BANKA")
    assert _durumlar(repo, borclu) == [
        (1, D("500.00"), "ODENDI"), (2, D("500.00"), "ODENDI"), (3, D("50.00"), "KISMI")]


def test_belirli_taksit_secimi_once_ona_uygulanir(repo, borclu):
    t3 = taksit.taksitler(repo, cari_id=borclu)[2]
    tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=600, odeme_hesabi="POS",
                      taksit_id=t3.taksit_id)
    # 500 seçilene, artan 100 en eskiye
    assert _durumlar(repo, borclu) == [
        (1, D("100.00"), "KISMI"), (2, D("0.00"), "BEKLIYOR"), (3, D("500.00"), "ODENDI")]


def test_fazla_tahsilat_avans_olarak_kalir(repo, borclu):
    sonuc = tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=1600, odeme_hesabi="NAKIT")
    assert sonuc.dagitim.dagitilmayan == D("100.00")
    assert all(d == "ODENDI" for _, _, d in _durumlar(repo, borclu))
    assert cari.bakiye(repo, borclu) == D("-100.00")
    assert "100,00 ₺ fazla ödeme" in repo.read(schema.LOG)[-1]["detay"]


def test_taksiti_olmayan_musteriden_tahsilat(repo):
    m = musteri(repo)
    sonuc = tahsilat.tahsilat(repo, K, cari_id=m, tutar=250, odeme_hesabi="NAKIT")
    assert sonuc.dagitim.uygulamalar == [] and sonuc.dagitim.dagitilmayan == D("250.00")
    assert cari.bakiye(repo, m) == D("-250.00")


def test_dagitim_sekmesine_yazilir(repo, borclu):
    ts = taksit.taksitler(repo, cari_id=borclu)
    s1 = tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=650, odeme_hesabi="NAKIT")
    s2 = tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=100, odeme_hesabi="POS")
    d1 = tahsilat.dagitimlar(repo, s1.islem_id)
    assert [(d["taksit_id"], d["tutar"]) for d in d1] == [
        (ts[0].taksit_id, 500), (ts[1].taksit_id, 150)]
    assert all(d["dagitim_id"].startswith("DGT-") for d in d1)
    assert [(d["taksit_id"], d["tutar"]) for d in tahsilat.dagitimlar(repo, s2.islem_id)] == [
        (ts[1].taksit_id, 100)]
    # her taksitin ödeneni = dağılım satırlarının toplamı
    for t in taksit.taksitler(repo, cari_id=borclu):
        toplam = sum(D(str(d["tutar"])) for d in repo.read(schema.TAHSILAT_DAGITIMLARI)
                     if d["taksit_id"] == t.taksit_id)
        assert toplam == t.odenen
    # log'da insan okuyacağı özet var, makine kodu yok
    detay = repo.read(schema.LOG)[-1]["detay"]
    assert detay == "100,00 ₺ (POS), 1 taksite dağıtıldı" and "TKS-" not in detay


def test_avans_tahsilatinda_dagitim_satiri_yok(repo):
    m = musteri(repo)
    s = tahsilat.tahsilat(repo, K, cari_id=m, tutar=250, odeme_hesabi="NAKIT")
    assert tahsilat.dagitimlar(repo, s.islem_id) == []


def test_onizleme_yazmaz(repo, borclu):
    once = len(repo.read(schema.KASA_HAREKETLERI))
    d = tahsilat.onizleme(repo, borclu, 700)
    assert [u.tutar for u in d.uygulamalar] == [D("500.00"), D("200.00")]
    assert [u.yeni_durum for u in d.uygulamalar] == ["ODENDI", "KISMI"]
    assert len(repo.read(schema.KASA_HAREKETLERI)) == once


def test_iptal_ve_odenmis_taksitler_atlanir(repo, borclu):
    t1 = taksit.taksitler(repo, cari_id=borclu)[0]
    repo.update(schema.TAKSITLER, t1.taksit_id, {"durum": "IPTAL"})
    tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=100, odeme_hesabi="NAKIT")
    assert _durumlar(repo, borclu)[1] == (2, D("100.00"), "KISMI")
    with pytest.raises(IsKuraliHatasi, match="açık bir taksit değil"):
        tahsilat.tahsilat(repo, K, cari_id=borclu, tutar=1, odeme_hesabi="NAKIT",
                          taksit_id=t1.taksit_id)


@pytest.mark.parametrize("kw,mesaj", [
    ({"cari_id": ""}, "Müşteri seçin"),
    ({"cari_id": schema.PERAKENDE_CARI_ID}, "tahsilat girilemez"),
    ({"tutar": 0}, "Tutar"),
    ({"odeme_hesabi": "YOK"}, "Ödeme hesabı"),
    ({"taksit_id": "TKS-YOK"}, "açık bir taksit değil"),
])
def test_tahsilat_dogrulamalari(repo, borclu, kw, mesaj):
    args = {"cari_id": borclu, "tutar": 100, "odeme_hesabi": "NAKIT", **kw}
    with pytest.raises(IsKuraliHatasi, match=mesaj):
        tahsilat.tahsilat(repo, K, **args)
    assert kasa(repo) == {}


def test_tedarikciden_tahsilat_olmaz(repo):
    with pytest.raises(IsKuraliHatasi, match="Ödeme"):
        tahsilat.tahsilat(repo, K, cari_id=tedarikci(repo), tutar=1, odeme_hesabi="NAKIT")


# --- ÖDEME -------------------------------------------------------------------------
def test_tedarikciye_odeme(repo):
    from services import alis
    _, a, _ = katalog(repo)
    t = tedarikci(repo)
    alis.alis(repo, K, cari_id=t, pesin=False,
              satirlar=[{"varyant_id": a, "adet": 2, "birim_fiyat": 1000}])
    assert cari.bakiye(repo, t) == D("-2000.00")
    iid = odeme.odeme(repo, K, cari_id=t, tutar=1250.5, odeme_hesabi="BANKA")
    assert kasa(repo) == {"BANKA": D("-1250.5")}
    assert cari.bakiye(repo, t) == D("-749.50")
    i = repo.find(schema.ISLEMLER, iid)
    assert (i["tip"], i["toplam"], i["odeme_hesabi"]) == ("ODEME", 1250.5, "BANKA")
    assert repo.read(schema.LOG)[-1]["eylem"] == "ODEME"


@pytest.mark.parametrize("kw,mesaj", [
    ({"cari_id": ""}, "Tedarikçi seçin"),
    ({"cari_id": "YOK"}, "bulunamadı"),
    ({"tutar": -1}, "Tutar"),
    ({"odeme_hesabi": ""}, "Ödeme hesabı"),
])
def test_odeme_dogrulamalari(repo, kw, mesaj):
    args = {"cari_id": tedarikci(repo), "tutar": 100, "odeme_hesabi": "NAKIT", **kw}
    with pytest.raises(IsKuraliHatasi, match=mesaj):
        odeme.odeme(repo, K, **args)
    assert kasa(repo) == {}


def test_musteriye_odeme_yapilmaz(repo):
    with pytest.raises(IsKuraliHatasi, match="Tahsilat"):
        odeme.odeme(repo, K, cari_id=musteri(repo), tutar=1, odeme_hesabi="NAKIT")
