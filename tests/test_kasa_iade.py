"""Açılış bakiyesi, virman ve müşteriye iade (+ iptalleri)."""
from datetime import date, datetime
from decimal import Decimal

import pytest

from core import schema
from services import cari, iade, iptal, kasa as kasa_srv, rapor, satis, tahsilat
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, kasa, katalog, musteri, tedarikci
from utils.tarih import TZ, bugun

D = Decimal


def _islem(repo, iid):
    return repo.find(schema.ISLEMLER, iid)


def _kasa_h(repo, iid):
    return [h for h in repo.read(schema.KASA_HAREKETLERI) if h["islem_id"] == iid]


# ---------------------------------------------------------------------------
# Açılış bakiyesi
# ---------------------------------------------------------------------------
def test_acilis_sadece_kasa_hareketi_yazar(repo):
    iid = kasa_srv.acilis_bakiyesi(repo, K, hesap="NAKIT", tutar="12500.50",
                                   tarih=date(2026, 12, 1))
    assert iid.startswith("ACL-")
    i = _islem(repo, iid)
    assert (i["tip"], i["odeme_hesabi"], i["toplam"], i["cari_id"]) == ("ACILIS", "NAKIT", D("12500.50"), "")
    assert i["tarih"] == "2026-12-01 00:00:00"
    assert [(h["hesap"], h["tutar"]) for h in _kasa_h(repo, iid)] == [("NAKIT", D("12500.50"))]
    assert not [h for h in repo.read(schema.CARI_HAREKETLERI) if h["islem_id"] == iid]
    assert not [h for h in repo.read(schema.STOK_HAREKETLERI) if h["islem_id"] == iid]
    assert rapor.kasa_bakiyeleri(repo)["NAKIT"] == D("12500.50")
    assert repo.read(schema.LOG)[-1]["eylem"] == "ACILIS"


def test_acilis_gunun_ilk_hareketi_olarak_siralanir_ve_devir_olur(repo):
    gider_zamani = datetime(2026, 12, 1, 9, 30, tzinfo=TZ)
    from services import gider
    gider.gider(repo, K, kategori="Kira", tutar=1000, odeme_hesabi="BANKA", zaman=gider_zamani)
    kasa_srv.acilis_bakiyesi(repo, K, hesap="BANKA", tutar=5000, tarih=date(2026, 12, 1))
    d = rapor.kasa_dokumu(repo, hesap="BANKA")
    assert [h.tutar for h in d.hareketler] == [D(5000), D(-1000)]
    assert [h.bakiye for h in d.hareketler] == [D(5000), D(4000)]
    assert d.hareketler[0].islem_tipi == "Açılış bakiyesi"
    # sonraki gün için devir
    assert rapor.kasa_dokumu(repo, hesap="BANKA", baslangic=date(2026, 12, 2)).devir == D(4000)


def test_ayni_hesaba_ikinci_acilis_engellenir_iptalden_sonra_girilir(repo):
    iid = kasa_srv.acilis_bakiyesi(repo, K, hesap="POS", tutar=100)
    kasa_srv.acilis_bakiyesi(repo, K, hesap="BANKA", tutar=200)  # başka hesap serbest
    with pytest.raises(IsKuraliHatasi, match="zaten girilmiş"):
        kasa_srv.acilis_bakiyesi(repo, K, hesap="POS", tutar=150)
    iptal.iptal_et(repo, K, iid, "Yanlış tutar")
    assert rapor.kasa_bakiyeleri(repo)["POS"] == 0
    assert "POS" not in kasa_srv.gecerli_acilislar(repo)
    kasa_srv.acilis_bakiyesi(repo, K, hesap="POS", tutar=150)
    assert rapor.kasa_bakiyeleri(repo) == {"NAKIT": 0, "BANKA": D(200), "POS": D(150)}


@pytest.mark.parametrize("girdi, mesaj", [
    ({"hesap": "NAKIT", "tutar": 0}, "sıfırdan büyük"),
    ({"hesap": "NAKIT", "tutar": -5}, "sıfırdan büyük"),
    ({"hesap": "KASA", "tutar": 10}, "Nakit, Banka veya POS"),
])
def test_acilis_gecersiz_girdiler(repo, girdi, mesaj):
    with pytest.raises(IsKuraliHatasi, match=mesaj):
        kasa_srv.acilis_bakiyesi(repo, K, **girdi)
    assert repo.read(schema.ISLEMLER) == []


def test_acilis_ileri_tarih_engellenir(repo):
    with pytest.raises(IsKuraliHatasi, match="ileri"):
        kasa_srv.acilis_bakiyesi(repo, K, hesap="NAKIT", tutar=10,
                                 tarih=date.fromordinal(bugun().toordinal() + 1))


# ---------------------------------------------------------------------------
# Virman
# ---------------------------------------------------------------------------
def test_virman_kaynaktan_dusup_hedefe_ekler_toplam_degismez(repo):
    kasa_srv.acilis_bakiyesi(repo, K, hesap="POS", tutar=3000)
    once = sum(rapor.kasa_bakiyeleri(repo).values())
    iid = kasa_srv.virman(repo, K, kaynak="POS", hedef="BANKA", tutar="1250.75")
    assert iid.startswith("VRM-")
    assert sorted((h["hesap"], h["tutar"]) for h in _kasa_h(repo, iid)) == [
        ("BANKA", D("1250.75")), ("POS", D("-1250.75"))]
    b = rapor.kasa_bakiyeleri(repo)
    assert (b["POS"], b["BANKA"]) == (D("1749.25"), D("1250.75"))
    assert sum(b.values()) == once
    assert not repo.read(schema.CARI_HAREKETLERI)
    assert repo.read(schema.LOG)[-1]["detay"].startswith("POS → Banka")


def test_virman_ayni_hesap_engellenir(repo):
    with pytest.raises(IsKuraliHatasi, match="aynı olamaz"):
        kasa_srv.virman(repo, K, kaynak="NAKIT", hedef="NAKIT", tutar=10)
    assert repo.read(schema.KASA_HAREKETLERI) == []


def test_virman_raporlarda_gelir_gider_sayilmaz(repo):
    g = bugun()
    kasa_srv.acilis_bakiyesi(repo, K, hesap="NAKIT", tutar=5000)
    kasa_srv.virman(repo, K, kaynak="NAKIT", hedef="BANKA", tutar=2000)
    o = rapor.donem_ozeti(repo, g, g)
    assert (o.satis, o.gider, o.net) == (0, 0, 0)
    # tüm hesaplar birlikte: virman giriş/çıkışa katılmaz, satırda görünür
    d = rapor.kasa_dokumu(repo, baslangic=g, bitis=g)
    assert (d.giris, d.cikis) == (D(5000), 0)
    assert sum(h.islem_tipi == "Virman" for h in d.hareketler) == 2
    # tek hesapta virman giriş/çıkıştır
    assert rapor.kasa_dokumu(repo, hesap="BANKA", baslangic=g, bitis=g).giris == D(2000)
    gs = rapor.gun_sonu(repo, g)
    assert (gs.toplam_giris, gs.toplam_cikis, gs.toplam_kapanis) == (D(5000), 0, D(5000))
    assert gs.tip_bazinda["Virman"] == 0
    assert rapor.gunluk_ozet(repo, g).tahsilat_toplami == 0


def test_virman_iptali_bakiyeleri_geri_alir(repo):
    kasa_srv.acilis_bakiyesi(repo, K, hesap="NAKIT", tutar=1000)
    once = rapor.kasa_bakiyeleri(repo)
    iid = kasa_srv.virman(repo, K, kaynak="NAKIT", hedef="POS", tutar=400)
    o = iptal.onizleme(repo, iid)
    assert (o.kasa_hareketi, o.cari_hareketi, o.engel) == (2, 0, None)
    ref = iptal.iptal_et(repo, K, iid, "Yanlış hesap")
    assert rapor.kasa_bakiyeleri(repo) == once
    assert _islem(repo, iid)["iptal_ref"] == ref
    assert len(_kasa_h(repo, iid)) == 4


def test_bakiye_uyarisi(repo):
    kasa_srv.acilis_bakiyesi(repo, K, hesap="NAKIT", tutar=100)
    assert kasa_srv.bakiye_uyarisi(repo, "NAKIT", 100) is None
    assert "eksiye" in kasa_srv.bakiye_uyarisi(repo, "NAKIT", "100.01")


# ---------------------------------------------------------------------------
# Müşteriye iade
# ---------------------------------------------------------------------------
@pytest.fixture
def alacakli(repo):
    """300 ₺ avansı (alacağı) olan müşteri: taksitli satış ödendikten sonra iptal edildi."""
    _, a, _ = katalog(repo)
    m = musteri(repo)
    sid = satis.taksitli_satis(repo, K, cari_id=m, taksit_sayisi=2, ilk_vade=date(2026, 12, 1),
                               satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1000}])
    tahsilat.tahsilat(repo, K, cari_id=m, tutar=300, odeme_hesabi="NAKIT")
    iptal.iptal_et(repo, K, sid, "Müşteri vazgeçti")
    assert cari.bakiye(repo, m) == D(-300)
    return m


def test_iade_kasa_eksi_cari_borc_arti(repo, alacakli):
    assert iade.iade_edilebilir(repo, alacakli) == D(300)
    iid = iade.iade(repo, K, cari_id=alacakli, tutar=120, odeme_hesabi="NAKIT")
    assert iid.startswith("IAD-")
    assert [(h["hesap"], h["tutar"]) for h in _kasa_h(repo, iid)] == [("NAKIT", D(-120))]
    ch = [h for h in repo.read(schema.CARI_HAREKETLERI) if h["islem_id"] == iid]
    assert [(h["borc"], h["alacak"]) for h in ch] == [(D(120), 0)]
    assert cari.bakiye(repo, alacakli) == D(-180)
    assert iade.iade_edilebilir(repo, alacakli) == D(180)
    # kalanın tamamı iade edilebilir; sonrasında bakiye sıfır
    iade.iade(repo, K, cari_id=alacakli, tutar=180, odeme_hesabi="BANKA")
    assert cari.bakiye(repo, alacakli) == 0
    assert kasa(repo) == {"NAKIT": D(180), "BANKA": D(-180)}
    log = repo.read(schema.LOG)[-1]
    assert log["eylem"] == "IADE" and "0532" not in log["detay"] and "Atakum" not in log["detay"]


def test_iade_alacagi_asamaz(repo, alacakli):
    uyari = iade.asim_uyarisi(repo, alacakli, "300.01")
    assert "aşamaz" in uyari and "300,00 ₺" in uyari
    with pytest.raises(IsKuraliHatasi, match="aşamaz"):
        iade.iade(repo, K, cari_id=alacakli, tutar="300.01", odeme_hesabi="NAKIT")
    assert not [i for i in repo.read(schema.ISLEMLER) if i["tip"] == "IADE"]
    assert iade.asim_uyarisi(repo, alacakli, 300) is None


def test_iade_alacagi_olmayan_veya_borclu_musteriye_yapilmaz(repo):
    _, a, _ = katalog(repo)
    m = musteri(repo)
    with pytest.raises(IsKuraliHatasi, match="alacağı yok"):
        iade.iade(repo, K, cari_id=m, tutar=10, odeme_hesabi="NAKIT")
    satis.acik_hesap_satis(repo, K, cari_id=m, vade=date(2027, 1, 1),
                           satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    assert iade.iade_edilebilir(repo, m) == 0
    with pytest.raises(IsKuraliHatasi, match="alacağı yok"):
        iade.iade(repo, K, cari_id=m, tutar=10, odeme_hesabi="NAKIT")


def test_iade_sadece_musteriye(repo):
    t = tedarikci(repo)
    with pytest.raises(IsKuraliHatasi, match="yalnızca müşteriye"):
        iade.iade(repo, K, cari_id=t, tutar=10, odeme_hesabi="NAKIT")
    with pytest.raises(IsKuraliHatasi, match="Müşteri seçin"):
        iade.iade(repo, K, cari_id="", tutar=10, odeme_hesabi="NAKIT")


def test_iade_iptali_alacagi_ve_kasayi_geri_getirir(repo, alacakli):
    once_kasa, once_cari = kasa(repo), cari.bakiye(repo, alacakli)
    iid = iade.iade(repo, K, cari_id=alacakli, tutar=300, odeme_hesabi="POS")
    assert cari.bakiye(repo, alacakli) == 0
    iptal.iptal_et(repo, K, iid, "Para verilmedi")
    assert cari.bakiye(repo, alacakli) == once_cari == D(-300)
    assert {k: v for k, v in kasa(repo).items() if v} == {k: v for k, v in once_kasa.items() if v}
    ch = [h for h in repo.read(schema.CARI_HAREKETLERI) if h["islem_id"] == iid]
    assert sorted((h["borc"], h["alacak"]) for h in ch) == [(0, D(300)), (D(300), 0)]


def test_yeni_tipler_iptal_listesinde_ve_ekstrede(repo, alacakli):
    kasa_srv.acilis_bakiyesi(repo, K, hesap="BANKA", tutar=10)
    kasa_srv.virman(repo, K, kaynak="BANKA", hedef="POS", tutar=5)
    iade.iade(repo, K, cari_id=alacakli, tutar=50, odeme_hesabi="NAKIT")
    tipler = {i["tip"] for i in iptal.iptal_edilebilir_islemler(repo)}
    assert {"ACILIS", "VIRMAN", "IADE"} <= tipler
    assert iptal.TIP_AD["IADE"] == "Müşteriye iade"
    assert any(s.borc == D(50) for s in cari.ekstre(repo, alacakli).satirlar)


def test_kasa_dokumu_iptalleri_gizler(repo):
    from services import odeme
    kasa_srv.acilis_bakiyesi(repo, K, hesap="NAKIT", tutar=5000)
    t = cari.cari_ekle(repo, K, tip="TEDARIKCI", ad="Ali yardımcı")
    iid = odeme.odeme(repo, K, cari_id=t, tutar=1000, odeme_hesabi="NAKIT")
    iptal.iptal_et(repo, K, iid, "yanlış giriş")
    odeme.odeme(repo, K, cari_id=t, tutar=300, odeme_hesabi="NAKIT")

    hepsi = rapor.kasa_dokumu(repo, hesap="NAKIT")
    gizli = rapor.kasa_dokumu(repo, hesap="NAKIT", iptaller=False)
    assert len(hepsi.hareketler) == 4 and len(gizli.hareketler) == 2
    assert all(h.islem_id != iid for h in gizli.hareketler)
    assert gizli.kapanis == hepsi.kapanis == Decimal(4700)
    assert (gizli.giris, gizli.cikis) == (Decimal(5000), Decimal(-300))
    assert gizli.hareketler[-1].bakiye == Decimal(4700)
