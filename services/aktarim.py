"""CARİYE AKTARIM (odeme_hesabi = "CARI"): para kasaya girmeden / kasadan çıkmadan başka bir
carinin hesabı üzerinden geçer. Kasa hareketi YAZILMAZ; onun yerine "karşı cari"ye bir
cari hareketi yazılır. Tek işlemdir: iptal edilince tüm cari hareketleri birlikte geri alınır.

- Para bize GELİRDİ (tahsilat, peşin satış, satış peşinatı): para doğrudan karşı cariye
  gitti → karşı cariye BORÇ + tutar (ör. tedarikçiye borcumuz azalır).
- Para bizden ÇIKARDI (tedarikçiye ödeme, gider, peşin alış, müşteriye iade): ödemeyi
  karşı cari bizim yerimize yaptı → karşı cariye ALACAK + tutar (ör. ona borçlanırız ya da
  müşterinin bize borcundan düşülür).

Karşı cari: işlemin kendi carisi ve Perakende Müşteri olamaz.
"""
from __future__ import annotations

from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services.ortak import IsKuraliHatasi, YazmaPaketi, metin
from services.ortak import silinmis_cari_engeli

CARI = schema.CARI_AKTARIM
# Parası bize gelen işlem tipleri (karşı cariye borç yazılır); diğerleri çıkıştır.
GIRIS_TIPLERI = ("TAHSILAT", "SATIS")


def aktarim_mi(odeme_hesabi) -> bool:
    return metin(odeme_hesabi).upper() == CARI


def karsi_cari(repo: Repo, cari_id, *, haric: str | None = None) -> dict:
    """Karşı cariyi doğrular ve döner."""
    kid = metin(cari_id)
    if not kid:
        raise IsKuraliHatasi("Cariye aktar seçildi: aktarılacak cariyi seçin.")
    if kid == schema.PERAKENDE_CARI_ID:
        raise IsKuraliHatasi(f"'{schema.PERAKENDE_CARI_AD}' carisine aktarım yapılamaz.")
    if haric and kid == metin(haric):
        raise IsKuraliHatasi("Aktarım aynı cariye yapılamaz; başka bir cari seçin.")
    c = repo.find(schema.CARILER, kid)
    if c is None:
        raise IsKuraliHatasi("Aktarılacak cari bulunamadı.")
    silinmis_cari_engeli(c)
    return c


def hareket_ekle(p: YazmaPaketi, karsi: dict, *, giris: bool, tutar: Decimal, tarih: str,
                 islem_id: str, aciklama: str) -> None:
    """Karşı cariye hareket: giriş işlemlerinde borç, çıkış işlemlerinde alacak."""
    p.ekle(schema.CARI_HAREKETLERI, {
        "hareket_id": yeni_id("cari_hareket"), "tarih": tarih, "cari_id": karsi["cari_id"],
        "borc": tutar if giris else 0, "alacak": 0 if giris else tutar,
        "islem_id": islem_id, "aciklama": aciklama,
    })


def karsi_cari_bul(repo: Repo, islem: dict) -> dict | None:
    """Cariye aktarımlı işlemde karşı cari (yoksa None)."""
    if not aktarim_mi(islem.get("odeme_hesabi")):
        return None
    iid, asil = str(islem["islem_id"]), str(islem.get("cari_id") or "")
    for h in repo.read(schema.CARI_HAREKETLERI):
        if str(h["islem_id"]) == iid and str(h["cari_id"]) != asil:
            return repo.find(schema.CARILER, str(h["cari_id"]))
    return None
