"""BK Mobilya Ticari Program — giriş noktası.

Yerel deneme (girişsiz, bellek içi sahte veri):
    APP_MODE=demo streamlit run app.py
    APP_MODE=demo DEMO_VERI=1 streamlit run app.py   # sahte örnek veriyle
"""
import os
import sys
from pathlib import Path

import streamlit as st

_IKON = Path(__file__).resolve().parent / "static" / "icon-192.png"
st.set_page_config(page_title="BK Mobilya", page_icon=str(_IKON) if _IKON.exists() else "🪑",
                   layout="wide")

# Streamlit Cloud yeni kodu çalışan sürecin üstüne çeker; app.py yeniden okunur ama
# daha önce yüklenmiş core/services/views/utils modülleri bellekte ESKİ haliyle kalır
# (ImportError veya sessizce eski+yeni kodun karışması). Kod dosyaları değiştiyse
# projenin modüllerini ve önbellekleri atıp yeniden yükle.
_KOK = Path(__file__).resolve().parent
_PAKETLER = ("core", "services", "views", "utils")


def _kod_surumu() -> str:
    return str(max((p.stat().st_mtime_ns for d in _PAKETLER for p in (_KOK / d).glob("*.py")),
                   default=0))


_surum = _kod_surumu()
if os.environ.get("BK_KOD_SURUMU") != _surum:
    for _ad, _mod in list(sys.modules.items()):
        _dosya = getattr(_mod, "__file__", None) or ""
        if _ad.split(".")[0] in _PAKETLER and _dosya.startswith(str(_KOK)):
            del sys.modules[_ad]
    st.cache_resource.clear()  # eski sınıftan üretilmiş SheetsRepo örneği kalmasın
    st.cache_data.clear()
os.environ["BK_KOD_SURUMU"] = _surum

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
    st.Page("views/siparisler.py", title="Siparişler", icon="📝"),
    st.Page("views/taksitler.py", title="Taksitler", icon="📅"),
    st.Page("views/cariler.py", title="Cariler", icon="👥"),
    st.Page("views/kasa.py", title="Kasa", icon="💰"),
    st.Page("views/kartlar.py", title="Kredi Kartları", icon="💳"),
    st.Page("views/teslimat.py", title="Teslimat", icon="🚚"),
    st.Page("views/raporlar.py", title="Raporlar", icon="📊"),
    st.Page("views/ayarlar.py", title="Ayarlar", icon="⚙️"),
]

st.navigation(sayfalar).run()
