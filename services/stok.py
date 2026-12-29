"""Ürün, varyant (renk/ebat), stok hesaplama ve sayım düzeltme.

Stok adedi SAKLANMAZ: stok_hareketleri.miktar toplamından hesaplanır.
"""
from __future__ import annotations

import re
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


def _renkleri_coz(renkler) -> list[tuple[str, int]]:
    """[(renk, adet), …] satırlarını doğrular; tamamen boş satır atlanır."""
    kalemler, gorulen = [], set()
    for r, adet in renkler:
        r = metin(r)
        if not r and not tamsayi(adet or 0, "Adet", en_az=0):
            continue
        if not r:
            raise IsKuraliHatasi("Her renk/döşeme satırına bir ad yazın.")
        if r.casefold() in gorulen:
            raise IsKuraliHatasi(f"'{r}' rengi iki kez yazılmış.")
        gorulen.add(r.casefold())
        kalemler.append((r, tamsayi(adet or 0, f"{r} adedi", en_az=0)))
    if not kalemler:
        raise IsKuraliHatasi("En az bir renk/döşeme yazın.")
    return kalemler


def _kalem_yaz(p: YazmaPaketi, kullanici: str, *, urun_id: str, ad: str, renk: str, ebat: str,
               alis: Decimal, satis: Decimal, kritik: int, acilis: int) -> str:
    """Pakete bir renk/ebat kalemi (+ varsa açılış stoğu sayım kaydı) ekler; varyant_id döner."""
    varyant_id = yeni_id("varyant")
    p.ekle(schema.VARYANTLAR, {
        "varyant_id": varyant_id, "urun_id": urun_id, "renk": renk, "ebat": ebat,
        "alis_fiyat": alis, "satis_fiyat": satis, "kritik_seviye": kritik, "aktif": 1,
    })
    p.ekle(schema.LOG, log_satiri(kullanici, "URUN_EKLE", varyant_id,
                                  _urun_etiketi(ad, renk, ebat)))
    if acilis:  # açılış stoğu aynı atomik yazımda sayım kaydıyla girilir
        _sayim_kayitlari(p, kullanici, varyant_id=varyant_id, mevcut=0, sayilan=acilis,
                         aciklama="Açılış stoğu", islem_id=yeni_id("STOK_DUZELTME"))
    return varyant_id


@kilitli
def urun_ekle_tam(repo: Repo, kullanici: str, *, ad: str, kategori: str = "",
                  aciklama: str = "", renk: str = "", ebat: str = "", alis_fiyat=0,
                  satis_fiyat=0, kritik_seviye=0, acilis_stogu=0,
                  renkler=None) -> str:
    """Ürünü renk, ebat, fiyatlar ve açılış stoğuyla TEK atomik yazımda açar; satışa hazırdır.

    Aynı adla farklı renk/ebatta ürün açılabilir; ad + renk + ebat üçü aynıysa engellenir.
    `renkler` = [(renk/döşeme, adet), …] verilirse tek ürün kaydının altında her renk ayrı
    kalem (varyant) olarak açılır: fiyatlar ve kritik seviye ortaktır, her rengin kendi
    açılış stoğu vardır (`renk` ve `acilis_stogu` kullanılmaz).
    Dönüş: satış/alışta kullanılan kimlik (varyant_id; renkli üründe ilk rengin)."""
    ad = zorunlu(ad, "Ürün adı")
    ebat = metin(ebat)
    alis = _fiyat(alis_fiyat, "Alış fiyatı")
    satis = _fiyat(satis_fiyat, "Satış fiyatı")
    kritik = tamsayi(kritik_seviye, "Kritik seviye", en_az=0)
    if renkler is None:
        kalemler = [(metin(renk), tamsayi(acilis_stogu, "Açılış stoğu", en_az=0))]
    else:
        kalemler = _renkleri_coz(renkler)
    for renk_, _ in kalemler:
        if _ayni_urun_var_mi(repo, ad, renk_, ebat):
            raise IsKuraliHatasi(f"'{_urun_etiketi(ad, renk_, ebat)}' zaten kayıtlı. "
                                 "Farklı renk veya ebat yazın ya da mevcut ürünü düzenleyin.")
    zaman = iso_zaman()
    urun_id = yeni_id("urun")
    p = YazmaPaketi()
    p.ekle(schema.URUNLER, {
        "urun_id": urun_id, "ad": ad, "kategori": metin(kategori),
        "aciklama": metin(aciklama), "aktif": 1, "olusturma": zaman,
    })
    idler = [_kalem_yaz(p, kullanici, urun_id=urun_id, ad=ad, renk=renk_, ebat=ebat, alis=alis,
                        satis=satis, kritik=kritik, acilis=acilis) for renk_, acilis in kalemler]
    p.yaz(repo)
    return idler[0]


@kilitli
def renkleri_ekle(repo: Repo, kullanici: str, varyant_id: str, *, renkler) -> list[str]:
    """Mevcut ürüne bir ya da birkaç renk, adetleriyle TEK atomik yazımda eklenir.

    `renkler` = [(renk, adet), …]. Ebat, fiyatlar ve kritik seviye `varyant_id` kaleminden
    alınır. Silinmiş bir rengin adı yeniden kullanılabilir. Dönüş: yeni kalemlerin kimlikleri."""
    v = _varyant_bul(repo, varyant_id)
    urun = _urun_bul(repo, str(v["urun_id"]))
    if silindi_mi(v["aktif"]) or not aktif_mi(urun["aktif"]):
        raise IsKuraliHatasi("Pasif ya da silinmiş ürüne renk eklenemez.")
    ad, ebat = metin(urun["ad"]), metin(v["ebat"])
    kalemler = _renkleri_coz(renkler)
    for renk, _ in kalemler:
        if _ayni_urun_var_mi(repo, ad, renk, ebat):
            raise IsKuraliHatasi(f"{ad} için '{renk}' rengi zaten var. Adedini artırmak için "
                                 "'Adet gir'i kullanın.")
    p = YazmaPaketi()
    idler = [_kalem_yaz(p, kullanici, urun_id=str(v["urun_id"]), ad=ad, renk=renk, ebat=ebat,
                        alis=yuvarla(v["alis_fiyat"] or 0), satis=yuvarla(v["satis_fiyat"] or 0),
                        kritik=tamsayi(v["kritik_seviye"] or 0, "Kritik seviye", en_az=0),
                        acilis=adet) for renk, adet in kalemler]
    p.yaz(repo)
    return idler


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


@kilitli
def toplu_fiyat(repo: Repo, kullanici: str, urun_id: str, *, alis_fiyat=None,
                satis_fiyat=None) -> int:
    """Ürünün silinmemiş tüm renklerine aynı fiyatı TEK atomik yazımda girer.

    None verilen fiyat değişmez. Geçmiş satış/alışlar etkilenmez. Dönüş: değişen renk sayısı."""
    urun = _urun_bul(repo, urun_id)
    if silindi_mi(urun["aktif"]):
        raise IsKuraliHatasi("Bu ürün silinmiş; fiyatı değiştirilemez.")
    yeni = {}
    if alis_fiyat is not None:
        yeni["alis_fiyat"] = _fiyat(alis_fiyat, "Alış fiyatı")
    if satis_fiyat is not None:
        yeni["satis_fiyat"] = _fiyat(satis_fiyat, "Satış fiyatı")
    if not yeni:
        raise IsKuraliHatasi("Alış ya da satış fiyatından en az birini yazın.")
    ad = {"alis_fiyat": "alış", "satis_fiyat": "satış"}
    p, sayi = YazmaPaketi(), 0
    for v in repo.read(schema.VARYANTLAR):
        if str(v["urun_id"]) != urun_id or silindi_mi(v["aktif"]):
            continue
        fark = {k: d for k, d in yeni.items() if yuvarla(v[k] or 0) != d}
        if not fark:
            continue
        sayi += 1
        p.guncelle(schema.VARYANTLAR, str(v["varyant_id"]), fark)
        p.ekle(schema.LOG, log_satiri(
            kullanici, "FIYAT_GUNCELLE", str(v["varyant_id"]),
            _urun_etiketi(metin(urun["ad"]), metin(v["renk"]), metin(v["ebat"])) + ": "
            + ", ".join(f"{ad[k]} {tl(v[k] or 0)} → {tl(d)}" for k, d in fark.items())))
    if not sayi:
        raise IsKuraliHatasi("Tüm renklerin fiyatı zaten bu; değişen bir şey yok.")
    p.yaz(repo)
    return sayi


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
ACIK_GIRIS = "Açıktan giriş"   # Stok > Açıktan: faturasız giriş/çıkış (ör. iade ürün)
ACIK_CIKIS = "Açıktan çıkış"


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
                                     + ". Adetleri kontrol edin.")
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


@dataclass
class AcikHareket:
    islem_id: str
    tarih: str
    giris: bool
    urunler: str      # "2 × Sandalye – Bej, 1 × Masa"
    aciklama: str


def acik_hareketler(repo: Repo) -> list[AcikHareket]:
    """Açıktan giriş/çıkış kayıtları, en yeni önce (iptal edilenler hariç)."""
    ad = {v.varyant_id: " – ".join(p for p in (v.urun_ad, v.renk, v.ebat) if p)
          for v in varyant_listesi(repo)}
    kalem: dict[str, list[str]] = {}
    for h in repo.read(schema.STOK_HAREKETLERI):
        kalem.setdefault(str(h["islem_id"]), []).append(
            f"{abs(tamsayi(h['miktar'], 'miktar'))} × {ad.get(str(h['varyant_id']), '?')}")
    sonuc = []
    for i in reversed(repo.read(schema.ISLEMLER)):
        acik, iid = metin(i["aciklama"]), str(i["islem_id"])
        sebep = next((x for x in (ACIK_GIRIS, ACIK_CIKIS) if acik.startswith(x)), None)
        if (sebep is None or metin(i["tip"]) not in ("DEPO_GIRIS", "DEPO_CIKIS")
                or aktif_mi(i["iptal"])):
            continue
        sonuc.append(AcikHareket(iid, str(i["tarih"]), sebep == ACIK_GIRIS,
                                 ", ".join(kalem.get(iid, [])), acik[len(sebep):].lstrip(": ")))
    return sonuc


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
    "SATIS_IADE": "Satış iadesi (girdi)", "ALIS_IADE": "Alış iadesi (çıktı)",
    schema.STOK_PARCA_TIPI: "Ürünle birlikte",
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
# Ürün ekstresi (cari ekstresi gibi): bir ürünün dönemdeki giriş/çıkışları,
# yürüyen kalan, dönem başı devreden ve güncel stok
# ---------------------------------------------------------------------------
@dataclass
class EkstreSatiri:
    tarih: str
    islem: str        # Satış / Alış / Açılış stoğu / Stok devri / Sayım / Depoya giriş…
    aciklama: str     # cari adı · birim fiyat ya da işlemin açıklaması
    giren: int
    cikan: int
    kalan: int        # bu hareketten sonra depoda kalan
    islem_id: str
    cari_id: str


@dataclass
class UrunEkstresi:
    varyant_id: str
    urun: str
    alis_fiyat: Decimal
    devir: int
    satirlar: list[EkstreSatiri]
    donem_var: bool

    @property
    def toplam_giren(self) -> int:
        return sum(s.giren for s in self.satirlar)

    @property
    def toplam_cikan(self) -> int:
        return sum(s.cikan for s in self.satirlar)

    @property
    def kalan(self) -> int:
        return self.devir + self.toplam_giren - self.toplam_cikan

    @property
    def deger(self) -> Decimal:
        """Kalan stoğun alış fiyatıyla değeri (eksi stok 0 sayılır)."""
        return yuvarla(Decimal(max(self.kalan, 0)) * self.alis_fiyat)


def _ekstre_islem_adi(tip: str, aciklama: str) -> str:
    if tip == "SATIS":
        return "Satış"
    if tip == "ALIS":
        return "Alış"
    if tip == "STOK_DUZELTME":
        return "Açılış stoğu" if aciklama.startswith("Açılış stoğu") else "Sayım"
    if tip in ("DEPO_GIRIS", "DEPO_CIKIS"):
        for sebep in (ACIK_GIRIS, ACIK_CIKIS):
            if aciklama.startswith(sebep):
                return sebep
    if tip == "DEPO_GIRIS":
        return "Stok devri" if aciklama.startswith(STOK_DEVRI_SEBEBI) else "Depoya giriş"
    if tip == "DEPO_CIKIS":
        return "Depodan çıkış"
    return schema.ISLEM_TIP_ADLARI.get(tip, tip)


def urun_ekstresi(repo: Repo, varyant_id: str, baslangic=None, bitis=None) -> UrunEkstresi:
    """Bir ürünün ekstresi, tarih sırasıyla (eskiden yeniye), her satırda yürüyen kalan.

    İptal edilen işlemlerin asıl ve ters (IPTAL) hareketleri gösterilmez (birbirini sıfırlar).
    Dönem verilirse öncesi devreden olur.
    """
    if baslangic and bitis and baslangic > bitis:
        raise IsKuraliHatasi("Başlangıç tarihi bitiş tarihinden sonra olamaz.")
    vid = metin(varyant_id)
    v = next((x for x in varyant_listesi(repo) if x.varyant_id == vid), None)
    if v is None:
        raise IsKuraliHatasi("Ürün bulunamadı.")
    islemler = {str(i["islem_id"]): i for i in repo.read(schema.ISLEMLER)}
    cari_ad = {str(c["cari_id"]): metin(c["ad"]) for c in repo.read(schema.CARILER)}
    birim: dict[str, Decimal] = {}
    for r in repo.read(schema.ISLEM_SATIRLARI):
        if str(r["varyant_id"]) == vid:
            birim.setdefault(str(r["islem_id"]), yuvarla(r["birim_fiyat"]))
    hareketler = sorted(
        (h for h in repo.read(schema.STOK_HAREKETLERI) if str(h["varyant_id"]) == vid
         and not aktif_mi(islemler.get(str(h["islem_id"]), {}).get("iptal", 0))),
        key=lambda h: str(h["tarih"]))
    devir, kalan, satirlar = 0, 0, []
    for h in hareketler:
        gun = tarih_coz(h["tarih"])
        if bitis and gun and gun > bitis:
            continue
        miktar = tamsayi(h["miktar"], "miktar")
        if baslangic and gun and gun < baslangic:
            devir += miktar
            continue
        if not satirlar:
            kalan = devir
        kalan += miktar
        iid = str(h["islem_id"])
        i = islemler.get(iid, {})
        tip, acik = metin(i.get("tip")), metin(i.get("aciklama"))
        cid = metin(i.get("cari_id"))
        if tip in ("SATIS", "ALIS", "SATIS_IADE", "ALIS_IADE"):
            parca = [cari_ad.get(cid, "")]
            if metin(h["tip"]) == schema.STOK_PARCA_TIPI:
                parca.append("ürünle birlikte")
            elif iid in birim:
                parca.append(f"{abs(miktar)} × {tl(birim[iid])}")
            if acik:
                parca.append(acik)
            aciklama = " · ".join(p for p in parca if p)
        else:
            # "Açılış stoğu" / "Devir (programdan önceki stok): not" → yalnızca not kalır
            aciklama = acik
            for onek in ("Açılış stoğu", STOK_DEVRI_SEBEBI, ACIK_GIRIS, ACIK_CIKIS):
                if aciklama.startswith(onek):
                    aciklama = aciklama[len(onek):].lstrip(" :·-")
        islem_adi = _ekstre_islem_adi(tip, acik)
        satirlar.append(EkstreSatiri(
            tarih=str(h["tarih"]), islem=islem_adi, aciklama=aciklama,
            giren=max(miktar, 0), cikan=max(-miktar, 0), kalan=kalan, islem_id=iid,
            cari_id=cid))
    return UrunEkstresi(
        varyant_id=vid, urun=" – ".join([v.urun_ad] + [x for x in (v.renk, v.ebat) if x]),
        alis_fiyat=v.alis_fiyat, devir=devir, satirlar=satirlar,
        donem_var=bool(baslangic))


# "80x130 klb mdf" gibi adında "masa" yazmayan masalar: ölçü + malzeme
_MASA_OLCUSU = re.compile(r"(\d+)\s*[x*×]\s*(\d+)")
_MASA_MALZEMESI = re.compile(r"\b(mdf|klb|gloss)\b")


def olcu(ad: str) -> tuple[int, int] | None:
    """Addaki ölçü: "70x110 klb masa" → (70, 110); yoksa None."""
    m = _MASA_OLCUSU.search(ad.lower())
    return (int(m[1]), int(m[2])) if m else None


def urun_grubu(urun_ad: str) -> str:
    """Modelin adından rapor grubu; anlaşılmazsa "Diğer" (kaybolmasın)."""
    ad = urun_ad.replace("I", "ı").replace("İ", "i").lower()
    if "sehpa" in ad or "zigon" in ad:
        return "Zigon sehpa"
    if "sandalye" in ad:
        return "Sandalyeler"
    if "masa" in ad or (_MASA_OLCUSU.search(ad) and _MASA_MALZEMESI.search(ad)):
        return "Masalar"
    return "Diğer"
