"""BANKALAR: işletmenin banka hesapları (CLAUDE.md §5 BANKA HESAPLARI).

Banka tanımı yalnızca ad + isteğe bağlı not tutar; IBAN / hesap no için ALAN YOKTUR.
Kasa hesabı BANKA olan her kasa hareketinde `banka_id` hangi bankada olduğunu söyler.
Banka bakiyesi = o bankanın kasa hareketlerinin toplamı (saklanmaz, hesaplanır).
Banka seçilmemiş eski BANKA hareketleri "Banka (seçilmemiş)" olarak ayrı görünür.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services.ortak import (
    SIFIR, IsKuraliHatasi, YazmaPaketi, aktif_mi, kilitli, log_satiri, metin, zorunlu,
)
from utils.para import yuvarla
from utils.tarih import bugun, iso_zaman, tarih_coz

SECILMEMIS_AD = "Banka (seçilmemiş)"


@dataclass
class BankaOzeti:
    banka_id: str
    ad: str
    aciklama: str
    aktif: bool
    bakiye: Decimal


def _aktif(deger) -> bool:
    # boş = aktif (elle eklenen satırlar için); 0 = pasif
    return metin(deger) == "" or aktif_mi(deger)


def banka_bakiyeleri(repo: Repo) -> dict[str, Decimal]:
    """banka_id -> bakiye. Banka seçilmemiş BANKA hareketleri "" anahtarında; o grup
    boşsa (geçerli, iptal edilmemiş hareketi yok) hiç verilmez (kullanıcı isteği)."""
    b: dict[str, Decimal] = {}
    secilmemis_gecerli = False
    iptal = None
    son = bugun()   # bankaya henüz geçmemiş QNBpay parası bakiyeye girmez
    for k in repo.read(schema.KASA_HAREKETLERI):
        if metin(k["hesap"]) != "BANKA" or tarih_coz(k["tarih"]) > son:
            continue
        bid = metin(k.get("banka_id", ""))
        b[bid] = b.get(bid, SIFIR) + yuvarla(k["tutar"])
        if not bid and not secilmemis_gecerli:
            if iptal is None:
                iptal = {str(i["islem_id"]) for i in repo.read(schema.ISLEMLER)
                         if str(i.get("iptal", "")).strip() in ("1", "1.0")}
            secilmemis_gecerli = str(k["islem_id"]) not in iptal
    if "" in b and not secilmemis_gecerli and b[""] == 0:
        del b[""]
    return {k: yuvarla(v) for k, v in b.items()}


def bankalar(repo: Repo, *, pasifler: bool = True) -> list[BankaOzeti]:
    """Tanımlı bankalar (eklenme sırasıyla), bakiyeleriyle."""
    bak = banka_bakiyeleri(repo)
    sonuc = []
    for r in repo.read(schema.BANKALAR):
        bid = str(r["banka_id"])
        o = BankaOzeti(banka_id=bid, ad=metin(r["ad"]), aciklama=metin(r["aciklama"]),
                       aktif=_aktif(r["aktif"]), bakiye=bak.get(bid, SIFIR))
        if pasifler or o.aktif:
            sonuc.append(o)
    return sonuc


def banka_adlari(repo: Repo) -> dict[str, str]:
    """banka_id -> ad (pasifler dahil; eski kayıtların adı görünsün)."""
    return {str(r["banka_id"]): metin(r["ad"]) for r in repo.read(schema.BANKALAR)}


def banka_adi(repo: Repo, banka_id) -> str:
    bid = metin(banka_id)
    return banka_adlari(repo).get(bid, SECILMEMIS_AD) if bid else SECILMEMIS_AD


def banka_dogrula(repo: Repo, banka_id) -> str:
    """Seçilen bankanın kayıtlı ve aktif olduğunu doğrular; kimliği döner."""
    bid = metin(banka_id)
    r = repo.find(schema.BANKALAR, bid) if bid else None
    if r is None:
        raise IsKuraliHatasi("Seçilen banka bulunamadı.")
    if not _aktif(r["aktif"]):
        raise IsKuraliHatasi(f"{metin(r['ad'])} pasif; Banka > Bankalar'dan aktifleştirin.")
    return bid


def hesap_bankasi(repo: Repo, hesap: str, banka_id) -> str:
    """Kasa hareketine yazılacak banka_id.

    Hesap BANKA değilse "" döner (banka verilmişse hata). Hesap BANKA ise ve aktif banka
    tanımlıysa banka seçimi ZORUNLUDUR; hiç banka tanımlı değilse "" (eski davranış).
    """
    if hesap != "BANKA":
        if metin(banka_id):
            raise IsKuraliHatasi("Banka yalnızca ödeme hesabı Banka iken seçilir.")
        return ""
    if metin(banka_id):
        return banka_dogrula(repo, banka_id)
    if bankalar(repo, pasifler=False):
        raise IsKuraliHatasi("Hangi bankaya/bankadan olduğunu seçin.")
    return ""


# ---------------------------------------------------------------------------
# Tanım
# ---------------------------------------------------------------------------
def _alanlar(ad, aciklama) -> dict:
    ad = zorunlu(ad, "Banka adı")
    for deger in (ad, metin(aciklama)):
        if sum(ch.isdigit() for ch in deger) > 6:
            raise IsKuraliHatasi("IBAN veya hesap numarası yazmayın; ör. 'Ziraat' ya da "
                                 "'Garanti ticari' yeterli.")
    return {"ad": ad, "aciklama": metin(aciklama)}


def _ayni_ad(repo: Repo, ad: str, haric: str | None = None) -> None:
    for r in repo.read(schema.BANKALAR):
        if metin(r["ad"]).casefold() == ad.casefold() and str(r["banka_id"]) != haric:
            raise IsKuraliHatasi(f"'{ad}' adında bir banka zaten var.")


@kilitli
def banka_ekle(repo: Repo, kullanici: str, *, ad: str, aciklama: str = "") -> str:
    a = _alanlar(ad, aciklama)
    _ayni_ad(repo, a["ad"])
    bid = yeni_id("banka")
    p = YazmaPaketi()
    p.ekle(schema.BANKALAR, {"banka_id": bid, **a, "aktif": 1, "olusturma": iso_zaman()})
    p.ekle(schema.LOG, log_satiri(kullanici, "BANKA_EKLE", bid, a["ad"]))
    p.yaz(repo)
    return bid


@kilitli
def banka_guncelle(repo: Repo, kullanici: str, banka_id: str, *, ad: str, aciklama: str = "",
                   aktif: bool = True) -> None:
    r = repo.find(schema.BANKALAR, metin(banka_id))
    if r is None:
        raise IsKuraliHatasi("Banka bulunamadı.")
    a = _alanlar(ad, aciklama)
    _ayni_ad(repo, a["ad"], haric=str(r["banka_id"]))
    p = YazmaPaketi()
    p.guncelle(schema.BANKALAR, str(r["banka_id"]), {**a, "aktif": 1 if aktif else 0})
    p.ekle(schema.LOG, log_satiri(kullanici, "BANKA_GUNCELLE", str(r["banka_id"]),
                                  f"{a['ad']}{'' if aktif else ' (pasif)'}"))
    p.yaz(repo)
