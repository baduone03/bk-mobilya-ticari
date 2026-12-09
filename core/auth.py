"""Giriş ve e-posta beyaz listesi.

`giris_kontrolu()` app.py'nin en başında, her sayfadan önce çağrılır.
Yetkisiz kullanıcıda `st.stop()` ile sayfanın geri kalanı hiç çalışmaz.
"""
from __future__ import annotations

from typing import Iterable

from core.repo import demo_modu

DEMO_KULLANICI = "demo@yerel"


def email_izinli(email: str | None, izinli: Iterable[str] | None) -> bool:
    """Büyük/küçük harf ve baştaki/sondaki boşluklardan bağımsız karşılaştırma."""
    if not email or not izinli:
        return False
    hedef = email.strip().lower()
    return any(hedef == str(e).strip().lower() for e in izinli if str(e).strip())


def giris_kontrolu() -> str:
    """Giriş yapmış ve yetkili kullanıcının e-postasını döner; aksi halde sayfayı durdurur.

    APP_MODE=demo ise giriş istenmez (yalnızca yerel deneme; veri bellekte, sahte).
    """
    import streamlit as st

    if demo_modu():
        return DEMO_KULLANICI

    if not st.user.get("is_logged_in", False):
        st.title("BK Mobilya")
        st.write("Devam etmek için Google hesabınızla giriş yapın.")
        st.button("Google ile giriş yap", on_click=st.login, type="primary")
        st.stop()

    email = st.user.get("email")
    try:
        izinli = st.secrets["app"]["allowed_emails"]
    except (KeyError, FileNotFoundError):
        izinli = []

    if not email_izinli(email, izinli):
        st.title("Yetkiniz yok")
        st.error("Bu hesabın programa erişim izni yok.")
        st.button("Çıkış yap", on_click=st.logout)
        st.stop()

    return email.strip().lower()
