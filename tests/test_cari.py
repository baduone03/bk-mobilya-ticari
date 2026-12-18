from datetime import date
from decimal import Decimal

import pytest

from core import schema
from services import cari
from services.ortak import IsKuraliHatasi
from tests.yardimci import eski_perakende

K = "test@example.com"


def test_cari_ekle_telefon_normalize_ve_log_gizliligi(repo):
    cid = cari.cari_ekle(repo, K, tip="MUSTERI", ad="Ayşe Yılmaz",
                         telefon="+90 532 123 45 67", adres="Atakum")
    c = repo.find(schema.CARILER, cid)
    assert c["telefon"] == "05321234567" and c["adres"] == "Atakum"
    log = repo.read(schema.LOG)[-1]
    assert log["eylem"] == "CARI_EKLE"
    assert "532" not in log["detay"] and "Atakum" not in log["detay"]


def test_hatali_girisler(repo):
    with pytest.raises(IsKuraliHatasi, match="Telefon"):
        cari.cari_ekle(repo, K, tip="MUSTERI", ad="A", telefon="123")
    with pytest.raises(IsKuraliHatasi, match="tipi"):
        cari.cari_ekle(repo, K, tip="BAYI", ad="A")
    with pytest.raises(IsKuraliHatasi, match="Ad"):
        cari.cari_ekle(repo, K, tip="MUSTERI", ad="")


def test_ayni_ad_ve_ayni_telefon_engellenir(repo):
    cari.cari_ekle(repo, K, tip="MUSTERI", ad="Ali Kaya", telefon="0532 111 22 33")
    with pytest.raises(IsKuraliHatasi, match="aynı telefon"):
        cari.cari_ekle(repo, K, tip="MUSTERI", ad=" ali kaya ", telefon="+905321112233")
    # telefonsuz iki aynı ad ayırt edilemez → engel
    cari.cari_ekle(repo, K, tip="MUSTERI", ad="Veli")
    with pytest.raises(IsKuraliHatasi, match="telefonsuz"):
        cari.cari_ekle(repo, K, tip="MUSTERI", ad="veli")


def test_ayni_ad_farkli_telefon_eklenir_ve_uyari_verilir(repo):
    assert cari.ayni_ad_uyarisi(repo, "MUSTERI", "Ali Kaya") is None
    a1 = cari.cari_ekle(repo, K, tip="MUSTERI", ad="Ali Kaya", telefon="0532 111 22 33")
    uyari = cari.ayni_ad_uyarisi(repo, "MUSTERI", "ali kaya")
    assert uyari and "Ali Kaya (…2233)" in uyari
    a2 = cari.cari_ekle(repo, K, tip="MUSTERI", ad="Ali Kaya", telefon="0533 444 55 66")
    a3 = cari.cari_ekle(repo, K, tip="MUSTERI", ad="Ali Kaya")  # biri telefonsuz olabilir
    assert len({a1, a2, a3}) == 3
    # aynı ad başka tipte uyarı vermez
    assert cari.ayni_ad_uyarisi(repo, "TEDARIKCI", "Ali Kaya") is None
    cari.cari_ekle(repo, K, tip="TEDARIKCI", ad="Ali Kaya", telefon="0532 111 22 33")


def test_etiket_son_dort_hane(repo):
    a1 = cari.cari_ekle(repo, K, tip="MUSTERI", ad="Ali Kaya", telefon="0532 111 22 33")
    a2 = cari.cari_ekle(repo, K, tip="MUSTERI", ad="Ali Kaya", telefon="0533 444 55 66")
    etiketler = {c.cari_id: c.etiket for c in cari.cari_listesi(repo)}
    assert etiketler[a1] == "Ali Kaya (…2233)" and etiketler[a2] == "Ali Kaya (…5566)"
    assert schema.PERAKENDE_CARI_ID not in etiketler  # Perakende Müşteri kaldırıldı


def test_guncellemede_ayni_ad_telefon_engeli(repo):
    a1 = cari.cari_ekle(repo, K, tip="MUSTERI", ad="Ali", telefon="05321112233")
    a2 = cari.cari_ekle(repo, K, tip="MUSTERI", ad="Ali", telefon="05334445566")
    with pytest.raises(IsKuraliHatasi, match="aynı telefon"):
        cari.cari_guncelle(repo, K, a2, ad="Ali", telefon="0532 111 22 33")
    cari.cari_guncelle(repo, K, a1, ad="Ali", telefon="05321112233", adres="Yeni")  # kendisi sayılmaz
    assert cari.ayni_ad_uyarisi(repo, "MUSTERI", "Ali", haric=a1).count("…5566") == 1


def test_guncelle(repo):
    cid = cari.cari_ekle(repo, K, tip="TEDARIKCI", ad="Kaya Mobilya")
    cari.cari_guncelle(repo, K, cid, ad="Kaya Mobilya A.Ş.", telefon="0362 111 22 33")
    c = repo.find(schema.CARILER, cid)
    assert c["ad"] == "Kaya Mobilya A.Ş." and c["telefon"] == "03621112233"
    assert c["tip"] == "TEDARIKCI"
    eski_perakende(repo)
    with pytest.raises(IsKuraliHatasi, match="sabit"):
        cari.cari_guncelle(repo, K, schema.PERAKENDE_CARI_ID, ad="X")
    with pytest.raises(IsKuraliHatasi, match="bulunamadı"):
        cari.cari_guncelle(repo, K, "YOK", ad="X")


def test_liste_perakende_yok_ve_tip_filtresi(repo):
    eski_perakende(repo)  # eski tabloda işaretsiz kalmış olsa da listede görünmez
    cari.cari_ekle(repo, K, tip="MUSTERI", ad="Zeynep")
    cari.cari_ekle(repo, K, tip="MUSTERI", ad="Ahmet")
    cari.cari_ekle(repo, K, tip="TEDARIKCI", ad="Bora")
    assert [c.ad for c in cari.cari_listesi(repo, "MUSTERI")] == ["Ahmet", "Zeynep"]
    assert [c.ad for c in cari.cari_listesi(repo, "TEDARIKCI")] == ["Bora"]


def _hareket(repo, cid, tarih, borc=0, alacak=0, hid=None):
    repo.append_rows(schema.CARI_HAREKETLERI, [{
        "hareket_id": hid or f"CRH-{tarih}-{borc}-{alacak}", "tarih": tarih,
        "cari_id": cid, "borc": Decimal(str(borc)), "alacak": Decimal(str(alacak)),
        "aciklama": "test",
    }])


def test_bakiye_borc_eksi_alacak(repo):
    m = cari.cari_ekle(repo, K, tip="MUSTERI", ad="M")
    t = cari.cari_ekle(repo, K, tip="TEDARIKCI", ad="T")
    _hareket(repo, m, "2026-12-01 10:00:00", borc=1000.10)
    _hareket(repo, m, "2026-12-02 10:00:00", alacak=300.05)
    _hareket(repo, t, "2026-12-02 10:00:00", alacak=500)
    assert cari.bakiye(repo, m) == Decimal("700.05")
    assert cari.bakiye(repo, t) == Decimal("-500.00")
    assert cari.bakiye(repo, schema.PERAKENDE_CARI_ID) == Decimal("0.00")
    liste = {c.cari_id: c.bakiye for c in cari.cari_listesi(repo)}
    assert liste[m] == Decimal("700.05")


def test_ekstre_tarih_araligi_ve_devir(repo):
    m = cari.cari_ekle(repo, K, tip="MUSTERI", ad="M")
    _hareket(repo, m, "2026-11-10 09:00:00", borc=1000)
    _hareket(repo, m, "2026-11-20 09:00:00", alacak=200)
    _hareket(repo, m, "2026-12-01 09:00:00", alacak=100)
    _hareket(repo, m, "2026-12-05 18:00:00", borc=50)
    _hareket(repo, m, "2026-12-20 09:00:00", alacak=10)
    e = cari.ekstre(repo, m, date(2026, 12, 1), date(2026, 12, 5))
    assert e.devir == Decimal("800.00")
    assert [s.bakiye for s in e.satirlar] == [Decimal("700.00"), Decimal("750.00")]
    assert (e.toplam_borc, e.toplam_alacak, e.son_bakiye) == (50, 100, Decimal("750.00"))
    tum = cari.ekstre(repo, m)
    assert tum.devir == 0 and tum.son_bakiye == cari.bakiye(repo, m) == Decimal("740.00")
    bos = cari.ekstre(repo, m, date(2027, 1, 1))
    assert bos.satirlar == [] and bos.son_bakiye == Decimal("740.00")
    with pytest.raises(IsKuraliHatasi):
        cari.ekstre(repo, m, date(2026, 12, 5), date(2026, 12, 1))


def test_bakiye_ozeti_cari_tipine_gore_ayri(repo):
    from decimal import Decimal as D
    from datetime import date
    from services import odeme, satis, stok, tahsilat
    u = stok.urun_ekle(repo, "t", ad="Masa")
    v = stok.varyant_ekle(repo, "t", urun_id=u, satis_fiyat=500, acilis_stogu=5)
    borclu = cari.cari_ekle(repo, "t", tip="MUSTERI", ad="Borçlu", telefon="05320000001")
    avansli = cari.cari_ekle(repo, "t", tip="MUSTERI", ad="Avanslı", telefon="05320000002")
    ted = cari.cari_ekle(repo, "t", tip="TEDARIKCI", ad="Tedarikçi")
    ted2 = cari.cari_ekle(repo, "t", tip="TEDARIKCI", ad="Tedarikçi 2")
    satis.acik_hesap_satis(repo, "t", cari_id=borclu, vade=date(2027, 1, 1),
                           satirlar=[{"varyant_id": v, "adet": 1, "birim_fiyat": 500}])
    tahsilat.tahsilat(repo, "t", cari_id=avansli, tutar=110, odeme_hesabi="NAKIT")  # 110 TL avans
    repo.append_rows("cari_hareketleri", [{"hareket_id": "CRH-T1", "tarih": "2026-12-01",
                                           "cari_id": ted, "borc": 0, "alacak": 900,
                                           "islem_id": "", "aciklama": "test"}])
    odeme.odeme(repo, "t", cari_id=ted2, tutar=50, odeme_hesabi="NAKIT")  # tedarikçide avans
    oz = cari.bakiye_ozeti(cari.cari_listesi(repo))
    assert oz.musteri_alacagimiz == D(500)
    assert oz.musteri_avanslari == D(110)
    assert oz.tedarikci_borcumuz == D(900)      # 110 TL müşteri avansı buraya karışmaz
    assert oz.tedarikci_avanslari == D(50)      # tedarikçi avansı müşteri alacağına karışmaz


def test_islemsiz_carinin_tipi_degistirilebilir(repo):
    """Yanlış tipte açılan cari, henüz işlem yoksa Düzenle'den düzeltilir."""
    cid = cari.cari_ekle(repo, K, tip="MUSTERI", ad="Toptancı Ahmet")
    assert cari.tip_degisebilir_mi(repo, cid)
    cari.cari_guncelle(repo, K, cid, ad="Toptancı Ahmet", tip="TEDARIKCI")
    assert repo.find(schema.CARILER, cid)["tip"] == "TEDARIKCI"
    assert "MUSTERI → TEDARIKCI" in repo.read(schema.LOG)[-1]["detay"]
    cari.cari_guncelle(repo, K, cid, ad="Toptancı Ahmet")          # tip verilmezse korunur
    assert repo.find(schema.CARILER, cid)["tip"] == "TEDARIKCI"
    assert not cari.tip_degisebilir_mi(repo, schema.PERAKENDE_CARI_ID)


def test_islemi_olan_carinin_tipi_degistirilemez(repo):
    from services import devir, iptal
    cid = cari.cari_ekle(repo, K, tip="MUSTERI", ad="Veli")
    iid = devir.devir(repo, K, cari_id=cid, tutar="1000", bize_borclu=True)
    assert not cari.tip_degisebilir_mi(repo, cid)
    with pytest.raises(IsKuraliHatasi, match="tipi değiştirilemez"):
        cari.cari_guncelle(repo, K, cid, ad="Veli", tip="TEDARIKCI")
    iptal.iptal_et(repo, K, iid, "Yanlış")                         # iptal edilmiş olsa da
    with pytest.raises(IsKuraliHatasi, match="tipi değiştirilemez"):
        cari.cari_guncelle(repo, K, cid, ad="Veli", tip="TEDARIKCI")
    cari.cari_guncelle(repo, K, cid, ad="Veli Bey", tip="MUSTERI")  # aynı tip: sorun yok
    assert repo.find(schema.CARILER, cid)["ad"] == "Veli Bey"


# ---------------------------------------------------------------------------
# Cari silme (kayıt tabloda kalır, aktif = -1)
# ---------------------------------------------------------------------------
def test_cari_sil_listelerden_kalkar_kayit_kalir(repo):
    from services.ortak import cari_silindi_mi
    r = repo
    cid = cari.cari_ekle(r, "test", tip="MUSTERI", ad="Yanlış Kayıt")
    assert cari.silme_engeli(r, cid) is None
    cari.cari_sil(r, "test", cid)
    assert cid not in {c.cari_id for c in cari.cari_listesi(r)}
    assert cid in {c.cari_id for c in cari.cari_listesi(r, silinenler=True)}
    assert cari_silindi_mi(r.find(schema.CARILER, cid))
    assert any(l["eylem"] == "CARI_SIL" and l["kayit_id"] == cid for l in r.read(schema.LOG))
    with pytest.raises(IsKuraliHatasi, match="zaten silinmiş"):
        cari.cari_sil(r, "test", cid)
    with pytest.raises(IsKuraliHatasi, match="silinmiş"):
        cari.cari_guncelle(r, "test", cid, ad="X")
    # aynı adla yeni cari açılabilir (silinen sayılmaz)
    assert cari.ayni_ad_uyarisi(r, "MUSTERI", "Yanlış Kayıt") is None
    cari.cari_ekle(r, "test", tip="MUSTERI", ad="Yanlış Kayıt")


def test_cari_sil_engelleri_ve_yeni_islem_engeli(repo):
    from services import devir, tahsilat
    r = repo
    eski_perakende(r)
    with pytest.raises(IsKuraliHatasi, match="sabit"):
        cari.cari_sil(r, "test", schema.PERAKENDE_CARI_ID)
    cid = cari.cari_ekle(r, "test", tip="MUSTERI", ad="Borçlu")
    devir.devir(r, "test", cari_id=cid, tutar=500, bize_borclu=True)
    with pytest.raises(IsKuraliHatasi, match="hesabı kapalı değil"):
        cari.cari_sil(r, "test", cid)
    tahsilat.tahsilat(r, "test", cari_id=cid, tutar=500, odeme_hesabi="NAKIT")
    cari.cari_sil(r, "test", cid)   # hesap kapandı: silinebilir
    with pytest.raises(Exception, match="silinmiş bir cari"):   # modül yeniden yüklenebilir
        tahsilat.tahsilat(r, "test", cari_id=cid, tutar=10, odeme_hesabi="NAKIT")
