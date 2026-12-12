"""Tahsilatta "Cariye aktar": müşterinin parası kasaya girmeden başka bir cariye gider.

Örnek: Suat'ın ödemesi doğrudan tedarikçi Anka Metal'e yapıldı.
- Kasa değişmez.
- Suat'ın borcu azalır, taksitlerine en eski vadeden dağıtılır.
- Anka Metal'e borcumuz azalır (cari borç + tutar).
- Tek işlemdir; iptal edilince iki taraf birlikte geri alınır.
"""
from datetime import date
from decimal import Decimal

import pytest

from core import schema
from services import cari, devir, dokum, iptal, tahsilat, taksit
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, kasa, musteri, tedarikci


@pytest.fixture
def durum(repo):
    suat = musteri(repo, ad="Suat", tel="05320000001")
    anka = tedarikci(repo, ad="Anka Metal")
    devir.devir(repo, K, cari_id=suat, tutar="6000", bize_borclu=True,
                taksit_sayisi=3, ilk_vade=date(2026, 11, 1))
    devir.devir(repo, K, cari_id=anka, tutar="5000", bize_borclu=False)  # tedarikçiye borcumuz
    return suat, anka


def test_aktarim_bakiyeleri_ve_taksitleri_gunceller_kasaya_dokunmaz(repo, durum):
    suat, anka = durum
    kasa_once = kasa(repo)
    s = tahsilat.tahsilat(repo, K, cari_id=suat, tutar="3000", odeme_hesabi="CARI",
                          hedef_cari_id=anka)
    assert cari.bakiye(repo, suat) == Decimal("3000")         # 6000 − 3000
    assert cari.bakiye(repo, anka) == Decimal("-2000")        # borcumuz 5000 → 2000
    assert kasa(repo) == kasa_once                            # kasa değişmez
    assert not [h for h in repo.read(schema.KASA_HAREKETLERI) if h["islem_id"] == s.islem_id]
    assert s.taksit_sayisi == 2                               # 2000 + 1000
    kalan = [t.kalan for t in taksit.acik_taksitler(repo, suat)]
    assert kalan == [Decimal("1000"), Decimal("2000")]
    i = repo.find(schema.ISLEMLER, s.islem_id)
    assert i["tip"] == "TAHSILAT" and i["odeme_hesabi"] == "CARI" and i["cari_id"] == suat
    assert tahsilat.aktarim_hedefi(repo, i)["cari_id"] == anka
    assert "Anka Metal" in repo.read(schema.LOG)[-1]["detay"]


def test_aktarim_iptali_iki_tarafi_da_geri_alir(repo, durum):
    suat, anka = durum
    s = tahsilat.tahsilat(repo, K, cari_id=suat, tutar="3000", odeme_hesabi="CARI",
                          hedef_cari_id=anka)
    iptal.iptal_et(repo, K, s.islem_id, "Yanlış cari")
    assert cari.bakiye(repo, suat) == Decimal("6000")
    assert cari.bakiye(repo, anka) == Decimal("-5000")
    assert sum((t.kalan for t in taksit.acik_taksitler(repo, suat)), Decimal(0)) == Decimal("6000")


def test_aktarim_ayni_kimlikle_tekrar_yazilmaz(repo, durum):
    suat, anka = durum
    kimlik = "THS-20261212-TEKRAR"
    tahsilat.tahsilat(repo, K, cari_id=suat, tutar="1000", odeme_hesabi="CARI",
                      hedef_cari_id=anka, islem_id=kimlik)
    ikinci = tahsilat.tahsilat(repo, K, cari_id=suat, tutar="1000", odeme_hesabi="CARI",
                               hedef_cari_id=anka, islem_id=kimlik)
    assert ikinci.zaten_kayitli
    assert cari.bakiye(repo, anka) == Decimal("-4000")


def test_aktarim_hatalari(repo, durum):
    suat, anka = durum
    with pytest.raises(IsKuraliHatasi, match="aktarıldığı cariyi seçin"):
        tahsilat.tahsilat(repo, K, cari_id=suat, tutar="100", odeme_hesabi="CARI")
    with pytest.raises(IsKuraliHatasi, match="aynı cariye"):
        tahsilat.tahsilat(repo, K, cari_id=suat, tutar="100", odeme_hesabi="CARI",
                          hedef_cari_id=suat)
    with pytest.raises(IsKuraliHatasi, match="Perakende"):
        tahsilat.tahsilat(repo, K, cari_id=suat, tutar="100", odeme_hesabi="CARI",
                          hedef_cari_id=schema.PERAKENDE_CARI_ID)
    with pytest.raises(IsKuraliHatasi, match="bulunamadı"):
        tahsilat.tahsilat(repo, K, cari_id=suat, tutar="100", odeme_hesabi="CARI",
                          hedef_cari_id="YOK")
    assert cari.bakiye(repo, anka) == Decimal("-5000")       # hiçbiri yazılmadı


def test_aktarim_iki_carinin_dokumunde_gorunur(repo, durum):
    suat, anka = durum
    tahsilat.tahsilat(repo, K, cari_id=suat, tutar="3000", odeme_hesabi="CARI",
                      hedef_cari_id=anka)
    ds = dokum.cari_dokumu(repo, suat)
    son = ds.islemler[-1]
    assert son.tip_ad == "Tahsilat" and "Anka Metal" in son.odeme_sekli
    assert son.alacak == Decimal("3000") and son.borc == 0
    assert ds.son_bakiye == Decimal("3000")

    da = dokum.cari_dokumu(repo, anka)
    gelen = da.islemler[-1]
    assert gelen.tip_ad == "Cariden aktarım" and "Suat" in gelen.odeme_sekli
    assert gelen.borc == Decimal("3000") and gelen.alacak == 0
    assert gelen.dagitim == []                                # Suat'ın taksitleri burada yazmaz
    assert da.son_bakiye == Decimal("-2000")
    assert "Cariden aktarım" in dokum.dokum_html(da)
    # Hesap ekstresi de cari hareketlerinden gelir
    e = cari.ekstre(repo, anka)
    assert e.son_bakiye == Decimal("-2000")
    assert any("Suat" in s.aciklama for s in e.satirlar)
