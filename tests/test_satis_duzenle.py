"""Fatura düzenleme: eski satış iptal + yeni satış tek yazımda; stok, borç, fiş no,
alınmış ödemeler ve maliyet doğru kalır."""
from datetime import date, datetime
from decimal import Decimal as D

import pytest

from core import schema
from core.ids import asil_id, duzenleme_id
from core.repo import MemoryRepo, SheetsRepo, semayi_hazirla
from services import (
    ayarlar, cari, dokum, iptal, parca, rapor, satis, satis_duzenle, stok, tahsilat, taksit,
)
from services.ortak import IsKuraliHatasi
from tests.fakes import FakeSpreadsheet
from tests.yardimci import K, musteri

GUN = datetime(2026, 12, 20, 10, 0)


@pytest.fixture
def repo():
    r = MemoryRepo()
    semayi_hazirla(r)
    return r


def urun(r, ad, stok_=10, alis=100, satis_=200):
    return stok.urun_ekle_tam(r, K, ad=ad, alis_fiyat=alis, satis_fiyat=satis_, acilis_stogu=stok_)


def s(vid, adet, fiyat, pid="", padet=0):
    return {"varyant_id": vid, "adet": adet, "birim_fiyat": fiyat, "parca_id": pid,
            "parca_adet": padet}


def sat(r, m, satirlar, **kw):
    return satis.acik_hesap_satis(r, K, cari_id=m, satirlar=satirlar, vade=date(2026, 12, 27),
                                  vade_gun=7, fis_odeme_sekli="NAKIT", zaman=GUN, **kw)


def duzenle(r, eski, satirlar, **kw):
    kw.setdefault("fis_odeme_sekli", "NAKIT")
    kw.setdefault("islem_id", duzenleme_id(eski))
    return satis_duzenle.satis_duzenle(r, K, eski, satirlar=satirlar, **kw)


def adet(r, vid):
    return stok.stok_adetleri(r).get(vid, 0)


def test_urun_ve_adet_degisince_stok_borc_fis_no_ve_tarih(repo):
    m, a, b = musteri(repo), urun(repo, "Masa"), urun(repo, "Puf")
    ilk = sat(repo, m, [s(a, 1, 200)])
    x = sat(repo, m, [s(a, 3, 200)])
    son = sat(repo, m, [s(a, 1, 200)])
    yeni = duzenle(repo, x, [s(a, 2, 190), s(b, 4, 50)], aciklama="renk değişti")
    assert (adet(repo, a), adet(repo, b)) == (6, 6)
    assert cari.bakiye(repo, m) == D(200 + 580 + 200)
    nolar = dokum.fis_numaralari(repo)
    assert [nolar[i] for i in (ilk, x, yeni, son)] == ["0001", "0002", "0002", "0003"]
    assert dokum.siradaki_fis_no(repo) == "0004"
    e = dokum.hesap_hareketleri(repo, m, iptaller=False)
    assert sorted(x.islem_id for x in e.satirlar) == sorted([ilk, yeni, son])
    _, i = dokum.islem_ozeti(repo, m, yeni)
    assert (i.fis_no, i.vade_gun, i.fis_odeme_sekli, i.aciklama) == \
        ("0002", 7, "Nakit", "renk değişti")
    assert i.tarih.startswith("2026-12-20")
    assert rapor.donem_ozeti(repo, date(2026, 12, 1), date(2026, 12, 31)).satis == D(980)


def test_ust_uste_duzenleme_ve_silme(repo):
    m, a = musteri(repo), urun(repo, "Masa")
    x = sat(repo, m, [s(a, 3, 200)])
    y = duzenle(repo, x, [s(a, 5, 200)])
    z = duzenle(repo, y, [s(a, 1, 200)])
    assert asil_id(z) == x and dokum.fis_numaralari(repo)[z] == "0001"
    assert adet(repo, a) == 9 and cari.bakiye(repo, m) == 200
    with pytest.raises(IsKuraliHatasi, match="bu arada"):
        duzenle(repo, y, [s(a, 2, 200)])
    iptal.iptal_et(repo, K, z, "")
    assert adet(repo, a) == 10 and cari.bakiye(repo, m) == 0
    assert cari.silme_engeli(repo, m) is None


def test_faturadaki_adet_stoga_sayilir_fazlasi_engellenir(repo):
    m, a = musteri(repo), urun(repo, "Masa", 5)
    x = sat(repo, m, [s(a, 4, 200)])
    with pytest.raises(IsKuraliHatasi, match="istenen 6, stokta 5"):
        duzenle(repo, x, [s(a, 6, 200)])
    assert adet(repo, a) == 1
    duzenle(repo, x, [s(a, 5, 200)])
    assert adet(repo, a) == 0


def test_silinmis_urun_faturada_kalabilir(repo):
    m, a, b = musteri(repo), urun(repo, "Masa"), urun(repo, "Puf")
    x = sat(repo, m, [s(a, 2, 200)])
    stok.kalem_sil(repo, K, a)
    duzenle(repo, x, [s(a, 1, 200), s(b, 1, 100)])
    assert cari.bakiye(repo, m) == 300


def _taksit(r, iid):
    return next(t for t in taksit.taksitler(r) if t.islem_id == iid)


def test_alinmis_odeme_yeni_faturaya_gecer_ve_geri_alinabilir(repo):
    m, a = musteri(repo), urun(repo, "Masa")
    x = sat(repo, m, [s(a, 2, 200)])
    t1 = tahsilat.tahsilat(repo, K, cari_id=m, tutar=100, odeme_hesabi="NAKIT").islem_id
    t2 = tahsilat.tahsilat(repo, K, cari_id=m, tutar=100, odeme_hesabi="NAKIT").islem_id
    y = duzenle(repo, x, [s(a, 3, 200)])
    assert (_taksit(repo, y).odenen, _taksit(repo, y).durum) == (200, "KISMI")
    assert _taksit(repo, x).odenen == 0
    assert cari.bakiye(repo, m) == 400
    iptal.iptal_et(repo, K, t1, "")
    assert _taksit(repo, y).odenen == 100 and cari.bakiye(repo, m) == 500
    z = duzenle(repo, y, [s(a, 1, 200)])
    assert _taksit(repo, z).odenen == 100
    iptal.iptal_et(repo, K, t2, "")
    iptal.iptal_et(repo, K, z, "")
    assert all(t.odenen == 0 for t in taksit.taksitler(repo))
    assert cari.bakiye(repo, m) == 0 and adet(repo, a) == 10


def test_fatura_kuculunce_artan_odeme_diger_borca_sonra_buyuyunce_geri(repo):
    m, a = musteri(repo), urun(repo, "Masa", 50)
    x = sat(repo, m, [s(a, 5, 200)])
    tahsilat.tahsilat(repo, K, cari_id=m, tutar=1000, odeme_hesabi="NAKIT")
    b = sat(repo, m, [s(a, 1, 50)])
    y = duzenle(repo, x, [s(a, 4, 200)])          # 800: artan 200'ün 50'si b'ye
    assert _taksit(repo, y).durum == "ODENDI" and _taksit(repo, b).durum == "ODENDI"
    assert cari.bakiye(repo, m) == -150
    z = duzenle(repo, y, [s(a, 4, 230)])          # 920: boşta kalan 150 yeniden sayılır
    assert _taksit(repo, z).odenen == 920 and cari.bakiye(repo, m) == -30


def _ayakli(repo):
    sa, ma = urun(repo, "Sandalye", 50), urun(repo, "Masa", 50)
    b1, b2 = urun(repo, "Sandalye ayağı", 200, 10), urun(repo, "Masa ayağı", 20, 300)
    return sa, ma, b1, b2


def test_ayaklar_bulunur_degisir_stok_ve_maliyet(repo):
    m = musteri(repo)
    sa, ma, b1, b2 = _ayakli(repo)
    x = sat(repo, m, [s(sa, 6, 300, b1, 4), s(ma, 1, 900, b2, 1)])
    f = satis_duzenle.oku(repo, x)
    assert f.ayak_kesin and [(r["parca_id"], r["parca_adet"]) for r in f.satirlar] == \
        [(b1, 4), (b2, 1)]
    assert f.geri == {sa: 6, ma: 1, b1: 24, b2: 1}
    stok.toplu_fiyat(repo, K, _uid(repo, sa), alis_fiyat=999)   # sonradan zamlandı
    y = duzenle(repo, x, [s(sa, 8, 300, b1, 4), s(ma, 1, 900)])
    assert (adet(repo, b1), adet(repo, b2)) == (200 - 32, 20)
    mal = {r["varyant_id"]: D(str(r["birim_maliyet"])) for r in repo.read(schema.ISLEM_SATIRLARI)
           if r["islem_id"] == y}
    assert mal == {sa: D(140), ma: D(100)}   # sandalye satış günündeki, masa ayaksız


def _uid(r, vid):
    return next(v.urun_id for v in stok.varyant_listesi(r) if v.varyant_id == vid)


def test_ayak_dagilimi_belirsizse_soylenir(repo):
    m = musteri(repo)
    sa = urun(repo, "Sandalye A", 50)
    sb = urun(repo, "Sandalye B", 50)
    b1, b2 = urun(repo, "Ayak siyah", 200), urun(repo, "Ayak krom", 200)
    x = sat(repo, m, [s(sa, 6, 300, b1, 4), s(sb, 6, 300, b2, 4)])
    assert satis_duzenle.oku(repo, x).ayak_kesin
    sat(repo, m, [s(sa, 1, 300, b2, 4), s(sb, 1, 300, b1, 4)])   # artık ikisi de olabilir
    assert not satis_duzenle.oku(repo, x).ayak_kesin
    parca.parca_kaldir(repo, K, parca.baglar(repo, _uid(repo, sa))[0].parca_id)
    satis_duzenle.oku(repo, x)


def test_ayni_kimlikle_yeniden_deneme_cift_yazmaz(repo):
    m, a = musteri(repo), urun(repo, "Masa")
    x = sat(repo, m, [s(a, 1, 200)])
    kid = duzenleme_id(x)
    assert duzenle(repo, x, [s(a, 2, 200)], islem_id=kid) == kid
    assert duzenle(repo, x, [s(a, 2, 200)], islem_id=kid) == kid
    assert cari.bakiye(repo, m) == 400


def test_engeller(repo):
    m, a = musteri(repo), urun(repo, "Masa")
    x = sat(repo, m, [s(a, 1, 200)])
    with pytest.raises(IsKuraliHatasi, match="değişiklik yapmadınız"):
        duzenle(repo, x, [s(a, 1, 200)])
    with pytest.raises(IsKuraliHatasi, match="kimliği"):
        duzenle(repo, x, [s(a, 2, 200)], islem_id="SAT-20261220-AAAAAAAA-D0001")
    with pytest.raises(IsKuraliHatasi, match="Ödeme şekli"):
        duzenle(repo, x, [s(a, 2, 200)], fis_odeme_sekli="")
    with pytest.raises(IsKuraliHatasi, match="sıfır"):
        duzenle(repo, x, [s(a, 2, 0)])
    t = tahsilat.tahsilat(repo, K, cari_id=m, tutar=10, odeme_hesabi="NAKIT").islem_id
    with pytest.raises(IsKuraliHatasi, match="Yalnızca satış"):
        satis_duzenle.oku(repo, t)
    p = satis.pesin_satis(repo, K, satirlar=[s(a, 1, 200)], odeme_hesabi="NAKIT", cari_id=m)
    with pytest.raises(IsKuraliHatasi, match="eski usul"):
        satis_duzenle.oku(repo, p)


def test_fis_no_sifirlamasi_duzenlenen_faturayi_bozmaz(repo):
    m, a = musteri(repo), urun(repo, "Masa", 50)
    x = sat(repo, m, [s(a, 1, 200)])
    y = duzenle(repo, x, [s(a, 2, 200)])
    ayarlar.fis_no_sifirla(repo, K)          # son satış, düzenlenmiş sürüm
    b = sat(repo, m, [s(a, 1, 200)])
    z = duzenle(repo, y, [s(a, 3, 200)])
    c = duzenle(repo, b, [s(a, 4, 200)])
    n = dokum.fis_numaralari(repo)
    assert (n[y], n[z], n[b], n[c]) == ("Eski-0001", "Eski-0001", "0001", "0001")
    assert dokum.siradaki_fis_no(repo) == "0002"


def test_onbellek_tabloyla_ayni_ve_tek_yazim():
    ss = FakeSpreadsheet()
    r = SheetsRepo(ss, onbellek=True, bekle=lambda s: None)
    semayi_hazirla(r)
    m, a = musteri(r), urun(r, "Masa")
    x = sat(r, m, [s(a, 2, 200)])
    tahsilat.tahsilat(r, K, cari_id=m, tutar=150, odeme_hesabi="NAKIT")
    duzenle(r, x, [s(a, 1, 200)])
    taze = SheetsRepo(ss)
    for sekme in schema.SEKMELER:
        assert r.read(sekme) == taze.read(sekme), sekme
