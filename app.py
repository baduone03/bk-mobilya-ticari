"""BK Mobilya Ticari Program — giriş noktası.

Yerel deneme (girişsiz, bellek içi sahte veri):
    APP_MODE=demo streamlit run app.py
    APP_MODE=demo DEMO_VERI=1 streamlit run app.py   # sahte örnek veriyle
"""
import os

import streamlit as st

st.set_page_config(page_title="BK Mobilya", page_icon="🪑", layout="wide")

from core.auth import giris_kontrolu  # noqa: E402
from core.repo import RepoHatasi, demo_modu, get_repo  # noqa: E402
from views.ortak import kalici_durumu_koru, stil_yukle  # noqa: E402

stil_yukle()

# 1) Yetki kontrolü: her sayfadan ÖNCE çalışır.
kullanici = giris_kontrolu()
st.session_state["kullanici"] = kullanici

# 2) Veri bağlantısı
try:
    st.session_state["repo"] = get_repo()
    if demo_modu() and os.environ.get("DEMO_VERI") == "1" and not st.session_state["repo"].read("urunler"):
        from scripts.seed_demo import demo_veri_yukle  # yalnızca bellekteki demo repoya
        demo_veri_yukle(st.session_state["repo"])
except RepoHatasi as e:
    st.error(str(e))
    st.stop()
except Exception:
    st.error("Veri tablosuna bağlanılamadı. Ayarları (secrets) kontrol edin.")
    st.stop()

# Adımlı formların (satış) değerleri sayfa/adım değişince kaybolmasın
kalici_durumu_koru()

# 3) Kenar menüsü
with st.sidebar:
    st.markdown("### 🪑 BK Mobilya")
    if demo_modu():
        st.warning("DEMO MODU — veriler bellekte, kalıcı değil.")
    st.caption(kullanici)
    if not demo_modu():
        st.button("Çıkış yap", on_click=st.logout)

sayfalar = [
    st.Page("views/ana_sayfa.py", title="Ana Sayfa", icon="🏠", default=True),
    st.Page("views/islem_gir.py", title="İşlem Gir", icon="➕"),
    st.Page("views/stok.py", title="Stok", icon="📦"),
    st.Page("views/taksitler.py", title="Taksitler", icon="📅"),
    st.Page("views/cariler.py", title="Cariler", icon="👥"),
    st.Page("views/kasa.py", title="Kasa", icon="💰"),
    st.Page("views/teslimat.py", title="Teslimat", icon="🚚"),
    st.Page("views/raporlar.py", title="Raporlar", icon="📊"),
    st.Page("views/ayarlar.py", title="Ayarlar", icon="⚙️"),
]

st.navigation(sayfalar).run()
