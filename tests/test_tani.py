import json

from core.tani import secrets_tanisi

GECERLI = {
    "app": {"spreadsheet_id": "abc123", "allowed_emails": ["a@x.com", "b@x.com"]},
    "auth": {
        "redirect_uri": "https://ornek.streamlit.app/oauth2callback",
        "cookie_secret": "0123456789abcdef0123",
        "client_id": "123-abc.apps.googleusercontent.com",
        "client_secret": "GOCSPX-gizli",
        "server_metadata_url": "https://accounts.google.com/.well-known/openid-configuration",
    },
    "gcp": {"service_account_json": json.dumps(
        {"client_email": "x@y.iam.gserviceaccount.com", "private_key": "k", "token_uri": "t"})},
}


def _sonuc(s):
    return {ad: (ok, ac) for ad, ok, ac in secrets_tanisi(lambda: s)}


def test_gecerli_hepsi_basarili():
    assert all(ok for ok, _ in _sonuc(GECERLI).values())


def test_bicim_hatasi_satir_bilgisi_ve_deger_sizdirmaz():
    def bozuk():
        raise ValueError("Invalid value 'GOCSPX-gizli' (line 7 column 3)")
    sonuc = secrets_tanisi(bozuk)
    assert sonuc[0][1] is False
    assert "satır 7" in sonuc[0][2]
    assert "GOCSPX" not in sonuc[0][2]


def test_bosluk_ve_eksik_bolum_yakalanir():
    s = json.loads(json.dumps(GECERLI))
    s["auth"]["client_id"] = " 123-abc.apps.googleusercontent.com"
    del s["gcp"]
    r = _sonuc(s)
    assert r["auth → client_id"][0] is False
    assert r["[gcp] bölümü var"][0] is False


def test_bozuk_json():
    s = json.loads(json.dumps(GECERLI))
    s["gcp"]["service_account_json"] = '{"client_email": "x"'
    assert _sonuc(s)["gcp → service_account_json"][0] is False


def test_sir_degerleri_ciktida_yok():
    metin = " ".join(f"{a} {ac}" for a, _, ac in secrets_tanisi(lambda: GECERLI))
    for sir in ("GOCSPX-gizli", "0123456789abcdef0123", "abc123", "a@x.com", "123-abc"):
        assert sir not in metin
