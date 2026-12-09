"""Secrets tanılama (kurulum sorunlarını bulmak için).

Giriş ekranında adresin sonuna `?tani=1` eklenince gösterilir.
GÜVENLİK: Hiçbir sır değeri (şifre, anahtar, client_id, e-posta, tablo kimliği)
ekrana yazılmaz; yalnızca var/yok, biçim doğru/yanlış bilgisi ve
sır olmayan redirect_uri adresi gösterilir.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

AUTH_ANAHTARLARI = ("redirect_uri", "cookie_secret", "client_id", "client_secret",
                    "server_metadata_url")
GOOGLE_METADATA = "https://accounts.google.com/.well-known/openid-configuration"
KIVRIK = "“”‘’"


def _satir_bilgisi(hata: Exception) -> str:
    """TOML hata mesajından YALNIZCA satır/sütun bilgisini çıkarır (değer sızdırmaz)."""
    m = re.search(r"line (\d+)(?:,? column (\d+))?", str(hata))
    if not m:
        return ""
    return f" (satır {m.group(1)}" + (f", sütun {m.group(2)})" if m.group(2) else ")")


def _temiz_mi(deger: Any) -> tuple[bool, str]:
    s = deger if isinstance(deger, str) else str(deger)
    if s != s.strip():
        return False, "başında/sonunda boşluk var"
    if "\n" in s:
        return False, "değer ikiye bölünmüş (içinde satır sonu var)"
    if any(k in s for k in KIVRIK):
        return False, "kıvrık tırnak var"
    if not s:
        return False, "boş"
    return True, ""


def secrets_tanisi(secrets_getir: Callable[[], Any]) -> list[tuple[str, bool, str]]:
    """[(kontrol adı, başarılı mı, açıklama)] döner. Sır değeri döndürmez."""
    sonuc: list[tuple[str, bool, str]] = []
    try:
        s = secrets_getir()
        bolumler = {k: s[k] for k in s.keys()}
    except Exception as e:  # TOML biçim hatası vb.
        sonuc.append(("Secrets metni okunabiliyor", False,
                      "Biçim hatası" + _satir_bilgisi(e)
                      + ". Tırnakları (düz \" ve ''' olmalı) ve köşeli parantezli başlıkları kontrol edin."))
        return sonuc
    sonuc.append(("Secrets metni okunabiliyor", True, ""))

    for bolum in ("app", "auth", "gcp"):
        var = bolum in bolumler and hasattr(bolumler[bolum], "keys")
        sonuc.append((f"[{bolum}] bölümü var", var,
                      "" if var else f"[{bolum}] başlığı bulunamadı veya yanlış yazılmış"))

    auth = bolumler.get("auth")
    if auth is not None and hasattr(auth, "keys"):
        for k in AUTH_ANAHTARLARI:
            if k not in auth:
                sonuc.append((f"auth → {k}", False, "satır yok"))
                continue
            ok, neden = _temiz_mi(auth[k])
            if ok and k == "client_id" and not str(auth[k]).endswith(".apps.googleusercontent.com"):
                ok, neden = False, "'.apps.googleusercontent.com' ile bitmiyor"
            if ok and k == "client_secret" and not str(auth[k]).startswith("GOCSPX-"):
                ok, neden = False, "'GOCSPX-' ile başlamıyor (yine de doğru olabilir)"
            if ok and k == "cookie_secret" and len(str(auth[k])) < 16:
                ok, neden = False, "çok kısa"
            if ok and k == "server_metadata_url" and str(auth[k]) != GOOGLE_METADATA:
                ok, neden = False, "Google adresiyle birebir aynı değil"
            if k == "redirect_uri" and ok:
                uri = str(auth[k])
                if not uri.endswith("/oauth2callback"):
                    ok, neden = False, f"'/oauth2callback' ile bitmeli. Şu an: {uri}"
                else:
                    neden = f"Değer: {uri} — Google Cloud'daki adresle birebir aynı olmalı"
            sonuc.append((f"auth → {k}", ok, neden))
        fazla = [k for k in auth.keys() if k not in AUTH_ANAHTARLARI]
        if fazla:
            sonuc.append(("auth → fazladan satır", False,
                          f"{len(fazla)} beklenmeyen anahtar var; yazım hatası olabilir"))

    app = bolumler.get("app")
    if app is not None and hasattr(app, "keys"):
        sid = app.get("spreadsheet_id") if hasattr(app, "get") else None
        ok, neden = _temiz_mi(sid) if sid is not None else (False, "satır yok")
        sonuc.append(("app → spreadsheet_id", ok, neden))
        ep = app.get("allowed_emails") if hasattr(app, "get") else None
        ep_ok = isinstance(ep, (list, tuple)) and len(ep) > 0 and all("@" in str(e) for e in ep)
        sonuc.append(("app → allowed_emails", ep_ok,
                      f"{len(ep)} e-posta" if ep_ok else "liste değil, boş ya da geçersiz e-posta var"))

    gcp = bolumler.get("gcp")
    if gcp is not None and hasattr(gcp, "keys"):
        metin = gcp.get("service_account_json") if hasattr(gcp, "get") else None
        if metin is None:
            sonuc.append(("gcp → service_account_json", False, "satır yok"))
        else:
            try:
                bilgi = json.loads(str(metin))
                eksik = [k for k in ("client_email", "private_key", "token_uri") if k not in bilgi]
                sonuc.append(("gcp → service_account_json", not eksik,
                              "" if not eksik else f"JSON'da eksik alan: {', '.join(eksik)}"))
            except json.JSONDecodeError as e:
                sonuc.append(("gcp → service_account_json", False,
                              f"JSON okunamadı (satır {e.lineno}); dosyanın tamamı yapıştırılmamış olabilir"))
    return sonuc
