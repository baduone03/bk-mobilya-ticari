"""Tarih/saat yardımcıları. Tüm zamanlar Europe/Istanbul saat dilimindedir.

Sheets'e tarih ISO biçiminde (yyyy-aa-gg, saatli ise yyyy-aa-gg SS:DD:ss) metin
olarak yazılır; ekranda gg.aa.yyyy gösterilir.
"""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Istanbul")


def simdi() -> datetime:
    return datetime.now(TZ)


def bugun() -> date:
    return simdi().date()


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
    s = str(deger).strip()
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
