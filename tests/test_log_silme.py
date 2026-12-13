"""İşlem geçmişinden (log) silme: her işlem tipinin stok, kasa, cari ve taksit
yansımaları geri alınır; silme sırası ne olursa olsun sonuç başlangıç durumudur."""
import random
from datetime import date
from decimal import Decimal

import pytest

from core import schema
from services import (
    alis, cari, cari_virman, devir, gider, iptal, kasa as kasa_srv, odeme, rapor, satis, stok,
    tahsilat, taksit,
)
from tests.yardimci import K, kasa, katalog, musteri, tedarikci


def durum(repo):
    return {
        "stok": {k: v for k, v in stok.stok_adetleri(repo).items() if v},
        "kasa": {k: v for k, v in kasa(repo).items() if v},
        "cari": {k: v for k, v in cari.bakiyeler(repo).items() if v},
    }


def _her_tip_islem(repo):
    _, a, b = katalog(repo, stoklar=(10, 5))
    m, m2, t = musteri(repo), musteri(repo, ad="Mehmet Kaya", tel="05330000000"), tedarikci(repo)
    once = durum(repo)
    log_basi = len(repo.read(schema.LOG))
    alis.alis(repo, K, cari_id=t, pesin=False,
              satirlar=[{"varyant_id": a, "adet": 2, "birim_fiyat": 1100}])
    satis.pesin_satis(repo, K, odeme_hesabi="NAKIT",
                      satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    satis.taksitli_satis(repo, K, cari_id=m, taksit_sayisi=3, pesinat=100, pesinat_hesabi="POS",
                         ilk_vade=date(2026, 12, 1),
                         satirlar=[{"varyant_id": b, "adet": 2, "birim_fiyat": 650}])
    tahsilat.tahsilat(repo, K, cari_id=m, tutar=500, odeme_hesabi="POS", komisyon_orani=2)
    tahsilat.tahsilat(repo, K, cari_id=m, tutar=100, odeme_hesabi="CARI", hedef_cari_id=t)
    odeme.odeme(repo, K, cari_id=t, tutar=300, odeme_hesabi="BANKA")
    gider.gider(repo, K, kategori="Kira", tutar=80, odeme_hesabi="NAKIT")
    gider.gider(repo, K, kategori="Nakliye", tutar=50, odeme_hesabi="NAKIT", aktarim_cari_id=t)
    kasa_srv.acilis_bakiyesi(repo, K, hesap="BANKA", tutar=5000, tarih=date(2026, 1, 1))
    kasa_srv.virman(repo, K, kaynak="BANKA", hedef="NAKIT", tutar=1000)
    devir.devir(repo, K, cari_id=m2, tutar=900, bize_borclu=True, taksit_sayisi=2,
                ilk_vade=date(2026, 11, 1))
    cari_virman.cari_virman(repo, K, kaynak_id=m2, hedef_id=t, tutar=200, aciklama="")
    stok.stok_devri(repo, K, satirlar=[{"varyant_id": b, "adet": 3, "birim_fiyat": 450}])
    # ekranın yaptığı gibi: log satırlarından işlem kimlikleri (en yeni üstte)
    islemler = {str(i["islem_id"]) for i in repo.read(schema.ISLEMLER)}
    idler = list(dict.fromkeys(
        str(k["kayit_id"]) for k in reversed(repo.read(schema.LOG)[log_basi:])
        if str(k["kayit_id"]) in islemler))
    return once, idler


def _sil(repo, idler):
    for iid in idler:
        if not repo.find(schema.ISLEMLER, iid)["iptal"]:  # komisyon tahsilatla birlikte gider
            iptal.iptal_et(repo, K, iid, "")


def _bitti(repo, once):
    assert durum(repo) == once
    assert all(t.durum == "IPTAL" for t in taksit.taksitler(repo))
    assert all(i["iptal"] for i in repo.read(schema.ISLEMLER)
               if i["tip"] != "STOK_DUZELTME")
    ozet = rapor.gunluk_ozet(repo)
    assert ozet.satis_sayisi == 0


def test_log_en_yeniden_eskiye_silinince_her_sey_geri_doner(repo):
    once, idler = _her_tip_islem(repo)
    assert len(idler) == 14  # komisyon gideri ayrı satır
    _sil(repo, idler)
    _bitti(repo, once)


@pytest.mark.parametrize("tohum", range(6))
def test_log_karisik_sirayla_silinince_her_sey_geri_doner(repo, tohum):
    """Kullanıcı satırları herhangi bir sırayla silebilir (ör. önce satış, sonra tahsilatı)."""
    once, idler = _her_tip_islem(repo)
    random.Random(tohum).shuffle(idler)
    _sil(repo, idler)
    _bitti(repo, once)


def test_satis_once_silinirse_tahsilat_cariye_alacak_kalir(repo):
    _, a, _ = katalog(repo)
    m = musteri(repo)
    sid = satis.taksitli_satis(repo, K, cari_id=m, taksit_sayisi=2, pesinat=0,
                               ilk_vade=date(2026, 12, 1),
                               satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1000}])
    th = tahsilat.tahsilat(repo, K, cari_id=m, tutar=300, odeme_hesabi="NAKIT").islem_id
    iptal.iptal_et(repo, K, sid, "")
    assert cari.bakiye(repo, m) == Decimal("-300")  # parası bizde: Biz borçluyuz
    assert kasa(repo)["NAKIT"] == 300
    iptal.iptal_et(repo, K, th, "")
    assert cari.bakiye(repo, m) == 0 and kasa(repo)["NAKIT"] == 0
