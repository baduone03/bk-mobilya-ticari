"""Cari virman: iki cari arasında bakiye aktarımı (kasa yok)."""
import pytest

from core import schema
from services import cari, cari_virman, dokum, iptal
from services.ortak import IsKuraliHatasi
from tests.yardimci import K


@pytest.fixture
def iki_cari(repo):
    m = cari.cari_ekle(repo, K, tip="MUSTERI", ad="Mağaza A")
    t = cari.cari_ekle(repo, K, tip="TEDARIKCI", ad="Kayseri Tedarik")
    from services import devir
    devir.devir(repo, K, cari_id=m, tutar=10000, bize_borclu=True)
    devir.devir(repo, K, cari_id=t, tutar=10000, bize_borclu=False)
    return m, t


def test_mahsup_iki_hesabi_kapatir(repo, iki_cari):
    m, t = iki_cari
    assert cari_virman.onizleme(repo, m, t, 10000) == {m: (10000, 0), t: (-10000, 0)}
    iid = cari_virman.cari_virman(repo, K, kaynak_id=m, hedef_id=t, tutar=10000,
                                  aciklama="Borç mahsubu")
    assert iid.startswith("CVR-")
    assert cari.bakiye(repo, m) == 0 and cari.bakiye(repo, t) == 0
    assert not repo.read(schema.KASA_HAREKETLERI)
    # her iki carinin ekstresinde de görünür
    hm = dokum.hesap_hareketleri(repo, m).satirlar[-1]
    ht = dokum.hesap_hareketleri(repo, t).satirlar[-1]
    assert hm.islem == ht.islem == "Cari virman"
    assert hm.nasil == "Kayseri Tedarik hesabına aktarıldı"
    assert ht.nasil == "Mağaza A hesabından aktarıldı"
    assert (hm.sag, ht.sag, hm.kalan, ht.kalan) == (10000, 10000, 0, 0)
    # aynı kimlikle tekrar: çift kayıt yok
    cari_virman.cari_virman(repo, K, kaynak_id=m, hedef_id=t, tutar=10000,
                            aciklama="Borç mahsubu", islem_id=iid)
    assert cari.bakiye(repo, m) == 0


def test_iptal_bakiyeleri_geri_alir(repo, iki_cari):
    m, t = iki_cari
    iid = cari_virman.cari_virman(repo, K, kaynak_id=m, hedef_id=t, tutar=4000,
                                  aciklama="kısmi mahsup")
    assert (cari.bakiye(repo, m), cari.bakiye(repo, t)) == (6000, -6000)
    iptal.iptal_et(repo, K, iid, "yanlış tutar")
    assert (cari.bakiye(repo, m), cari.bakiye(repo, t)) == (10000, -10000)


def test_kurallar(repo, iki_cari):
    m, t = iki_cari
    with pytest.raises(IsKuraliHatasi, match="Aynı cari"):
        cari_virman.cari_virman(repo, K, kaynak_id=m, hedef_id=m, tutar=1, aciklama="x")
    with pytest.raises(IsKuraliHatasi, match="Perakende"):
        cari_virman.cari_virman(repo, K, kaynak_id=m, hedef_id=schema.PERAKENDE_CARI_ID,
                                tutar=1, aciklama="x")
    with pytest.raises(IsKuraliHatasi, match="Açıklama"):
        cari_virman.cari_virman(repo, K, kaynak_id=m, hedef_id=t, tutar=1, aciklama=" ")
    with pytest.raises(IsKuraliHatasi):
        cari_virman.cari_virman(repo, K, kaynak_id=m, hedef_id=t, tutar=0, aciklama="x")
