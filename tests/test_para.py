"""Tutar kutusu: Türkçe yazım okuma ve binlik ayıraçlı gösterim."""
from decimal import Decimal as D

import pytest

from utils.para import tl_metin, tutar_coz


@pytest.mark.parametrize("metin,beklenen", [
    ("10000", "10000.00"), ("10.000", "10000.00"), ("10000,5", "10000.50"),
    ("1.234.567,89", "1234567.89"), ("10.5", "10.50"), ("1.500", "1500.00"),
    ("0,99", "0.99"), ("", "0.00"), (" 2 500 ₺", "2500.00"), ("750 TL", "750.00"),
])
def test_tutar_coz_turkce_yazimi_okur(metin, beklenen):
    assert tutar_coz(metin) == D(beklenen)


@pytest.mark.parametrize("metin", ["1.5000", "10,000.5", "-5", "abc", "1,234,5", "12,345"])
def test_tutar_coz_belirsiz_yazimi_reddeder(metin):
    with pytest.raises(ValueError):
        tutar_coz(metin)


def test_tl_metin_binlik_ayiraci():
    assert tl_metin(D("10000")) == "10.000,00"
    assert tl_metin(D("1234567.8")) == "1.234.567,80"
    assert tl_metin(tutar_coz(tl_metin(D("98765.43")))) == "98.765,43"   # gidiş-dönüş
