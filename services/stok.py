"""Ürün, varyant (renk/ebat), stok hesaplama ve sayım düzeltme.

Stok adedi SAKLANMAZ: stok_hareketleri.miktar toplamından hesaplanır.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services.ortak import (
    IsKuraliHatasi, aktif_mi, log_satiri, metin, tamsayi, zorunlu,
)
from utils.para import tl, yuvarla
from utils.tarih import iso_zaman


# ---------------------------------------------------------------------------
# Okuma / hesaplama
# ---------------------------------------------------------------------------
def stok_adetleri(repo: Repo) -> dict[str, int]:
    """varyant_id -> mevcut stok (hareketlerin toplamı)."""
    toplam: dict[str, int] = defaultdict(int)
    for h in repo.read(schema.STOK_HAREKETLERI):
        toplam[str(h["varyant_id"])] += tamsayi(h["miktar"], "miktar")
    return dict(toplam)


def stok_adedi(repo: Repo, varyant_id: str) -> int:
    return stok_adetleri(repo).get(varyant_id, 0)


def kritik_mi(stok: int, kritik_seviye) -> bool:
    """Kritik seviye tanımlıysa (>0) ve stok bu seviyede veya altındaysa True."""
    seviye = tamsayi(kritik_seviye, "kritik seviye")
    return seviye > 0 and stok <= seviye


@dataclass
class VaryantSatiri:
    varyant_id: str
    urun_id: str
    urun_ad: str
    kategori: str
    renk: str
    ebat: str
    alis_fiyat: Decimal
    satis_fiyat: Decimal
    kritik_seviye: int
    stok: int
    aktif: bool  # varyant ve ürün birlikte aktif mi

    @property
    def kritik(self) -> bool:
        return kritik_mi(self.stok, self.kritik_seviye)

    @property
    def etiket(self) -> str:
        """Seçim kutuları için: 'Ürün – Renk – Ebat (Stok: N)'."""
        parcalar = [self.urun_ad] + [p for p in (self.renk, self.ebat) if p]
        return f"{' – '.join(parcalar)} (Stok: {self.stok})"


def urunler(repo: Repo, *, sadece_aktif: bool = False) -> list[dict]:
    kayitlar = repo.read(schema.URUNLER)
    if sadece_aktif:
        kayitlar = [u for u in kayitlar if aktif_mi(u["aktif"])]
    return sorted(kayitlar, key=lambda u: metin(u["ad"]).casefold())


def varyant_listesi(repo: Repo, *, sadece_aktif: bool = False) -> list[VaryantSatiri]:
    """Varyantları ürün bilgisi ve hesaplanmış stokla birlikte döner."""
    urun_map = {str(u["urun_id"]): u for u in repo.read(schema.URUNLER)}
    stoklar = stok_adetleri(repo)
    sonuc = []
    for v in repo.read(schema.VARYANTLAR):
        u = urun_map.get(str(v["urun_id"]), {})
        satir = VaryantSatiri(
            varyant_id=str(v["varyant_id"]),
            urun_id=str(v["urun_id"]),
            urun_ad=metin(u.get("ad")) or "(ürün bulunamadı)",
            kategori=metin(u.get("kategori")),
            renk=metin(v["renk"]),
            ebat=metin(v["ebat"]),
            alis_fiyat=yuvarla(v["alis_fiyat"]),
            satis_fiyat=yuvarla(v["satis_fiyat"]),
            kritik_seviye=tamsayi(v["kritik_seviye"], "kritik seviye"),
            stok=stoklar.get(str(v["varyant_id"]), 0),
            aktif=aktif_mi(v["aktif"]) and aktif_mi(u.get("aktif", 0)),
        )
        if satir.aktif or not sadece_aktif:
            sonuc.append(satir)
    sonuc.sort(key=lambda s: (s.urun_ad.casefold(), s.renk.casefold(), s.ebat.casefold()))
    return sonuc


def kritik_varyantlar(repo: Repo) -> list[VaryantSatiri]:
    return [v for v in varyant_listesi(repo, sadece_aktif=True) if v.kritik]


# ---------------------------------------------------------------------------
# Doğrulama yardımcıları
# ---------------------------------------------------------------------------
def _fiyat(deger, alan: str) -> Decimal:
    try:
        d = yuvarla(deger)
    except ValueError:
        raise IsKuraliHatasi(f"{alan} geçersiz.") from None
    if d < 0:
        raise IsKuraliHatasi(f"{alan} negatif olamaz.")
    return d


def _urun_bul(repo: Repo, urun_id: str) -> dict:
    u = repo.find(schema.URUNLER, urun_id)
    if u is None:
        raise IsKuraliHatasi("Ürün bulunamadı.")
    return u


def _varyant_bul(repo: Repo, varyant_id: str) -> dict:
    v = repo.find(schema.VARYANTLAR, varyant_id)
    if v is None:
        raise IsKuraliHatasi("Varyant bulunamadı.")
    return v


# ---------------------------------------------------------------------------
# Ürün
# ---------------------------------------------------------------------------
def urun_ekle(repo: Repo, kullanici: str, *, ad: str, kategori: str = "",
              aciklama: str = "") -> str:
    ad = zorunlu(ad, "Ürün adı")
    if any(metin(u["ad"]).casefold() == ad.casefold() for u in repo.read(schema.URUNLER)):
        raise IsKuraliHatasi(f"'{ad}' adında bir ürün zaten var.")
    urun_id = yeni_id("urun")
    repo.append_rows(schema.URUNLER, [{
        "urun_id": urun_id, "ad": ad, "kategori": metin(kategori),
        "aciklama": metin(aciklama), "aktif": 1, "olusturma": iso_zaman(),
    }])
    repo.append_rows(schema.LOG, [log_satiri(kullanici, "URUN_EKLE", urun_id, ad)])
    return urun_id


def urun_guncelle(repo: Repo, kullanici: str, urun_id: str, *, ad: str,
                  kategori: str = "", aciklama: str = "") -> None:
    _urun_bul(repo, urun_id)
    ad = zorunlu(ad, "Ürün adı")
    if any(metin(u["ad"]).casefold() == ad.casefold() and str(u["urun_id"]) != urun_id
           for u in repo.read(schema.URUNLER)):
        raise IsKuraliHatasi(f"'{ad}' adında başka bir ürün var.")
    repo.update(schema.URUNLER, urun_id,
                {"ad": ad, "kategori": metin(kategori), "aciklama": metin(aciklama)})
    repo.append_rows(schema.LOG, [log_satiri(kullanici, "URUN_GUNCELLE", urun_id, ad)])


def urun_aktiflik(repo: Repo, kullanici: str, urun_id: str, aktif: bool) -> None:
    _urun_bul(repo, urun_id)
    repo.update(schema.URUNLER, urun_id, {"aktif": int(aktif)})
    eylem = "URUN_AKTIFLESTIR" if aktif else "URUN_PASIFLESTIR"
    repo.append_rows(schema.LOG, [log_satiri(kullanici, eylem, urun_id)])


# ---------------------------------------------------------------------------
# Varyant
# ---------------------------------------------------------------------------
def varyant_ekle(repo: Repo, kullanici: str, *, urun_id: str, renk: str = "",
                 ebat: str = "", alis_fiyat=0, satis_fiyat=0, kritik_seviye=0,
                 acilis_stogu=0) -> str:
    """Yeni renk/ebat varyantı. `acilis_stogu` > 0 ise sayım kaydıyla stoğa girilir."""
    urun = _urun_bul(repo, urun_id)
    if not aktif_mi(urun["aktif"]):
        raise IsKuraliHatasi("Pasif ürüne varyant eklenemez.")
    renk, ebat = metin(renk), metin(ebat)
    alis = _fiyat(alis_fiyat, "Alış fiyatı")
    satis = _fiyat(satis_fiyat, "Satış fiyatı")
    kritik = tamsayi(kritik_seviye, "Kritik seviye", en_az=0)
    acilis = tamsayi(acilis_stogu, "Açılış stoğu", en_az=0)
    for v in repo.read(schema.VARYANTLAR):
        if (str(v["urun_id"]) == urun_id
                and metin(v["renk"]).casefold() == renk.casefold()
                and metin(v["ebat"]).casefold() == ebat.casefold()):
            raise IsKuraliHatasi("Bu ürün için aynı renk ve ebatta bir varyant zaten var.")

    varyant_id = yeni_id("varyant")
    repo.append_rows(schema.VARYANTLAR, [{
        "varyant_id": varyant_id, "urun_id": urun_id, "renk": renk, "ebat": ebat,
        "alis_fiyat": alis, "satis_fiyat": satis, "kritik_seviye": kritik, "aktif": 1,
    }])
    repo.append_rows(schema.LOG, [log_satiri(
        kullanici, "VARYANT_EKLE", varyant_id,
        f"{urun['ad']} {renk} {ebat}".strip())])
    if acilis:
        sayim_duzelt(repo, kullanici, varyant_id=varyant_id, sayilan=acilis,
                     aciklama="Açılış stoğu")
    return varyant_id


def varyant_fiyat_guncelle(repo: Repo, kullanici: str, varyant_id: str, *,
                           alis_fiyat, satis_fiyat, kritik_seviye=None) -> None:
    v = _varyant_bul(repo, varyant_id)
    degisiklik = {
        "alis_fiyat": _fiyat(alis_fiyat, "Alış fiyatı"),
        "satis_fiyat": _fiyat(satis_fiyat, "Satış fiyatı"),
    }
    if kritik_seviye is not None:
        degisiklik["kritik_seviye"] = tamsayi(kritik_seviye, "Kritik seviye", en_az=0)
    repo.update(schema.VARYANTLAR, varyant_id, degisiklik)
    detay = (f"alış {tl(v['alis_fiyat'])} → {tl(degisiklik['alis_fiyat'])}, "
             f"satış {tl(v['satis_fiyat'])} → {tl(degisiklik['satis_fiyat'])}")
    repo.append_rows(schema.LOG, [log_satiri(kullanici, "FIYAT_GUNCELLE", varyant_id, detay)])


def varyant_aktiflik(repo: Repo, kullanici: str, varyant_id: str, aktif: bool) -> None:
    _varyant_bul(repo, varyant_id)
    repo.update(schema.VARYANTLAR, varyant_id, {"aktif": int(aktif)})
    eylem = "VARYANT_AKTIFLESTIR" if aktif else "VARYANT_PASIFLESTIR"
    repo.append_rows(schema.LOG, [log_satiri(kullanici, eylem, varyant_id)])


# ---------------------------------------------------------------------------
# Sayım düzeltme
# ---------------------------------------------------------------------------
def sayim_duzelt(repo: Repo, kullanici: str, *, varyant_id: str, sayilan,
                 aciklama: str) -> str:
    """Sayılan adede göre fark kadar stok hareketi yazar. İşlem kimliğini döner.

    `islemler` sekmesine STOK_DUZELTME kaydı da açılır (iptal edilebilsin diye).
    """
    aciklama = zorunlu(aciklama, "Açıklama")
    _varyant_bul(repo, varyant_id)
    sayilan = tamsayi(sayilan, "Sayılan adet", en_az=0)
    mevcut = stok_adedi(repo, varyant_id)
    fark = sayilan - mevcut
    if fark == 0:
        raise IsKuraliHatasi(f"Fark yok: sistemdeki stok zaten {mevcut}.")

    zaman = iso_zaman()
    islem_id = yeni_id("STOK_DUZELTME")
    islem = {
        "islem_id": islem_id, "tarih": zaman, "tip": "STOK_DUZELTME",
        "ara_toplam": 0, "indirim": 0, "toplam": 0, "pesinat": 0,
        "odeme_hesabi": "YOK", "aciklama": aciklama, "kullanici": kullanici,
        "iptal": 0,
    }
    hareket = {
        "hareket_id": yeni_id("stok_hareket"), "tarih": zaman,
        "varyant_id": varyant_id, "miktar": fark, "islem_id": islem_id,
        "tip": "STOK_DUZELTME",
    }
    repo.append_rows(schema.ISLEMLER, [islem])
    repo.append_rows(schema.STOK_HAREKETLERI, [hareket])
    repo.append_rows(schema.LOG, [log_satiri(
        kullanici, "STOK_DUZELTME", islem_id,
        f"{varyant_id}: {mevcut} → {sayilan} (fark {fark:+d})")])
    return islem_id

