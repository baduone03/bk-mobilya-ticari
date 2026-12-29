"""Tarih/saat yardımcıları. Tüm zamanlar Europe/Istanbul saat dilimindedir.

Sheets'e tarih ISO biçiminde (yyyy-aa-gg, saatli ise yyyy-aa-gg SS:DD:ss) metin
olarak yazılır; ekranda gg.aa.yyyy gösterilir.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Istanbul")


def simdi() -> datetime:
    return datetime.now(TZ)


def bugun() -> date:
    return simdi().date()


# Bankaların kapalı olduğu günler: her yıl aynı olan resmi tatiller (ay, gün) ve dini bayramlar.
# Dini bayramlar her yıl değişir; yeni yılınki açıklanınca buraya eklenir.
SABIT_TATILLER = {(1, 1), (4, 23), (5, 1), (5, 19), (7, 15), (8, 30), (10, 29)}
DINI_BAYRAMLAR = {
    *(date(2027, 3, g) for g in (9, 10, 11)),         # Ramazan Bayramı
    *(date(2027, 5, g) for g in (16, 17, 18, 19)),    # Kurban Bayramı
}


def is_gunu_mu(d: date) -> bool:
    return d.weekday() < 5 and (d.month, d.day) not in SABIT_TATILLER and d not in DINI_BAYRAMLAR


def sonraki_is_gunu(d: date) -> date:
    """`d`den sonraki ilk iş günü (hafta sonu ve resmi tatiller atlanır)."""
    d += timedelta(days=1)
    while not is_gunu_mu(d):
        d += timedelta(days=1)
    return d


_GUN_AD = ("Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar")


def gunlu(d: date) -> str:
    """29.12.2026 Salı"""
    return f"{d.strftime('%d.%m.%Y')} {_GUN_AD[d.weekday()]}"


def iso_tarih(d: date) -> str:
    return d.strftime("%Y-%m-%d")


def iso_zaman(dt: datetime | None = None) -> str:
    dt = dt or simdi()
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def tarih_coz(deger) -> date | None:
    """'2026-12-09', '2026-12-09 14:30:00', '09.12.2026' veya date -> date."""
    if deger in (None, ""):
        return None
    if isinstance(deger, datetime):
        return deger.date()
    if isinstance(deger, date):
        return deger
    return _metinden_tarih(str(deger).strip())


@lru_cache(maxsize=20000)   # raporlar aynı tarihleri defalarca çözer
def _metinden_tarih(s: str) -> date:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Tarih anlaşılamadı: {s!r}")


def gosterim(deger) -> str:
    """Ekranda gösterim: gg.aa.yyyy (boşsa boş metin)."""
    d = tarih_coz(deger)
    return d.strftime("%d.%m.%Y") if d else ""
