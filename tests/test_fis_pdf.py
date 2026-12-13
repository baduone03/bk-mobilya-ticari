"""Sade fişin PDF hâli: Türkçe harfler, fiş kuralları, ASCII dosya adı."""
import re
import zlib
from datetime import timedelta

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
