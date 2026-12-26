import io
from datetime import date, datetime
from decimal import Decimal

import openpyxl

from core import schema
from services import fatura_iade, gider, iptal, rapor, satis, stok, tahsilat
from tests.yardimci import K, katalog, musteri
from utils.tarih import TZ

D = Decimal


def z(ay, gun):
    return datetime(2026, ay, gun, 12, 0, tzinfo=TZ)


def kur(repo):
    _, a, b = katalog(repo, stoklar=(20, 20))  # a: maliyet 1000, b: maliyet 400
    m = musteri(repo)
    satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", indirim=100, zaman=z(11, 5), satirlar=[
        {"varyant_id": a, "adet": 2, "birim_fiyat": 1500}, {"varyant_id": b, "adet": 1, "birim_fiyat": 650}])
    satis.taksitli_satis(repo, K, cari_id=m, taksit_sayisi=4, ilk_vade=date(2026, 11, 20),
                         zaman=z(11, 20), satirlar=[{"varyant_id": b, "adet": 4, "birim_fiyat": 600}])
    iptal_edilecek = satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", zaman=z(11, 21),
                                       satirlar=[{"varyant_id": a, "adet": 5, "birim_fiyat": 1500}])
    iptal.iptal_et(repo, K, iptal_edilecek, "test")
    satis.pesin_satis(repo, K, odeme_hesabi="POS", zaman=z(12, 2),
                      satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1600}])
    gider.gider(repo, K, kategori="Kira", tutar=1000, odeme_hesabi="BANKA", zaman=z(11, 1))
    gider.gider(repo, K, kategori="Elektrik", tutar=250, odeme_hesabi="NAKIT", zaman=z(11, 15))
    gider.gider(repo, K, kategori="Kira", tutar=1000, odeme_hesabi="BANKA", zaman=z(12, 1))
    tahsilat.tahsilat(repo, K, cari_id=m, tutar=900, odeme_hesabi="NAKIT", zaman=z(12, 5))
    return a, b, m


def test_kasim_donem_ozeti_iptal_haric(repo):
    kur(repo)
    o = rapor.donem_ozeti(repo, *rapor.ay_araligi(2026, 11))
    # satış: (3000+650−100) + 2400 = 5950; maliyet: 2×1000+400 + 4×400 = 4000
    assert (o.satis_sayisi, o.satis, o.maliyet) == (2, D("5950.00"), D("4000.00"))
    assert (o.brut_kar, o.gider, o.net) == (D("1950.00"), D("1250.00"), D("700.00"))


def test_aylik_ozet_ve_gider_kirilimi(repo):
    kur(repo)
    aylar = rapor.aylik_ozet(repo, 2026)
    assert len(aylar) == 12 and aylar[0].satis == 0
    aralik = aylar[11]
    assert (aralik.satis, aralik.maliyet, aralik.brut_kar, aralik.gider, aralik.net) == (
        D("1600.00"), D("1000.00"), D("600.00"), D("1000.00"), D("-400.00"))
    assert rapor.gider_kirilimi(repo, date(2026, 11, 1), date(2026, 12, 31)) == {
        "Kira": D("2000.00"), "Elektrik": D("250.00")}


def test_en_cok_satanlar(repo):
    a, b, _ = kur(repo)
    liste = rapor.en_cok_satanlar(repo, date(2026, 11, 1), date(2026, 12, 31))
    assert [(c.varyant_id, c.adet) for c in liste] == [(b, 5), (a, 3)]  # iptal edilen 5 adet sayılmaz
    assert (liste[0].ciro, liste[0].maliyet, liste[0].brut_kar) == (D("3050.00"), D("2000.00"), D("1050.00"))
    assert liste[0].etiket == "Koltuk Takımı – Krem – 3+2"
    assert len(rapor.en_cok_satanlar(repo, limit=1)) == 1


def test_taksit_tahsilat_orani(repo):
    kur(repo)
    # 4 × 600: vadeler 20.11, 20.12, 20.01, 20.02; tahsilat 900 → 1. taksit 600, 2. taksit 300
    o = rapor.taksit_tahsilat_orani(repo, bugun=date(2026, 12, 9))
    assert (o.taksit_sayisi, o.vadesi_gelen, o.tahsil_edilen, o.oran) == (1, D("600.00"), D("600.00"), D("100.0"))
    o2 = rapor.taksit_tahsilat_orani(repo, bugun=date(2026, 12, 25))
    assert (o2.vadesi_gelen, o2.tahsil_edilen, o2.oran) == (D("1200.00"), D("900.00"), D("75.0"))
    o3 = rapor.taksit_tahsilat_orani(repo, date(2026, 12, 1), date(2026, 12, 31), bugun=date(2027, 3, 1))
    assert (o3.vadesi_gelen, o3.tahsil_edilen) == (D("600.00"), D("300.00"))
    assert rapor.taksit_tahsilat_orani(repo, bugun=date(2026, 1, 1)).oran is None


def test_excel_tum_sekmeler(repo):
    kur(repo)
    veri = rapor.excel_disa_aktar(repo)
    wb = openpyxl.load_workbook(io.BytesIO(veri))
    assert wb.sheetnames == list(schema.SEKMELER)
    for sekme, kolonlar in schema.SEKMELER.items():
        ws = wb[sekme]
        assert [c.value for c in ws[1]] == kolonlar
        assert ws.max_row == len(repo.read(sekme)) + 1
    assert wb["cariler"]["D2"].value == "05321234567"  # telefon metin olarak kalır
    assert stok  # modül kullanımda


def test_excel_kullanici_metni_formul_olmaz_sayilar_sayi_kalir(repo):
    import io
    import zipfile

    import openpyxl

    from services import cari as cari_srv, gider as gider_srv
    m = cari_srv.cari_ekle(repo, "t", tip="MUSTERI", ad='=HYPERLINK("http://kotu","tıkla")',
                           telefon="05321234567", adres="+90 Atakum", notlar="@SUM(A1:A9)")
    gider_srv.gider(repo, "t", kategori="Kira", tutar="1234.50", odeme_hesabi="NAKIT",
                    aciklama="=1+1")
    b = rapor.excel_disa_aktar(repo)
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        for ad in z.namelist():
            if ad.startswith("xl/worksheets/"):
                assert "<f>" not in z.read(ad).decode(), ad   # hiç formül hücresi yok
    wb = openpyxl.load_workbook(io.BytesIO(b))
    ws = wb["cariler"]
    kol = [c.value for c in ws[1]]
    satir = next(r for r in ws.iter_rows(min_row=2) if r[0].value == m)
    hucre = {k: c for k, c in zip(kol, satir)}
    assert hucre["ad"].value.startswith("=HYPERLINK") and hucre["ad"].data_type == "s"
    assert hucre["notlar"].data_type == "s" and hucre["adres"].data_type == "s"
    assert hucre["telefon"].value == "05321234567" and hucre["telefon"].data_type == "s"
    ws = wb["islemler"]
    kol = [c.value for c in ws[1]]
    hucre = {k: c for k, c in zip(kol, ws[2])}
    assert hucre["aciklama"].value == "=1+1" and hucre["aciklama"].data_type == "s"
    assert hucre["toplam"].value == 1234.5 and hucre["toplam"].data_type == "n"
    assert hucre["iptal"].value == 0 and hucre["iptal"].data_type == "n"
    assert hucre["tarih"].data_type == "s"


def test_favoriler_renkler_birlesir_iade_duser(repo):
    m, m2 = musteri(repo), musteri(repo, ad="Ali Demir")
    stok.urun_ekle_tam(repo, K, ad="Sandalye", alis_fiyat=500, renkler=[("Bej", 20), ("Gri", 20)])
    stok.urun_ekle_tam(repo, K, ad="Masa", alis_fiyat=1000, acilis_stogu=20)
    v = {x.renk or x.urun_ad: x.varyant_id for x in stok.varyant_listesi(repo)}

    def sat(cid, gun, vid, adet, fiyat):
        return satis.acik_hesap_satis(repo, K, cari_id=cid, vade=date(2027, 1, 1), zaman=z(11, gun),
                                      satirlar=[{"varyant_id": vid, "adet": adet, "birim_fiyat": fiyat}])
    sat(m, 3, v["Bej"], 4, 900)
    sat(m, 4, v["Gri"], 3, 900)
    sat(m2, 5, v["Masa"], 5, 3000)
    iptal.iptal_et(repo, K, sat(m2, 6, v["Masa"], 9, 3000), "")
    fatura_iade.satis_iade(repo, K, cari_id=m, zaman=z(11, 8), satirlar=[
        {"varyant_id": v["Gri"], "adet": 1, "birim_fiyat": 900}])
    f = rapor.favoriler(repo, *rapor.ay_araligi(2026, 11))
    assert [(u.ad, u.adet) for u in f.urunler] == [("Sandalye", 6), ("Masa", 5)]
    assert f.urunler[0].renkler == [("Bej", 4), ("Gri", 2)] == f.renkler
    assert f.en_karli.ad == "Masa" and f.en_karli.brut_kar == 10000
    assert f.musteriler == [("Ali Demir", D(15000), 1), ("Ayşe Yılmaz", D(5400), 2)]
    assert f.gun == (date(2026, 11, 5), D(15000), 1)
    bos = rapor.favoriler(repo, *rapor.ay_araligi(2026, 1))
    assert bos.urunler == [] and bos.en_karli is None and bos.gun is None
