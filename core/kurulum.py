"""İlk kurulum yardımcısı: Streamlit Cloud > Secrets alanına yapıştırılacak metni üretir.

Uygulama henüz hiç secrets almamışken (ilk yayında) giriş ekranı yerine gösterilir.
Hiçbir değer saklanmaz, loglanmaz, tabloya yazılmaz; yalnızca kullanıcıya kopyalaması
için metin olarak geri verilir. Üretilen metin `core.tani.secrets_tanisi` ile denetlenir.
"""
from __future__ import annotations

import json
import re
import secrets as _secrets
import tomllib
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from core.tani import GOOGLE_METADATA, secrets_tanisi

_TABLO_DESENI = re.compile(r"/spreadsheets/d/([A-Za-z0-9_-]{20,})")
_KIMLIK_DESENI = re.compile(r"^[A-Za-z0-9_-]{20,}$")


def tablo_kimligi(girdi: str) -> str | None:
    """Google Sheets adresinden (veya doğrudan kimlikten) tablo kimliğini çıkarır."""
    s = (girdi or "").strip()
    if m := _TABLO_DESENI.search(s):
        return m.group(1)
    return s if _KIMLIK_DESENI.match(s) else None


def eposta_listesi(girdi: str) -> list[str]:
    """Virgül, boşluk veya satır sonuyla ayrılmış e-postalar → küçük harf, tekrarsız."""
    sonuc: list[str] = []
    for parca in re.split(r"[\s,;]+", girdi or ""):
        e = parca.strip().strip("<>\"'").lower()
        if e and e not in sonuc:
            sonuc.append(e)
    return sonuc


def yonlendirme_adresi(uygulama_adresi: str) -> str | None:
    """https://ad.streamlit.app/... → https://ad.streamlit.app/oauth2callback"""
    u = urlsplit((uygulama_adresi or "").strip())
    if u.scheme not in ("http", "https") or not u.netloc:
        return None
    return f"{u.scheme}://{u.netloc}/oauth2callback"


def cerez_anahtari() -> str:
    return _secrets.token_hex(32)


def _toml_metin(deger: str) -> str:
    # JSON dizgesi kaçışları (\" \\ \n \uXXXX) TOML temel dizgeleriyle uyumludur.
    return json.dumps(deger, ensure_ascii=True)


@dataclass
class KurulumSonucu:
    metin: str = ""
    hatalar: list[str] = field(default_factory=list)
    servis_hesabi: str = ""          # tabloyu paylaşacağı adres (sır değil)
    kontroller: list[tuple[str, bool, str]] = field(default_factory=list)


def secrets_metni(*, tablo: str, epostalar: str, uygulama_adresi: str, client_id: str,
                  client_secret: str, servis_json: str, cookie_secret: str | None = None
                  ) -> KurulumSonucu:
    """Girdileri doğrular; sorun yoksa yapıştırılmaya hazır TOML metnini döner."""
    s = KurulumSonucu()
    sid = tablo_kimligi(tablo)
    if not sid:
        s.hatalar.append("Tablo adresi tanınmadı: Google Sheets adresini tarayıcıdan "
                         "olduğu gibi yapıştırın (…/spreadsheets/d/…/edit).")
    eler = eposta_listesi(epostalar)
    if not eler or any(not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e) for e in eler):
        s.hatalar.append("Giriş yapacak e-postaları doğru yazın (virgülle ayırın).")
    uri = yonlendirme_adresi(uygulama_adresi)
    if not uri:
        s.hatalar.append("Uygulama adresi https://… ile başlamalı.")
    cid, csec = (client_id or "").strip(), (client_secret or "").strip()
    if not cid.endswith(".apps.googleusercontent.com"):
        s.hatalar.append("Client ID '.apps.googleusercontent.com' ile bitmeli.")
    if not csec:
        s.hatalar.append("Client secret boş.")
    try:
        bilgi = json.loads(servis_json or "")
        if not isinstance(bilgi, dict) or bilgi.get("type") != "service_account":
            raise ValueError
        eksik = [k for k in ("client_email", "private_key", "token_uri") if not bilgi.get(k)]
        if eksik:
            s.hatalar.append(f"JSON dosyasında eksik alan: {', '.join(eksik)}. Dosyanın tamamını yapıştırın.")
        s.servis_hesabi = str(bilgi.get("client_email", ""))
    except (ValueError, json.JSONDecodeError):
        bilgi = None
        s.hatalar.append("Servis hesabı JSON'u okunamadı: indirilen .json dosyasını not "
                         "defteriyle açıp TAMAMINI yapıştırın ({ ile başlar, } ile biter).")
    if s.hatalar:
        return s

    satirlar = [
        "[app]",
        f"spreadsheet_id = {_toml_metin(sid)}",
        "allowed_emails = [" + ", ".join(_toml_metin(e) for e in eler) + "]",
        "",
        "[auth]",
        f"redirect_uri = {_toml_metin(uri)}",
        f"cookie_secret = {_toml_metin(cookie_secret or cerez_anahtari())}",
        f"client_id = {_toml_metin(cid)}",
        f"client_secret = {_toml_metin(csec)}",
        f"server_metadata_url = {_toml_metin(GOOGLE_METADATA)}",
        "",
        "[gcp]",
        f"service_account_json = {_toml_metin(json.dumps(bilgi, ensure_ascii=True))}",
        "",
    ]
    s.metin = "\n".join(satirlar)
    ayristirilmis = tomllib.loads(s.metin)
    s.kontroller = secrets_tanisi(lambda: ayristirilmis)
    return s


def secrets_girilmis_mi(secrets_getir) -> bool:
    """Secrets'ta en az bir kurulum bölümü varsa True (yardımcı artık gösterilmez)."""
    try:
        s = secrets_getir()
        return any(b in s for b in ("app", "auth", "gcp"))
    except Exception:
        return False
