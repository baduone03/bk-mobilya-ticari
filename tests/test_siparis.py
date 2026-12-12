"""Sipariş: kime ne sipariş edildi, kalem kalem; teslim alınca alış ve stok."""
from datetime import date
from decimal import Decimal as D

import pytest

from core import schema
from services import cari, iptal, siparis, stok
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, kasa, katalog, musteri, tedarikci


@pytest.fixture
def ortam(repo):
    _, a, b = katalog(repo, stoklar=(0, 0))
    t = tedarikci(repo, ad="Anka Mobilya")
    m = musteri(repo, ad="Ayşe")
    sid = siparis.siparis_ver(repo, K, tedarikci_id=t, musteri_id=m,
                              beklenen_tarih=date(2026, 1, 10), kalemler=[
                                  {"varyant_id": a, "adet": 3, "birim_fiyat": 1000, "notlar": "ceviz"},
                                  {"varyant_id": b, "adet": 2, "birim_fiyat": 0},
                              ])
    return {"a": a, "b": b, "t": t, "m": m, "sid": sid}


def stok_adedi(repo, vid):
    return next(v.stok for v in stok.varyant_listesi(repo) if v.varyant_id == vid)


def test_siparis_bakiye_ve_stoga_dokunmaz(repo, ortam):
    s = siparis.siparis(repo, ortam["sid"])
    assert s.tedarikci_ad == "Anka Mobilya" and s.musteri_ad == "Ayşe"
    assert [(k.adet, k.durum) for k in s.kalemler] == [(3, "BEKLIYOR"), (2, "BEKLIYOR")]
    assert s.durum == "ACIK" and s.toplam == D("3000")
    assert s.gecikmis(date(2026, 1, 11)) and not s.gecikmis(date(2026, 1, 10))
    assert cari.bakiye(repo, ortam["t"]) == 0 and stok_adedi(repo, ortam["a"]) == 0
    assert not repo.read(schema.ISLEMLER)
    assert repo.read(schema.LOG)[-1]["eylem"] == "SIPARIS"


def test_kismi_teslim_alisla_stok_ve_borc(repo, ortam):
    s = siparis.siparis(repo, ortam["sid"])
    ka, kb = s.kalemler
    iid = siparis.teslim_al_alisla(repo, K, siparis_id=ortam["sid"], gelenler={ka.satir_id: 2})
    assert iid.startswith("ALS-")
    assert stok_adedi(repo, ortam["a"]) == 2
    assert cari.bakiye(repo, ortam["t"]) == D("-2000")         # tedarikçiye borcumuz
    s = siparis.siparis(repo, ortam["sid"])
    assert (s.kalemler[0].gelen, s.kalemler[0].kalan, s.kalemler[0].durum) == (2, 1, "KISMI")
    assert s.durum == "ACIK"
    # Aynı kimlikle yeniden deneme çift kayıt üretmez
    siparis.teslim_al_alisla(repo, K, siparis_id=ortam["sid"], gelenler={ka.satir_id: 1},
                             islem_id=iid)
    assert siparis.siparis(repo, ortam["sid"]).kalemler[0].gelen == 2
    # Fiyatı sıfır kalem fiyatsız alışa giremez
    with pytest.raises(IsKuraliHatasi, match="birim fiyat"):
        siparis.teslim_al_alisla(repo, K, siparis_id=ortam["sid"], gelenler={kb.satir_id: 2})
    siparis.teslim_al_alisla(repo, K, siparis_id=ortam["sid"], pesin=True, odeme_hesabi="NAKIT",
                             gelenler={ka.satir_id: 1, kb.satir_id: 2},
                             fiyatlar={kb.satir_id: "500"})
    s = siparis.siparis(repo, ortam["sid"])
    assert [k.durum for k in s.kalemler] == ["GELDI", "GELDI"] and s.durum == "TAMAMLANDI"
    assert kasa(repo)["NAKIT"] == D("-2000")                          # peşin 1000 + 2×500


def test_fazla_teslim_engellenir(repo, ortam):
    ka = siparis.siparis(repo, ortam["sid"]).kalemler[0]
    with pytest.raises(IsKuraliHatasi, match="fazla olamaz"):
        siparis.teslim_al(repo, K, siparis_id=ortam["sid"], gelenler={ka.satir_id: 4})
    with pytest.raises(IsKuraliHatasi, match="Gelen adet"):
        siparis.teslim_al(repo, K, siparis_id=ortam["sid"], gelenler={ka.satir_id: 0})


def test_sadece_geldi_isareti_stogu_degistirmez(repo, ortam):
    ka = siparis.siparis(repo, ortam["sid"]).kalemler[0]
    siparis.teslim_al(repo, K, siparis_id=ortam["sid"], gelenler={ka.satir_id: 3})
    assert siparis.siparis(repo, ortam["sid"]).kalemler[0].durum == "GELDI"
    assert stok_adedi(repo, ortam["a"]) == 0 and not repo.read(schema.ISLEMLER)


def test_alis_iptal_edilince_kalem_yeniden_bekler(repo, ortam):
    ka = siparis.siparis(repo, ortam["sid"]).kalemler[0]
    iid = siparis.teslim_al_alisla(repo, K, siparis_id=ortam["sid"], gelenler={ka.satir_id: 3})
    iptal.iptal_et(repo, K, iid, "yanlış giriş")
    k = siparis.siparis(repo, ortam["sid"]).kalemler[0]
    assert (k.gelen, k.kalan, k.durum) == (0, 3, "BEKLIYOR")
    assert stok_adedi(repo, ortam["a"]) == 0


def test_kalem_ve_siparis_iptali(repo, ortam):
    ka, kb = siparis.siparis(repo, ortam["sid"]).kalemler
    with pytest.raises(IsKuraliHatasi, match="sebebi"):
        siparis.kalem_iptal(repo, K, satir_id=kb.satir_id, sebep="")
    siparis.kalem_iptal(repo, K, satir_id=kb.satir_id, sebep="tedarikçide yok")
    s = siparis.siparis(repo, ortam["sid"])
    assert s.kalemler[1].durum == "IPTAL" and s.kalemler[1].kalan == 0 and s.durum == "ACIK"
    siparis.teslim_al(repo, K, siparis_id=ortam["sid"], gelenler={ka.satir_id: 1})
    siparis.siparis_iptal(repo, K, siparis_id=ortam["sid"], sebep="vazgeçildi")
    s = siparis.siparis(repo, ortam["sid"])
    assert s.durum == "IPTAL" and not s.acik and s.kalemler[0].gelen == 1
    assert siparis.siparisler(repo, yalniz_acik=True) == []
    with pytest.raises(IsKuraliHatasi):
        siparis.teslim_al(repo, K, siparis_id=ortam["sid"], gelenler={ka.satir_id: 1})
    # kayıt silinmez
    assert len(repo.read(schema.SIPARIS_SATIRLARI)) == 2


def test_siparis_dogrulamalari(repo, ortam):
    with pytest.raises(IsKuraliHatasi, match="tedarikçi"):
        siparis.siparis_ver(repo, K, tedarikci_id="", kalemler=[{"varyant_id": ortam["a"], "adet": 1}])
    with pytest.raises(IsKuraliHatasi, match="yalnızca tedarikçi"):
        siparis.siparis_ver(repo, K, tedarikci_id=ortam["m"],
                            kalemler=[{"varyant_id": ortam["a"], "adet": 1}])
    with pytest.raises(IsKuraliHatasi, match="en az bir"):
        siparis.siparis_ver(repo, K, tedarikci_id=ortam["t"], kalemler=[])
    # aynı kimlikle ikinci kez yazılmaz
    sid = siparis.siparis_ver(repo, K, tedarikci_id=ortam["t"], siparis_id="SPR-20260101-AAAA",
                              kalemler=[{"varyant_id": ortam["a"], "adet": 1}])
    siparis.siparis_ver(repo, K, tedarikci_id=ortam["t"], siparis_id=sid,
                        kalemler=[{"varyant_id": ortam["a"], "adet": 1}])
    assert len([s for s in repo.read(schema.SIPARISLER) if s["siparis_id"] == sid]) == 1
