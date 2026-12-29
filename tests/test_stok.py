from decimal import Decimal

import pytest

from core import schema
from services import stok
from services.ortak import IsKuraliHatasi

K = "test@example.com"


@pytest.fixture
def urun(repo):
    return stok.urun_ekle(repo, K, ad="Gardırop", kategori="Yatak Odası")


def test_urun_ekle_ve_cift_ad_engeli(repo, urun):
    [u] = stok.urunler(repo)
    assert u["ad"] == "Gardırop" and u["aktif"] == 1
    with pytest.raises(IsKuraliHatasi):
        stok.urun_ekle(repo, K, ad="  gardırop ")
    with pytest.raises(IsKuraliHatasi):
        stok.urun_ekle(repo, K, ad="   ")


def test_urun_guncelle_ve_pasiflestir(repo, urun):
    stok.urun_guncelle(repo, K, urun, ad="Gardırop 3 Kapılı", kategori="Yatak Odası")
    assert repo.find(schema.URUNLER, urun)["ad"] == "Gardırop 3 Kapılı"
    vid = stok.varyant_ekle(repo, K, urun_id=urun, renk="Beyaz", ebat="150")
    stok.urun_aktiflik(repo, K, urun, False)
    assert stok.urunler(repo, sadece_aktif=True) == []
    # ürün pasifse varyant da aktif listede görünmez
    assert stok.varyant_listesi(repo, sadece_aktif=True) == []
    assert stok.varyant_listesi(repo)[0].varyant_id == vid
    with pytest.raises(IsKuraliHatasi, match="Pasif"):
        stok.varyant_ekle(repo, K, urun_id=urun, renk="Siyah")


def test_varyant_ekle_fiyatlar_ve_etiket(repo, urun):
    vid = stok.varyant_ekle(repo, K, urun_id=urun, renk="Ceviz", ebat="180x60",
                            alis_fiyat=10000.005, satis_fiyat="15.000,50", kritik_seviye=2)
    [v] = stok.varyant_listesi(repo)
    assert v.varyant_id == vid
    assert v.alis_fiyat == Decimal("10000.01")
    assert v.satis_fiyat == Decimal("15000.50")
    assert v.stok == 0
    assert v.etiket == "Gardırop – Ceviz – 180x60 (Stok: 0)"


def test_ayni_renk_ebat_engellenir(repo, urun):
    stok.varyant_ekle(repo, K, urun_id=urun, renk="Ceviz", ebat="180")
    with pytest.raises(IsKuraliHatasi, match="aynı renk"):
        stok.varyant_ekle(repo, K, urun_id=urun, renk="ceviz ", ebat="180")
    stok.varyant_ekle(repo, K, urun_id=urun, renk="Ceviz", ebat="200")


@pytest.mark.parametrize("alan", [
    {"alis_fiyat": -1}, {"satis_fiyat": "abc"}, {"kritik_seviye": -1},
    {"kritik_seviye": 1.5}, {"acilis_stogu": -3},
])
def test_varyant_gecersiz_degerler(repo, urun, alan):
    with pytest.raises(IsKuraliHatasi):
        stok.varyant_ekle(repo, K, urun_id=urun, renk="X", **alan)
    assert repo.read(schema.VARYANTLAR) == []


def test_acilis_stogu_sayim_kaydi_olusturur(repo, urun):
    vid = stok.varyant_ekle(repo, K, urun_id=urun, renk="Beyaz", acilis_stogu=5)
    assert stok.stok_adedi(repo, vid) == 5
    [islem] = repo.read(schema.ISLEMLER)
    assert islem["tip"] == "STOK_DUZELTME" and islem["aciklama"] == "Açılış stoğu"


def test_stok_hareketlerin_toplami(repo, urun):
    v1 = stok.varyant_ekle(repo, K, urun_id=urun, renk="A")
    v2 = stok.varyant_ekle(repo, K, urun_id=urun, renk="B")
    repo.append_rows(schema.STOK_HAREKETLERI, [
        {"hareket_id": "H1", "varyant_id": v1, "miktar": 10},
        {"hareket_id": "H2", "varyant_id": v1, "miktar": -3},
        {"hareket_id": "H3", "varyant_id": v2, "miktar": 4},
        {"hareket_id": "H4", "varyant_id": v1, "miktar": 1},
    ])
    assert stok.stok_adetleri(repo) == {v1: 8, v2: 4}
    assert stok.stok_adedi(repo, "YOK") == 0


def test_sayim_duzeltme_fark_kadar_hareket(repo, urun):
    vid = stok.varyant_ekle(repo, K, urun_id=urun, renk="A", acilis_stogu=10)
    islem_id = stok.sayim_duzelt(repo, K, varyant_id=vid, sayilan=7, aciklama="Ay sonu sayım")
    assert stok.stok_adedi(repo, vid) == 7
    son = repo.read(schema.STOK_HAREKETLERI)[-1]
    assert (son["miktar"], son["islem_id"], son["tip"]) == (-3, islem_id, "STOK_DUZELTME")
    stok.sayim_duzelt(repo, K, varyant_id=vid, sayilan=12, aciklama="Fazla çıktı")
    assert stok.stok_adedi(repo, vid) == 12


def test_sayim_kurallari(repo, urun):
    vid = stok.varyant_ekle(repo, K, urun_id=urun, renk="A", acilis_stogu=2)
    stok.sayim_duzelt(repo, K, varyant_id=vid, sayilan=1, aciklama=" ")   # açıklama isteğe bağlı
    stok.sayim_duzelt(repo, K, varyant_id=vid, sayilan=2, aciklama="")
    with pytest.raises(IsKuraliHatasi, match="Fark yok"):
        stok.sayim_duzelt(repo, K, varyant_id=vid, sayilan=2, aciklama="x")
    with pytest.raises(IsKuraliHatasi):
        stok.sayim_duzelt(repo, K, varyant_id=vid, sayilan=-1, aciklama="x")
    with pytest.raises(IsKuraliHatasi, match="bulunamadı"):
        stok.sayim_duzelt(repo, K, varyant_id="YOK", sayilan=1, aciklama="x")
    assert stok.stok_adedi(repo, vid) == 2


def test_kritik_seviye(repo, urun):
    v1 = stok.varyant_ekle(repo, K, urun_id=urun, renk="A", kritik_seviye=3, acilis_stogu=3)
    v2 = stok.varyant_ekle(repo, K, urun_id=urun, renk="B", kritik_seviye=3, acilis_stogu=4)
    stok.varyant_ekle(repo, K, urun_id=urun, renk="C", kritik_seviye=0)  # tanımsız
    assert [v.varyant_id for v in stok.kritik_varyantlar(repo)] == [v1]
    stok.varyant_aktiflik(repo, K, v1, False)
    assert stok.kritik_varyantlar(repo) == []
    assert v2


def test_fiyat_guncelle(repo, urun):
    vid = stok.varyant_ekle(repo, K, urun_id=urun, renk="A", alis_fiyat=100, satis_fiyat=150)
    stok.varyant_fiyat_guncelle(repo, K, vid, alis_fiyat=120, satis_fiyat=179.99, kritik_seviye=1)
    v = repo.find(schema.VARYANTLAR, vid)
    assert (v["alis_fiyat"], v["satis_fiyat"], v["kritik_seviye"]) == (120, 179.99, 1)
    assert "100,00 ₺ → 120,00 ₺" in repo.read(schema.LOG)[-1]["detay"]


def test_her_yazma_loglanir(repo, urun):
    vid = stok.varyant_ekle(repo, K, urun_id=urun, renk="A")
    stok.varyant_fiyat_guncelle(repo, K, vid, alis_fiyat=1, satis_fiyat=2)
    stok.sayim_duzelt(repo, K, varyant_id=vid, sayilan=1, aciklama="x")
    eylemler = [l["eylem"] for l in repo.read(schema.LOG)]
    assert eylemler == ["URUN_EKLE", "VARYANT_EKLE", "FIYAT_GUNCELLE", "STOK_DUZELTME"]
    assert all(l["kullanici"] == K for l in repo.read(schema.LOG))


def test_urun_ekstresi_donem_ve_iptal():
    """Ürün ekstresi: giren/çıkan, yürüyen kalan, devreden; iptal edilen işlem görünmez."""
    from datetime import date, datetime
    from decimal import Decimal as D

    from core.repo import MemoryRepo
    from services import alis, iptal, satis, stok
    from tests.yardimci import musteri, tedarikci
    from utils.tarih import TZ
    repo = MemoryRepo()
    K = "test@example.com"
    vid = stok.urun_ekle_tam(repo, K, ad="Koltuk", alis_fiyat=1000, satis_fiyat=2000,
                             acilis_stogu=5)
    t, m = tedarikci(repo), musteri(repo)
    eski = datetime(2026, 1, 10, 12, tzinfo=TZ)
    alis.alis(repo, K, cari_id=t, satirlar=[{"varyant_id": vid, "adet": 3, "birim_fiyat": 1000}],
              pesin=False, zaman=eski)
    satis.acik_hesap_satis(repo, K, cari_id=m, satirlar=[{"varyant_id": vid, "adet": 2,
                                                           "birim_fiyat": 2000}],
                           vade=date(2026, 12, 31))
    silinen = satis.acik_hesap_satis(repo, K, cari_id=m,
                                     satirlar=[{"varyant_id": vid, "adet": 1,
                                                "birim_fiyat": 2000}],
                                     vade=date(2026, 12, 31))
    iptal.iptal_et(repo, K, getattr(silinen, "islem_id", silinen), "")
    e = stok.urun_ekstresi(repo, vid)
    assert [s.islem for s in e.satirlar] == ["Alış", "Açılış stoğu", "Satış"]
    assert [s.kalan for s in e.satirlar] == [3, 8, 6]
    assert (e.toplam_giren, e.toplam_cikan, e.kalan, e.deger) == (8, 2, 6, D("6000.00"))
    assert "2 × 2.000,00 ₺" in e.satirlar[-1].aciklama
    d = stok.urun_ekstresi(repo, vid, date(2026, 2, 1), None)
    assert d.devir == 3 and d.donem_var and [s.islem for s in d.satirlar] == ["Açılış stoğu", "Satış"]
    assert d.kalan == 6


def test_renkleri_ekle_tek_yazimda_fiyatlar_ayni(repo):
    v0 = stok.urun_ekle_tam(repo, K, ad="80x130 gloss", ebat="", alis_fiyat=4000, satis_fiyat=6200,
                            kritik_seviye=2, renkler=[("Beyaz", 1), ("Hazar", 3)])
    idler = stok.renkleri_ekle(repo, K, v0, renkler=[("Siyah", 5), ("", 0), ("Krem", 0)])
    v = {x.renk: x for x in stok.varyant_listesi(repo)}
    assert [v["Siyah"].varyant_id, v["Krem"].varyant_id] == idler
    assert (v["Siyah"].stok, v["Krem"].stok, v["Beyaz"].stok) == (5, 0, 1)
    assert (v["Siyah"].alis_fiyat, v["Siyah"].satis_fiyat, v["Siyah"].kritik_seviye) == (4000, 6200, 2)
    assert len({x.urun_id for x in v.values()}) == 1


@pytest.mark.parametrize("renkler, mesaj", [
    ([("Siyah", 2), ("beyaz ", 5)], "zaten var"), ([("Siyah", 1), ("siyah", 1)], "iki kez"),
    ([("", 4)], "bir ad yazın"), ([("", 0)], "En az bir"), ([("Siyah", -1)], "Siyah adedi"),
])
def test_renkleri_ekle_hatada_hicbir_sey_yazmaz(repo, renkler, mesaj):
    v0 = stok.urun_ekle_tam(repo, K, ad="Masa", renkler=[("Beyaz", 1)])
    with pytest.raises(IsKuraliHatasi, match=mesaj):
        stok.renkleri_ekle(repo, K, v0, renkler=renkler)
    assert len(repo.read(schema.VARYANTLAR)) == 1


def test_renkleri_ekle_silinen_renk_yeniden_eklenir_pasif_urune_eklenmez(repo):
    v0 = stok.urun_ekle_tam(repo, K, ad="Masa", renkler=[("Beyaz", 1), ("Siyah", 1)])
    siyah = next(x.varyant_id for x in stok.varyant_listesi(repo) if x.renk == "Siyah")
    stok.kalem_sil(repo, K, siyah)
    [yeni] = stok.renkleri_ekle(repo, K, v0, renkler=[("Siyah", 4)])
    assert yeni != siyah and stok.stok_adedi(repo, yeni) == 4
    stok.urun_aktiflik(repo, K, repo.find(schema.VARYANTLAR, v0)["urun_id"], False)
    with pytest.raises(IsKuraliHatasi, match="Pasif"):
        stok.renkleri_ekle(repo, K, v0, renkler=[("Gri", 1)])


def test_toplu_fiyat_tum_renklere_tek_seferde(repo):
    v0 = stok.urun_ekle_tam(repo, K, ad="70x80 klb mdf", alis_fiyat=3000, satis_fiyat=5000,
                            renkler=[("Beyaz", 1), ("Hazar", 3), ("Eski", 0)])
    diger = stok.urun_ekle_tam(repo, K, ad="Başka masa", alis_fiyat=1, satis_fiyat=2)
    eski = next(x.varyant_id for x in stok.varyant_listesi(repo) if x.renk == "Eski")
    stok.kalem_sil(repo, K, eski)
    uid = repo.find(schema.VARYANTLAR, v0)["urun_id"]
    assert stok.toplu_fiyat(repo, K, uid, satis_fiyat=4500) == 2      # alış aynı kalır
    f = {x.varyant_id: (x.alis_fiyat, x.satis_fiyat) for x in stok.varyant_listesi(repo)}
    assert f[v0] == (3000, 4500) and f[eski] == (3000, 5000) and f[diger] == (1, 2)
    assert stok.toplu_fiyat(repo, K, uid, alis_fiyat="2.700,50", satis_fiyat=4500) == 2
    assert {x.alis_fiyat for x in stok.varyant_listesi(repo)
            if x.urun_id == uid and not x.silindi} == {Decimal("2700.50")}
    assert [x["eylem"] for x in repo.read(schema.LOG)].count("FIYAT_GUNCELLE") == 4
    with pytest.raises(IsKuraliHatasi, match="zaten"):
        stok.toplu_fiyat(repo, K, uid, satis_fiyat=4500)
    with pytest.raises(IsKuraliHatasi, match="en az birini"):
        stok.toplu_fiyat(repo, K, uid)
    with pytest.raises(IsKuraliHatasi, match="negatif"):
        stok.toplu_fiyat(repo, K, uid, satis_fiyat=-1)
