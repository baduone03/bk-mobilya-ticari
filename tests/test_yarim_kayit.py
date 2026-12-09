"""Kayıt ortasında kota hatası: yarım kalan işlem açıkça bildirilir ve iptalle temizlenir."""
import pytest

from core import schema
from core.repo import MemoryRepo, RepoHatasi, semayi_hazirla
from services import iptal, rapor, satis, stok


class YarimRepo(MemoryRepo):
    """Belirli bir sekmeye yazarken kota hatası verir."""
    def __init__(self, patlayan=None):
        super().__init__(); self.patlayan = patlayan

    def append_rows(self, sekme, kayitlar):
        if sekme == self.patlayan:
            raise RepoHatasi("Google Sheets kota sınırına ulaşıldı.")
        super().append_rows(sekme, kayitlar)


def _hazir():
    r = YarimRepo(); semayi_hazirla(r)
    u = stok.urun_ekle(r, "t", ad="Koltuk")
    v = stok.varyant_ekle(r, "t", urun_id=u, satis_fiyat=100, acilis_stogu=5)
    return r, v


def _sat(r, v):
    return satis.pesin_satis(r, "t", odeme_hesabi="NAKIT",
                             satirlar=[{"varyant_id": v, "adet": 1, "birim_fiyat": 100}])


def test_ilk_sekmede_hata_hicbir_sey_yazmaz_ve_yarim_demez():
    r, v = _hazir(); r.patlayan = schema.ISLEMLER
    with pytest.raises(RepoHatasi) as e:
        _sat(r, v)
    assert "YARIM" not in str(e.value)
    assert stok.stok_adedi(r, v) == 5


def test_ortada_hata_yarim_uyarisi_verir_iptal_temizler():
    r, v = _hazir(); r.patlayan = schema.KASA_HAREKETLERI
    with pytest.raises(RepoHatasi) as e:
        _sat(r, v)
    assert "YARIM KALDI" in str(e.value) and "SAT-" in str(e.value)
    assert stok.stok_adedi(r, v) == 4          # stok düştü ama para girmedi
    islem_id = str(e.value).split("(")[1].split(")")[0]
    r.patlayan = None
    iptal.iptal_et(r, "t", islem_id, "yarım kaldı")
    assert stok.stok_adedi(r, v) == 5           # iptal stoğu geri getirdi
    assert all(b == 0 for b in rapor.kasa_bakiyeleri(r).values())
