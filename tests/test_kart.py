"""Kredi kartları: tanım, kartla gider/ödeme/alış, limit, kart borcu ödemesi, iptal, ekstre."""
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from core import schema
from services import alis, dokum, gider, iptal, kart, odeme, rapor
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, kasa, katalog, tedarikci
from utils.tarih import TZ, bugun

D = Decimal


@pytest.fixture
def kk(repo):
    return kart.kart_ekle(repo, K, ad="Ziraat Ticari", limit=50000, kesim_gunu=10,
                          son_odeme_gunu=20)


def _kart(repo, kid):
    return kart.kart(repo, kid)


# ---------------------------------------------------------------------------
# Tanım
# ---------------------------------------------------------------------------
def test_kart_ekle_ve_guncelle(repo, kk):
    k = _kart(repo, kk)
    assert kk.startswith(schema.KART_ONEKI)
    assert (k.ad, k.limit, k.borc, k.kalan_limit, k.aktif) == ("Ziraat Ticari", D(50000), 0,
                                                                D(50000), True)
    kart.kart_guncelle(repo, K, kk, ad="Ziraat İşletme", limit=60000, kesim_gunu=None,
                       son_odeme_gunu=None, aktif=False)
    k = _kart(repo, kk)
    assert (k.ad, k.limit, k.aktif, k.kesim_gunu, k.son_kesim) == ("Ziraat İşletme", D(60000),
                                                                    False, None, None)
    assert kart.kartlar(repo, yalniz_aktif=True) == []


def test_kart_tanim_hatalari(repo, kk):
    with pytest.raises(IsKuraliHatasi, match="kart numarası"):
        kart.kart_ekle(repo, K, ad="4543 1234 5678 9012", limit=1000)
    with pytest.raises(IsKuraliHatasi, match="zaten var"):
        kart.kart_ekle(repo, K, ad="ziraat ticari", limit=1000)
    with pytest.raises(IsKuraliHatasi, match="birlikte"):
        kart.kart_ekle(repo, K, ad="Garanti", limit=1000, kesim_gunu=5)
    with pytest.raises(IsKuraliHatasi):
        kart.kart_ekle(repo, K, ad="Garanti", limit=0)
    with pytest.raises(IsKuraliHatasi, match="1 ile 31"):
        kart.kart_ekle(repo, K, ad="Garanti", limit=100, kesim_gunu=32, son_odeme_gunu=5)


# ---------------------------------------------------------------------------
# Kartla para çıkışı
# ---------------------------------------------------------------------------
def test_kartla_gider_kasaya_dokunmaz_kart_borcunu_artirir(repo, kk):
    gid = gider.gider(repo, K, kategori="Nakliye", tutar=1200, odeme_hesabi=kk)
    assert kasa(repo) == {}
    k = _kart(repo, kk)
    assert (k.borc, k.kalan_limit) == (D(1200), D(48800))
    assert repo.find(schema.ISLEMLER, gid)["odeme_hesabi"] == kk
    # Gider raporuna girer
    g = bugun()
    assert rapor.donem_ozeti(repo, g, g).gider == D(1200)


def test_kartla_tedarikci_odemesi(repo, kk):
    t = tedarikci(repo)
    odeme.odeme(repo, K, cari_id=t, tutar=7000, odeme_hesabi=kk)
    assert kasa(repo) == {}
    assert _kart(repo, kk).borc == D(7000)
    h = [x for x in repo.read(schema.CARI_HAREKETLERI) if x["cari_id"] == t]
    assert D(str(h[0]["borc"])) == D(7000)
    # Cari dökümünde ödeme şekli kart olarak görünür
    d = dokum.cari_dokumu(repo, t)
    assert d.islemler[0].odemeler == {"Kredi kartı (Ziraat Ticari)": D(-7000)}
    assert "Kredi kartı (Ziraat Ticari)" in d.islemler[0].odeme_sekli
    assert dokum.dokum_excel(d)


def test_kartla_pesin_alis_ve_limit(repo, kk):
    _, a, _ = katalog(repo)
    t = tedarikci(repo)
    alis.alis(repo, K, cari_id=t, satirlar=[{"varyant_id": a, "adet": 2, "birim_fiyat": 1000}],
              pesin=True, odeme_hesabi=kk)
    assert _kart(repo, kk).borc == D(2000) and kasa(repo) == {}
    with pytest.raises(IsKuraliHatasi, match="kalan limiti"):
        alis.alis(repo, K, cari_id=t, satirlar=[{"varyant_id": a, "adet": 49, "birim_fiyat": 1000}],
                  pesin=True, odeme_hesabi=kk)
    assert _kart(repo, kk).borc == D(2000)


def test_limit_asimi_ve_pasif_kart_engellenir(repo, kk):
    with pytest.raises(IsKuraliHatasi, match="kalan limiti"):
        gider.gider(repo, K, kategori="Kira", tutar=50000.01, odeme_hesabi=kk)
    gider.gider(repo, K, kategori="Kira", tutar=50000, odeme_hesabi=kk)  # tam limit olur
    assert _kart(repo, kk).kalan_limit == 0
    assert kart.limit_uyarisi(repo, kk, 1)
    kart.kart_guncelle(repo, K, kk, ad="Ziraat Ticari", limit=90000, kesim_gunu=10,
                       son_odeme_gunu=20, aktif=False)
    with pytest.raises(IsKuraliHatasi, match="pasif"):
        gider.gider(repo, K, kategori="Kira", tutar=10, odeme_hesabi=kk)
    with pytest.raises(IsKuraliHatasi, match="bulunamadı"):
        gider.gider(repo, K, kategori="Kira", tutar=10, odeme_hesabi="KRT-YOK")


# ---------------------------------------------------------------------------
# Kart borcu ödemesi, açılış borcu, iptal
# ---------------------------------------------------------------------------
def test_kart_borcu_odemesi_bankadan(repo, kk):
    gider.gider(repo, K, kategori="Elektrik", tutar=3000, odeme_hesabi=kk)
    oid = kart.kart_borcu_ode(repo, K, kart_id=kk, tutar=2500, odeme_hesabi="BANKA")
    assert oid.startswith("KKO-")
    assert kasa(repo) == {"BANKA": D(-2500)}
    assert _kart(repo, kk).borc == D(500)
    # Gider sayılmaz
    g = bugun()
    assert rapor.donem_ozeti(repo, g, g).gider == D(3000)
    with pytest.raises(IsKuraliHatasi):
        kart.kart_borcu_ode(repo, K, kart_id=kk, tutar=10, odeme_hesabi=kk)


def test_ayni_kimlikle_yeniden_deneme_cift_yazmaz(repo, kk):
    kimlik = "KKO-20261212-ABCDEF01"
    kart.kart_borcu_ode(repo, K, kart_id=kk, tutar=100, odeme_hesabi="NAKIT", islem_id=kimlik)
    kart.kart_borcu_ode(repo, K, kart_id=kk, tutar=100, odeme_hesabi="NAKIT", islem_id=kimlik)
    assert len(repo.read(schema.KART_HAREKETLERI)) == 1 and kasa(repo) == {"NAKIT": D(-100)}


def test_baslangic_borcu_tek_ve_iptal_edilebilir(repo, kk):
    aid = kart.kart_acilis_borcu(repo, K, kart_id=kk, tutar=12000, tarih=bugun())
    assert _kart(repo, kk).borc == D(12000) and kasa(repo) == {}
    with pytest.raises(IsKuraliHatasi, match="zaten girilmiş"):
        kart.kart_acilis_borcu(repo, K, kart_id=kk, tutar=1)
    with pytest.raises(IsKuraliHatasi, match="ileri"):
        kart.kart_acilis_borcu(repo, K, kart_id=kk, tutar=1, tarih=bugun() + timedelta(days=1))
    iptal.iptal_et(repo, K, aid, "Yanlış tutar")
    assert _kart(repo, kk).borc == 0
    kart.kart_acilis_borcu(repo, K, kart_id=kk, tutar=11000)
    assert _kart(repo, kk).borc == D(11000)


def test_iptaller_kart_borcunu_geri_alir(repo, kk):
    t = tedarikci(repo)
    gid = gider.gider(repo, K, kategori="Nakliye", tutar=800, odeme_hesabi=kk)
    odm = odeme.odeme(repo, K, cari_id=t, tutar=1500, odeme_hesabi=kk)
    kko = kart.kart_borcu_ode(repo, K, kart_id=kk, tutar=1000, odeme_hesabi="BANKA")
    assert _kart(repo, kk).borc == D(1300)
    for iid in (gid, odm, kko):
        iptal.iptal_et(repo, K, iid, "deneme")
    assert _kart(repo, kk).borc == 0
    assert all(v == 0 for v in kasa(repo).values())
    tersler = [h for h in repo.read(schema.KART_HAREKETLERI) if str(h["aciklama"]).startswith("İptal")]
    assert len(tersler) == 3
    # Yeniden iptal denemesi engellenir, ters kayıt çoğalmaz
    with pytest.raises(IsKuraliHatasi):
        iptal.iptal_et(repo, K, gid, "tekrar")
    assert len(repo.read(schema.KART_HAREKETLERI)) == 6


def test_hareket_listesi_yuruyen_borc(repo, kk):
    t = tedarikci(repo, ad="Anka Metal")
    gider.gider(repo, K, kategori="Nakliye", tutar=800, odeme_hesabi=kk)
    odeme.odeme(repo, K, cari_id=t, tutar=1500, odeme_hesabi=kk)
    kart.kart_borcu_ode(repo, K, kart_id=kk, tutar=1000, odeme_hesabi="BANKA")
    devir, hs = kart.hareketler(repo, kk)
    assert devir == 0
    assert [(h.tur, h.kime, h.tutar, h.borc) for h in hs] == [
        ("Gider", "Nakliye", D(800), D(800)),
        ("Ödeme", "Anka Metal", D(1500), D(2300)),
        ("Kart borcu ödemesi", "Banka", D(-1000), D(1300)),
    ]
    assert kart.hesap_adi(repo, kk) == "💳 Ziraat Ticari"
    assert kart.hesap_adi(repo, "BANKA") == "Banka"


# ---------------------------------------------------------------------------
# Ekstre: kesim ve son ödeme tarihleri
# ---------------------------------------------------------------------------
def test_kesim_ve_son_odeme_tarihleri():
    assert kart.son_kesim_tarihi(10, date(2026, 12, 12)) == date(2026, 12, 10)
    assert kart.son_kesim_tarihi(15, date(2026, 12, 12)) == date(2026, 11, 15)
    assert kart.son_kesim_tarihi(31, date(2027, 3, 1)) == date(2027, 2, 28)   # ay sonu taşması
    assert kart.son_kesim_tarihi(15, date(2027, 1, 5)) == date(2026, 12, 15)  # yıl geçişi
    assert kart.son_odeme_tarihi(date(2026, 12, 10), 10, 20) == date(2026, 12, 20)
    assert kart.son_odeme_tarihi(date(2026, 12, 25), 25, 5) == date(2027, 1, 5)
    assert kart.son_odeme_tarihi(date(2027, 1, 31), 31, 30) == date(2027, 2, 28)


def _z(gun: date) -> datetime:
    return datetime(gun.year, gun.month, gun.day, 12, 0, tzinfo=TZ)


def test_ekstre_borcu_ve_donem_harcamasi(repo, kk):
    g = bugun()
    kesim = kart.son_kesim_tarihi(10, g)
    once = kesim - timedelta(days=3)
    gider.gider(repo, K, kategori="Kira", tutar=4000, odeme_hesabi=kk, zaman=_z(once))
    k = kart.kartlar(repo, bugun_=g)[0]
    assert (k.son_kesim, k.donem_borcu) == (kesim, D(4000))
    assert k.son_odeme_tarihi == kart.son_odeme_tarihi(kesim, 10, 20)
    # Kesimden sonra (bugün) harcama: sonraki ekstreye; kısmi ödeme ekstre borcunu düşürür
    if g > kesim:
        gider.gider(repo, K, kategori="Nakliye", tutar=500, odeme_hesabi=kk)
        kart.kart_borcu_ode(repo, K, kart_id=kk, tutar=1500, odeme_hesabi="BANKA")
        k = kart.kartlar(repo, bugun_=g)[0]
        assert (k.donem_borcu, k.donem_harcamasi, k.borc) == (D(2500), D(500), D(3000))


def test_geciken_ekstre(repo):
    kid = kart.kart_ekle(repo, K, ad="Garanti", limit=10000, kesim_gunu=1, son_odeme_gunu=2)
    g = date(2026, 12, 12)
    gider.gider(repo, K, kategori="Kira", tutar=100, odeme_hesabi=kid,
                zaman=_z(date(2026, 11, 20)))
    k = kart.kartlar(repo, bugun_=g)[0]
    assert k.son_kesim == date(2026, 12, 1) and k.son_odeme_tarihi == date(2026, 12, 2)
    assert k.donem_borcu == D(100)
