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
from services import ayarlar
from services.ortak import (
    IsKuraliHatasi, YazmaPaketi, aktif_mi, islem_servisi, kilitli, log_satiri, metin, tamsayi,
    zorunlu,
)
from utils.para import tl, yuvarla
from utils.tarih import iso_zaman, tarih_coz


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
    silindi: bool = False  # ürünü ya da kendisi silinmiş (listelerde gösterilmez; geçmiş kayıtlarda ad için durur)

    @property
    def kritik(self) -> bool:
        return kritik_mi(self.stok, self.kritik_seviye)

    @property
    def etiket(self) -> str:
        """Seçim kutuları için: 'Ürün – Renk – Ebat (Stok: N)'."""
        parcalar = [self.urun_ad] + [p for p in (self.renk, self.ebat) if p]
        return f"{' – '.join(parcalar)} (Stok: {self.stok})"


SILINDI = -1   # urunler.aktif: 1 aktif, 0 pasif, -1 silindi (kayıt tabloda kalır)


def silindi_mi(deger) -> bool:
    return str(deger).strip() in ("-1", "-1.0")


def urunler(repo: Repo, *, sadece_aktif: bool = False, silinenler: bool = False) -> list[dict]:
    """Ürün kayıtları. Silinmiş ürünler (aktif = -1) yalnızca silinenler=True ile gelir."""
    kayitlar = [u for u in repo.read(schema.URUNLER) if silinenler or not silindi_mi(u["aktif"])]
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
            silindi=silindi_mi(u.get("aktif", 0)) or silindi_mi(v["aktif"]),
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
        raise IsKuraliHatasi("Ürün bulunamadı.")
    return v


# ---------------------------------------------------------------------------
# Ürün
# ---------------------------------------------------------------------------
@kilitli
def urun_ekle(repo: Repo, kullanici: str, *, ad: str, kategori: str = "",
              aciklama: str = "") -> str:
    ad = zorunlu(ad, "Ürün adı")
    if any(metin(u["ad"]).casefold() == ad.casefold() for u in urunler(repo)):
        raise IsKuraliHatasi(f"'{ad}' adında bir ürün zaten var.")
    urun_id = yeni_id("urun")
    p = YazmaPaketi()
    p.ekle(schema.URUNLER, {
        "urun_id": urun_id, "ad": ad, "kategori": metin(kategori),
        "aciklama": metin(aciklama), "aktif": 1, "olusturma": iso_zaman(),
    })
    p.ekle(schema.LOG, log_satiri(kullanici, "URUN_EKLE", urun_id, ad))
    p.yaz(repo)
    return urun_id


@kilitli
def urun_guncelle(repo: Repo, kullanici: str, urun_id: str, *, ad: str,
                  kategori: str = "", aciklama: str = "") -> None:
    _urun_bul(repo, urun_id)
    ad = zorunlu(ad, "Ürün adı")
    if any(metin(u["ad"]).casefold() == ad.casefold() and str(u["urun_id"]) != urun_id
           for u in urunler(repo)):
        raise IsKuraliHatasi(f"'{ad}' adında başka bir ürün var.")
    p = YazmaPaketi()
    p.guncelle(schema.URUNLER, urun_id,
               {"ad": ad, "kategori": metin(kategori), "aciklama": metin(aciklama)})
    p.ekle(schema.LOG, log_satiri(kullanici, "URUN_GUNCELLE", urun_id, ad))
    p.yaz(repo)


def urun_aktiflik(repo: Repo, kullanici: str, urun_id: str, aktif: bool) -> None:
    if silindi_mi(_urun_bul(repo, urun_id)["aktif"]):
        raise IsKuraliHatasi("Bu ürün silinmiş.")
    p = YazmaPaketi()
    p.guncelle(schema.URUNLER, urun_id, {"aktif": int(aktif)})
    eylem = "URUN_AKTIFLESTIR" if aktif else "URUN_PASIFLESTIR"
    p.ekle(schema.LOG, log_satiri(kullanici, eylem, urun_id))
    p.yaz(repo)


@kilitli
def urun_sil(repo: Repo, kullanici: str, urun_id: str) -> None:
    """Ürünü siler: tüm listelerden ve seçim kutularından kalkar. Kayıt silinmez (CLAUDE.md):
    ürünün aktif değeri -1, varyantlarının 0 olur; geçmiş satış/alış, fiş ve ekstrelerde
    ürün adı görünmeye devam eder."""
    u = _urun_bul(repo, urun_id)
    if silindi_mi(u["aktif"]):
        raise IsKuraliHatasi("Bu ürün zaten silinmiş.")
    p = YazmaPaketi()
    p.guncelle(schema.URUNLER, urun_id, {"aktif": SILINDI})
    for v in repo.read(schema.VARYANTLAR):
        if str(v["urun_id"]) == metin(urun_id) and aktif_mi(v["aktif"]):
            p.guncelle(schema.VARYANTLAR, str(v["varyant_id"]), {"aktif": 0})
    p.ekle(schema.LOG, log_satiri(kullanici, "URUN_SIL", urun_id, metin(u["ad"])))
    p.yaz(repo)


# ---------------------------------------------------------------------------
# Tek adımda ürün (ekranda varyant kavramı yok: her renk/ebat ayrı bir üründür)
# ---------------------------------------------------------------------------
def _ayni_urun_var_mi(repo: Repo, ad: str, renk: str, ebat: str, haric: str | None = None) -> bool:
    """Silinmemiş kayıtlarda ad + renk + ebat üçü birden aynı olan başka ürün var mı?"""
    anahtar = (ad.casefold(), renk.casefold(), ebat.casefold())
    return any(
        (v.urun_ad.casefold(), v.renk.casefold(), v.ebat.casefold()) == anahtar
        and v.varyant_id != haric
        for v in varyant_listesi(repo) if not v.silindi)


def _urun_etiketi(ad: str, renk: str, ebat: str) -> str:
    return " – ".join(p for p in (ad, renk, ebat) if p)


@kilitli
def urun_ekle_tam(repo: Repo, kullanici: str, *, ad: str, kategori: str = "",
                  aciklama: str = "", renk: str = "", ebat: str = "", alis_fiyat=0,
                  satis_fiyat=0, kritik_seviye=0, acilis_stogu=0) -> str:
    """Ürünü renk, ebat, fiyatlar ve açılış stoğuyla TEK atomik yazımda açar; satışa hazırdır.

    Aynı adla farklı renk/ebatta ürün açılabilir; ad + renk + ebat üçü aynıysa engellenir.
    Dönüş: satış/alışta kullanılan kimlik (varyant_id)."""
    ad = zorunlu(ad, "Ürün adı")
    renk, ebat = metin(renk), metin(ebat)
    alis = _fiyat(alis_fiyat, "Alış fiyatı")
    satis = _fiyat(satis_fiyat, "Satış fiyatı")
    kritik = tamsayi(kritik_seviye, "Kritik seviye", en_az=0)
    acilis = tamsayi(acilis_stogu, "Açılış stoğu", en_az=0)
    if _ayni_urun_var_mi(repo, ad, renk, ebat):
        raise IsKuraliHatasi(f"'{_urun_etiketi(ad, renk, ebat)}' zaten kayıtlı. "
                             "Farklı renk veya ebat yazın ya da mevcut ürünü düzenleyin.")
    zaman = iso_zaman()
    urun_id, varyant_id = yeni_id("urun"), yeni_id("varyant")
    p = YazmaPaketi()
    p.ekle(schema.URUNLER, {
        "urun_id": urun_id, "ad": ad, "kategori": metin(kategori),
        "aciklama": metin(aciklama), "aktif": 1, "olusturma": zaman,
    })
    p.ekle(schema.VARYANTLAR, {
        "varyant_id": varyant_id, "urun_id": urun_id, "renk": renk, "ebat": ebat,
        "alis_fiyat": alis, "satis_fiyat": satis, "kritik_seviye": kritik, "aktif": 1,
    })
    p.ekle(schema.LOG, log_satiri(kullanici, "URUN_EKLE", varyant_id,
                                  _urun_etiketi(ad, renk, ebat)))
    if acilis:  # açılış stoğu aynı atomik yazımda sayım kaydıyla girilir
        _sayim_kayitlari(p, kullanici, varyant_id=varyant_id, mevcut=0, sayilan=acilis,
                         aciklama="Açılış stoğu", islem_id=yeni_id("STOK_DUZELTME"))
    p.yaz(repo)
    return varyant_id


@kilitli
def urun_duzenle(repo: Repo, kullanici: str, varyant_id: str, *, ad: str, kategori: str = "",
                 aciklama: str = "", renk: str = "", ebat: str = "", alis_fiyat=0,
                 satis_fiyat=0, kritik_seviye=0) -> None:
    """Ürünün adını, kategorisini, renk/ebadını, fiyatlarını ve kritik seviyesini günceller.
    (Eski kayıtlarda aynı ürün kaydına bağlı başka renkler varsa ad/kategori onlarda da değişir.)"""
    v = _varyant_bul(repo, varyant_id)
    if silindi_mi(v["aktif"]) or silindi_mi(_urun_bul(repo, str(v["urun_id"]))["aktif"]):
        raise IsKuraliHatasi("Bu ürün silinmiş; düzenlenemez.")
    ad = zorunlu(ad, "Ürün adı")
    renk, ebat = metin(renk), metin(ebat)
    alis = _fiyat(alis_fiyat, "Alış fiyatı")
    satis = _fiyat(satis_fiyat, "Satış fiyatı")
    kritik = tamsayi(kritik_seviye, "Kritik seviye", en_az=0)
    if _ayni_urun_var_mi(repo, ad, renk, ebat, haric=varyant_id):
        raise IsKuraliHatasi(f"'{_urun_etiketi(ad, renk, ebat)}' adında başka bir ürün var.")
    p = YazmaPaketi()
    p.guncelle(schema.URUNLER, str(v["urun_id"]),
               {"ad": ad, "kategori": metin(kategori), "aciklama": metin(aciklama)})
    p.guncelle(schema.VARYANTLAR, varyant_id, {
        "renk": renk, "ebat": ebat, "alis_fiyat": alis, "satis_fiyat": satis,
        "kritik_seviye": kritik})
    p.ekle(schema.LOG, log_satiri(
        kullanici, "URUN_GUNCELLE", varyant_id,
        f"{_urun_etiketi(ad, renk, ebat)} · alış {tl(v['alis_fiyat'])} → {tl(alis)}, "
        f"satış {tl(v['satis_fiyat'])} → {tl(satis)}"))
    p.yaz(repo)


@kilitli
def kalem_aktiflik(repo: Repo, kullanici: str, varyant_id: str, aktif: bool) -> None:
    """Ürünü pasifleştirir/aktifleştirir (satış listelerinde görünmez; kayıt silinmez)."""
    v = _varyant_bul(repo, varyant_id)
    u = _urun_bul(repo, str(v["urun_id"]))
    if silindi_mi(v["aktif"]) or silindi_mi(u["aktif"]):
        raise IsKuraliHatasi("Silinen ürün aktifleştirilemez.")
    p = YazmaPaketi()
    p.guncelle(schema.VARYANTLAR, varyant_id, {"aktif": int(aktif)})
    if aktif and not aktif_mi(u["aktif"]):  # eski usulle pasifleştirilmiş ürün kaydı
        p.guncelle(schema.URUNLER, str(v["urun_id"]), {"aktif": 1})
    p.ekle(schema.LOG, log_satiri(
        kullanici, "URUN_AKTIFLESTIR" if aktif else "URUN_PASIFLESTIR", varyant_id,
        _urun_etiketi(metin(u["ad"]), metin(v["renk"]), metin(v["ebat"]))))
    p.yaz(repo)


@kilitli
def kalem_sil(repo: Repo, kullanici: str, varyant_id: str) -> None:
    """Ürünü (bu renk/ebadı) siler: listelerden ve seçim kutularından kalkar. Kayıt silinmez:
    aktif = -1 yazılır; aynı ürün kaydında silinmemiş başka renk kalmadıysa ürün kaydı da
    -1 olur. Geçmiş satış/alış, fiş ve ekstrelerde adı görünmeye devam eder."""
    v = _varyant_bul(repo, varyant_id)
    uid = str(v["urun_id"])
    u = _urun_bul(repo, uid)
    if silindi_mi(v["aktif"]) or silindi_mi(u["aktif"]):
        raise IsKuraliHatasi("Bu ürün zaten silinmiş.")
    p = YazmaPaketi()
    p.guncelle(schema.VARYANTLAR, varyant_id, {"aktif": SILINDI})
    kalan = [x for x in repo.read(schema.VARYANTLAR)
             if str(x["urun_id"]) == uid and str(x["varyant_id"]) != varyant_id
             and not silindi_mi(x["aktif"])]
    if not kalan:
        p.guncelle(schema.URUNLER, uid, {"aktif": SILINDI})
    p.ekle(schema.LOG, log_satiri(
        kullanici, "URUN_SIL", varyant_id,
        _urun_etiketi(metin(u["ad"]), metin(v["renk"]), metin(v["ebat"]))))
    p.yaz(repo)


# ---------------------------------------------------------------------------
# Varyant
# ---------------------------------------------------------------------------
@kilitli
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
    p = YazmaPaketi()
    p.ekle(schema.VARYANTLAR, {
        "varyant_id": varyant_id, "urun_id": urun_id, "renk": renk, "ebat": ebat,
        "alis_fiyat": alis, "satis_fiyat": satis, "kritik_seviye": kritik, "aktif": 1,
    })
    p.ekle(schema.LOG, log_satiri(
        kullanici, "VARYANT_EKLE", varyant_id,
        f"{urun['ad']} {renk} {ebat}".strip()))
    if acilis:  # açılış stoğu aynı atomik yazımda sayım kaydıyla girilir
        _sayim_kayitlari(p, kullanici, varyant_id=varyant_id, mevcut=0, sayilan=acilis,
                         aciklama="Açılış stoğu", islem_id=yeni_id("STOK_DUZELTME"))
    p.yaz(repo)
    return varyant_id


@kilitli
def varyant_fiyat_guncelle(repo: Repo, kullanici: str, varyant_id: str, *,
                           alis_fiyat, satis_fiyat, kritik_seviye=None) -> None:
    v = _varyant_bul(repo, varyant_id)
    degisiklik = {
        "alis_fiyat": _fiyat(alis_fiyat, "Alış fiyatı"),
        "satis_fiyat": _fiyat(satis_fiyat, "Satış fiyatı"),
    }
    if kritik_seviye is not None:
        degisiklik["kritik_seviye"] = tamsayi(kritik_seviye, "Kritik seviye", en_az=0)
    detay = (f"alış {tl(v['alis_fiyat'])} → {tl(degisiklik['alis_fiyat'])}, "
             f"satış {tl(v['satis_fiyat'])} → {tl(degisiklik['satis_fiyat'])}")
    p = YazmaPaketi()
    p.guncelle(schema.VARYANTLAR, varyant_id, degisiklik)
    p.ekle(schema.LOG, log_satiri(kullanici, "FIYAT_GUNCELLE", varyant_id, detay))
    p.yaz(repo)


def varyant_aktiflik(repo: Repo, kullanici: str, varyant_id: str, aktif: bool) -> None:
    _varyant_bul(repo, varyant_id)
    p = YazmaPaketi()
    p.guncelle(schema.VARYANTLAR, varyant_id, {"aktif": int(aktif)})
    eylem = "VARYANT_AKTIFLESTIR" if aktif else "VARYANT_PASIFLESTIR"
    p.ekle(schema.LOG, log_satiri(kullanici, eylem, varyant_id))
    p.yaz(repo)


# ---------------------------------------------------------------------------
# Sayım düzeltme
# ---------------------------------------------------------------------------
@islem_servisi("STOK_DUZELTME")
def sayim_duzelt(repo: Repo, kullanici: str, *, varyant_id: str, sayilan,
                 aciklama: str, islem_id: str) -> str:
    """Sayılan adede göre fark kadar stok hareketi yazar. İşlem kimliğini döner.

    `islemler` sekmesine STOK_DUZELTME kaydı da açılır (iptal edilebilsin diye).
    """
    aciklama = metin(aciklama)
    _varyant_bul(repo, varyant_id)
    sayilan = tamsayi(sayilan, "Sayılan adet", en_az=0)
    mevcut = stok_adedi(repo, varyant_id)
    fark = sayilan - mevcut
    if fark == 0:
        raise IsKuraliHatasi(f"Fark yok: sistemdeki stok zaten {mevcut}.")

    p = YazmaPaketi()
    _sayim_kayitlari(p, kullanici, varyant_id=varyant_id, mevcut=mevcut, sayilan=sayilan,
                     aciklama=aciklama, islem_id=islem_id)
    p.yaz(repo)
    return islem_id


def _sayim_kayitlari(p: YazmaPaketi, kullanici: str, *, varyant_id: str, mevcut: int,
                     sayilan: int, aciklama: str, islem_id: str) -> None:
    fark = sayilan - mevcut
    zaman = iso_zaman()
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
    p.ekle(schema.ISLEMLER, islem)
    p.ekle(schema.STOK_HAREKETLERI, hareket)
    p.ekle(schema.LOG, log_satiri(
        kullanici, "STOK_DUZELTME", islem_id,
        f"{varyant_id}: {mevcut} → {sayilan} (fark {fark:+d})"))



# ---------------------------------------------------------------------------
# Depo giriş / çıkış (montajda kullanım, fire, hazır ürün girişi)
# ---------------------------------------------------------------------------
CIKIS_SEBEPLERI = ("Montajda kullanıldı", "Fire / hasarlı", "Numune / hediye", "Diğer")
GIRIS_SEBEPLERI = ("Montajdan çıktı (hazır ürün)", "Diğer")


STOK_DEVRI_SEBEBI = "Devir (programdan önceki stok)"


def _depo_hareketi(repo: Repo, kullanici: str, *, tip: str, sebep: str, satirlar,
                   aciklama: str, islem_id: str, fiyat_guncelle: bool = False) -> str:
    cikis = tip == "DEPO_CIKIS"
    sebep = zorunlu(sebep, "Sebep")
    vmap = {v.varyant_id: v for v in varyant_listesi(repo)}
    toplu: dict[str, int] = {}
    fiyatlar: dict[str, Decimal] = {}   # yalnızca fiyat_guncelle: varyantın yeni alış fiyatı
    for i, s in enumerate(satirlar or [], start=1):
        vid = metin(s.get("varyant_id"))
        if vid not in vmap:
            raise IsKuraliHatasi(f"{i}. satır: ürün bulunamadı.")
        toplu[vid] = toplu.get(vid, 0) + tamsayi(s.get("adet"), f"{i}. satır adedi", en_az=1)
        if fiyat_guncelle and metin(s.get("birim_fiyat")):
            fiyat = _fiyat(s.get("birim_fiyat"), f"{i}. satır alış fiyatı")
            if fiyat > 0:
                fiyatlar[vid] = fiyat
    if not toplu:
        raise IsKuraliHatasi("En az bir ürün ve adet girin.")
    if cikis:
        if not ayarlar.oku(repo).eksi_stok_izni:
            yetmeyen = [f"{vmap[v].etiket}: çıkış {a}" for v, a in toplu.items()
                        if a > vmap[v].stok]
            if yetmeyen:
                raise IsKuraliHatasi("Stok yetmiyor — " + "; ".join(yetmeyen)
                                     + ". Sayım yanlışsa önce Sayım sekmesinden düzeltin.")
    zaman = iso_zaman()
    deger = yuvarla(sum((fiyatlar.get(v, vmap[v].alis_fiyat) * a for v, a in toplu.items()),
                        Decimal(0)))
    aciklama = metin(aciklama)
    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": zaman, "tip": tip, "cari_id": "",
        "ara_toplam": deger, "indirim": 0, "toplam": deger, "pesinat": 0,
        "odeme_hesabi": "YOK", "aciklama": f"{sebep}" + (f": {aciklama}" if aciklama else ""),
        "kullanici": kullanici, "iptal": 0,
    })
    for vid, adet in toplu.items():
        p.ekle(schema.STOK_HAREKETLERI, {
            "hareket_id": yeni_id("stok_hareket"), "tarih": zaman, "varyant_id": vid,
            "miktar": -adet if cikis else adet, "islem_id": islem_id, "tip": tip,
        })
    for vid, fiyat in fiyatlar.items():
        if fiyat != vmap[vid].alis_fiyat:
            p.guncelle(schema.VARYANTLAR, vid, {"alis_fiyat": fiyat})
    p.ekle(schema.LOG, log_satiri(
        kullanici, tip, islem_id,
        f"{sebep}: " + ", ".join(f"{vmap[v].urun_ad} {vmap[v].renk} {vmap[v].ebat}".strip()
                                 + f" {'-' if cikis else '+'}{a}" for v, a in toplu.items())))
    p.yaz(repo)
    return islem_id


@islem_servisi("DEPO_CIKIS")
def depodan_cikis(repo: Repo, kullanici: str, *, sebep: str, satirlar, aciklama: str = "",
                  islem_id: str) -> str:
    """Malzeme/ürün depodan çıktı (montajda kullanıldı, fire…): stok − adet.
    Kasa/cari etkisi yok. Stok yetmezse engellenir (eksi stok izni açık değilse)."""
    return _depo_hareketi(repo, kullanici, tip="DEPO_CIKIS", sebep=sebep, satirlar=satirlar,
                          aciklama=aciklama, islem_id=islem_id)


@islem_servisi("DEPO_GIRIS")
def depoya_giris(repo: Repo, kullanici: str, *, sebep: str, satirlar, aciklama: str = "",
                 islem_id: str) -> str:
    """Depoya alış dışı giriş (montajdan çıkan hazır ürün…): stok + adet."""
    return _depo_hareketi(repo, kullanici, tip="DEPO_GIRIS", sebep=sebep, satirlar=satirlar,
                          aciklama=aciklama, islem_id=islem_id)


@islem_servisi("DEPO_GIRIS")
def stok_devri(repo: Repo, kullanici: str, *, satirlar, aciklama: str = "",
               islem_id: str) -> str:
    """Programdan önce depoda olan ürünler: stok + adet (kasa/cari yok, raporlara girmez).
    Satırda birim_fiyat (> 0) verilirse varyantın alış fiyatı da o fiyata güncellenir."""
    return _depo_hareketi(repo, kullanici, tip="DEPO_GIRIS", sebep=STOK_DEVRI_SEBEBI,
                          satirlar=satirlar, aciklama=aciklama, islem_id=islem_id,
                          fiyat_guncelle=True)


# ---------------------------------------------------------------------------
# Toplu sayım
# ---------------------------------------------------------------------------
@islem_servisi("STOK_DUZELTME")
def toplu_sayim(repo: Repo, kullanici: str, *, sayimlar: dict, aciklama: str,
                islem_id: str) -> list[tuple[str, int, int]]:
    """Birden çok ürünün sayılan adedi tek kayıtta. {varyant_id: sayılan}.
    Yalnızca farkı olanlar için hareket yazılır. [(varyant_id, eski, yeni)] döner."""
    aciklama = metin(aciklama)
    mevcut = stok_adetleri(repo)
    vmap = {str(v["varyant_id"]) for v in repo.read(schema.VARYANTLAR)}
    degisen = []
    for vid, sayilan in (sayimlar or {}).items():
        vid = metin(vid)
        if vid not in vmap:
            raise IsKuraliHatasi("Sayımdaki bir ürün bulunamadı.")
        yeni = tamsayi(sayilan, "Sayılan adet", en_az=0)
        eski = mevcut.get(vid, 0)
        if yeni != eski:
            degisen.append((vid, eski, yeni))
    if not degisen:
        raise IsKuraliHatasi("Değişen sayım yok: girilen adetler sistemdekiyle aynı.")
    zaman = iso_zaman()
    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": zaman, "tip": "STOK_DUZELTME",
        "ara_toplam": 0, "indirim": 0, "toplam": 0, "pesinat": 0, "odeme_hesabi": "YOK",
        "aciklama": aciklama, "kullanici": kullanici, "iptal": 0,
    })
    for vid, eski, yeni in degisen:
        p.ekle(schema.STOK_HAREKETLERI, {
            "hareket_id": yeni_id("stok_hareket"), "tarih": zaman, "varyant_id": vid,
            "miktar": yeni - eski, "islem_id": islem_id, "tip": "STOK_DUZELTME",
        })
    p.ekle(schema.LOG, log_satiri(kullanici, "STOK_DUZELTME", islem_id,
                                  f"Toplu sayım: {len(degisen)} üründe fark"))
    p.yaz(repo)
    return degisen


# ---------------------------------------------------------------------------
# Hareket geçmişi
# ---------------------------------------------------------------------------
HAREKET_AD = {
    "ALIS": "Alış (girdi)", "SATIS": "Satış (çıktı)", "STOK_DUZELTME": "Sayım düzeltme",
    "IPTAL": "İptal (geri alındı)", "DEPO_CIKIS": "Depodan çıkış", "DEPO_GIRIS": "Depoya giriş",
}


@dataclass
class StokHareketi:
    tarih: str
    hareket: str
    miktar: int
    kalan: int
    aciklama: str
    islem_id: str


def hareket_gecmisi(repo: Repo, varyant_id: str, *, iptaller: bool = True) -> list[StokHareketi]:
    """Bir ürünün tüm stok hareketleri, en yeni önce; her satırda hareketten sonraki stok.

    iptaller=False: iptal edilen işlemlerin asıl ve ters (IPTAL) hareketleri gösterilmez.
    İkisi birbirini sıfırladığı için 'kalan' değerleri değişmez.
    """
    islemler = {str(i["islem_id"]): i for i in repo.read(schema.ISLEMLER)}
    cari_ad = {str(c["cari_id"]): metin(c["ad"]) for c in repo.read(schema.CARILER)}

    def _gizli(h) -> bool:
        return (not iptaller
                and aktif_mi(islemler.get(str(h["islem_id"]), {}).get("iptal", 0)))

    hareketler = sorted((h for h in repo.read(schema.STOK_HAREKETLERI)
                         if str(h["varyant_id"]) == metin(varyant_id) and not _gizli(h)),
                        key=lambda h: str(h["tarih"]))  # aynı saniye: yazım sırası (kararlı)
    sonuc, kalan = [], 0
    for h in hareketler:
        miktar = tamsayi(h["miktar"], "miktar")
        kalan += miktar
        i = islemler.get(str(h["islem_id"]), {})
        parca = [cari_ad.get(str(i.get("cari_id")), "") if metin(i.get("cari_id")) else "",
                 metin(i.get("aciklama"))]
        sonuc.append(StokHareketi(
            tarih=str(h["tarih"]), hareket=HAREKET_AD.get(metin(h["tip"]), metin(h["tip"])),
            miktar=miktar, kalan=kalan, aciklama=" · ".join(x for x in parca if x),
            islem_id=str(h["islem_id"])))
    sonuc.reverse()
    return sonuc


# ---------------------------------------------------------------------------
# Stok ekstresi: dönem başı, giriş, çıkış, dönem sonu (ürün bazında)
# ---------------------------------------------------------------------------
@dataclass
class StokEkstreSatiri:
    varyant_id: str
    urun: str            # "Ürün – Renk – Ebat"
    devreden: int        # dönem başındaki stok
    alis: int            # dönemde alışla giren
    satis: int           # dönemde satışla çıkan (pozitif sayı)
    diger: int           # dönemdeki diğer hareketler (devir, açılış stoğu, sayım, depo; ±)
    kalan: int           # dönem sonu stok
    alis_fiyat: Decimal
    aktif: bool

    @property
    def deger(self) -> Decimal:
        """Dönem sonu stoğun alış fiyatıyla değeri (eksi stok 0 sayılır)."""
        return yuvarla(Decimal(max(self.kalan, 0)) * self.alis_fiyat)


def stok_ekstresi(repo: Repo, baslangic=None, bitis=None) -> list[StokEkstreSatiri]:
    """Silinmemiş her ürün için dönem başı / alış / satış / diğer / dönem sonu stok.

    İptal edilen işlemlerin asıl ve ters (IPTAL) hareketleri sayılmaz (birbirini sıfırlar).
    Tarih verilmezse tüm geçmiş (devreden 0).
    """
    if baslangic and bitis and baslangic > bitis:
        raise IsKuraliHatasi("Başlangıç tarihi bitiş tarihinden sonra olamaz.")
    islemler = {str(i["islem_id"]): i for i in repo.read(schema.ISLEMLER)}
    kalemler = {v.varyant_id: v for v in varyant_listesi(repo) if not v.silindi}
    toplam: dict[str, dict[str, int]] = defaultdict(
        lambda: {"devreden": 0, "alis": 0, "satis": 0, "diger": 0})
    for h in repo.read(schema.STOK_HAREKETLERI):
        vid = str(h["varyant_id"])
        if vid not in kalemler:
            continue
        i = islemler.get(str(h["islem_id"]), {})
        if aktif_mi(i.get("iptal", 0)):
            continue
        gun = tarih_coz(h["tarih"])
        if bitis and gun and gun > bitis:
            continue
        miktar = tamsayi(h["miktar"], "miktar")
        t = toplam[vid]
        if baslangic and gun and gun < baslangic:
            t["devreden"] += miktar
        elif metin(i.get("tip")) == "ALIS":
            t["alis"] += miktar
        elif metin(i.get("tip")) == "SATIS":
            t["satis"] -= miktar
        else:
            t["diger"] += miktar
    sonuc = []
    for vid, v in kalemler.items():
        t = toplam[vid]
        sonuc.append(StokEkstreSatiri(
            varyant_id=vid, urun=" – ".join([v.urun_ad] + [x for x in (v.renk, v.ebat) if x]),
            devreden=t["devreden"], alis=t["alis"], satis=t["satis"], diger=t["diger"],
            kalan=t["devreden"] + t["alis"] - t["satis"] + t["diger"],
            alis_fiyat=v.alis_fiyat, aktif=v.aktif))
    sonuc.sort(key=lambda r: (not r.aktif, r.urun.casefold()))
    return sonuc
