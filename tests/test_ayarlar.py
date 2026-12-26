import pytest

from core import schema
from core.repo import MemoryRepo, semayi_hazirla
from services import ayarlar, satis, taksit
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, katalog


def test_varsayilanlar_init_ile_yazilir_ve_idempotent(repo):
    kayitlar = {a["anahtar"]: a["deger"] for a in repo.read(schema.AYARLAR)}
    assert kayitlar == schema.AYAR_VARSAYILANLARI
    ayarlar.eksi_stok_izni_ayarla(repo, K, True)
    rapor = semayi_hazirla(repo)
    assert rapor["varsayilan_ayarlar"] == "mevcut"
    assert ayarlar.oku(repo).eksi_stok_izni is True  # init kullanıcı ayarını ezmez
    assert len(repo.read(schema.AYARLAR)) == len(schema.AYAR_VARSAYILANLARI)


def test_sekme_bossa_varsayilan_kullanilir():
    r = MemoryRepo()  # semayi_hazirla çağrılmadı: ayarlar sekmesi boş
    a = ayarlar.oku(r)
    assert a.eksi_stok_izni is False
    assert a.gider_kategorileri == schema.VARSAYILAN_GIDER_KATEGORILERI
    assert a.whatsapp_sablonu == schema.VARSAYILAN_WHATSAPP_SABLONU
    ayarlar.eksi_stok_izni_ayarla(r, K, True)  # satır yoksa eklenir
    assert ayarlar.oku(r).eksi_stok_izni is True


def test_gider_kategorileri(repo):
    liste = ayarlar.gider_kategorileri_ayarla(repo, K, " Kira \n\nYemek\nkira\nSigorta ")
    assert liste == ("Kira", "Yemek", "Sigorta")
    assert ayarlar.oku(repo).gider_kategorileri == ("Kira", "Yemek", "Sigorta")
    with pytest.raises(IsKuraliHatasi):
        ayarlar.gider_kategorileri_ayarla(repo, K, " \n ")
    with pytest.raises(IsKuraliHatasi):
        ayarlar.gider_kategorileri_ayarla(repo, K, ["x" * 41])
    assert repo.read(schema.LOG)[-1]["eylem"] == "AYAR"


def test_whatsapp_sablonu(repo):
    ayarlar.whatsapp_sablonu_ayarla(repo, K, "Sayın {ad}, {kalan} ödemeniz var.")
    assert ayarlar.oku(repo).whatsapp_sablonu == "Sayın {ad}, {kalan} ödemeniz var."
    for kotu in ["", "Merhaba {isim}", "Merhaba {0}", "Kapanmayan {ad"]:
        with pytest.raises(IsKuraliHatasi):
            ayarlar.whatsapp_sablonu_ayarla(repo, K, kotu)
    assert ayarlar.oku(repo).whatsapp_sablonu == "Sayın {ad}, {kalan} ödemeniz var."


def test_eksi_stok_ayari_satisa_yansir(repo):
    _, a, _ = katalog(repo, stoklar=(1, 0))
    satir = [{"varyant_id": a, "adet": 2, "birim_fiyat": 1500}]
    with pytest.raises(IsKuraliHatasi, match="Yetersiz stok"):
        satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", satirlar=satir)
    ayarlar.eksi_stok_izni_ayarla(repo, K, True)
    satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", satirlar=satir)
    # açık parametre ayarı geçersiz kılar
    with pytest.raises(IsKuraliHatasi):
        satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", satirlar=satir, eksi_stok_izni=False)


def test_sablon_mesajda_kullanilir(repo):
    from datetime import date
    from decimal import Decimal
    t = taksit.TaksitSatiri("T", "S", "C", "Ayşe", "05321234567", 1, 2, date(2027, 1, 31),
                            Decimal("100"), Decimal("0"), "BEKLIYOR", "")
    ayarlar.whatsapp_sablonu_ayarla(repo, K, "Sn. {ad}: {vade} - {kalan}")
    assert taksit.hatirlatma_mesaji(t, ayarlar.oku(repo).whatsapp_sablonu) == \
        "Sn. Ayşe: 31.01.2027 - 100,00 ₺"


def test_pos_komisyon_oranlari_varsayilan_ve_degisiklik(repo):
    from decimal import Decimal as D
    from services import tahsilat
    from tests.yardimci import musteri
    a = ayarlar.oku(repo)
    assert a.pos_secenekleri()[0] == (1, D("2.99"))
    assert a.pos_secenekleri()[-1] == (9, D("19.19"))
    assert len(a.pos_oranlari) == 9
    ayarlar.pos_oranlari_ayarla(repo, K, ["3,10", "%6", "8.5"])
    assert ayarlar.oku(repo).pos_oranlari == (D("3.10"), D("6.00"), D("8.50"))
    for hatali in (["2,99", ""], ["abc"], ["100"], []):
        with pytest.raises(Exception):
            ayarlar.pos_oranlari_ayarla(repo, K, hatali)
    # seçilen taksit gider açıklamasında
    m = musteri(repo)
    s = tahsilat.tahsilat(repo, K, cari_id=m, tutar=1000, odeme_hesabi="POS",
                          komisyon_orani=D("6"), pos_taksit=2)
    assert s.komisyon == 60
    g = repo.find(schema.ISLEMLER, tahsilat.komisyon_gider_id(s.islem_id))
    assert g["aciklama"].startswith("2 taksit %6 POS komisyonu")


def test_eski_varsayilan_whatsapp_sablonu_yeni_isletme_adina_gecer(repo):
    ayarlar.whatsapp_sablonu_ayarla(repo, "t", schema.ESKI_WHATSAPP_SABLONU)
    assert "B&K Home" in ayarlar.oku(repo).whatsapp_sablonu
    ayarlar.whatsapp_sablonu_ayarla(repo, "t", "Selam {ad}, BK Mobilya")   # elle yazılan değişmez
    assert ayarlar.oku(repo).whatsapp_sablonu == "Selam {ad}, BK Mobilya"
