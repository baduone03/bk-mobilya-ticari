"""Cariler (müşteri/tedarikçi), bakiye ve hesap ekstresi.

Bakiye SAKLANMAZ: Σborç − Σalacak (pozitif: cari bize borçlu).
Müşteriden yalnızca ad, telefon, adres tutulur.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services.ortak import IsKuraliHatasi, log_satiri, metin, zorunlu
from utils import telefon
from utils.para import yuvarla
from utils.tarih import iso_zaman, tarih_coz

SIFIR = Decimal("0.00")


def _tel(deger) -> str:
    try:
        return telefon.normalize(deger)
    except ValueError as e:
        raise IsKuraliHatasi(str(e)) from None


def _tip(deger) -> str:
    tip = metin(deger).upper()
    if tip not in schema.CARI_TIPLERI:
        raise IsKuraliHatasi("Cari tipi Müşteri veya Tedarikçi olmalı.")
    return tip


def sabit_mi(cari_id: str) -> bool:
    return cari_id == schema.PERAKENDE_CARI_ID


# ---------------------------------------------------------------------------
# Okuma / hesaplama
# ---------------------------------------------------------------------------
def bakiyeler(repo: Repo) -> dict[str, Decimal]:
    """cari_id -> Σborç − Σalacak."""
    toplam: dict[str, Decimal] = defaultdict(lambda: SIFIR)
    for h in repo.read(schema.CARI_HAREKETLERI):
        toplam[str(h["cari_id"])] += yuvarla(h["borc"]) - yuvarla(h["alacak"])
    return {k: yuvarla(v) for k, v in toplam.items()}


def bakiye(repo: Repo, cari_id: str) -> Decimal:
    return bakiyeler(repo).get(cari_id, SIFIR)


@dataclass
class CariSatiri:
    cari_id: str
    tip: str
    ad: str
    telefon: str
    adres: str
    notlar: str
    bakiye: Decimal

    @property
    def etiket(self) -> str:
        return self.ad


def cari_listesi(repo: Repo, tip: str | None = None) -> list[CariSatiri]:
    b = bakiyeler(repo)
    sonuc = [
        CariSatiri(
            cari_id=str(c["cari_id"]), tip=metin(c["tip"]), ad=metin(c["ad"]),
            telefon=metin(c["telefon"]), adres=metin(c["adres"]), notlar=metin(c["notlar"]),
            bakiye=b.get(str(c["cari_id"]), SIFIR),
        )
        for c in repo.read(schema.CARILER)
        if tip is None or metin(c["tip"]) == tip
    ]
    sonuc.sort(key=lambda c: (not sabit_mi(c.cari_id), c.ad.casefold()))
    return sonuc


@dataclass
class EkstreSatiri:
    tarih: str
    aciklama: str
    islem_id: str
    borc: Decimal
    alacak: Decimal
    bakiye: Decimal


@dataclass
class Ekstre:
    devir: Decimal
    satirlar: list[EkstreSatiri]
    toplam_borc: Decimal
    toplam_alacak: Decimal
    son_bakiye: Decimal


def ekstre(repo: Repo, cari_id: str, baslangic: date | None = None,
           bitis: date | None = None) -> Ekstre:
    """Tarih aralıklı hesap ekstresi; aralıktan önceki hareketler 'devir' olur."""
    if baslangic and bitis and baslangic > bitis:
        raise IsKuraliHatasi("Başlangıç tarihi bitiş tarihinden sonra olamaz.")
    hareketler = [h for h in repo.read(schema.CARI_HAREKETLERI) if str(h["cari_id"]) == cari_id]
    hareketler.sort(key=lambda h: str(h["tarih"]))
    devir = SIFIR
    satirlar: list[EkstreSatiri] = []
    toplam_borc = toplam_alacak = SIFIR
    bakiye_ = SIFIR
    for h in hareketler:
        gun = tarih_coz(h["tarih"])
        borc, alacak = yuvarla(h["borc"]), yuvarla(h["alacak"])
        if baslangic and gun and gun < baslangic:
            devir += borc - alacak
            continue
        if bitis and gun and gun > bitis:
            continue
        if not satirlar:
            bakiye_ = devir
        bakiye_ += borc - alacak
        toplam_borc += borc
        toplam_alacak += alacak
        satirlar.append(EkstreSatiri(
            tarih=str(h["tarih"]), aciklama=metin(h["aciklama"]),
            islem_id=metin(h["islem_id"]), borc=borc, alacak=alacak, bakiye=bakiye_,
        ))
    son = satirlar[-1].bakiye if satirlar else devir
    return Ekstre(devir=yuvarla(devir), satirlar=satirlar, toplam_borc=toplam_borc,
                  toplam_alacak=toplam_alacak, son_bakiye=yuvarla(son))


# ---------------------------------------------------------------------------
# Yazma
# ---------------------------------------------------------------------------
def _ayni_ad_var(repo: Repo, tip: str, ad: str, haric: str | None = None) -> bool:
    return any(
        metin(c["tip"]) == tip and metin(c["ad"]).casefold() == ad.casefold()
        and str(c["cari_id"]) != haric
        for c in repo.read(schema.CARILER)
    )


def cari_ekle(repo: Repo, kullanici: str, *, tip: str, ad: str, telefon: str = "",
              adres: str = "", notlar: str = "") -> str:
    tip = _tip(tip)
    ad = zorunlu(ad, "Ad")
    tel = _tel(telefon)
    if _ayni_ad_var(repo, tip, ad):
        raise IsKuraliHatasi(f"'{ad}' adında bir cari zaten var.")
    cari_id = yeni_id("cari")
    repo.append_rows(schema.CARILER, [{
        "cari_id": cari_id, "tip": tip, "ad": ad, "telefon": tel,
        "adres": metin(adres), "notlar": metin(notlar), "olusturma": iso_zaman(),
    }])
    # Log'a telefon/adres YAZILMAZ.
    repo.append_rows(schema.LOG, [log_satiri(kullanici, "CARI_EKLE", cari_id, f"{tip}: {ad}")])
    return cari_id


def cari_guncelle(repo: Repo, kullanici: str, cari_id: str, *, ad: str,
                  telefon: str = "", adres: str = "", notlar: str = "") -> None:
    """Tip değiştirilemez (hareketlerin anlamı değişirdi)."""
    mevcut = repo.find(schema.CARILER, cari_id)
    if mevcut is None:
        raise IsKuraliHatasi("Cari bulunamadı.")
    if sabit_mi(cari_id):
        raise IsKuraliHatasi(f"'{schema.PERAKENDE_CARI_AD}' sabit caridir, düzenlenemez.")
    ad = zorunlu(ad, "Ad")
    if _ayni_ad_var(repo, metin(mevcut["tip"]), ad, haric=cari_id):
        raise IsKuraliHatasi(f"'{ad}' adında başka bir cari var.")
    repo.update(schema.CARILER, cari_id, {
        "ad": ad, "telefon": _tel(telefon), "adres": metin(adres), "notlar": metin(notlar),
    })
    repo.append_rows(schema.LOG, [log_satiri(kullanici, "CARI_GUNCELLE", cari_id, ad)])
