"""Para yardımcıları: tüm hesaplar Decimal ile, 2 haneye ROUND_HALF_UP."""
from __future__ import annotations

import re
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


def tl_metin(deger) -> str:
    """Giriş kutusunda gösterim: Decimal -> '10.000,50' (₺ işaretsiz)."""
    return tl(deger)[:-2]


def tutar_coz(metin) -> Decimal:
    """Kullanıcının yazdığı tutarı okur (Türkçe biçim). Hatalıysa anlaşılır ValueError.

    Kabul: "10000", "10.000", "10000,5", "10.000,50", "1.234.567,89", "10.5" (tek
    noktadan sonra 1-2 hane: ondalık). Nokta binlik ayıracıdır: "1.500" = 1500.
    Belirsiz yazımlar ("1.5000", "10,000.5") tahmin edilmez, hata verir.
    """
    s = str(metin or "").strip().replace("₺", "").replace("TL", "").replace(" ", "")
    s = s.replace(" ", "")
    if not s:
        return Decimal("0")
    if s.startswith("-"):
        raise ValueError("Tutar eksi olamaz.")
    if "," in s:
        tam, _, kurus = s.partition(",")
        if "," in kurus or "." in kurus:
            raise ValueError("Tutarı 10.000,50 biçiminde yazın.")
    elif re.fullmatch(r"\d+\.\d{1,2}", s):
        tam, kurus = s.split(".")
    else:
        tam, kurus = s, ""
    if "." in tam and not re.fullmatch(r"\d{1,3}(\.\d{3})+", tam):
        raise ValueError("Binlik ayıracı hatalı; tutarı 10.000,50 biçiminde yazın.")
    tam = tam.replace(".", "")
    if not tam.isdigit() or (kurus and not kurus.isdigit()):
        raise ValueError("Tutara yalnızca rakam, nokta ve virgül yazın.")
    if len(kurus) > 2:
        raise ValueError("Kuruş en fazla 2 hane olabilir.")
    return Decimal(f"{tam}.{kurus or '0'}").quantize(IKI_HANE, rounding=ROUND_HALF_UP)
