"""Giriş ve e-posta beyaz listesi.

`giris_kontrolu()` app.py'nin en başında, her sayfadan önce çağrılır.
Yetkisiz kullanıcıda `st.stop()` ile sayfanın geri kalanı hiç çalışmaz.
"""
from __future__ import annotations

from typing import Iterable

from core.repo import demo_modu
from utils.marka import marka_html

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


def _kurulum_yardimcisi(st) -> None:
    """Secrets hiç girilmemişken: yapıştırılacak secrets metnini hazırlar (değer saklamaz)."""
    from core import kurulum

    st.html(marka_html("2rem", "3.6rem"))
    st.title("İlk kurulum")
    st.info("Bu ekran yalnızca uygulamaya henüz ayar (secrets) girilmemişken görünür. "
            "Girdiğiniz bilgiler hiçbir yere kaydedilmez; size kopyalamanız için metin üretilir. "
            "Adımların ayrıntısı: depodaki KURULUM.md.")
    st.caption("Secrets'a bir şey girdiğiniz halde bu ekranı görüyorsanız metin okunamıyor demektir; "
               "adresin sonuna ?tani=1 ekleyerek hatanın satırını görün.")
    try:
        adres = str(st.context.url or "")
    except Exception:
        adres = ""
    with st.form("kurulum"):
        uygulama = st.text_input("Uygulama adresi *", value=adres.split("?")[0],
                                 help="Tarayıcının adres çubuğundaki adres (https://…streamlit.app).")
        uri = kurulum.yonlendirme_adresi(uygulama)
        if uri:
            st.caption(f"Google Cloud'da 'Authorized redirect URI' olarak bunu girin: `{uri}`")
        tablo = st.text_input("Google Sheets tablo adresi *",
                              placeholder="https://docs.google.com/spreadsheets/d/…/edit")
        epostalar = st.text_area("Giriş yapacak Gmail adresleri *", height=80,
                                 placeholder="birinci@gmail.com, ikinci@gmail.com")
        client_id = st.text_input("OAuth Client ID *", placeholder="….apps.googleusercontent.com")
        client_secret = st.text_input("OAuth Client secret *", type="password")
        servis_json = st.text_area("Servis hesabı JSON dosyasının tamamı *", height=160,
                                   placeholder='{ "type": "service_account", … }')
        hazirla = st.form_submit_button("Secrets metnini hazırla", type="primary")
    if not hazirla:
        return
    sonuc = kurulum.secrets_metni(tablo=tablo, epostalar=epostalar, uygulama_adresi=uygulama,
                                  client_id=client_id, client_secret=client_secret,
                                  servis_json=servis_json)
    if sonuc.hatalar:
        for h in sonuc.hatalar:
            st.error(h)
        return
    sorunlu = [(a, n) for a, ok, n in sonuc.kontroller if not ok]
    for a, n in sorunlu:
        st.warning(f"{a}: {n}")
    st.success("Hazır. Aşağıdaki metnin tamamını kopyalayın (sağ üstteki kopyala simgesi).")
    st.code(sonuc.metin, language="toml")
    st.markdown(
        f"1. Google Sheets tablosunu **{sonuc.servis_hesabi}** adresiyle *Düzenleyen* olarak paylaşın.\n"
        "2. share.streamlit.io → bu uygulama → **⋮ → Settings → Secrets** → metni yapıştırın → **Save**.\n"
        "3. Bir dakika sonra bu sayfayı yenileyin: giriş ekranı gelmelidir.")


def giris_kontrolu() -> str:
    """Giriş yapmış ve yetkili kullanıcının e-postasını döner; aksi halde sayfayı durdurur.

    APP_MODE=demo ise giriş istenmez (yalnızca yerel deneme; veri bellekte, sahte).
    """
    import streamlit as st

    if demo_modu():
        return DEMO_KULLANICI

    from core.kurulum import secrets_girilmis_mi
    if not secrets_girilmis_mi(lambda: st.secrets):
        if st.query_params.get("tani") == "1":
            st.html(marka_html("2rem", "3.6rem"))
            _tani_goster(st)
        else:
            _kurulum_yardimcisi(st)
        st.stop()

    if not st.user.get("is_logged_in", False):
        st.html(marka_html("2rem", "3.6rem"))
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
