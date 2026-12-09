"""Telefon normalizasyonu (Türkiye).

Saklama biçimi: '05321234567' (0 + 10 hane).
WhatsApp biçimi: '905321234567'.
'0532 123 45 67', '+90 532 123 4567', '905321234567', '5321234567' hepsi kabul edilir.
"""
from __future__ import annotations

import re


def _on_hane(tel: str | None) -> str | None:
    if tel is None:
        return None
    rakam = re.sub(r"\D", "", str(tel))
    if not rakam:
        return None
    if rakam.startswith("0090"):
        rakam = rakam[4:]
    elif len(rakam) == 12 and rakam.startswith("90"):
        rakam = rakam[2:]
    elif len(rakam) == 11 and rakam.startswith("0"):
        rakam = rakam[1:]
    if len(rakam) != 10 or rakam[0] == "0":
        raise ValueError("Telefon numarası geçersiz. Örnek: 0532 123 45 67")
    return rakam


def normalize(tel: str | None) -> str:
    """Saklama biçimi '05XXXXXXXXX'; boş girişte boş metin."""
    on = _on_hane(tel)
    return f"0{on}" if on else ""


def uluslararasi(tel: str | None) -> str:
    """WhatsApp için '90XXXXXXXXXX'; boş girişte boş metin."""
    on = _on_hane(tel)
    return f"90{on}" if on else ""


def gosterim(tel: str | None) -> str:
    """'0532 123 45 67'."""
    try:
        on = _on_hane(tel)
    except ValueError:
        return str(tel or "")
    if not on:
        return str(tel or "").strip()
    return f"0{on[:3]} {on[3:6]} {on[6:8]} {on[8:]}"
