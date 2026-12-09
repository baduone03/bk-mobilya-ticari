"""Hesaplanan özetler: kasa bakiyeleri, kasa hareketleri, gün sonu, günlük özet.

Türetilen değerler SAKLANMAZ; hepsi hareket sekmelerinden hesaplanır.
İptal edilen işlemlerin ters kayıtları da kasa hareketi olduğundan bakiyeler
iptalden sonra kendiliğinden doğru kalır.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from core import schema
from core.repo import Repo
from services.ortak import SIFIR, IsKuraliHatasi, aktif_mi, metin
from utils.para import yuvarla
from utils.tarih import bugun as bugun_, tarih_coz

ISLEM_TIP_AD = {
    "SATIS": "Satış", "ALIS": "Alış", "TAHSILAT": "Tahsilat", "ODEME": "Ödeme",
    "GIDER": "Gider", "STOK_DUZELTME": "Stok düzeltme",
}


# ---------------------------------------------------------------------------
# Kasa
# ---------------------------------------------------------------------------
def kasa_bakiyeleri(repo: Repo, *, tarihe_kadar: date | None = None) -> dict[str, Decimal]:
    """Hesap -> bakiye (NAKIT/BANKA/POS her zaman döner). tarihe_kadar dahil."""
    b = {h: SIFIR for h in schema.KASA_HESAPLARI}
    for k in repo.read(schema.KASA_HAREKETLERI):
        if tarihe_kadar and tarih_coz(k["tarih"]) > tarihe_kadar:
            continue
        hesap = metin(k["hesap"])
        b[hesap] = b.get(hesap, SIFIR) + yuvarla(k["tutar"])
    return {h: yuvarla(v) for h, v in b.items()}


@dataclass
class KasaHareketi:
    hareket_id: str
    tarih: str
    hesap: str
    tutar: Decimal
    islem_id: str
    islem_tipi: str
    cari_ad: str
    aciklama: str
    bakiye: Decimal | None = None  # tek hesap süzüldüğünde yürüyen bakiye


@dataclass
class KasaDokumu:
    devir: Decimal
    hareketler: list[KasaHareketi]
    giris: Decimal
    cikis: Decimal

    @property
    def net(self) -> Decimal:
        return yuvarla(self.giris + self.cikis)

    @property
    def kapanis(self) -> Decimal:
        return yuvarla(self.devir + self.net)


def kasa_dokumu(repo: Repo, *, hesap: str | None = None, baslangic: date | None = None,
                bitis: date | None = None) -> KasaDokumu:
    """Tarih aralığındaki kasa hareketleri; aralıktan öncekiler devir olur.

    hesap verilirse her satırda yürüyen bakiye hesaplanır.
    """
    if baslangic and bitis and baslangic > bitis:
        raise IsKuraliHatasi("Başlangıç tarihi bitiş tarihinden sonra olamaz.")
    islemler = {str(i["islem_id"]): i for i in repo.read(schema.ISLEMLER)}
    cariler = {str(c["cari_id"]): metin(c["ad"]) for c in repo.read(schema.CARILER)}
    kayitlar = sorted(repo.read(schema.KASA_HAREKETLERI), key=lambda k: str(k["tarih"]))

    devir = giris = cikis = SIFIR
    hareketler: list[KasaHareketi] = []
    for k in kayitlar:
        if hesap and metin(k["hesap"]) != hesap:
            continue
        gun = tarih_coz(k["tarih"])
        tutar = yuvarla(k["tutar"])
        if baslangic and gun < baslangic:
            devir += tutar
            continue
        if bitis and gun > bitis:
            continue
        i = islemler.get(str(k["islem_id"]), {})
        hareketler.append(KasaHareketi(
            hareket_id=str(k["hareket_id"]), tarih=str(k["tarih"]), hesap=metin(k["hesap"]),
            tutar=tutar, islem_id=str(k["islem_id"]),
            islem_tipi=ISLEM_TIP_AD.get(metin(i.get("tip")), metin(i.get("tip"))),
            cari_ad=cariler.get(str(i.get("cari_id", "")), ""), aciklama=metin(k["aciklama"]),
        ))
        if tutar >= 0:
            giris += tutar
        else:
            cikis += tutar
    if hesap:
        b = devir
        for h in hareketler:
            b += h.tutar
            h.bakiye = yuvarla(b)
    return KasaDokumu(devir=yuvarla(devir), hareketler=hareketler,
                      giris=yuvarla(giris), cikis=yuvarla(cikis))


@dataclass
class GunSonuHesap:
    hesap: str
    acilis: Decimal
    giris: Decimal
    cikis: Decimal

    @property
    def kapanis(self) -> Decimal:
        return yuvarla(self.acilis + self.giris + self.cikis)


@dataclass
class GunSonu:
    gun: date
    hesaplar: list[GunSonuHesap]
    tip_bazinda: dict[str, Decimal] = field(default_factory=dict)  # işlem tipi -> net

    @property
    def toplam_kapanis(self) -> Decimal:
        return yuvarla(sum((h.kapanis for h in self.hesaplar), SIFIR))


def gun_sonu(repo: Repo, gun: date | None = None) -> GunSonu:
    """Seçilen gün için hesap bazında açılış / giriş / çıkış / kapanış ve
    işlem tipine göre net hareket."""
    g = gun or bugun_()
    hesaplar = []
    for h in schema.KASA_HESAPLARI:
        d = kasa_dokumu(repo, hesap=h, baslangic=g, bitis=g)
        hesaplar.append(GunSonuHesap(hesap=h, acilis=d.devir, giris=d.giris, cikis=d.cikis))
    tip: dict[str, Decimal] = defaultdict(lambda: SIFIR)
    for k in kasa_dokumu(repo, baslangic=g, bitis=g).hareketler:
        tip[k.islem_tipi or "Diğer"] += k.tutar
    return GunSonu(gun=g, hesaplar=hesaplar, tip_bazinda={k: yuvarla(v) for k, v in tip.items()})


# ---------------------------------------------------------------------------
# Günlük özet (Ana Sayfa)
# ---------------------------------------------------------------------------
@dataclass
class GunlukOzet:
    satis_sayisi: int
    satis_toplami: Decimal
    tahsilat_sayisi: int
    tahsilat_toplami: Decimal


def gunluk_ozet(repo: Repo, gun: date | None = None) -> GunlukOzet:
    """Günün iptal edilmemiş satışları (tüm ödeme şekilleri, indirim sonrası toplam)
    ve tahsilatları."""
    g = gun or bugun_()
    satis = [i for i in repo.read(schema.ISLEMLER)
             if not aktif_mi(i["iptal"]) and tarih_coz(i["tarih"]) == g]
    s = [i for i in satis if metin(i["tip"]) == "SATIS"]
    t = [i for i in satis if metin(i["tip"]) == "TAHSILAT"]
    return GunlukOzet(
        satis_sayisi=len(s), satis_toplami=yuvarla(sum((yuvarla(i["toplam"]) for i in s), SIFIR)),
        tahsilat_sayisi=len(t),
        tahsilat_toplami=yuvarla(sum((yuvarla(i["toplam"]) for i in t), SIFIR)),
    )
