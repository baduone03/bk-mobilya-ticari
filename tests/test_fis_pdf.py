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
    assert ad.isascii() and ad.endswith(".pdf") and ad.startswith("satis-fis-Sukru-Caglar-Ogut-")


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
    assert dokum.satir_aciklamasi(e.satirlar[1]).startswith("Kasa")
    assert dokum.guncel_bakiye_metni(e.kalan) == "2.000,00 ₺ (Bize borçlu)"
    import shutil
    import subprocess
    if not shutil.which("pdftotext"):
        pytest.skip("pdftotext yok: PDF metni okunamıyor")
    metin = subprocess.run(["pdftotext", "-", "-"], input=ekstre_pdf(e),
                           capture_output=True, check=True).stdout.decode()
    for v in ("Açıklama", "Tahsilat", "Kalan", "Durum", "Güncel bakiye",
              "2.000,00 ₺ (Bize borçlu)"):
        assert "yerine geçmez" not in metin and "Sayfa 1/1" in metin
    assert v in metin, v
    for yok in ("Aldığımız para", "Nasıl", "Para aldık"):
        assert yok not in metin, yok


def test_fis_pdf_bakiye_etiketleri_ve_ekler():
    from decimal import Decimal

    from services.fis_pdf import _ayrilma, _bakiye_etiketi, _buyuk

    assert _ayrilma("Satış") == "Satıştan" and _ayrilma("Alış") == "Alıştan"
    assert _ayrilma("Tahsilat") == "Tahsilattan" and _ayrilma("Ödeme") == "Ödemeden"
    assert _buyuk("Satış fişi") == "SATIŞ FİŞİ"
    assert _bakiye_etiketi(Decimal("37500"), True) == ("borcu", "37.500,00 ₺")
    assert _bakiye_etiketi(Decimal("-200"), True)[0] == "alacağı"
    assert _bakiye_etiketi(Decimal("-200"), False) == ("borcumuz", "200,00 ₺")
    assert _bakiye_etiketi(Decimal("50"), False)[0] == "alacağımız"


def test_fis_pdf_onceki_ve_sonraki_borc(repo):
    """Fişte o işlemden önceki ve sonraki borç yazar; sonraki işlemler fişi değiştirmez."""
    _, a, _ = katalog(repo, stoklar=(5, 5))
    m = musteri(repo, ad="Deneme")
    from services import devir, tahsilat

    devir.devir(repo, K, cari_id=m, tutar=1000, bize_borclu=True)   # bugünün 00:00'ı
    iid = satis.acik_hesap_satis(repo, K, cari_id=m, vade=bugun() + timedelta(days=30),
                                 satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 500}])
    tahsilat.tahsilat(repo, K, cari_id=m, tutar=300, odeme_hesabi="NAKIT")
    d, i = dokum.islem_ozeti(repo, m, iid)
    assert i.bakiye == 1500 and i.bakiye - (i.borc - i.alacak) == 1000
    assert fis_pdf(d, i).startswith(b"%PDF")


def test_belgelerde_isletme_adi_ve_basliksiz_cari_tarih(repo):
    from datetime import date

    from services.dokum import UrunSatiri
    from services.fis_pdf import onizleme_html
    from utils.marka import FIRMA

    assert FIRMA == "B&K Home"
    html = onizleme_html("Ali", [UrunSatiri("Masa", 1, 5)], 0, date(2026, 12, 27))
    assert "B&amp;K</span>" in html and " Home</span>" in html and "Mobilya" not in html and "27.12.2026" in html
    assert "Müşteri" not in html and "Tarih" not in html


def test_iade_onizlemesi_kaydedilen_fisle_ayni(repo):
    """Önizlemedeki numara ve iadeden sonraki bakiye, kayıttan sonra fişte yazanla aynıdır."""
    from datetime import date, datetime

    from services import cari, dokum, fatura_iade, stok
    from services.fis_pdf import _bakiye_etiketi, onizleme_html

    vid = stok.urun_ekle_tam(repo, "t", ad="Masa", alis_fiyat=60, satis_fiyat=100, acilis_stogu=9)
    satir = [{"varyant_id": vid, "adet": 2, "birim_fiyat": 100}]
    for tip, cari_tip, fn in (("SATIS_IADE", "MUSTERI", fatura_iade.satis_iade),
                              ("ALIS_IADE", "TEDARIKCI", fatura_iade.alis_iade)):
        c = cari.cari_ekle(repo, "t", tip=cari_tip, ad=cari_tip)
        for saat in (10, 11):   # ikincide önceki bakiye de var
            html = onizleme_html(cari_tip, [dokum.UrunSatiri("Masa", 2, 100)],
                                 cari.bakiye(repo, c), date(2026, 12, 27), tip=tip,
                                 fis_no=dokum.siradaki_fis_no(repo, tip))
            _, i = dokum.islem_ozeti(repo, c, fn(repo, "t", cari_id=c, satirlar=satir,
                                                   zaman=datetime(2026, 12, 27, saat)))
            ne, tutar = _bakiye_etiketi(i.bakiye, cari_tip == "MUSTERI")
            assert f"Fiş No: {i.fis_no}" in html and f"Bu {i.tip_ad.lower()}" in html
            assert f"İadeden sonra {ne}</span><span style='white-space:nowrap'>{tutar}" in html


def test_satis_fisinde_odeme_vadesi(repo, monkeypatch):
    """Vade satışla kaydedilir: ayar değişse de fiş değişmez; eski satışta ve borç
    kalmayan satışta yazmaz."""
    from datetime import date, datetime

    from fpdf import FPDF

    from services import ayarlar, cari, dokum, satis, stok, tahsilat
    from services import fis_pdf as modul
    from services.fis_pdf import fis_pdf, onizleme_html

    yazilar = []
    asil = FPDF.cell
    monkeypatch.setattr(FPDF, "cell", lambda s, w=None, h=None, text="", *a, **k:
                        (yazilar.append(text), asil(s, w, h, text, *a, **k))[1])

    vid = stok.urun_ekle_tam(repo, "t", ad="Masa", alis_fiyat=60, satis_fiyat=100, acilis_stogu=9)
    c = cari.cari_ekle(repo, "t", tip="MUSTERI", ad="Örnek")

    def sat(saat, **kw):
        iid = satis.acik_hesap_satis(
            repo, "t", cari_id=c, vade=date(2027, 1, 5), zaman=datetime(2026, 12, 29, saat),
            satirlar=[{"varyant_id": vid, "adet": 1, "birim_fiyat": 100}], **kw)
        return iid

    def fis(iid):
        yazilar.clear()
        modul._HAZIR.clear()      # hazır PDF verilmesin, yeniden üretilsin
        fis_pdf(*dokum.islem_ozeti(repo, c, iid))
        return " ".join(yazilar)

    assert ayarlar.oku(repo).satis_vade_gun == 7
    vadeli, eski = sat(9, vade_gun=7, fis_odeme_sekli="HAVALE"), sat(10)
    ayarlar.satis_vade_gun_ayarla(repo, "t", 15)
    assert ayarlar.oku(repo).satis_vade_gun == 15
    assert "Ödeme vadesi / Ödeme şekli" in fis(vadeli)
    assert "7 gün / Banka havale/EFT" in fis(vadeli)
    assert repo.read("kasa_hareketleri") == []   # ödeme şekli yalnızca bilgi, para girmez
    with pytest.raises(ValueError):
        sat(10, fis_odeme_sekli="CEK")
    with pytest.raises(ValueError):
        sat(10, fis_odeme_sekli="TAKSITLI")   # seçenekten kaldırıldı
    repo.uygula({}, [("islemler", vadeli, {"fis_odeme_sekli": "TAKSITLI"})])
    assert "7 gün / Taksitli" in fis(vadeli)   # eski kayıtta adı kalır
    repo.uygula({}, [("islemler", vadeli, {"fis_odeme_sekli": "KREDI_KARTI"})])
    assert "7 gün / Kredi kartı" in fis(vadeli)
    assert "7 gün / K.K/Taksitli" in fis(sat(10, vade_gun=7, fis_odeme_sekli="KK_TAKSITLI"))
    assert "7 gün / Karma (Nakit + K.K)" in fis(sat(10, vade_gun=7, fis_odeme_sekli="KARMA"))
    assert "05.01.2027" in fis(vadeli) and "Lütfen dikkatle okuyunuz." in fis(vadeli)
    assert "dikkatle" not in fis(eski)
    assert "vade" not in fis(eski).lower()
    tahsilat.tahsilat(repo, "t", cari_id=c, tutar=500, odeme_hesabi="NAKIT",
                      zaman=datetime(2026, 12, 29, 11))
    assert "vade" not in fis(sat(12, vade_gun=7)).lower()   # müşteri hâlâ alacaklı

    satir = [dokum.UrunSatiri("Masa", 1, 100)]
    g = date(2026, 12, 29)
    html = onizleme_html("Örnek", satir, 0, g, vade_gun=7)
    assert "Ödeme koşulları yukarıda belirtildiği gibidir." in html and "05.01.2027" in html
    assert "7 gün" in html and "yerine geçmez" not in html
    html = onizleme_html("Örnek", satir, 0, g, odeme_sekli="Nakit")   # vade kapalı
    assert "Ödeme şekli" in html and "vade" not in html.lower() and "Son ödeme" not in html
    for kw in ({"vade_gun": 0}, {"vade_gun": 7, "tip": "ALIS"}, {"vade_gun": 7, "tip": "SATIS_IADE"}):
        assert "vade" not in onizleme_html("Örnek", satir, 0, g, **kw).lower()
    assert "vade" not in onizleme_html("Örnek", satir, -500, g, vade_gun=7).lower()


@pytest.mark.parametrize("gun", [-1, 366, 2.5, "bir hafta", float("inf")])
def test_gecersiz_vade_ayari(repo, gun):
    from services import ayarlar

    with pytest.raises(ValueError):
        ayarlar.satis_vade_gun_ayarla(repo, "t", gun)
    assert ayarlar.oku(repo).satis_vade_gun == 7


@pytest.mark.parametrize("kalem", range(5, 13))
def test_vade_kutusu_bolunmez(repo, monkeypatch, kalem):
    from datetime import date

    from fpdf import FPDF

    from services import cari, dokum, satis, stok
    from services.fis_pdf import fis_pdf, odeme_kutusu

    sayfalar = {}
    asil = FPDF.multi_cell

    def izle(s, w, h=None, text="", *a, **k):
        ilk = s.page
        sonuc = asil(s, w, h, text, *a, **k)
        sayfalar[text] = (ilk, s.page)
        return sonuc
    monkeypatch.setattr(FPDF, "multi_cell", izle)
    c = cari.cari_ekle(repo, "t", tip="MUSTERI", ad="Örnek")
    satirlar = [{"varyant_id": stok.urun_ekle_tam(repo, "t", ad=f"Masa {n}", alis_fiyat=1,
                                                  satis_fiyat=2, acilis_stogu=3),
                 "adet": 1, "birim_fiyat": 2} for n in range(kalem)]
    iid = satis.acik_hesap_satis(repo, "t", cari_id=c, vade=date(2027, 1, 3), vade_gun=7,
                                 satirlar=satirlar)
    fis_pdf(*dokum.islem_ozeti(repo, c, iid))
    ilk, son = sayfalar[odeme_kutusu("2026-12-27", 7, "")[3]]
    assert ilk == son
    assert not any("yerine geçmez" in t for t in sayfalar)


def test_tahsilat_onizlemesi_pdf_ile_ayni(repo):
    """Tahsilat önizlemesi kaydedilince çıkacak fişle aynı bakiyeleri yazar."""
    from datetime import date

    from services import cari, devir, dokum, tahsilat
    from services.fis_pdf import _bakiye_etiketi, onizleme_html
    from utils.para import tl

    m = cari.cari_ekle(repo, "t", tip="MUSTERI", ad="Ali <b>")
    devir.devir(repo, "t", cari_id=m, tutar=1000, bize_borclu=True)
    for tutar, etiket in ((400, "Tahsilattan sonra borcu"), (900, "Tahsilattan sonra alacağı")):
        html = onizleme_html("Ali <b>", [], cari.bakiye(repo, m), date(2026, 12, 28),
                             tip="TAHSILAT", tutar=tutar)
        iid = tahsilat.tahsilat(repo, "t", cari_id=m, tutar=tutar, odeme_hesabi="NAKIT").islem_id
        i = dokum.islem_ozeti(repo, m, iid)[1]
        assert etiket in html and _bakiye_etiketi(i.bakiye, True)[1] in html
        assert "TAHSİLAT" in html and "Bu tahsilat" in html and tl(tutar) in html
        assert "<table" not in html and "Ali <b>" not in html and "vade" not in html.lower()


def test_tahsilat_fisinde_nereden_alindigi(repo):
    """Fişte "Tahsilat / QNBpay"; komisyon ve banka adı müşteriye giden fişte yazmaz."""
    from services import banka, cari, dokum, tahsilat

    m = cari.cari_ekle(repo, "t", tip="MUSTERI", ad="Ali")
    b = banka.banka_ekle(repo, "t", ad="Örnekbank")
    for hesap, bid, ad in (("NAKIT", "", "Kasa"), ("BANKA", b, "Banka"), ("POS", b, "QNBpay")):
        s = tahsilat.tahsilat(repo, "t", cari_id=m, tutar=100, odeme_hesabi=hesap, banka_id=bid,
                              komisyon_orani=10 if hesap == "POS" else 0)
        d, i = dokum.islem_ozeti(repo, m, s.islem_id)
        assert i.fis_adi == dokum.tahsilat_adi(hesap) == f"Tahsilat / {ad}"
        assert fis_pdf_adi(d, i).startswith("tahsilat-fis-Ali-")
        html = dokum.fis_html(d, i)
        assert i.fis_adi in html and "Örnekbank" not in html and "omisyon" not in html
    assert dokum.tahsilat_adi("CARI") == "Tahsilat"
