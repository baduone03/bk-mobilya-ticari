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


def _giris() -> None:
    """st.login'i çağırır; hata olursa (ör. secrets [auth] okunamazsa) Türkçe mesaj bırakır."""
    import streamlit as st

    st.session_state.pop("_giris_hatasi", None)
    try:
        st.login()
    except Exception as e:  # mesajda sır değeri olmaması için yalnızca tür gösterilir
        st.session_state["_giris_hatasi"] = (
            f"Giriş başlatılamadı ({type(e).__name__}). Ayarlarda sorun var; "
            "adresin sonuna ?tani=1 ekleyerek kontrol edin."
        )


def _tani_goster(st) -> None:
    from core.tani import secrets_tanisi

    st.subheader("Kurulum kontrolü")
    st.caption("Sır değerleri gösterilmez; yalnızca doğru okunup okunmadıkları.")
    for ad, ok, aciklama in secrets_tanisi(lambda: st.secrets):
        st.write(f"{'✅' if ok else '❌'} **{ad}**" + (f" — {aciklama}" if aciklama else ""))


def giris_kontrolu() -> str:
    """Giriş yapmış ve yetkili kullanıcının e-postasını döner; aksi halde sayfayı durdurur.

    APP_MODE=demo ise giriş istenmez (yalnızca yerel deneme; veri bellekte, sahte).
    """
    import streamlit as st

    if demo_modu():
        return DEMO_KULLANICI

    if not st.user.get("is_logged_in", False):
        st.title("BK Mobilya")
        if st.query_params.get("tani") == "1":
            _tani_goster(st)
            st.stop()
        st.write("Devam etmek için Google hesabınızla giriş yapın.")
        st.button("Google ile giriş yap", on_click=_giris, type="primary")
        if st.session_state.get("_giris_hatasi"):
            st.error(st.session_state["_giris_hatasi"])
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
