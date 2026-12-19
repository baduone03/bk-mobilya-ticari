"""Silme (iptal) denetimi: ekrandaki tüm akışlar (bankalı tahsilat, QNBpay → banka,
bankadan bankaya virman, açık hesap satış, devir taksitli…) hangi sırayla silinirse
silinsin stok, kasa, banka banka bakiye, cari, taksit ödemeleri ve raporlar başa döner."""
import random
from datetime import date, timedelta
from decimal import Decimal

import pytest

from core import schema
from core.repo import MemoryRepo, semayi_hazirla
from services import (alis, banka, cari, cari_virman, devir, gider, iptal, kasa as ks, odeme,
                      rapor, satis, stok, tahsilat)
from tests.yardimci import K, kasa, katalog, musteri, tedarikci


def durum(r):
    return dict(
        stok={k: v for k, v in stok.stok_adetleri(r).items() if v},
        kasa={k: v for k, v in kasa(r).items() if v},
        banka={k: v for k, v in banka.banka_bakiyeleri(r).items() if v},
        cari={k: v for k, v in cari.bakiyeler(r).items() if v},
        odenen=sum(Decimal(str(t["odenen"] or 0)) for t in r.read(schema.TAKSITLER)
                   if t["durum"] != "IPTAL"),
        acik_taksit=sum(1 for t in r.read(schema.TAKSITLER) if t["durum"] != "IPTAL"),
        gider=len(rapor.gider_listesi(r)),
        satis=rapor.donem_ozeti(r, date(2026,1,1), date(2027,12,31)).satis,
        gider_tl=rapor.donem_ozeti(r, date(2026,1,1), date(2027,12,31)).gider,
    )


@pytest.mark.parametrize("tohum", range(8))
def test_tum_akislar_silinince_her_sey_basa_doner(tohum):
    r = MemoryRepo(); semayi_hazirla(r)
    _, a, b = katalog(r, stoklar=(10, 10))
    m, m2, t = musteri(r), musteri(r, ad="Mehmet", tel="05330000000"), tedarikci(r)
    z = banka.banka_ekle(r, K, ad="Ziraat"); g = banka.banka_ekle(r, K, ad="Garanti")
    once = durum(r)
    ids = []
    ids.append(satis.acik_hesap_satis(r, K, cari_id=m, vade=date.today()+timedelta(30),
               satirlar=[{"varyant_id": a, "adet": 2, "birim_fiyat": 1500}]))
    ids.append(alis.alis(r, K, cari_id=t, pesin=True, odeme_hesabi="BANKA", banka_id=z,
               satirlar=[{"varyant_id": b, "adet": 3, "birim_fiyat": 400}]))
    ids.append(alis.alis(r, K, cari_id=t, pesin=False,
               satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 900}]))
    ids.append(tahsilat.tahsilat(r, K, cari_id=m, tutar=1000, odeme_hesabi="POS",
               komisyon_orani=Decimal("2.99"), pos_taksit=1, banka_id=g).islem_id)
    ids.append(tahsilat.tahsilat(r, K, cari_id=m, tutar=500, odeme_hesabi="BANKA", banka_id=z).islem_id)
    ids.append(tahsilat.tahsilat(r, K, cari_id=m, tutar=200, odeme_hesabi="POS",
               komisyon_orani=Decimal("5.87"), pos_taksit=2).islem_id)
    ids.append(odeme.odeme(r, K, cari_id=t, tutar=300, odeme_hesabi="BANKA", banka_id=g))
    ids.append(gider.gider(r, K, kategori="Kira", tutar=80, odeme_hesabi="BANKA", banka_id=z))
    ids.append(ks.acilis_bakiyesi(r, K, hesap="BANKA", banka_id=z, tutar=5000, tarih=date(2026,1,1)))
    ids.append(ks.virman(r, K, kaynak="BANKA", hedef="BANKA", kaynak_banka_id=z, hedef_banka_id=g, tutar=700))
    ids.append(devir.devir(r, K, cari_id=m2, tutar=900, bize_borclu=True, taksit_sayisi=2, ilk_vade=date(2026,11,1)))
    ids.append(tahsilat.tahsilat(r, K, cari_id=m2, tutar=400, odeme_hesabi="NAKIT").islem_id)
    ids.append(cari_virman.cari_virman(r, K, kaynak_id=m2, hedef_id=t, tutar=200, aciklama=""))
    ids.append(stok.stok_devri(r, K, satirlar=[{"varyant_id": b, "adet": 2, "birim_fiyat": 450}]))
    ids = [x if isinstance(x, str) else x.islem_id for x in ids]
    random.Random(tohum).shuffle(ids)
    for i in ids:
        if str(r.find(schema.ISLEMLER, i)["iptal"]) not in ("1", "1.0"):
            iptal.iptal_et(r, K, i, "")
    # bağlı komisyon giderleri de iptal mi?
    acik = [i["islem_id"] for i in r.read(schema.ISLEMLER)
            if str(i["iptal"]) not in ("1","1.0") and i["tip"] != "STOK_DUZELTME"]
    acik = [i["islem_id"] for i in r.read(schema.ISLEMLER)
            if str(i["iptal"]) not in ("1", "1.0") and i["tip"] != "STOK_DUZELTME"]
    assert acik == []
    assert durum(r) == once
