from datetime import date
from decimal import Decimal

import pytest

from core import schema
from services import (
    alis, ayarlar, cari, gider, iptal, odeme, rapor, satis, stok, tahsilat, taksit,
)
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, kasa, katalog, musteri, tedarikci

D = Decimal


def bakiyeler(repo):
    """Tüm türetilmiş değerlerin anlık görüntüsü."""
    return {
        "stok": {k: v for k, v in stok.stok_adetleri(repo).items() if v},
        "kasa": {k: v for k, v in kasa(repo).items() if v},
        "cari": {k: v for k, v in cari.bakiyeler(repo).items() if v},
    }


@pytest.fixture
def ortam(repo):
    _, a, b = katalog(repo, stoklar=(10, 5))
    return {"a": a, "b": b, "m": musteri(repo), "t": tedarikci(repo)}


def _iptal_sonrasi_ayni(repo, once, islem_id):
    ref = iptal.iptal_et(repo, K, islem_id, "Hatalı giriş")
    assert bakiyeler(repo) == once
    i = repo.find(schema.ISLEMLER, islem_id)
    assert (i["iptal"], i["iptal_ref"]) == (1, ref) and ref.startswith("IPT-")
    assert repo.read(schema.LOG)[-1]["eylem"] == "IPTAL"
    return ref


def test_pesin_satis_iptali_tum_bakiyeleri_sifirlar(repo, ortam):
    once = bakiyeler(repo)
    iid = satis.pesin_satis(repo, K, odeme_hesabi="POS", indirim=50, satirlar=[
        {"varyant_id": ortam["a"], "adet": 2, "birim_fiyat": 1500},
        {"varyant_id": ortam["b"], "adet": 1, "birim_fiyat": 650}])
    assert bakiyeler(repo) != once
    _iptal_sonrasi_ayni(repo, once, iid)
    ters = [h for h in repo.read(schema.STOK_HAREKETLERI) if h["islem_id"] == iid]
    assert sorted(h["miktar"] for h in ters) == [-2, -1, 1, 2]


def test_taksitli_satis_iptali_taksit_ve_teslimat_iptal(repo, ortam):
    once = bakiyeler(repo)
    iid = satis.taksitli_satis(
        repo, K, cari_id=ortam["m"], pesinat=500, pesinat_hesabi="NAKIT", taksit_sayisi=3,
        ilk_vade=date(2027, 1, 31), satirlar=[{"varyant_id": ortam["a"], "adet": 1, "birim_fiyat": 1500}],
        teslimat=satis.TeslimatGirdisi(planlanan_tarih=date(2026, 12, 20)))
    o = iptal.onizleme(repo, iid)
    assert (o.taksit, o.teslimat, o.uyarilar, o.engel) == (3, 1, [], None)
    _iptal_sonrasi_ayni(repo, once, iid)
    assert {t["durum"] for t in repo.read(schema.TAKSITLER)} == {"IPTAL"}
    assert repo.read(schema.TESLIMATLAR)[0]["durum"] == "IPTAL"
    assert taksit.filtrele(taksit.taksitler(repo), "TUMU") == []
    # cari ters kayıt: borç/alacak yer değiştirir, negatif değer yok
    ch = [h for h in repo.read(schema.CARI_HAREKETLERI) if h["islem_id"] == iid]
    assert sorted((h["borc"], h["alacak"]) for h in ch) == [(0, 500), (0, 1500), (500, 0), (1500, 0)]


def test_odemesi_alinmis_satis_uyarisi_ve_avans(repo, ortam):
    iid = satis.taksitli_satis(repo, K, cari_id=ortam["m"], taksit_sayisi=2,
                               ilk_vade=date(2026, 12, 1),
                               satirlar=[{"varyant_id": ortam["a"], "adet": 1, "birim_fiyat": 1000}])
    s = tahsilat.tahsilat(repo, K, cari_id=ortam["m"], tutar=300, odeme_hesabi="NAKIT")
    o = iptal.onizleme(repo, iid)
    assert len(o.uyarilar) == 1 and "300,00 ₺" in o.uyarilar[0] and s.islem_id in o.uyarilar[0]
    iptal.iptal_et(repo, K, iid, "Müşteri vazgeçti")
    assert cari.bakiye(repo, ortam["m"]) == D("-300.00")  # avans olarak kalır
    # para iade edildiyse tahsilat da iptal edilir → her şey sıfır
    iptal.iptal_et(repo, K, s.islem_id, "Para iade edildi")
    assert cari.bakiye(repo, ortam["m"]) == 0
    assert kasa(repo).get("NAKIT", 0) == 0
    t1 = taksit.taksitler(repo, cari_id=ortam["m"])[0]
    assert (t1.odenen, t1.durum) == (0, "IPTAL")


def test_tahsilat_iptali_taksitleri_geri_alir(repo, ortam):
    satis.taksitli_satis(repo, K, cari_id=ortam["m"], taksit_sayisi=3, ilk_vade=date(2026, 11, 1),
                         satirlar=[{"varyant_id": ortam["a"], "adet": 1, "birim_fiyat": 1500}])
    s1 = tahsilat.tahsilat(repo, K, cari_id=ortam["m"], tutar=600, odeme_hesabi="NAKIT")
    s2 = tahsilat.tahsilat(repo, K, cari_id=ortam["m"], tutar=300, odeme_hesabi="POS")
    once_s2 = [(t.odenen, t.durum) for t in taksit.taksitler(repo, cari_id=ortam["m"])]
    assert once_s2 == [(D("500.00"), "ODENDI"), (D("400.00"), "KISMI"), (0, "BEKLIYOR")]
    o = iptal.onizleme(repo, s1.islem_id)
    assert o.uyarilar == ["2 taksitin ödenen tutarı geri alınacak."]
    iptal.iptal_et(repo, K, s1.islem_id, "Yanlış müşteri")
    # s1'in 500 + 100'ü geri alınır, s2'nin 300'ü kalır (2. taksitte)
    assert [(t.odenen, t.durum) for t in taksit.taksitler(repo, cari_id=ortam["m"])] == [
        (0, "BEKLIYOR"), (D("300.00"), "KISMI"), (0, "BEKLIYOR")]
    assert taksit.taksitler(repo, cari_id=ortam["m"])[0].son_odeme_tarihi == ""
    assert kasa(repo) == {"NAKIT": 0, "POS": D("300")}
    # değişmez: odenen = Σ dağılım
    for t in taksit.taksitler(repo, cari_id=ortam["m"]):
        assert t.odenen == sum(D(str(d["tutar"])) for d in repo.read(schema.TAHSILAT_DAGITIMLARI)
                               if d["taksit_id"] == t.taksit_id)
    # yeni tahsilat yine en eskiden başlar
    tahsilat.tahsilat(repo, K, cari_id=ortam["m"], tutar=100, odeme_hesabi="NAKIT")
    assert taksit.taksitler(repo, cari_id=ortam["m"])[0].odenen == D("100.00")
    assert s2


@pytest.mark.parametrize("pesin", [True, False])
def test_alis_iptali(repo, ortam, pesin):
    once = bakiyeler(repo)
    iid = alis.alis(repo, K, cari_id=ortam["t"], pesin=pesin, odeme_hesabi="BANKA",
                    satirlar=[{"varyant_id": ortam["a"], "adet": 3, "birim_fiyat": 900}])
    assert any("alış fiyatı" in u for u in iptal.onizleme(repo, iid).uyarilar)
    _iptal_sonrasi_ayni(repo, once, iid)


def test_alis_iptali_eksi_stoga_dusurecekse_engellenir(repo, ortam):
    iid = alis.alis(repo, K, cari_id=ortam["t"], pesin=False,
                    satirlar=[{"varyant_id": ortam["b"], "adet": 3, "birim_fiyat": 400}])
    satis.pesin_satis(repo, K, odeme_hesabi="NAKIT",
                      satirlar=[{"varyant_id": ortam["b"], "adet": 7, "birim_fiyat": 650}])
    assert iptal.onizleme(repo, iid).engel
    once = bakiyeler(repo)
    with pytest.raises(IsKuraliHatasi, match="eksiye"):
        iptal.iptal_et(repo, K, iid, "x")
    assert bakiyeler(repo) == once and not repo.find(schema.ISLEMLER, iid)["iptal"]
    ayarlar.eksi_stok_izni_ayarla(repo, K, True)
    iptal.iptal_et(repo, K, iid, "x")
    assert stok.stok_adedi(repo, ortam["b"]) == -2


def test_odeme_gider_sayim_iptali(repo, ortam):
    once = bakiyeler(repo)
    i1 = odeme.odeme(repo, K, cari_id=ortam["t"], tutar=250, odeme_hesabi="NAKIT")
    i2 = gider.gider(repo, K, kategori="Kira", tutar=1000, odeme_hesabi="BANKA")
    i3 = stok.sayim_duzelt(repo, K, varyant_id=ortam["a"], sayilan=7, aciklama="Sayım")
    for iid in (i1, i2, i3):
        iptal.iptal_et(repo, K, iid, "Hatalı")
    assert bakiyeler(repo) == once


def test_tum_islemler_iptal_edilince_her_sey_sifir(repo, ortam):
    """Zorunlu test: iptal tüm bakiyeleri (stok, kasa, cari, taksit) eski haline getirir."""
    once = bakiyeler(repo)
    idler = [
        alis.alis(repo, K, cari_id=ortam["t"], pesin=False,
                  satirlar=[{"varyant_id": ortam["a"], "adet": 2, "birim_fiyat": 1000}]),
        satis.pesin_satis(repo, K, odeme_hesabi="NAKIT",
                          satirlar=[{"varyant_id": ortam["a"], "adet": 1, "birim_fiyat": 1500}]),
        satis.taksitli_satis(repo, K, cari_id=ortam["m"], taksit_sayisi=2, pesinat=100,
                             pesinat_hesabi="POS", ilk_vade=date(2026, 12, 1),
                             satirlar=[{"varyant_id": ortam["b"], "adet": 2, "birim_fiyat": 650}]),
    ]
    idler.append(tahsilat.tahsilat(repo, K, cari_id=ortam["m"], tutar=700,
                                   odeme_hesabi="BANKA").islem_id)
    idler.append(odeme.odeme(repo, K, cari_id=ortam["t"], tutar=500, odeme_hesabi="NAKIT"))
    idler.append(gider.gider(repo, K, kategori="Elektrik", tutar=80, odeme_hesabi="NAKIT"))
    for iid in reversed(idler):  # para iadeleri önce: tahsilat, sonra satış
        iptal.iptal_et(repo, K, iid, "Toplu test")
    assert bakiyeler(repo) == once
    assert all(t.odenen == 0 and t.durum == "IPTAL" for t in taksit.taksitler(repo))
    assert rapor.gunluk_ozet(repo).satis_sayisi == 0
    assert iptal.iptal_edilebilir_islemler(repo) == [
        i for i in iptal.iptal_edilebilir_islemler(repo) if i["tip"] == "STOK_DUZELTME"]


def test_iptal_kurallari(repo, ortam):
    iid = gider.gider(repo, K, kategori="Kira", tutar=10, odeme_hesabi="NAKIT")
    with pytest.raises(IsKuraliHatasi, match="sebebi"):
        iptal.iptal_et(repo, K, iid, " ")
    iptal.iptal_et(repo, K, iid, "x")
    with pytest.raises(IsKuraliHatasi, match="zaten iptal"):
        iptal.iptal_et(repo, K, iid, "x")
    with pytest.raises(IsKuraliHatasi, match="bulunamadı"):
        iptal.iptal_et(repo, K, "YOK", "x")
    assert iid not in [i["islem_id"] for i in iptal.iptal_edilebilir_islemler(repo)]


def test_yarida_kalan_iptal_tekrar_calisinca_cift_ters_kayit_yok(repo, ortam, monkeypatch):
    satis.taksitli_satis(repo, K, cari_id=ortam["m"], taksit_sayisi=2, ilk_vade=date(2026, 11, 1),
                         satirlar=[{"varyant_id": ortam["a"], "adet": 1, "birim_fiyat": 1000}])
    once = bakiyeler(repo)
    s = tahsilat.tahsilat(repo, K, cari_id=ortam["m"], tutar=700, odeme_hesabi="NAKIT")
    asil = repo.update

    def bozuk(sekme, kid, degisiklik):
        if sekme == schema.ISLEMLER:
            raise RuntimeError("bağlantı koptu")
        return asil(sekme, kid, degisiklik)

    monkeypatch.setattr(repo, "update", bozuk)
    with pytest.raises(RuntimeError):
        iptal.iptal_et(repo, K, s.islem_id, "x")
    monkeypatch.setattr(repo, "update", asil)
    iptal.iptal_et(repo, K, s.islem_id, "x")  # tekrar
    assert bakiyeler(repo) == once
    assert all(t.odenen == 0 for t in taksit.taksitler(repo, cari_id=ortam["m"]))
