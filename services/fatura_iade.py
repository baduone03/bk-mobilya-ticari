"""FATURA İADE: satış iadesi (müşteri malı geri getirdi) ve alış iadesi (malı
tedarikçiye geri gönderdik).

CLAUDE.md §5 FATURA İADE:
- SATIŞ İADE (SATIS_IADE, önek SIA): müşteri zorunlu; her satır stok + adet;
  `birim_maliyet` = o anki alış fiyatı + parça maliyeti (raporda kârdan düşmek için); müşteriye cari
  ALACAK + toplam (borcu azalır). Kasa hareketi YAZILMAZ (`odeme_hesabi` = YOK);
  para geri verilirse ayrıca kaydedilir. Taksitlere dokunmaz.
- ALIŞ İADE (ALIS_IADE, önek AIA): tedarikçi zorunlu; her satır stok − adet (stok
  yetmezse engellenir, eksi stok izni açık değilse); tedarikçiye cari BORÇ + toplam
  (ona borcumuz azalır). Varyantın alış fiyatı DEĞİŞMEZ. Kasa yok.
- İptal genel iptal kuralıyla stok ve cari hareketlerini ters kaydeder.
"""
from __future__ import annotations

from datetime import datetime

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import parca, satis, stok
from services.ortak import (
    SIFIR, IsKuraliHatasi, YazmaPaketi, islem_servisi, log_satiri, metin, satirlari_coz,
    silinmis_cari_engeli,
)
from utils.para import tl, yuvarla
from utils.tarih import iso_zaman


def _cari(repo: Repo, cari_id: str | None, tip: str, ad: str) -> dict:
    if not metin(cari_id) or metin(cari_id) == schema.PERAKENDE_CARI_ID:
        raise IsKuraliHatasi(f"İadede {ad} seçmek zorunludur.")
    c = repo.find(schema.CARILER, metin(cari_id))
    if c is None:
        raise IsKuraliHatasi(f"{ad.capitalize()} bulunamadı.")
    silinmis_cari_engeli(c)
    if metin(c["tip"]) != tip:
        raise IsKuraliHatasi(f"Bu iadede yalnızca {ad} tipindeki cariler seçilebilir.")
    return c


def _paket(repo: Repo, kullanici: str, *, tip: str, cari: dict, girdiler, varyantlar,
           aciklama: str, zaman: datetime | None, islem_id: str) -> YazmaPaketi:
    satis_iade = tip == "SATIS_IADE"
    toplam = yuvarla(sum((s.tutar for s in girdiler), SIFIR))
    tarih = iso_zaman(zaman) if zaman else iso_zaman()
    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": tip, "cari_id": cari["cari_id"],
        "ara_toplam": toplam, "indirim": 0, "toplam": toplam, "pesinat": 0,
        "odeme_hesabi": "YOK", "aciklama": metin(aciklama), "kullanici": kullanici,
        "iptal": 0,
    })
    ekler = parca.ek_maliyetler(repo, girdiler) if satis_iade else [SIFIR] * len(girdiler)
    for s, ek in zip(girdiler, ekler):
        p.ekle(schema.ISLEM_SATIRLARI, {
            "satir_id": yeni_id("satir"), "islem_id": islem_id,
            "varyant_id": s.varyant_id, "adet": s.adet, "birim_fiyat": s.birim_fiyat,
            "birim_maliyet": (varyantlar[s.varyant_id].alis_fiyat + ek if satis_iade
                              else s.birim_fiyat),
        })
        p.ekle(schema.STOK_HAREKETLERI, {
            "hareket_id": yeni_id("stok_hareket"), "tarih": tarih,
            "varyant_id": s.varyant_id, "miktar": s.adet if satis_iade else -s.adet,
            "islem_id": islem_id, "tip": tip,
        })
    if satis_iade:   # ürünle birlikte satılan parça da depoya döner
        parca.hareketleri_ekle(repo, p, girdiler, yon=1, tarih=tarih, islem_id=islem_id)
    if toplam > 0:
        p.ekle(schema.CARI_HAREKETLERI, {
            "hareket_id": yeni_id("cari_hareket"), "tarih": tarih,
            "cari_id": cari["cari_id"],
            "borc": 0 if satis_iade else toplam, "alacak": toplam if satis_iade else 0,
            "islem_id": islem_id, "aciklama": schema.ISLEM_TIP_ADLARI[tip],
        })
    p.ekle(schema.LOG, log_satiri(
        kullanici, tip, islem_id,
        f"{schema.ISLEM_TIP_ADLARI[tip]} {tl(toplam)}, {len(girdiler)} kalem"))
    return p


@islem_servisi("SATIS_IADE")
def satis_iade(repo: Repo, kullanici: str, *, cari_id: str, satirlar, aciklama: str = "",
               zaman: datetime | None = None, islem_id: str) -> str:
    """Müşteri malı geri getirdi: stok +, müşteriye cari alacak + toplam."""
    musteri = _cari(repo, cari_id, "MUSTERI", "müşteri")
    girdiler = satirlari_coz(satirlar, fiyat_sifir_olabilir=True)
    varyantlar = {v.varyant_id: v for v in stok.varyant_listesi(repo)}
    for s in girdiler:
        if s.varyant_id not in varyantlar:
            raise IsKuraliHatasi("Seçilen ürün bulunamadı.")
    _paket(repo, kullanici, tip="SATIS_IADE", cari=musteri, girdiler=girdiler,
           varyantlar=varyantlar, aciklama=aciklama, zaman=zaman, islem_id=islem_id).yaz(repo)
    return islem_id


@islem_servisi("ALIS_IADE")
def alis_iade(repo: Repo, kullanici: str, *, cari_id: str, satirlar, aciklama: str = "",
              eksi_stok_izni: bool | None = None, zaman: datetime | None = None,
              islem_id: str) -> str:
    """Malı tedarikçiye geri gönderdik: stok −, tedarikçiye cari borç + toplam."""
    tedarikci = _cari(repo, cari_id, "TEDARIKCI", "tedarikçi")
    girdiler = satirlari_coz(satirlar, fiyat_sifir_olabilir=True)
    varyantlar = satis.stok_kontrolu(repo, girdiler, eksi_stok_izni=eksi_stok_izni,
                                     pasif_serbest=True)
    _paket(repo, kullanici, tip="ALIS_IADE", cari=tedarikci, girdiler=girdiler,
           varyantlar=varyantlar, aciklama=aciklama, zaman=zaman, islem_id=islem_id).yaz(repo)
    return islem_id
