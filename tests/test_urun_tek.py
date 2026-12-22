"""Arayüzde varyant yok: her renk/ebat ayrı ürün, tek adımda fiyat ve açılış stoğuyla açılır."""
import pytest

from core import schema
from services import stok
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, katalog


def _kalem(repo, vid):
    return next(v for v in stok.varyant_listesi(repo) if v.varyant_id == vid)


def test_urun_ekle_tam_fiyat_renk_ve_acilis_stogu(repo):
    vid = stok.urun_ekle_tam(repo, K, ad="Gardırop", kategori="Yatak Odası", renk="Ceviz",
                             ebat="180x60", alis_fiyat="1.000,50", satis_fiyat=2500,
                             kritik_seviye=1, acilis_stogu=3)
    v = _kalem(repo, vid)
    assert (v.urun_ad, v.renk, v.ebat, v.kategori) == ("Gardırop", "Ceviz", "180x60", "Yatak Odası")
    assert (v.alis_fiyat, v.satis_fiyat, v.kritik_seviye, v.stok, v.aktif) == (
        __import__("decimal").Decimal("1000.50"), 2500, 1, 3, True)
    # açılış stoğu yoksa stok hareketi de yok
    vid2 = stok.urun_ekle_tam(repo, K, ad="Gardırop", renk="Beyaz")
    assert _kalem(repo, vid2).stok == 0
    assert len(repo.read(schema.STOK_HAREKETLERI)) == 1


def test_ayni_ad_farkli_renk_serbest_ayni_uclu_engellenir(repo):
    stok.urun_ekle_tam(repo, K, ad="Masa", renk="Beyaz", ebat="90x160")
    stok.urun_ekle_tam(repo, K, ad="Masa", renk="Siyah", ebat="90x160")
    stok.urun_ekle_tam(repo, K, ad="Masa", renk="Beyaz", ebat="80x140")
    with pytest.raises(IsKuraliHatasi, match="zaten kayıtlı"):
        stok.urun_ekle_tam(repo, K, ad=" masa ", renk="BEYAZ", ebat="90x160")
    with pytest.raises(IsKuraliHatasi):
        stok.urun_ekle_tam(repo, K, ad="  ")


def test_urun_duzenle(repo):
    a = stok.urun_ekle_tam(repo, K, ad="Sehpa", renk="Beyaz", satis_fiyat=100)
    b = stok.urun_ekle_tam(repo, K, ad="Sehpa", renk="Siyah", satis_fiyat=100)
    stok.urun_duzenle(repo, K, a, ad="Orta Sehpa", kategori="Salon", renk="Krem", ebat="60x60",
                      alis_fiyat=50, satis_fiyat=150, kritik_seviye=2)
    v = _kalem(repo, a)
    assert (v.urun_ad, v.kategori, v.renk, v.ebat, v.alis_fiyat, v.satis_fiyat, v.kritik_seviye) \
        == ("Orta Sehpa", "Salon", "Krem", "60x60", 50, 150, 2)
    assert _kalem(repo, b).urun_ad == "Sehpa"
    with pytest.raises(IsKuraliHatasi, match="başka bir ürün"):
        stok.urun_duzenle(repo, K, b, ad="Orta Sehpa", renk="Krem", ebat="60x60")


def test_kalem_aktiflik_ve_sil(repo):
    vid = stok.urun_ekle_tam(repo, K, ad="Puf", acilis_stogu=2)
    stok.kalem_aktiflik(repo, K, vid, False)
    assert not _kalem(repo, vid).aktif
    assert vid not in {v.varyant_id for v in stok.varyant_listesi(repo, sadece_aktif=True)}
    stok.kalem_aktiflik(repo, K, vid, True)
    assert _kalem(repo, vid).aktif

    uid = str(repo.find(schema.VARYANTLAR, vid)["urun_id"])
    stok.kalem_sil(repo, K, vid)
    assert _kalem(repo, vid).silindi
    assert uid not in {str(u["urun_id"]) for u in stok.urunler(repo)}
    with pytest.raises(IsKuraliHatasi):
        stok.kalem_sil(repo, K, vid)
    with pytest.raises(IsKuraliHatasi):
        stok.kalem_aktiflik(repo, K, vid, True)
    # aynı adla yeniden açılabilir
    stok.urun_ekle_tam(repo, K, ad="Puf")


def test_eski_kayitta_kardes_renk_kalirsa_urun_kaydi_durur(repo):
    uid, a, b = katalog(repo)
    stok.kalem_sil(repo, K, a)
    assert _kalem(repo, a).silindi and not _kalem(repo, b).silindi
    assert uid in {str(u["urun_id"]) for u in stok.urunler(repo)}
    stok.kalem_sil(repo, K, b)
    assert uid not in {str(u["urun_id"]) for u in stok.urunler(repo)}


def test_renkli_urun_tek_kayit_altinda_renkler(repo):
    from services import stok
    from core import schema
    from services.ortak import IsKuraliHatasi
    import pytest
    vid = stok.urun_ekle_tam(repo, K, ad="MDF Masa", alis_fiyat=2000, satis_fiyat=3500,
                             kritik_seviye=2, renkler=[("Mavi", 10), ("Yeşil", 0), ("", 0)])
    vs = [v for v in stok.varyant_listesi(repo) if v.urun_ad == "MDF Masa"]
    assert len(repo.read(schema.URUNLER)) == 1 and len(vs) == 2       # boş satır atlandı
    assert {(v.renk, v.stok, v.kritik_seviye) for v in vs} == {("Mavi", 10, 2), ("Yeşil", 0, 2)}
    assert vid == next(v.varyant_id for v in vs if v.renk == "Mavi")
    with pytest.raises(IsKuraliHatasi, match="iki kez"):
        stok.urun_ekle_tam(repo, K, ad="Masa B", renkler=[("Mavi", 1), ("mavi", 2)])
    with pytest.raises(IsKuraliHatasi, match="ad yazın"):
        stok.urun_ekle_tam(repo, K, ad="Masa C", renkler=[("", 3)])
    with pytest.raises(IsKuraliHatasi, match="En az bir"):
        stok.urun_ekle_tam(repo, K, ad="Masa D", renkler=[])
    with pytest.raises(IsKuraliHatasi, match="zaten kayıtlı"):
        stok.urun_ekle_tam(repo, K, ad="MDF Masa", renkler=[("Mavi", 1)])


def test_renkli_urun_satisi_fise_renk_adiyla_gecer(repo):
    from datetime import date
    from services import cari, dokum, fis_pdf, satis
    stok.urun_ekle_tam(repo, K, ad="MDF Masa", alis_fiyat=2000, satis_fiyat=3500,
                       renkler=[("Mavi", 10), ("Yeşil", 10)])
    mavi = next(v for v in stok.varyant_listesi(repo) if v.renk == "Mavi")
    m = cari.cari_ekle(repo, K, tip="MUSTERI", ad="Ali")
    satis.acik_hesap_satis(repo, K, cari_id=m, vade=date.today(),
                           satirlar=[{"varyant_id": mavi.varyant_id, "adet": 2,
                                      "birim_fiyat": 3500}])
    stoklar = {v.renk: v.stok for v in stok.varyant_listesi(repo) if v.urun_ad == "MDF Masa"}
    assert stoklar == {"Mavi": 8, "Yeşil": 10}       # yalnızca seçilen renk düştü
    d, i = dokum.son_alisveris(repo, m)
    assert "MDF Masa – Mavi" in dokum.fis_html(d, i)
    assert fis_pdf.fis_pdf(d, i)[:4] == b"%PDF"
