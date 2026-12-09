from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

import pytest

from services import taksit
from services.ortak import IsKuraliHatasi
from services.taksit import TaksitSatiri, ay_ekle, plan_olustur

D = Decimal


# --- kuruş farkı ---------------------------------------------------------------
@pytest.mark.parametrize("kalan,n,beklenen", [
    ("1000", 3, ["333.33", "333.33", "333.34"]),
    ("200", 3, ["66.66", "66.66", "66.68"]),     # fark son taksite EKLENİR (azaltılmaz)
    ("100", 6, ["16.66"] * 5 + ["16.70"]),
    ("0.05", 3, ["0.01", "0.01", "0.03"]),
    ("0.02", 3, None),                           # bölünemeyecek kadar küçük
    ("1200", 12, ["100.00"] * 12),
    ("999.99", 1, ["999.99"]),
    ("10000.01", 7, ["1428.57"] * 6 + ["1428.59"]),
])
def test_kurus_farki_son_taksite(kalan, n, beklenen):
    if beklenen is None:
        with pytest.raises(IsKuraliHatasi):
            plan_olustur(D(kalan), n, date(2027, 1, 15))
        return
    plan = plan_olustur(D(kalan), n, date(2027, 1, 15))
    assert [p.tutar for p in plan] == [D(x) for x in beklenen]
    assert sum(p.tutar for p in plan) == D(kalan)
    assert [p.sira for p in plan] == list(range(1, n + 1))


def test_plan_toplami_her_zaman_kalan():
    for kuruş in range(1, 3000, 7):
        kalan = D(kuruş) / 100 + D("1000")
        for n in (1, 2, 3, 5, 7, 9, 12):
            plan = plan_olustur(kalan, n, date(2027, 1, 1))
            assert sum(p.tutar for p in plan) == kalan
            assert plan[-1].tutar >= plan[0].tutar
            assert len({p.tutar for p in plan[:-1]}) <= 1


# --- ay sonu vadeleri --------------------------------------------------------------
def test_31_ocak_subat_sonuna_kayar():
    assert ay_ekle(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert ay_ekle(date(2028, 1, 31), 1) == date(2028, 2, 29)  # artık yıl


def test_31_ocak_plan_vadeleri():
    plan = plan_olustur(D("600"), 6, date(2027, 1, 31))
    assert [p.vade for p in plan] == [
        date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31),
        date(2027, 4, 30), date(2027, 5, 31), date(2027, 6, 30),
    ]


def test_artik_yil_plani_ve_yil_gecisi():
    plan = plan_olustur(D("300"), 3, date(2027, 12, 31))
    assert [p.vade for p in plan] == [date(2027, 12, 31), date(2028, 1, 31), date(2028, 2, 29)]


@pytest.mark.parametrize("bas,ay,beklenen", [
    (date(2027, 3, 31), 1, date(2027, 4, 30)),
    (date(2027, 5, 30), 9, date(2028, 2, 29)),
    (date(2027, 1, 29), 1, date(2027, 2, 28)),
    (date(2027, 1, 15), 13, date(2028, 2, 15)),
    (date(2027, 8, 31), 0, date(2027, 8, 31)),
])
def test_ay_ekle(bas, ay, beklenen):
    assert ay_ekle(bas, ay) == beklenen


@pytest.mark.parametrize("kw", [
    {"kalan": D("0")}, {"kalan": D("-5")}, {"n": 0}, {"n": 61}, {"vade": None},
])
def test_plan_dogrulamalari(kw):
    with pytest.raises(IsKuraliHatasi):
        plan_olustur(kw.get("kalan", D("100")), kw.get("n", 3), kw.get("vade", date(2027, 1, 1)))


# --- gecikme ve filtreler ----------------------------------------------------------
def _t(tid, vade, tutar="100", odenen="0", durum="BEKLIYOR", tel="05321234567"):
    return TaksitSatiri(taksit_id=tid, islem_id="SAT-1", cari_id="CAR-1", cari_ad="Ayşe",
                        telefon=tel, sira=1, taksit_sayisi=3, vade=vade, tutar=D(tutar),
                        odenen=D(odenen), durum=durum, son_odeme_tarihi="")


BUGUN = date(2026, 12, 9)


def test_filtreler():
    liste = [
        _t("gecmis", date(2026, 12, 8)),
        _t("gecmis_odendi", date(2026, 12, 1), odenen="100", durum="ODENDI"),
        _t("gecmis_kismi", date(2026, 11, 9), odenen="40", durum="KISMI"),
        _t("bugun", BUGUN),
        _t("hafta_son", date(2026, 12, 15)),
        _t("hafta_disi", date(2026, 12, 16)),
        _t("iptal", date(2026, 12, 1), durum="IPTAL"),
    ]
    ids = lambda f: [t.taksit_id for t in taksit.filtrele(liste, f, BUGUN)]
    assert ids("GECIKEN") == ["gecmis", "gecmis_kismi"]
    assert ids("BUGUN") == ["bugun"]
    assert ids("BU_HAFTA") == ["bugun", "hafta_son"]
    assert "iptal" not in ids("TUMU") and "gecmis_odendi" in ids("TUMU")
    assert liste[2].gecikme_gunu(BUGUN) == 30 and liste[2].kalan == D("60")
    assert liste[3].gecikme_gunu(BUGUN) == 0


def test_durum_hesapla():
    assert taksit.durum_hesapla(D("100"), D("0")) == "BEKLIYOR"
    assert taksit.durum_hesapla(D("100"), D("0.01")) == "KISMI"
    assert taksit.durum_hesapla(D("100"), D("100")) == "ODENDI"


# --- WhatsApp ----------------------------------------------------------------------
@pytest.mark.parametrize("tel", ["05321234567", "+90 532 123 45 67", "905321234567"])
def test_whatsapp_linki_normalize_ve_url_encode(tel):
    link = taksit.whatsapp_linki(tel, "Merhaba Ayşe & ailesi, kalan 1.234,56 ₺?")
    u = urlparse(link)
    assert (u.scheme, u.netloc, u.path) == ("https", "wa.me", "/905321234567")
    assert " " not in link and "&ailesi" not in link
    assert parse_qs(u.query)["text"] == ["Merhaba Ayşe & ailesi, kalan 1.234,56 ₺?"]


def test_whatsapp_telefonsuz_veya_gecersiz():
    assert taksit.whatsapp_linki("", "x") is None
    assert taksit.whatsapp_linki("123", "x") is None


def test_hatirlatma_mesaji():
    t = _t("x", date(2027, 1, 31), tutar="1500", odenen="500", durum="KISMI")
    m = taksit.hatirlatma_mesaji(t)
    assert "Ayşe" in m and "31.01.2027" in m and "1.000,00 ₺" in m and "1/3" in m
    assert taksit.hatirlatma_linki(t).startswith("https://wa.me/905321234567?text=")
    with pytest.raises(IsKuraliHatasi):
        taksit.hatirlatma_mesaji(t, "Merhaba {bilinmeyen}")
