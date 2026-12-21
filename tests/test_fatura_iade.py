"""Fatura iade: satış iadesi (stok +, müşterinin borcu azalır) ve alış iadesi
(stok −, tedarikçiye borcumuz azalır). Kasa hareketi yazılmaz; iptal hepsini geri alır."""
from datetime import date
from decimal import Decimal

import pytest

from core import schema
from services import alis, cari, dokum, fatura_iade, fis_pdf, iptal, rapor, satis, stok
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, kasa, katalog, musteri, tedarikci


def test_satis_iadesi_stoga_girer_musteri_borcu_azalir(repo):
    _, a, b = katalog(repo)
    m = musteri(repo)
    satis.acik_hesap_satis(repo, K, cari_id=m, vade=date(2027, 1, 1), satirlar=[
        {"varyant_id": a, "adet": 2, "birim_fiyat": 1500}])
    assert stok.stok_adedi(repo, a) == 3 and cari.bakiye(repo, m) == 3000
    iid = fatura_iade.satis_iade(repo, K, cari_id=m, aciklama="çizik", satirlar=[
        {"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    assert iid.startswith("SIA-")
    assert stok.stok_adedi(repo, a) == 4
    assert cari.bakiye(repo, m) == 1500
    assert kasa(repo) == {}
    i = repo.find(schema.ISLEMLER, iid)
    assert (i["tip"], i["toplam"], i["odeme_hesabi"], i["aciklama"]) == \
        ("SATIS_IADE", 1500, "YOK", "çizik")
    [sat] = [s for s in repo.read(schema.ISLEM_SATIRLARI) if s["islem_id"] == iid]
    assert sat["birim_maliyet"] == 1000          # kârdan düşmek için alış fiyatı
    # Rapor: satış ve maliyet iadeyle azalır
    o = rapor.donem_ozeti(repo, date(2000, 1, 1), date(2100, 1, 1))
    assert (o.satis, o.maliyet, o.brut_kar) == (Decimal("1500"), Decimal("1000"), Decimal("500"))
    [c] = rapor.en_cok_satanlar(repo)
    assert c.adet == 1
    # İptal: stok ve bakiye geri döner
    iptal.iptal_et(repo, K, iid, "")
    assert stok.stok_adedi(repo, a) == 3 and cari.bakiye(repo, m) == 3000


def test_alis_iadesi_stoktan_duser_tedarikci_borcu_azalir(repo):
    _, a, _ = katalog(repo)
    t = tedarikci(repo)
    alis.alis(repo, K, cari_id=t, pesin=False,
              satirlar=[{"varyant_id": a, "adet": 3, "birim_fiyat": 1000}])
    assert cari.bakiye(repo, t) == -3000 and stok.stok_adedi(repo, a) == 8
    iid = fatura_iade.alis_iade(repo, K, cari_id=t, satirlar=[
        {"varyant_id": a, "adet": 2, "birim_fiyat": 900}])
    assert iid.startswith("AIA-")
    assert stok.stok_adedi(repo, a) == 6
    assert cari.bakiye(repo, t) == -1200
    assert kasa(repo) == {}
    assert repo.find(schema.VARYANTLAR, a)["alis_fiyat"] == 1000   # alış fiyatı değişmez
    iptal.iptal_et(repo, K, iid, "")
    assert stok.stok_adedi(repo, a) == 8 and cari.bakiye(repo, t) == -3000


def test_alis_iadesinde_stok_yetmezse_engellenir(repo):
    _, a, _ = katalog(repo)   # A stokta 5
    t = tedarikci(repo)
    with pytest.raises(IsKuraliHatasi, match="Yetersiz stok"):
        fatura_iade.alis_iade(repo, K, cari_id=t, satirlar=[
            {"varyant_id": a, "adet": 6, "birim_fiyat": 1000}])
    assert fatura_iade.alis_iade(repo, K, cari_id=t, eksi_stok_izni=True, satirlar=[
        {"varyant_id": a, "adet": 6, "birim_fiyat": 1000}])
    assert stok.stok_adedi(repo, a) == -1


def test_iade_cari_tipi_ve_zorunluluk(repo):
    _, a, _ = katalog(repo)
    m, t = musteri(repo), tedarikci(repo)
    s = [{"varyant_id": a, "adet": 1, "birim_fiyat": 100}]
    with pytest.raises(IsKuraliHatasi, match="zorunlu"):
        fatura_iade.satis_iade(repo, K, cari_id="", satirlar=s)
    with pytest.raises(IsKuraliHatasi, match="müşteri tipindeki"):
        fatura_iade.satis_iade(repo, K, cari_id=t, satirlar=s)
    with pytest.raises(IsKuraliHatasi, match="tedarikçi tipindeki"):
        fatura_iade.alis_iade(repo, K, cari_id=m, satirlar=s)


def test_iade_ekstrede_fiste_ve_stok_ekstresinde(repo):
    _, a, _ = katalog(repo)
    m = musteri(repo)
    satis.acik_hesap_satis(repo, K, cari_id=m, vade=date(2027, 1, 1), satirlar=[
        {"varyant_id": a, "adet": 2, "birim_fiyat": 1500}])
    iid = fatura_iade.satis_iade(repo, K, cari_id=m, satirlar=[
        {"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    h = dokum.hesap_hareketleri(repo, m)
    son = h.satirlar[-1]
    assert (son.islem, son.sol, son.sag, son.kalan) == \
        ("Satış iadesi", 0, Decimal("1500"), Decimal("1500"))
    d, i = dokum.islem_ozeti(repo, m, iid)
    assert dokum.fis_basligi(i) == "Satış iade fişi"
    assert fis_pdf.fis_pdf(d, i)[:4] == b"%PDF"
    _, liste = dokum.alisverisler(repo, m)
    assert iid in [x.islem_id for x in liste]
    e = stok.urun_ekstresi(repo, a)
    assert any(s.islem == "Satış iadesi" and s.giren == 1 for s in e.satirlar)
