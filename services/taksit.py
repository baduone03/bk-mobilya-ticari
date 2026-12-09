"""Taksit planı, taksit listeleri, gecikme ve WhatsApp hatırlatma linki.

CLAUDE.md §5:
- Kalan tutar taksit sayısına eşit bölünür; kuruş farkı SON taksite eklenir.
- Vadeler ilk vade tarihinden itibaren aylık; ay sonu taşmasında ayın son günü.
- GECİKME: vade < bugün ve odenen < tutar.
- WhatsApp: https://wa.me/90XXXXXXXXXX?text=... (mesaj URL-encode). Otomatik gönderim YOK.
"""
from __future__ import annotations

import calendar
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal
from urllib.parse import quote

from core import schema
from core.repo import Repo
from services.ortak import SIFIR, IsKuraliHatasi, metin, tamsayi
from utils import telefon
from utils.para import tl, yuvarla
from utils.tarih import bugun as bugun_, gosterim, tarih_coz

EN_FAZLA_TAKSIT = 60
ACIK_DURUMLAR = ("BEKLIYOR", "KISMI")

# Ayarlar ekranı (Faz 5) gelene kadar sabit şablon.
# Kullanılabilir alanlar: {ad} {sira} {taksit_sayisi} {vade} {kalan}
VARSAYILAN_WHATSAPP_SABLONU = (
    "Merhaba {ad}, BK Mobilya'dan hatırlatma: {vade} vadeli {sira}/{taksit_sayisi}. "
    "taksitinizin kalan tutarı {kalan}. İyi günler dileriz."
)


# ---------------------------------------------------------------------------
# Plan üretimi
# ---------------------------------------------------------------------------
def ay_ekle(baslangic: date, ay: int) -> date:
    """Takvim ayı ekler; hedef ayda o gün yoksa ayın son günü (31 Oca + 1 → 28/29 Şub).

    Her vade İLK vadeden hesaplanır, böylece 31 Oca → 28 Şub → 31 Mar olur (28 Mar değil).
    """
    toplam = baslangic.month - 1 + ay
    yil, ay_no = baslangic.year + toplam // 12, toplam % 12 + 1
    gun = min(baslangic.day, calendar.monthrange(yil, ay_no)[1])
    return date(yil, ay_no, gun)


@dataclass(frozen=True)
class PlanSatiri:
    sira: int
    vade: date
    tutar: Decimal


def plan_olustur(kalan, taksit_sayisi, ilk_vade: date) -> list[PlanSatiri]:
    """Kalan tutarı eşit böler (kuruş aşağı yuvarlanır), farkı son taksite ekler."""
    kalan = yuvarla(kalan)
    n = tamsayi(taksit_sayisi, "Taksit sayısı", en_az=1)
    if n > EN_FAZLA_TAKSIT:
        raise IsKuraliHatasi(f"Taksit sayısı en fazla {EN_FAZLA_TAKSIT} olabilir.")
    if kalan <= 0:
        raise IsKuraliHatasi("Taksitlendirilecek tutar sıfırdan büyük olmalı.")
    ilk = tarih_coz(ilk_vade)
    if ilk is None:
        raise IsKuraliHatasi("İlk vade tarihini seçin.")
    taban = (kalan / n).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    if taban <= 0:
        raise IsKuraliHatasi("Tutar bu kadar taksite bölünemeyecek kadar küçük.")
    son = kalan - taban * (n - 1)
    return [
        PlanSatiri(sira=i + 1, vade=ay_ekle(ilk, i), tutar=(son if i == n - 1 else taban))
        for i in range(n)
    ]


# ---------------------------------------------------------------------------
# Okuma
# ---------------------------------------------------------------------------
def durum_hesapla(tutar: Decimal, odenen: Decimal) -> str:
    if odenen >= tutar:
        return "ODENDI"
    return "KISMI" if odenen > 0 else "BEKLIYOR"


@dataclass
class TaksitSatiri:
    taksit_id: str
    islem_id: str
    cari_id: str
    cari_ad: str
    telefon: str
    sira: int
    taksit_sayisi: int
    vade: date
    tutar: Decimal
    odenen: Decimal
    durum: str
    son_odeme_tarihi: str

    @property
    def kalan(self) -> Decimal:
        return max(yuvarla(self.tutar - self.odenen), SIFIR)

    @property
    def acik(self) -> bool:
        return self.durum in ACIK_DURUMLAR and self.kalan > 0

    def gecikme_gunu(self, bugun: date) -> int:
        return (bugun - self.vade).days if self.acik and self.vade < bugun else 0

    def gecikmis(self, bugun: date) -> bool:
        return self.gecikme_gunu(bugun) > 0


def taksitler(repo: Repo, *, cari_id: str | None = None) -> list[TaksitSatiri]:
    """Tüm taksitler (IPTAL dahil), vade sırasına göre."""
    kayitlar = repo.read(schema.TAKSITLER)
    cariler = {str(c["cari_id"]): c for c in repo.read(schema.CARILER)}
    adet = Counter(str(t["islem_id"]) for t in kayitlar)
    sonuc = []
    for t in kayitlar:
        if cari_id and str(t["cari_id"]) != cari_id:
            continue
        c = cariler.get(str(t["cari_id"]), {})
        sonuc.append(TaksitSatiri(
            taksit_id=str(t["taksit_id"]), islem_id=str(t["islem_id"]),
            cari_id=str(t["cari_id"]), cari_ad=metin(c.get("ad")) or "(cari bulunamadı)",
            telefon=metin(c.get("telefon")), sira=tamsayi(t["sira"], "sıra"),
            taksit_sayisi=adet[str(t["islem_id"])], vade=tarih_coz(t["vade"]),
            tutar=yuvarla(t["tutar"]), odenen=yuvarla(t["odenen"]),
            durum=metin(t["durum"]), son_odeme_tarihi=metin(t["son_odeme_tarihi"]),
        ))
    sonuc.sort(key=lambda t: (t.vade, t.islem_id, t.sira))
    return sonuc


FILTRELER = ("GECIKEN", "BUGUN", "BU_HAFTA", "TUMU")


def filtrele(liste: list[TaksitSatiri], filtre: str, bugun: date | None = None
             ) -> list[TaksitSatiri]:
    """GECIKEN: vade < bugün, açık. BUGUN: vade = bugün, açık.
    BU_HAFTA: bugünden itibaren 7 gün içinde vadesi gelen açık taksitler.
    TUMU: iptal edilmemiş tüm taksitler (ödenenler dahil)."""
    g = bugun or bugun_()
    if filtre == "GECIKEN":
        return [t for t in liste if t.gecikmis(g)]
    if filtre == "BUGUN":
        return [t for t in liste if t.acik and t.vade == g]
    if filtre == "BU_HAFTA":
        return [t for t in liste if t.acik and g <= t.vade <= g + timedelta(days=6)]
    if filtre == "TUMU":
        return [t for t in liste if t.durum != "IPTAL"]
    raise ValueError(f"Bilinmeyen filtre: {filtre}")


def acik_taksitler(repo: Repo, cari_id: str) -> list[TaksitSatiri]:
    """Müşterinin ödenmemiş taksitleri, en eski vadeden başlayarak."""
    return [t for t in taksitler(repo, cari_id=cari_id) if t.acik]


@dataclass
class GecikmeOzeti:
    sayi: int
    toplam: Decimal


def gecikme_ozeti(repo: Repo, bugun: date | None = None) -> GecikmeOzeti:
    gec = filtrele(taksitler(repo), "GECIKEN", bugun)
    return GecikmeOzeti(sayi=len(gec), toplam=yuvarla(sum((t.kalan for t in gec), SIFIR)))


# ---------------------------------------------------------------------------
# WhatsApp
# ---------------------------------------------------------------------------
def whatsapp_linki(tel: str, mesaj: str) -> str | None:
    """wa.me linki; telefon yok/geçersizse None. Mesaj gönderilmez, yalnızca link üretilir."""
    try:
        numara = telefon.uluslararasi(tel)
    except ValueError:
        return None
    if not numara:
        return None
    return f"https://wa.me/{numara}?text={quote(mesaj, safe='')}"


def hatirlatma_mesaji(t: TaksitSatiri, sablon: str = VARSAYILAN_WHATSAPP_SABLONU) -> str:
    try:
        return sablon.format(ad=t.cari_ad, sira=t.sira, taksit_sayisi=t.taksit_sayisi,
                             vade=gosterim(t.vade), kalan=tl(t.kalan))
    except (KeyError, IndexError, ValueError):
        raise IsKuraliHatasi("WhatsApp mesaj şablonunda geçersiz alan var.") from None


def hatirlatma_linki(t: TaksitSatiri, sablon: str = VARSAYILAN_WHATSAPP_SABLONU) -> str | None:
    return whatsapp_linki(t.telefon, hatirlatma_mesaji(t, sablon))
