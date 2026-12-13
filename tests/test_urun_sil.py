"""Ürün silme: listelerden kalkar, kayıt tabloda durur, geçmiş bozulmaz."""
from datetime import date

import pytest

from core import schema
from services import cari, dokum, satis, stok
from services.ortak import IsKuraliHatasi
from tests.yardimci import K


def test_silinen_urun_listelerden_kalkar_gecmis_durur(repo):
    uid = stok.urun_ekle(repo, K, ad="Masa 90.160", kategori="Masa")
    vid = stok.varyant_ekle(repo, K, urun_id=uid, renk="Beyaz", alis_fiyat=1000,
                            satis_fiyat=2000, acilis_stogu=3)
    m = cari.cari_ekle(repo, K, tip="MUSTERI", ad="Mağaza A")
    satis.acik_hesap_satis(repo, K, cari_id=m, vade=date(2027, 1, 1),
                           satirlar=[{"varyant_id": vid, "adet": 1, "birim_fiyat": 2000}])

    stok.urun_sil(repo, K, uid)

    assert repo.find(schema.URUNLER, uid) is not None              # kayıt silinmedi
    assert uid not in {u["urun_id"] for u in stok.urunler(repo)}
    assert uid in {u["urun_id"] for u in stok.urunler(repo, silinenler=True)}
    assert vid not in {v.varyant_id for v in stok.varyant_listesi(repo, sadece_aktif=True)}
    assert next(v for v in stok.varyant_listesi(repo) if v.varyant_id == vid).silindi
    # geçmiş satışın ekstresinde ürün adı durur
    assert "Masa 90.160" in dokum.hesap_hareketleri(repo, m).satirlar[-1].icerik
    # silinen ürün satılamaz
    with pytest.raises(IsKuraliHatasi):
        satis.pesin_satis(repo, K, satirlar=[{"varyant_id": vid, "adet": 1, "birim_fiyat": 2000}],
                          odeme_hesabi="NAKIT")
    # aynı adla yeniden ürün açılabilir; ikinci silme ve aktifleştirme engellenir
    stok.urun_ekle(repo, K, ad="Masa 90.160")
    with pytest.raises(IsKuraliHatasi, match="zaten silinmiş"):
        stok.urun_sil(repo, K, uid)
    with pytest.raises(IsKuraliHatasi, match="silinmiş"):
        stok.urun_aktiflik(repo, K, uid, True)
    assert any(l["eylem"] == "URUN_SIL" for l in repo.read(schema.LOG))
