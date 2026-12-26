"""Uygulama ayarları (`ayarlar` sekmesi: anahtar / deger).

- eksi_stok_izni: "1" ise stok yetmese de satış yapılabilir (varsayılan "0").
- gider_kategorileri: her satırda bir kategori.
- whatsapp_sablonu: {ad} {sira} {taksit_sayisi} {vade} {kalan} alanlarını kullanabilir.
- pos_komisyon_oranlari: satır başına bir oran (%); 1. satır tek çekim, n. satır n taksit.

- satis_vade_gun: satış fişinde yazan ödeme vadesi (gün); 0 ise yazmaz.

Sekmede olmayan anahtar için schema'daki varsayılan kullanılır.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from core import schema
from core.repo import Repo, RepoHatasi
from services.ortak import IsKuraliHatasi, YazmaPaketi, aktif_mi, kilitli, log_satiri, metin, tamsayi

ORNEK_ALANLAR = {"ad": "Ayşe Yılmaz", "sira": 2, "taksit_sayisi": 6,
                 "vade": "31.01.2027", "kalan": "3.333,33 ₺"}


@dataclass(frozen=True)
class Ayarlar:
    eksi_stok_izni: bool
    gider_kategorileri: tuple[str, ...]
    whatsapp_sablonu: str
    pos_oranlari: tuple[Decimal, ...] = ()   # [0] tek çekim, [n-1] n taksit
    satis_vade_gun: int = 0                  # satış fişindeki ödeme vadesi; 0 = yazmaz

    def pos_secenekleri(self) -> list[tuple[int, Decimal]]:
        """(taksit sayısı, oran) listesi; 1 = tek çekim."""
        return [(n, o) for n, o in enumerate(self.pos_oranlari, start=1)]


def _ham(repo: Repo) -> dict[str, str]:
    degerler = dict(schema.AYAR_VARSAYILANLARI)
    try:
        kayitlar = repo.read(schema.AYARLAR)
    except RepoHatasi:  # sekme henüz oluşturulmadıysa varsayılanlarla devam
        kayitlar = []
    for a in kayitlar:
        degerler[metin(a["anahtar"])] = "" if a["deger"] is None else str(a["deger"])
    return degerler


def kategorileri_coz(metin_: str) -> tuple[str, ...]:
    gorulen, sonuc = set(), []
    for satir in str(metin_ or "").splitlines():
        k = satir.strip()
        if k and k.casefold() not in gorulen:
            gorulen.add(k.casefold())
            sonuc.append(k)
    return tuple(sonuc)


def pos_oranlarini_coz(deger) -> tuple[Decimal, ...]:
    """Satır başına bir oran ("2,99" ya da "%2.99"); 0 ≤ oran < 100, 2 hane."""
    if isinstance(deger, str):
        parcalar = deger.splitlines()
    else:
        parcalar = [str(x) for x in deger]
    sonuc = []
    for n, satir in enumerate(parcalar, start=1):
        y = str(satir).strip().lstrip("%").strip().replace(",", ".")
        if not y:
            raise IsKuraliHatasi(f"{_taksit_adi(n)} oranı boş olamaz.")
        try:
            o = Decimal(y)
        except InvalidOperation:
            raise IsKuraliHatasi(f"{_taksit_adi(n)} oranı sayı olmalı.") from None
        if not o.is_finite() or o < 0 or o >= 100:
            raise IsKuraliHatasi(f"{_taksit_adi(n)} oranı 0 ile 100 arasında olmalı.")
        sonuc.append(o.quantize(Decimal("0.01")))
    return tuple(sonuc)


def _taksit_adi(n: int) -> str:
    return "Tek çekim" if n == 1 else f"{n} taksit"


taksit_adi = _taksit_adi


def vade_gun_coz(deger) -> int:
    """0 (vade yok) ile 365 arasında tam sayı."""
    try:
        gun = tamsayi(deger, "Vade")
    except (ValueError, OverflowError):
        gun = -1
    if not 0 <= gun <= 365:
        raise IsKuraliHatasi("Vade 0 ile 365 gün arasında olmalı.")
    return gun


def oku(repo: Repo) -> Ayarlar:
    h = _ham(repo)
    kategoriler = kategorileri_coz(h[schema.AYAR_GIDER_KATEGORILERI]) or \
        schema.VARSAYILAN_GIDER_KATEGORILERI
    sablon = h[schema.AYAR_WHATSAPP_SABLONU].strip() or schema.VARSAYILAN_WHATSAPP_SABLONU
    if sablon == schema.ESKI_WHATSAPP_SABLONU:
        sablon = schema.VARSAYILAN_WHATSAPP_SABLONU
    try:
        oranlar = pos_oranlarini_coz(h[schema.AYAR_POS_ORANLARI].strip()) if \
            h[schema.AYAR_POS_ORANLARI].strip() else ()
    except IsKuraliHatasi:  # tabloda elle bozulmuşsa varsayılan
        oranlar = ()
    oranlar = oranlar or pos_oranlarini_coz(schema.VARSAYILAN_POS_ORANLARI)
    try:
        vade = vade_gun_coz(h[schema.AYAR_SATIS_VADE_GUN])
    except IsKuraliHatasi:  # tabloda elle bozulmuşsa varsayılan
        vade = int(schema.AYAR_VARSAYILANLARI[schema.AYAR_SATIS_VADE_GUN])
    return Ayarlar(eksi_stok_izni=aktif_mi(h[schema.AYAR_EKSI_STOK]),
                   gider_kategorileri=kategoriler, whatsapp_sablonu=sablon,
                   pos_oranlari=oranlar, satis_vade_gun=vade)


@kilitli
def _yaz(repo: Repo, kullanici: str, anahtar: str, deger: str, log_detay: str) -> None:
    p = YazmaPaketi()
    if repo.find(schema.AYARLAR, anahtar) is None:
        p.ekle(schema.AYARLAR, {"anahtar": anahtar, "deger": deger})
    else:
        p.guncelle(schema.AYARLAR, anahtar, {"deger": deger})
    p.ekle(schema.LOG, log_satiri(kullanici, "AYAR", anahtar, log_detay))
    # Güncellemede kimlikli ekleme yok; değerin yazılıp yazılmadığına bakılır
    p.kontrol = lambda r: metin((r.find(schema.AYARLAR, anahtar) or {}).get("deger")) == deger
    p.yaz(repo)


def eksi_stok_izni_ayarla(repo: Repo, kullanici: str, izin: bool) -> None:
    _yaz(repo, kullanici, schema.AYAR_EKSI_STOK, "1" if izin else "0",
         "Eksi stok izni " + ("açıldı" if izin else "kapatıldı"))


def gider_kategorileri_ayarla(repo: Repo, kullanici: str, kategoriler) -> tuple[str, ...]:
    if isinstance(kategoriler, str):
        liste = kategorileri_coz(kategoriler)
    else:
        liste = kategorileri_coz("\n".join(str(k) for k in kategoriler))
    if not liste:
        raise IsKuraliHatasi("En az bir gider kategorisi olmalı.")
    if any(len(k) > 40 for k in liste):
        raise IsKuraliHatasi("Kategori adları en fazla 40 karakter olabilir.")
    _yaz(repo, kullanici, schema.AYAR_GIDER_KATEGORILERI, "\n".join(liste),
         "Gider kategorileri: " + ", ".join(liste))
    return liste


def satis_vade_gun_ayarla(repo: Repo, kullanici: str, gun) -> int:
    """Satış fişindeki ödeme vadesi. Kayıtlı satışların vadesi değişmez."""
    gun = vade_gun_coz(gun)
    _yaz(repo, kullanici, schema.AYAR_SATIS_VADE_GUN, str(gun),
         f"Satış vadesi {gun} gün" if gun else "Satış fişinde vade kapatıldı")
    return gun


def sablon_dogrula(sablon: str) -> str:
    s = metin(sablon)
    if not s:
        raise IsKuraliHatasi("WhatsApp mesaj şablonu boş olamaz.")
    try:
        return s.format(**ORNEK_ALANLAR)
    except (KeyError, IndexError, ValueError):
        raise IsKuraliHatasi(
            "Şablonda geçersiz alan var. Kullanılabilecek alanlar: "
            "{ad}, {sira}, {taksit_sayisi}, {vade}, {kalan}") from None


def whatsapp_sablonu_ayarla(repo: Repo, kullanici: str, sablon: str) -> None:
    sablon_dogrula(sablon)
    _yaz(repo, kullanici, schema.AYAR_WHATSAPP_SABLONU, metin(sablon), "WhatsApp şablonu güncellendi")


def fis_no_sifirlamalari(repo: Repo, tip: str = "SATIS") -> list[str]:
    """Fiş numarası sıfırlanırken bu tipin (SATIS / ALIS) son işlemi olan kimlikler
    (eskiden yeniye)."""
    return _ham(repo).get(schema.AYAR_FIS_NO_SIFIRLAMA[tip], "").split()


@kilitli
def fis_no_sifirla(repo: Repo, kullanici: str, tip: str = "SATIS") -> None:
    """Bundan sonraki ilk satış (ya da alış) fişi 0001 olur. Eski işlemler değişmez,
    fişleri "Eski-0012" biçiminde görünür (numaralar karışmasın)."""
    ad = schema.ISLEM_TIP_ADLARI[tip]
    son = next((str(i["islem_id"]) for i in reversed(repo.read(schema.ISLEMLER))
                if metin(i["tip"]) == tip), None)
    onceki = fis_no_sifirlamalari(repo, tip)
    if son is None or son in onceki:
        raise IsKuraliHatasi(f"{ad} fişi numarası zaten 0001'den başlayacak.")
    _yaz(repo, kullanici, schema.AYAR_FIS_NO_SIFIRLAMA[tip], "\n".join([*onceki, son]),
         f"{ad} fişi numarası sıfırlandı; sıradaki fiş 0001")


def pos_oranlari_ayarla(repo: Repo, kullanici: str, oranlar) -> tuple[Decimal, ...]:
    """Tek çekim ve taksit komisyon oranlarını (%) kaydeder."""
    liste = pos_oranlarini_coz(oranlar)
    if not liste:
        raise IsKuraliHatasi("En az tek çekim oranı girilmeli.")
    if len(liste) > 12:
        raise IsKuraliHatasi("En fazla 12 taksit seçeneği girilebilir.")
    _yaz(repo, kullanici, schema.AYAR_POS_ORANLARI, "\n".join(str(o) for o in liste),
         "POS komisyon oranları: " + ", ".join(
             f"{_taksit_adi(n)} %{str(o).replace('.', ',')}" for n, o in enumerate(liste, 1)))
    return liste
