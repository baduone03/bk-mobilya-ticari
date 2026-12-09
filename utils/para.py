"""Para yardımcıları: tüm hesaplar Decimal ile, 2 haneye ROUND_HALF_UP."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

IKI_HANE = Decimal("0.01")


def yuvarla(deger) -> Decimal:
    return to_decimal(deger).quantize(IKI_HANE, rounding=ROUND_HALF_UP)


def to_decimal(deger) -> Decimal:
    """Sayı veya metni Decimal'e çevirir. Boş değer 0 kabul edilir.

    float, kayan nokta hatası taşımaması için önce str'e çevrilir.
    Metinde Türkçe biçim ("1.234,56") de kabul edilir.
    """
    if deger is None or deger == "":
        return Decimal("0")
    if isinstance(deger, Decimal):
        return deger
    if isinstance(deger, bool):
        return Decimal(int(deger))
    if isinstance(deger, (int, float)):
        return Decimal(str(deger))
    s = str(deger).strip().replace("₺", "").replace("TL", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return Decimal(s)
    except InvalidOperation as e:
        raise ValueError(f"Geçersiz tutar: {deger!r}") from e


def tl(deger) -> str:
    """Decimal -> '1.234,56 ₺'."""
    d = yuvarla(deger)
    isaret = "-" if d < 0 else ""
    tam, kurus = f"{abs(d):.2f}".split(".")
    gruplu = f"{int(tam):,}".replace(",", ".")
    return f"{isaret}{gruplu},{kurus} ₺"
