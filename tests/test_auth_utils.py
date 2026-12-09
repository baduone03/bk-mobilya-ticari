from decimal import Decimal

import pytest

from core.auth import email_izinli
from core.repo import demo_modu
from utils.para import tl, to_decimal, yuvarla
from utils.tarih import gosterim, tarih_coz

IZINLI = ["ornek1@example.com", " Ornek2@Example.com "]


@pytest.mark.parametrize("email,beklenen", [
    ("ornek1@example.com", True),
    ("ORNEK1@example.com ", True),
    ("ornek2@example.com", True),
    ("baska@example.com", False),
    ("", False),
    (None, False),
])
def test_beyaz_liste(email, beklenen):
    assert email_izinli(email, IZINLI) is beklenen


def test_bos_beyaz_liste_kimseyi_almaz():
    assert not email_izinli("ornek1@example.com", [])
    assert not email_izinli("ornek1@example.com", None)
    assert not email_izinli("ornek1@example.com", [""])


def test_demo_modu(monkeypatch):
    monkeypatch.delenv("APP_MODE", raising=False)
    assert not demo_modu()
    monkeypatch.setenv("APP_MODE", "Demo")
    assert demo_modu()
    monkeypatch.setenv("APP_MODE", "prod")
    assert not demo_modu()


def test_para():
    assert yuvarla("2.345") == Decimal("2.35")
    assert yuvarla(0.1 + 0.2) == Decimal("0.30")
    assert to_decimal("1.234,56 ₺") == Decimal("1234.56")
    assert to_decimal("") == 0
    assert tl(Decimal("1234.5")) == "1.234,50 ₺"
    assert tl(-1234567.891) == "-1.234.567,89 ₺"
    assert tl(0) == "0,00 ₺"
    with pytest.raises(ValueError):
        to_decimal("abc")


def test_tarih():
    assert gosterim("2026-12-09") == "09.12.2026"
    assert gosterim("2026-12-09 14:30:00") == "09.12.2026"
    assert tarih_coz("09.12.2026").isoformat() == "2026-12-09"
    assert gosterim("") == ""
