"""Stok > Rapor: model model kalan stok, renk dağılımı, durum ve grafik."""
import pytest

from services import ayarlar, rapor, stok
from tests.yardimci import K
from views.stok_grafik import eksen, grafik_html


def test_stok_raporu_gruplar_durum_ve_siralama(repo):
    stok.urun_ekle_tam(repo, K, ad="70x110 mdf masa", kritik_seviye=3,
                       renkler=[("Hazar", 12), ("Beyaz", 5), ("Ceviz", 2)])
    stok.urun_ekle_tam(repo, K, ad="80x130 klb masa", kritik_seviye=5, acilis_stogu=9)
    stok.urun_ekle_tam(repo, K, ad="Sandalye A", kritik_seviye=2, acilis_stogu=40)
    stok.urun_ekle_tam(repo, K, ad="Sandalye ayağı", renkler=[("Siyah", 200), ("Krom", 0)])
    bitti = stok.urun_ekle_tam(repo, K, ad="Puf")
    pasif = stok.urun_ekle_tam(repo, K, ad="Eski masa", acilis_stogu=4)
    stok.kalem_aktiflik(repo, K, pasif, False)
    m = {x.ad: x for x in rapor.stok_raporu(repo)}
    assert {a: (x.grup, x.stok, x.durum) for a, x in m.items()} == {
        "70x110 mdf masa": ("Masalar", 19, "KRITIK"),          # Ceviz kritik
        "80x130 klb masa": ("Masalar", 9, "AZALIYOR"),         # 9 <= 2 x 5
        "Sandalye A": ("Sandalyeler", 40, "YETERLI"),
        "Sandalye ayağı": ("Ayaklar", 200, "SEVIYESIZ"),
        "Puf": ("Diğer", 0, "KRITIK")}
    assert [(r.ad, r.stok, r.durum) for r in m["70x110 mdf masa"].renkler] == [
        ("Hazar", 12, "YETERLI"), ("Beyaz", 5, "AZALIYOR"), ("Ceviz", 2, "KRITIK")]
    assert [x.ad for x in rapor.stok_raporu(repo)][:3] == ["70x110 mdf masa", "80x130 klb masa", "Puf"]
    assert bitti


def test_grafik_metni_kacislanir_ve_eksi_stok_bozmaz(repo):
    v = stok.urun_ekle_tam(repo, K, ad="<b>Masa</b>", renkler=[("<i>Mavi", 3), ("Gri", 1)])
    ayarlar.eksi_stok_izni_ayarla(repo, K, True)
    stok.depodan_cikis(repo, K, sebep=stok.ACIK_CIKIS,
                       satirlar=[{"varyant_id": v, "adet": 9}])
    html = grafik_html(rapor.stok_raporu(repo))
    assert "&lt;b&gt;Masa" in html and "<b>Masa" not in html and "&lt;i&gt;Mavi" in html
    assert "width:-" not in html and "<b>-6</b>" in html


@pytest.mark.parametrize("en_cok, beklenen", [
    (0, (1, 1)), (-3, (1, 1)), (4, (4, 1)), (9, (10, 2)), (19, (20, 5)), (47, (50, 10)),
    (240, (250, 50)), (1100, (1500, 500))])
def test_eksen(en_cok, beklenen):
    assert eksen(en_cok) == beklenen


def test_model_cubugu_renk_durumlarina_bolunur(repo):
    stok.urun_ekle_tam(repo, K, ad="Masa", kritik_seviye=3,
                       renkler=[("Hazar", 12), ("Ceviz", 5), ("Gri", 3)])
    ozet = grafik_html(rapor.stok_raporu(repo)).split("<summary>")[1].split("</summary>")[0]
    assert [w.split("%")[0] for w in ozet.split("width:")[1:]] == ["60.00", "25.00", "15.00"]


@pytest.mark.parametrize("grup, adlar", [
    ("Masalar", ["80x130 sabit mdf", "90x160 klb mdf", "80x130 klb mdf", "80x130 klb gloss",
                 "90x160 KLB GLOSS", "Yuvarlak masa"]),
    ("Zigon sehpa", ["Lüx orta sehpa", "60x60 yuv. orta sehpa", "Zigon sehpa 3lü lüx",
                     "51x90 orta sehpa eko", "ZİGON 3lü", "60x90 mdf sehpa"]),
    ("Sandalyeler", ["Klasik sandalye"]),
    ("Diğer", ["Puf", "Mdf raf", "Halı 80x150"])])
def test_urun_adindan_grup(repo, grup, adlar):
    for ad in adlar:
        stok.urun_ekle_tam(repo, K, ad=ad, acilis_stogu=1)
    assert {m.ad: m.grup for m in rapor.stok_raporu(repo)} == {ad: grup for ad in adlar}
    assert f"<h4>{grup}</h4>" in (h := grafik_html(rapor.stok_raporu(repo))) and h.count("<h4>") == 1


def test_olculu_modeller_kucukten_buyuge(repo):
    for ad in ("100x200 klb mdf", "80x130 klb mdf", "80x130 klb gloss", "70x110 klb masa mdf", "80x100 mdf",
               "70x70 sabit mdf", "70 X 80 sabit masa mdf"):
        stok.urun_ekle_tam(repo, K, ad=ad, acilis_stogu=3)
    stok.urun_ekle_tam(repo, K, ad="Yuvarlak masa")            # bitti ama ölçüsüz: en sonda
    assert [x.ad for x in rapor.stok_raporu(repo)] == [
        "70x70 sabit mdf", "70 X 80 sabit masa mdf", "70x110 klb masa mdf", "80x100 mdf", "80x130 klb gloss",
        "80x130 klb mdf", "100x200 klb mdf", "Yuvarlak masa"]
