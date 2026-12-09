"""Servislerin ortak yardımcıları (Streamlit'ten bağımsız)."""
from __future__ import annotations

from utils.tarih import iso_zaman


class IsKuraliHatasi(ValueError):
    """İş kuralı ihlali; mesajı Türkçe ve kullanıcıya doğrudan gösterilebilir."""


def log_satiri(kullanici: str, eylem: str, kayit_id: str, detay: str = "") -> dict:
    """`log` sekmesi için satır. Detaya telefon/adres YAZILMAZ."""
    return {
        "zaman": iso_zaman(),
        "kullanici": kullanici,
        "eylem": eylem,
        "kayit_id": kayit_id,
        "detay": detay,
    }


def aktif_mi(deger) -> bool:
    return str(deger).strip().lower() in ("1", "1.0", "true", "evet")


def metin(deger) -> str:
    return "" if deger is None else str(deger).strip()


def zorunlu(deger, alan: str) -> str:
    s = metin(deger)
    if not s:
        raise IsKuraliHatasi(f"{alan} boş bırakılamaz.")
    return s


def tamsayi(deger, alan: str, *, en_az: int | None = None) -> int:
    try:
        f = float(deger if deger not in (None, "") else 0)
    except (TypeError, ValueError):
        raise IsKuraliHatasi(f"{alan} sayı olmalı.") from None
    if f != int(f):
        raise IsKuraliHatasi(f"{alan} tam sayı olmalı.")
    n = int(f)
    if en_az is not None and n < en_az:
        raise IsKuraliHatasi(f"{alan} en az {en_az} olmalı.")
    return n
