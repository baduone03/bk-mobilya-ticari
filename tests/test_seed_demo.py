import pytest

from core import schema
from scripts import seed_demo
from services import cari, iptal, rapor


def test_kuru_calistirma_yazmaz(capsys):
    assert seed_demo.main(["--kuru"]) == 0
    assert "hiçbir tabloya yazılmadı" in capsys.readouterr().out


def test_demo_verisi_tutarli_ve_sahte(repo):
    sayilar = seed_demo.demo_veri_yukle(repo)
    assert sayilar[schema.TAKSITLER] == 7 and sayilar[schema.TESLIMATLAR] == 1
    for c in cari.cari_listesi(repo):
        assert c.cari_id == schema.PERAKENDE_CARI_ID or c.ad.startswith("Örnek")
        assert c.telefon in ("", "05550000001", "05550000002")
    assert sum(rapor.kasa_bakiyeleri(repo).values()) > 0
    assert iptal.iptal_edilebilir_islemler(repo)
    with pytest.raises(SystemExit):  # dolu tabloya ikinci kez yüklenmez
        seed_demo.demo_veri_yukle(repo)


def test_onaysiz_gercek_tabloya_yazmaz(monkeypatch, tmp_path):
    from tests.fakes import FakeSpreadsheet
    ss = FakeSpreadsheet()
    ss.title = "Gerçek Tablo"
    monkeypatch.setattr(seed_demo.SheetsRepo, "secretsten",
                        classmethod(lambda cls, s: cls(ss)))
    gizli = tmp_path / "secrets.toml"
    gizli.write_text("[app]\nspreadsheet_id='x'\n")
    monkeypatch.setattr("builtins.input", lambda _: "yanlış ad")
    assert seed_demo.main(["--secrets", str(gizli)]) == 1
    assert ss.sayfalar == {}
