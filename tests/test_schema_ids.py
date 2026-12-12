import re
from datetime import datetime

import pytest

from core import schema
from core.ids import ONEKLER, yeni_id
from utils.tarih import TZ


def test_tum_sekmeler_claude_md_ile_ayni():
    assert set(schema.SEKMELER) == {
        "urunler", "varyantlar", "cariler", "islemler", "islem_satirlari",
        "stok_hareketleri", "kasa_hareketleri", "cari_hareketleri",
        "taksitler", "teslimatlar", "tahsilat_dagitimlari", "ayarlar", "log",
        "kredi_kartlari", "kart_hareketleri",
        "siparisler", "siparis_satirlari", "siparis_teslimleri",
        "receteler", "recete_satirlari",
    }


def test_kolonlar_tekrarsiz_ve_id_ilk_kolon():
    for sekme, kolonlar in schema.SEKMELER.items():
        assert len(kolonlar) == len(set(kolonlar)), sekme
        if sekme == schema.AYARLAR:
            assert schema.ID_KOLONU[sekme] == "anahtar"
        elif sekme != schema.LOG:
            assert kolonlar[0].endswith("_id")
            assert schema.ID_KOLONU[sekme] == kolonlar[0]
    assert schema.ID_KOLONU[schema.LOG] is None


def test_hassas_alan_yok():
    tum = {k for kol in schema.SEKMELER.values() for k in kol}
    for yasak in ("tc", "tckn", "tc_kimlik", "kart", "kart_no", "iban"):
        assert yasak not in tum


def test_bilinmeyen_sekme():
    with pytest.raises(KeyError):
        schema.kolonlar("yok")


def test_id_bicimi():
    z = datetime(2026, 12, 9, 10, 0, tzinfo=TZ)
    k = yeni_id("SATIS", z)
    assert re.fullmatch(r"SAT-20261209-[0-9A-F]{8}", k)
    assert yeni_id("XYZ", z).startswith("XYZ-20261209-")


def test_id_benzersiz():
    assert len({yeni_id("stok_hareket") for _ in range(20000)}) == 20000


def test_onekler_benzersiz():
    assert len(set(ONEKLER.values())) == len(ONEKLER)


def test_gecersiz_onek():
    with pytest.raises(ValueError):
        yeni_id("SA-T")
