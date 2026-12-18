"""Sade fişin PDF hâli: Türkçe harfler, fiş kuralları, ASCII dosya adı."""
import re
import zlib
from datetime import timedelta

import pytest

from services import dokum, satis
from services.fis_pdf import fis_pdf, fis_pdf_adi
from tests.yardimci import K, katalog, musteri
from utils.tarih import bugun


def _metin(pdf: bytes) -> bytes:
    """Sıkıştırılmış içerik akışlarını açar (yazı tipi alt kümesi glif kodlarıyla yazar)."""
    parcalar = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.DOTALL):
        try:
            parcalar.append(zlib.decompress(m.group(1)))
        except zlib.error:
            pass
    return b"".join(parcalar)


def test_fis_pdf_uretilir_turkce_ve_sade(repo):
    _, a, _ = katalog(repo, stoklar=(5, 5))
    m = musteri(repo, ad="Şükrü Çağlar Öğüt", tel="05321112233", adres="Atakum")
    iid = satis.acik_hesap_satis(repo, K, cari_id=m, vade=bugun() + timedelta(days=30),
                                 indirim=100,
                                 satirlar=[{"varyant_id": a, "adet": 2, "birim_fiyat": 1500}])
    d, i = dokum.islem_ozeti(repo, m, iid)
    pdf = fis_pdf(d, i)
    assert pdf.startswith(b"%PDF") and len(pdf) > 1000
    assert b"DejaVu" in pdf  # Türkçe harfler için gömülü yazı tipi
    icerik = _metin(pdf)
    assert iid.encode() not in pdf and iid.encode() not in icerik
    assert b"05321112233" not in pdf and b"05321112233" not in icerik
    ad = fis_pdf_adi(d, i)
    assert ad.isascii() and ad.endswith(".pdf") and ad.startswith("fis-Sukru-Caglar-Ogut-")


def test_ekstre_pdf_uretilir_sade(repo):
    from services import tahsilat
    from services.fis_pdf import ekstre_pdf, ekstre_pdf_adi

    _, a, _ = katalog(repo, stoklar=(5, 5))
    m = musteri(repo, ad="Ayşe Işık", tel="05321112233", adres="Atakum")
    iid = satis.acik_hesap_satis(repo, K, cari_id=m, vade=bugun() + timedelta(days=30),
                                 satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    tahsilat.tahsilat(repo, K, cari_id=m, tutar=500, odeme_hesabi="NAKIT")
    e = dokum.hesap_hareketleri(repo, m)
    pdf = ekstre_pdf(e, bugun() - timedelta(days=30), bugun())
    assert pdf.startswith(b"%PDF") and b"DejaVu" in pdf
    assert iid.encode() not in pdf and iid.encode() not in _metin(pdf)
    assert b"05321112233" not in pdf and b"05321112233" not in _metin(pdf)
    ad = ekstre_pdf_adi(e)
    assert ad.isascii() and ad.startswith("ekstre-Ayse-Isik-") and ad.endswith(".pdf")
    # Hareketsiz cari de PDF verir
    bos = dokum.hesap_hareketleri(repo, musteri(repo, ad="Boş Cari"))
    assert ekstre_pdf(bos).startswith(b"%PDF")


def test_ekstre_pdf_profesyonel_basliklar(repo):
    """Ekstre: Açıklama, Tahsilat, Kalan, Durum sütunları; 'Aldığımız para', 'Nasıl' ve
    'Para aldık' yok; sağ altta Güncel bakiye (Bize borçlu)."""
    from services import tahsilat
    from services.fis_pdf import ekstre_pdf

    _, a, _ = katalog(repo, stoklar=(5, 5))
    m = musteri(repo, ad="Lazev Mobilya", tel="05321112233", adres="Atakum")
    satis.acik_hesap_satis(repo, K, cari_id=m, vade=bugun() + timedelta(days=30),
                           satirlar=[{"varyant_id": a, "adet": 2, "birim_fiyat": 1500}])
    tahsilat.tahsilat(repo, K, cari_id=m, tutar=1000, odeme_hesabi="NAKIT")
    e = dokum.hesap_hareketleri(repo, m)
    assert [s.islem for s in e.satirlar] == ["Satış", "Tahsilat"]
    assert e.sag_baslik == "Tahsilat"
    assert dokum.satir_aciklamasi(e.satirlar[1]).startswith("Nakit")
    assert dokum.guncel_bakiye_metni(e.kalan) == "2.000,00 ₺ (Bize borçlu)"
    import shutil
    import subprocess
    if not shutil.which("pdftotext"):
        pytest.skip("pdftotext yok: PDF metni okunamıyor")
    metin = subprocess.run(["pdftotext", "-", "-"], input=ekstre_pdf(e),
                           capture_output=True, check=True).stdout.decode()
    for v in ("Açıklama", "Tahsilat", "Kalan", "Durum", "Güncel bakiye",
              "2.000,00 ₺ (Bize borçlu)"):
        assert v in metin, v
    for yok in ("Aldığımız para", "Nasıl", "Para aldık"):
        assert yok not in metin, yok
