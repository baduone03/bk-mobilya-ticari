import pytest

from utils.telefon import gosterim, normalize, uluslararasi


@pytest.mark.parametrize("giris", [
    "05321234567", "0532 123 45 67", "+90 532 123 45 67", "905321234567",
    "5321234567", "0090 532 123 4567", "(0532) 123-45-67", 5321234567,
])
def test_normalize(giris):
    assert normalize(giris) == "05321234567"
    assert uluslararasi(giris) == "905321234567"


def test_bos():
    assert normalize("") == "" and normalize(None) == "" and uluslararasi("  ") == ""


@pytest.mark.parametrize("hatali", ["123", "0532123456", "053212345678", "00000000000"])
def test_gecersiz(hatali):
    with pytest.raises(ValueError):
        normalize(hatali)


def test_gosterim():
    assert gosterim("+905321234567") == "0532 123 45 67"
    assert gosterim("") == ""
    assert gosterim("abc") == "abc"
