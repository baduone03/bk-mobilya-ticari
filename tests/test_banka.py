"""Banka hesapları: tanım, bankaya göre kasa hareketleri, QNBpay → banka, iptal."""
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from core import schema
from services import (
    alis, banka, dokum, gider, iptal, kasa as kasa_srv, odeme, rapor, satis, tahsilat, taksit,
)
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, kasa, katalog, musteri, tedarikci
from utils.tarih import bugun, sonraki_is_gunu

D = Decimal
GECEN = datetime(2026, 1, 5, 10, 0)   # Pazartesi: QNBpay parası bankaya çoktan geçmiş


@pytest.fixture
def ortam(repo):
    _, a, _ = katalog(repo)
    m = musteri(repo)
    t = tedarikci(repo)
    satis.acik_hesap_satis(repo, K, cari_id=m, vade=date(2026, 12, 31),
                           satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    alis.alis(repo, K, cari_id=t, pesin=False,
              satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 2000}])
    z = banka.banka_ekle(repo, K, ad="Ziraat")
    g = banka.banka_ekle(repo, K, ad="Garanti", aciklama="ticari")
    return {"m": m, "t": t, "a": a, "z": z, "g": g}


def test_banka_tanimi(repo):
    z = banka.banka_ekle(repo, K, ad="Ziraat")
    assert z.startswith("BNK-")
    with pytest.raises(IsKuraliHatasi, match="zaten var"):
        banka.banka_ekle(repo, K, ad=" ziraat ")
    with pytest.raises(IsKuraliHatasi, match="IBAN"):
        banka.banka_ekle(repo, K, ad="TR12 0001 0002 0003")
    with pytest.raises(IsKuraliHatasi, match="boş"):
        banka.banka_ekle(repo, K, ad="  ")
    banka.banka_guncelle(repo, K, z, ad="Ziraat Bankası", aktif=False)
    b = banka.bankalar(repo)[0]
    assert b.ad == "Ziraat Bankası" and not b.aktif
    assert banka.bankalar(repo, pasifler=False) == []
    assert any(r["eylem"] == "BANKA_EKLE" for r in repo.read(schema.LOG))


def test_bankaya_tahsilat_ve_banka_bakiyeleri(repo, ortam):
    m, z, g = ortam["m"], ortam["z"], ortam["g"]
    # banka tanımlıyken Banka seçilip banka seçilmezse engellenir
    with pytest.raises(IsKuraliHatasi, match="seçin"):
        tahsilat.tahsilat(repo, K, cari_id=m, tutar=100, odeme_hesabi="BANKA")
    with pytest.raises(IsKuraliHatasi, match="yalnızca"):
        tahsilat.tahsilat(repo, K, cari_id=m, tutar=100, odeme_hesabi="NAKIT", banka_id=z)
    s = tahsilat.tahsilat(repo, K, cari_id=m, tutar=400, odeme_hesabi="BANKA", banka_id=z)
    assert s.banka_ad == "Ziraat"
    tahsilat.tahsilat(repo, K, cari_id=m, tutar=100, odeme_hesabi="BANKA", banka_id=g)
    assert banka.banka_bakiyeleri(repo) == {z: D("400.00"), g: D("100.00")}
    assert kasa(repo) == {"BANKA": D("500.00")}
    # hesap ekstresinde bankanın adı görünür
    e = dokum.hesap_hareketleri(repo, m)
    assert any(x.nasil == "Banka (Ziraat)" for x in e.satirlar)
    # banka süzgeci
    d = rapor.kasa_dokumu(repo, hesap="BANKA", banka=z)
    assert [h.tutar for h in d.hareketler] == [D("400.00")]
    assert d.hareketler[0].banka_ad == "Ziraat"


def test_pasif_bankaya_kayit_yapilamaz(repo, ortam):
    banka.banka_guncelle(repo, K, ortam["z"], ad="Ziraat", aktif=False)
    with pytest.raises(IsKuraliHatasi, match="pasif"):
        tahsilat.tahsilat(repo, K, cari_id=ortam["m"], tutar=100, odeme_hesabi="BANKA",
                          banka_id=ortam["z"])


def test_qnbpay_bankaya_aktarilir(repo, ortam):
    m, z = ortam["m"], ortam["z"]
    s = tahsilat.tahsilat(repo, K, cari_id=m, tutar=1000, odeme_hesabi="POS",
                          komisyon_orani="2,99", pos_taksit=1, banka_id=z, zaman=GECEN)
    assert s.komisyon == D("29.90") and s.banka_ad == "Ziraat"
    # para ve komisyon kesintisi Ziraat'te; POS'a hiç hareket yazılmaz
    assert kasa(repo) == {"BANKA": D("970.10")}
    assert banka.banka_bakiyeleri(repo) == {z: D("970.10")}
    i = repo.find(schema.ISLEMLER, s.islem_id)
    assert i["odeme_hesabi"] == "POS"
    assert taksit.acik_taksitler(repo, m)[0].odenen == D("1000.00")
    e = dokum.hesap_hareketleri(repo, m)
    assert any(x.nasil == "QNBpay → Ziraat" for x in e.satirlar)
    # aynı kimlikle tekrar: banka adı döner, çift kayıt yok
    s2 = tahsilat.tahsilat(repo, K, cari_id=m, tutar=1000, odeme_hesabi="POS",
                           komisyon_orani="2,99", banka_id=z, islem_id=s.islem_id)
    assert s2.zaten_kayitli and s2.banka_ad == "Ziraat"
    # silince banka bakiyesi geri döner (ters kayıtlar da aynı bankada)
    iptal.iptal_et(repo, K, s.islem_id, "")
    assert banka.banka_bakiyeleri(repo) == {z: D("0.00")}
    assert kasa(repo) == {"BANKA": D("0.00")}


def test_qnbpay_hem_bankaya_hem_cariye_aktarilamaz(repo, ortam):
    with pytest.raises(IsKuraliHatasi, match="hem bankaya hem cariye"):
        tahsilat.tahsilat(repo, K, cari_id=ortam["m"], tutar=100, odeme_hesabi="POS",
                          banka_id=ortam["z"], pos_aktarim_cari_id=ortam["t"])


def test_gider_odeme_alis_bankadan(repo, ortam):
    z, g, t, a = ortam["z"], ortam["g"], ortam["t"], ortam["a"]
    gider.gider(repo, K, kategori="Kira", tutar=300, odeme_hesabi="BANKA", banka_id=z)
    odeme.odeme(repo, K, cari_id=t, tutar=200, odeme_hesabi="BANKA", banka_id=g)
    alis.alis(repo, K, cari_id=t, pesin=True, odeme_hesabi="BANKA", banka_id=z,
              satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 50}])
    assert banka.banka_bakiyeleri(repo) == {z: D("-350.00"), g: D("-200.00")}
    with pytest.raises(IsKuraliHatasi, match="seçin"):
        gider.gider(repo, K, kategori="Kira", tutar=1, odeme_hesabi="BANKA")
    # nakitte banka gerekmez
    gider.gider(repo, K, kategori="Kira", tutar=1, odeme_hesabi="NAKIT")


def test_banka_virmani_ve_acilis(repo, ortam):
    z, g = ortam["z"], ortam["g"]
    kasa_srv.acilis_bakiyesi(repo, K, hesap="BANKA", banka_id=z, tutar=1000)
    kasa_srv.acilis_bakiyesi(repo, K, hesap="BANKA", banka_id=g, tutar=500)   # ayrı banka
    with pytest.raises(IsKuraliHatasi, match="Ziraat hesabının açılış"):
        kasa_srv.acilis_bakiyesi(repo, K, hesap="BANKA", banka_id=z, tutar=1)
    assert set(kasa_srv.gecerli_acilislar(repo)) == {f"BANKA:{z}", f"BANKA:{g}"}
    kasa_srv.virman(repo, K, kaynak="BANKA", hedef="BANKA", kaynak_banka_id=z,
                    hedef_banka_id=g, tutar=300)
    with pytest.raises(IsKuraliHatasi, match="aynı olamaz"):
        kasa_srv.virman(repo, K, kaynak="BANKA", hedef="BANKA", kaynak_banka_id=z,
                        hedef_banka_id=z, tutar=1)
    kasa_srv.virman(repo, K, kaynak="BANKA", hedef="NAKIT", kaynak_banka_id=g, tutar=100)
    assert banka.banka_bakiyeleri(repo) == {z: D("700.00"), g: D("700.00")}
    assert kasa(repo)["NAKIT"] == D("100.00")
    assert "Garanti bakiyesi" in kasa_srv.bakiye_uyarisi(repo, "BANKA", 5000, g)


def test_eski_banka_kayitlari_secilmemis_gorunur(repo):
    # banka tanımlı değilken Banka eski davranışla çalışır
    gider.gider(repo, K, kategori="Kira", tutar=10, odeme_hesabi="BANKA")
    assert banka.banka_bakiyeleri(repo) == {"": D("-10.00")}
    d = rapor.kasa_dokumu(repo, hesap="BANKA")
    assert d.hareketler[0].banka_ad == banka.SECILMEMIS_AD


def test_gider_listesinde_banka_adi(repo, ortam):
    z = ortam["z"]
    gider.gider(repo, K, kategori="Kira", tutar=300, odeme_hesabi="BANKA", banka_id=z)
    tahsilat.tahsilat(repo, K, cari_id=ortam["m"], tutar=1000, odeme_hesabi="POS",
                      komisyon_orani="2,99", banka_id=z, zaman=GECEN)
    nasil = {g.kategori: g.nasil for g in rapor.gider_listesi(repo)}
    assert nasil["Kira"] == "Banka (Ziraat)"
    assert nasil["POS komisyonu"] == "QNBpay → Ziraat"


def test_islem_carisi_ekstre_icin(repo):
    from services import dokum, gider, tahsilat
    m = musteri(repo)
    m2 = musteri(repo, ad="Mehmet", tel="05339998877")
    t1 = tahsilat.tahsilat(repo, K, cari_id=m, tutar=100, odeme_hesabi="NAKIT").islem_id
    t2 = tahsilat.tahsilat(repo, K, cari_id=m, tutar=50, odeme_hesabi="NAKIT").islem_id
    t3 = tahsilat.tahsilat(repo, K, cari_id=m2, tutar=50, odeme_hesabi="NAKIT").islem_id
    g = gider.gider(repo, K, kategori="Kira", tutar=10, odeme_hesabi="NAKIT")
    assert dokum.islem_carisi(repo, [t1]) == (m, "")
    assert dokum.islem_carisi(repo, [t1, t2]) == (m, "")
    assert dokum.islem_carisi(repo, [t1, t3])[0] is None
    assert "cari yok" in dokum.islem_carisi(repo, [g])[1]


def test_yil_sonu_devri(repo):
    from datetime import date, datetime
    from services import banka, devir, rapor, tahsilat
    z = banka.banka_ekle(repo, K, ad="Ziraat")
    m = musteri(repo)
    devir.devir(repo, K, cari_id=m, tutar=1000, bize_borclu=True, tarih=date(2026, 3, 1))
    tahsilat.tahsilat(repo, K, cari_id=m, tutar=400, odeme_hesabi="BANKA", banka_id=z,
                      zaman=datetime(2026, 6, 1, 10))
    tahsilat.tahsilat(repo, K, cari_id=m, tutar=100, odeme_hesabi="NAKIT",
                      zaman=datetime(2027, 1, 5, 10))   # sonraki yıl: 2026 devrine girmez
    d = rapor.yil_sonu_devri(repo, 2026, bugun=date(2027, 2, 1))
    assert d.bitti and d.tarih == date(2026, 12, 31)
    assert dict(d.hesaplar)["Ziraat"] == Decimal("400.00")
    assert dict(d.hesaplar)["Kasa"] == Decimal("0.00")
    assert d.kasa_toplam == Decimal("400.00")
    assert [(c.cari_id, c.bakiye) for c in d.cariler] == [(m, Decimal("600.00"))]
    assert d.bize_borclu == Decimal("600.00") and d.biz_borcluyuz == 0
    d2 = rapor.yil_sonu_devri(repo, 2027, bugun=date(2027, 2, 1))
    assert not d2.bitti and d2.cariler[0].bakiye == Decimal("500.00")


def test_bos_secilmemis_banka_gorunmez(repo):
    """Banka tanımlanmadan girilen BANKA kaydı silindiyse 'Banka (seçilmemiş)' çıkmaz;
    geçerli kaydı varsa görünür."""
    from services import banka, gider, iptal
    g = gider.gider(repo, K, kategori="Kira", tutar=100, odeme_hesabi="BANKA")
    assert banka.banka_bakiyeleri(repo)[""] == Decimal("-100.00")
    iptal.iptal_et(repo, K, g, "")
    z = banka.banka_ekle(repo, K, ad="Ziraat")
    assert "" not in banka.banka_bakiyeleri(repo)
    assert set(banka.banka_bakiyeleri(repo)) <= {z}


@pytest.mark.parametrize("gun, beklenen", [
    (date(2026, 12, 28), date(2026, 12, 29)),   # Pazartesi → Salı
    (date(2027, 1, 8), date(2027, 1, 11)),      # Cuma → Pazartesi
    (date(2027, 1, 9), date(2027, 1, 11)),      # Cumartesi → Pazartesi
    (date(2026, 12, 31), date(2027, 1, 4)),     # yılbaşı (Cuma) + hafta sonu
    (date(2027, 3, 8), date(2027, 3, 12)),      # Ramazan Bayramı
    (date(2027, 5, 14), date(2027, 5, 20)),     # Kurban Bayramı + 19 Mayıs
])
def test_sonraki_is_gunu(gun, beklenen):
    assert sonraki_is_gunu(gun) == beklenen


def _gune_git(monkeypatch, gun):
    monkeypatch.setattr(rapor, "bugun_", lambda: gun)
    monkeypatch.setattr(banka, "bugun", lambda: gun)


def test_qnbpay_bir_is_gunu_sonra_bankaya_ve_gidere(repo, ortam, monkeypatch):
    m, z = ortam["m"], ortam["z"]
    g = bugun()
    ertesi = sonraki_is_gunu(g)
    s = tahsilat.tahsilat(repo, K, cari_id=m, tutar=18500, odeme_hesabi="POS",
                          komisyon_orani="11,71", pos_taksit=5, banka_id=z)
    assert s.banka_gunu == ertesi
    # bugün: müşterinin borcu düştü; banka, gider ve hareketlerde henüz yok, "yolda" var
    assert str(repo.find(schema.ISLEMLER, s.islem_id)["tarih"])[:10] == g.isoformat()
    assert rapor.kasa_bakiyeleri(repo)["BANKA"] == 0
    assert banka.banka_bakiyeleri(repo) == {}
    assert rapor.kasa_dokumu(repo, hesap="BANKA").hareketler == []
    assert rapor.gider_listesi(repo) == []
    assert rapor.donem_ozeti(repo, g, ertesi + timedelta(days=30)).gider == 0
    y = rapor.yoldaki_para(repo)
    assert [(x.gun, x.net, x.banka_ad) for x in y] == [(ertesi, D("16333.65"), "Ziraat")]
    # bir gün önce hâlâ yok, iş günü gelince kendiliğinden görünür
    _gune_git(monkeypatch, ertesi - timedelta(days=1))
    assert banka.banka_bakiyeleri(repo) == {}
    _gune_git(monkeypatch, ertesi)
    assert banka.banka_bakiyeleri(repo) == {z: D("16333.65")}
    assert rapor.kasa_bakiyeleri(repo)["BANKA"] == D("16333.65")
    assert rapor.yoldaki_para(repo) == []
    gl = rapor.gider_listesi(repo)
    assert [(x.tutar, x.tarih[:10]) for x in gl] == [(D("2166.35"), ertesi.isoformat())]
    # banka hareketinde tek satır, net tutar; ayrı gösterimle bakiye aynı
    net = rapor.kasa_dokumu(repo, hesap="BANKA", qnbpay_net=True)
    assert [(h.tutar, h.bakiye, h.islem_id) for h in net.hareketler] == [
        (D("16333.65"), D("16333.65"), s.islem_id)]
    assert net.hareketler[0].aciklama == \
        "QNBpay 18.500,00 ₺ − komisyon 2.166,35 ₺ (5 taksit %11,71)"
    ham = rapor.kasa_dokumu(repo, hesap="BANKA")
    assert (net.giris, net.cikis) == (D("16333.65"), 0) and len(ham.hareketler) == 2
    assert net.kapanis == ham.kapanis


def test_yoldaki_qnbpay_silinince_bakiye_bozulmaz(repo, ortam, monkeypatch):
    m, z = ortam["m"], ortam["z"]
    s = tahsilat.tahsilat(repo, K, cari_id=m, tutar=1000, odeme_hesabi="POS",
                          komisyon_orani=10, banka_id=z)
    iptal.iptal_et(repo, K, s.islem_id, "")
    # para henüz bankada değildi: ters kaydı bugün eksiye düşürmez
    assert rapor.kasa_bakiyeleri(repo)["BANKA"] == 0 and rapor.yoldaki_para(repo) == []
    _gune_git(monkeypatch, s.banka_gunu)
    assert banka.banka_bakiyeleri(repo) == {z: 0}
    assert rapor.gider_listesi(repo) == []
    assert rapor.kasa_dokumu(repo, hesap="BANKA", iptaller=False).hareketler == []
