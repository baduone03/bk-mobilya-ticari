"""İlk kurulum yardımcısı: secrets metni üretimi (sahte değerlerle)."""
import json
import tomllib

from core import kurulum

SAHTE_JSON = json.dumps({
    "type": "service_account", "project_id": "ornek",
    "private_key": "-----BEGIN PRIVATE KEY-----\nSAHTE\n-----END PRIVATE KEY-----\n",
    "client_email": "bk@ornek.iam.gserviceaccount.com",
    "token_uri": "https://oauth2.googleapis.com/token",
}, indent=2)
TABLO = "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/edit#gid=0"


def _uret(**degistir):
    girdi = dict(tablo=TABLO, epostalar="Bir@Example.com, iki@example.com\nbir@example.com",
                 uygulama_adresi="https://bk-ornek.streamlit.app/?embed=true",
                 client_id="123-abc.apps.googleusercontent.com", client_secret="GOCSPX-sahte",
                 servis_json=SAHTE_JSON)
    girdi.update(degistir)
    return kurulum.secrets_metni(**girdi)


def test_gecerli_girdiden_okunabilir_ve_tani_temiz_metin():
    s = _uret()
    assert not s.hatalar
    d = tomllib.loads(s.metin)
    assert d["app"]["spreadsheet_id"] == "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"
    assert d["app"]["allowed_emails"] == ["bir@example.com", "iki@example.com"]
    assert d["auth"]["redirect_uri"] == "https://bk-ornek.streamlit.app/oauth2callback"
    assert len(d["auth"]["cookie_secret"]) == 64
    # Uygulamanın okuduğu biçim: json.loads ile servis hesabı sözlüğü
    bilgi = json.loads(d["gcp"]["service_account_json"])
    assert bilgi["private_key"].startswith("-----BEGIN") and "\n" in bilgi["private_key"]
    assert s.servis_hesabi == "bk@ornek.iam.gserviceaccount.com"
    assert all(ok for _, ok, _ in s.kontroller), s.kontroller


def test_her_seferinde_farkli_cerez_anahtari():
    assert tomllib.loads(_uret().metin)["auth"]["cookie_secret"] != \
        tomllib.loads(_uret().metin)["auth"]["cookie_secret"]


def test_hatali_girdiler_metin_uretmez():
    s = _uret(tablo="tablo", epostalar="", uygulama_adresi="bk", client_id="x",
              client_secret="", servis_json='{"type": "service_account"')
    assert s.metin == "" and len(s.hatalar) == 6


def test_eksik_json_alani():
    s = _uret(servis_json=json.dumps({"type": "service_account", "client_email": "a@b.c"}))
    assert any("eksik alan" in h for h in s.hatalar)


def test_tablo_kimligi_dogrudan_kimlik_de_kabul_edilir():
    assert kurulum.tablo_kimligi("1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789") == \
        "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"
    assert kurulum.tablo_kimligi("https://example.com") is None


def test_secrets_girilmis_mi():
    assert kurulum.secrets_girilmis_mi(lambda: {"app": {}}) is True
    assert kurulum.secrets_girilmis_mi(lambda: {}) is False

    def bozuk():
        raise FileNotFoundError

    assert kurulum.secrets_girilmis_mi(bozuk) is False
