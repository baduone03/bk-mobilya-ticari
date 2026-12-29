from datetime import date
from decimal import Decimal

import pytest

from core import schema
from core.repo import MemoryRepo, RepoHatasi, SheetsRepo, semayi_hazirla
from tests.fakes import FakeSpreadsheet, FakeWorksheet


def sheets_repo(**kw):
    return SheetsRepo(FakeSpreadsheet(), bekle=lambda s: None, **kw)


@pytest.fixture(params=["memory", "sheets"])
def repo(request):
    r = MemoryRepo() if request.param == "memory" else sheets_repo()
    semayi_hazirla(r)
    return r


def test_append_ve_read(repo):
    repo.append_rows(schema.VARYANTLAR, [
        {"varyant_id": "VAR-1", "urun_id": "URN-1", "renk": "Ceviz", "ebat": "160x200",
         "alis_fiyat": Decimal("1000.005"), "satis_fiyat": Decimal("1500"),
         "kritik_seviye": 2, "aktif": True},
    ])
    [v] = repo.read(schema.VARYANTLAR)
    assert v["alis_fiyat"] == 1000.01  # ROUND_HALF_UP, sayı olarak
    assert v["satis_fiyat"] == 1500
    assert v["aktif"] == 1
    assert list(v) == schema.kolonlar(schema.VARYANTLAR)


def test_eksik_kolon_bos_yazilir_ve_tarih_iso(repo):
    repo.append_rows(schema.TAKSITLER, [{"taksit_id": "TKS-1", "vade": date(2027, 1, 31)}])
    [t] = repo.read(schema.TAKSITLER)
    assert t["vade"] == "2027-01-31"
    assert t["odenen"] == ""


def test_telefon_metin_olarak_kalir(repo):
    repo.append_rows(schema.CARILER, [{"cari_id": "CAR-1", "tip": "MUSTERI",
                                      "ad": "Ali", "telefon": "05321234567"}])
    assert repo.find(schema.CARILER, "CAR-1")["telefon"] == "05321234567"


def test_bilinmeyen_kolon_hicbir_sey_yazmaz(repo):
    with pytest.raises(RepoHatasi):
        repo.append_rows(schema.URUNLER, [
            {"urun_id": "URN-1", "ad": "Dolap"},
            {"urun_id": "URN-2", "tc_kimlik": "1"},
        ])
    assert repo.read(schema.URUNLER) == []


def test_update(repo):
    repo.append_rows(schema.TAKSITLER, [
        {"taksit_id": "TKS-1", "tutar": Decimal("100"), "odenen": 0, "durum": "BEKLIYOR"},
        {"taksit_id": "TKS-2", "tutar": Decimal("100"), "odenen": 0, "durum": "BEKLIYOR"},
    ])
    repo.update(schema.TAKSITLER, "TKS-2", {"odenen": Decimal("40"), "durum": "KISMI"})
    t1, t2 = repo.read(schema.TAKSITLER)
    assert (t1["odenen"], t1["durum"]) == (0, "BEKLIYOR")
    assert (t2["odenen"], t2["durum"]) == (40, "KISMI")


def test_update_hatalari(repo):
    with pytest.raises(RepoHatasi):
        repo.update(schema.TAKSITLER, "YOK", {"durum": "ODENDI"})
    with pytest.raises(RepoHatasi):
        repo.update(schema.LOG, "x", {"detay": "a"})
    repo.append_rows(schema.URUNLER, [{"urun_id": "URN-1"}])
    with pytest.raises(RepoHatasi):
        repo.update(schema.URUNLER, "URN-1", {"urun_id": "URN-2"})


def test_read_kopya_dondurur(repo):
    repo.append_rows(schema.URUNLER, [{"urun_id": "URN-1", "ad": "Dolap"}])
    repo.read(schema.URUNLER)[0]["ad"] = "değişti"
    assert repo.read(schema.URUNLER)[0]["ad"] == "Dolap"


def test_silme_yontemi_yok():
    for sinif in (MemoryRepo, SheetsRepo):
        assert not any(a.startswith(("delete", "sil", "remove")) for a in dir(sinif))


def test_semayi_hazirla_idempotent(repo):
    repo.append_rows(schema.URUNLER, [{"urun_id": "URN-1", "ad": "Dolap"}])
    rapor = semayi_hazirla(repo)
    assert all(rapor[s] == "mevcut" for s in schema.SEKMELER)
    assert rapor["perakende_cari"] == "yok"  # Perakende Müşteri artık oluşturulmaz
    assert repo.read(schema.CARILER) == []
    assert len(repo.read(schema.URUNLER)) == 1


def test_eski_perakende_bir_kez_silindi_isaretlenir(repo):
    repo.append_rows(schema.CARILER, [{"cari_id": schema.PERAKENDE_CARI_ID, "tip": "MUSTERI",
                                       "ad": schema.PERAKENDE_CARI_AD}])
    assert semayi_hazirla(repo)["perakende_cari"] == "silindi"
    c = repo.find(schema.CARILER, schema.PERAKENDE_CARI_ID)
    assert str(c["aktif"]) in ("-1", "-1.0") and c["ad"] == schema.PERAKENDE_CARI_AD
    loglar = [x for x in repo.read(schema.LOG) if x["eylem"] == "CARI_SIL"]
    assert len(loglar) == 1 and loglar[0]["kayit_id"] == schema.PERAKENDE_CARI_ID
    assert semayi_hazirla(repo)["perakende_cari"] == "silinmiş"  # ikinci kez yazmaz
    assert len(repo.read(schema.CARILER)) == 1
    assert len([x for x in repo.read(schema.LOG) if x["eylem"] == "CARI_SIL"]) == 1


def test_ilk_kurulum_raporu():
    r = sheets_repo()
    rapor = semayi_hazirla(r)
    assert all(rapor[s] == "olusturuldu" for s in schema.SEKMELER)
    assert rapor["perakende_cari"] == "yok"
    ws = r._ss.sayfalar[schema.CARILER]
    assert ws.satirlar[0] == schema.kolonlar(schema.CARILER)


def test_bos_sekmeye_baslik_yazilir():
    ss = FakeSpreadsheet([FakeWorksheet(schema.URUNLER)])
    r = SheetsRepo(ss)
    assert r.sekme_hazirla(schema.URUNLER) == "baslik_yazildi"
    assert ss.sayfalar[schema.URUNLER].satirlar == [schema.kolonlar(schema.URUNLER)]


def test_farkli_baslik_dokunulmaz():
    ws = FakeWorksheet(schema.URUNLER, [["x", "y"], ["1", "2"]])
    r = SheetsRepo(FakeSpreadsheet([ws]))
    with pytest.raises(RepoHatasi):
        r.sekme_hazirla(schema.URUNLER)
    with pytest.raises(RepoHatasi):
        r.read(schema.URUNLER)
    assert ws.satirlar == [["x", "y"], ["1", "2"]]


def test_eksik_sekme_hatasi():
    with pytest.raises(RepoHatasi, match="init_sheets"):
        SheetsRepo(FakeSpreadsheet()).read(schema.URUNLER)
    with pytest.raises(RepoHatasi, match="init_sheets"):
        MemoryRepo(tum_sekmeler=False).read(schema.URUNLER)


def test_sheets_tek_append_cagrisi_ve_bos_satir_atlama():
    r = sheets_repo()
    semayi_hazirla(r)
    ws = r._ss.sayfalar[schema.STOK_HAREKETLERI]
    r.append_rows(schema.STOK_HAREKETLERI, [{"hareket_id": f"STH-{i}", "miktar": -1} for i in range(5)])
    assert ws.cagri["append_rows"] == 1
    ws.satirlar.insert(2, ["", "", ""])  # elle bırakılmış boş satır
    ws.satirlar[3] = ws.satirlar[3][:2]  # sondaki boş hücreleri kırpılmış satır
    kayitlar = r.read(schema.STOK_HAREKETLERI)
    assert len(kayitlar) == 5
    assert kayitlar[1]["miktar"] == ""


def test_kota_429_ucustel_bekleme_ve_basari():
    beklemeler = []
    r = SheetsRepo(FakeSpreadsheet(), bekle=beklemeler.append)
    semayi_hazirla(r)
    r._ss.sayfalar[schema.LOG].kota_hatasi = 2
    r.append_rows(schema.LOG, [{"zaman": "2026-12-09 10:00:00", "eylem": "TEST"}])
    assert beklemeler == [2, 4]
    assert len(r.read(schema.LOG)) == 1


def test_kota_6_denemeden_sonra_anlasilir_hata():
    beklemeler = []
    r = SheetsRepo(FakeSpreadsheet(), bekle=beklemeler.append)
    semayi_hazirla(r)
    r._ss.sayfalar[schema.LOG].kota_hatasi = 10
    with pytest.raises(RepoHatasi, match="kota"):
        r.read(schema.LOG)
    assert beklemeler == [2, 4, 8, 16, 32]  # 6 deneme ≈ 1 dk (Google kotası dakikalık)


def test_kota_disi_hata_tekrar_denenmez():
    class Patla:
        title = schema.LOG
        def get_values(self, **kw):
            raise ValueError("başka hata")
    r = SheetsRepo(FakeSpreadsheet([Patla()]), bekle=lambda s: pytest.fail("beklememeli"))
    with pytest.raises(ValueError):
        r.read(schema.LOG)


def test_eski_tabloya_yeni_sekme_eklenir_veriye_dokunulmaz():
    """Faz 3 öncesi kurulmuş tablo: init yalnızca eksik sekmeyi oluşturur."""
    eski = [s for s in schema.SEKMELER if s != schema.TAHSILAT_DAGITIMLARI]
    ss = FakeSpreadsheet()
    r = SheetsRepo(ss)
    semayi_hazirla(r, eski)
    r.append_rows(schema.TAKSITLER, [{"taksit_id": "TKS-1", "tutar": 100}])
    rapor = semayi_hazirla(r)
    assert rapor[schema.TAHSILAT_DAGITIMLARI] == "olusturuldu"
    assert all(rapor[s] == "mevcut" for s in eski)
    assert len(r.read(schema.TAKSITLER)) == 1


# ---------------------------------------------------------------------------
# Hız: API istek sayısı
# ---------------------------------------------------------------------------
def _hazir_tablo():
    r = sheets_repo()
    semayi_hazirla(r)
    r.append_rows(schema.CARILER, [{"cari_id": "CAR-1", "tip": "MUSTERI", "ad": "Ayşe"}])
    ss = r._ss
    ss.cagri = {k: 0 for k in ss.cagri}
    for ws in ss.sayfalar.values():
        ws.cagri["get_values"] = 0
    return ss


def test_acilista_hazir_tablo_iki_istekle_kontrol_edilir():
    ss = _hazir_tablo()
    r = SheetsRepo(ss, bekle=lambda s: None)
    rapor = r.sekmeleri_hazirla(list(schema.SEKMELER))
    assert all(v == "mevcut" for v in rapor.values())
    assert ss.cagri == {"worksheets": 1, "values_batch_get": 1}
    assert sum(ws.cagri["get_values"] for ws in ss.sayfalar.values()) == 0


def test_hizli_kontrol_eksik_sekmeyi_yine_olusturur():
    ss = _hazir_tablo()
    del ss.sayfalar[schema.TESLIMATLAR]
    rapor = SheetsRepo(ss, bekle=lambda s: None).sekmeleri_hazirla(list(schema.SEKMELER))
    assert rapor[schema.TESLIMATLAR] == "olusturuldu"
    assert ss.sayfalar[schema.TESLIMATLAR].satirlar[0] == schema.kolonlar(schema.TESLIMATLAR)


def test_kilit_icinde_tum_sekmeler_tek_istekte_okunur():
    ss = _hazir_tablo()
    r = SheetsRepo(ss, bekle=lambda s: None)
    with r.kilit():
        for s in schema.SEKMELER:
            if s != schema.LOG:
                r.read(s)
        r.read(schema.CARILER)
        assert ss.cagri["values_batch_get"] == 1
        r.read(schema.LOG)                       # log yalnızca istenince, ayrıca okunur
        r.read(schema.LOG)
    assert ss.cagri["values_batch_get"] == 2
    assert sum(ws.cagri["get_values"] for ws in ss.sayfalar.values()) == 0


def test_onbellekli_okuma_tek_istek_ve_yazimdan_sonra_yenilenir():
    ss = _hazir_tablo()
    r = SheetsRepo(ss, onbellek=True, bekle=lambda s: None)
    for _ in range(3):
        for s in schema.SEKMELER:
            r.read(s)
    assert ss.cagri["values_batch_get"] == 2     # log ayrı: yalnızca istenince okunur
    r.append_rows(schema.LOG, [{"zaman": "2026-12-11 10:00:00", "eylem": "TEST"}])
    assert len(r.read(schema.LOG)) == 1          # yazımdan sonra taze veri
    assert ss.cagri["values_batch_get"] == 4


def test_toplu_okumada_eksik_sekme_yalniz_o_sekmede_hata():
    ss = _hazir_tablo()
    del ss.sayfalar[schema.TESLIMATLAR]
    r = SheetsRepo(ss, bekle=lambda s: None)
    with r.kilit():
        assert r.read(schema.CARILER)
        with pytest.raises(RepoHatasi, match="bulunamadı"):
            r.read(schema.TESLIMATLAR)


def test_donen_satiri_degistirmek_onbellegi_bozmaz():
    ss = _hazir_tablo()
    r = SheetsRepo(ss, bekle=lambda s: None)
    with r.kilit():
        satir = r.read(schema.CARILER)[0]
        satir["ad"] = "DEĞİŞTİ"
        r.read(schema.CARILER).append({"x": 1})
        assert r.read(schema.CARILER)[0]["ad"] == "Ayşe"
        assert len(r.read(schema.CARILER)) == 1


def test_sonradan_eklenen_kolon_basliga_eklenir_veri_korunur():
    """Eski şemadaki cariler sekmesi (aktif kolonu yok): başlığa kolon eklenir,
    mevcut satırlar aynen kalır ve aktif boş okunur."""
    eski = [k for k in schema.kolonlar(schema.CARILER) if k != "aktif"]
    ws = FakeWorksheet(schema.CARILER, [eski, ["CAR-1", "MUSTERI", "Ali", "", "", "", "2026-01-01"]])
    r = SheetsRepo(FakeSpreadsheet([ws]))
    assert r.sekme_hazirla(schema.CARILER) == "kolon_eklendi"
    assert ws.satirlar[0] == schema.kolonlar(schema.CARILER)
    assert ws.satirlar[1] == ["CAR-1", "MUSTERI", "Ali", "", "", "", "2026-01-01"]
    assert r.find(schema.CARILER, "CAR-1")["aktif"] == ""
    assert r.sekme_hazirla(schema.CARILER) == "mevcut"
