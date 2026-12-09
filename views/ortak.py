"""Ekranların ortak arayüz yardımcıları (sayfa değildir, menüde yer almaz).

İş kuralı içermez; yalnızca gösterim ve gönderim akışı.
"""
from __future__ import annotations

import logging
import time
from decimal import Decimal
from typing import Any, Callable

import streamlit as st

from core.repo import Repo, RepoHatasi
from services.ortak import IsKuraliHatasi
from utils.para import yuvarla

_log = logging.getLogger("bk_mobilya")
_TEKRAR_SURESI = 10  # sn: aynı içerik bu süre içinde tekrar gönderilirse yok sayılır


def repo() -> Repo:
    return st.session_state["repo"]


def kullanici() -> str:
    return st.session_state["kullanici"]


def bekleyen_bildirimi_goster() -> None:
    """Bir önceki çalıştırmada kaydedilen işlemin onayını gösterir (rerun sonrası)."""
    mesaj = st.session_state.pop("_bildirim", None)
    if mesaj:
        st.toast(mesaj, icon="✅")
    uyari = st.session_state.pop("_uyari", None)
    if uyari:
        st.warning(uyari)


def kaydet(anahtar: str, islem: Callable[[], Any], *, basari: str | Callable[[Any], str],
           imza: Any = None, yenile: bool = True, uyari: str | None = None) -> Any:
    """Kaydı kilitli ve tek sefer çalıştırır; hatayı Türkçe gösterir.

    - Kilit: aynı anahtarla çalışan bir kayıt varken ikincisi başlamaz.
    - imza: aynı içerik kısa süre içinde ikinci kez gönderilirse (çift tıklama) yok sayılır.
    - Başarıda onay mesajı saklanır ve sayfa yenilenir (listeler güncel görünsün).
    - basari: metin ya da işlemin sonucunu alıp metin üreten fonksiyon.
    - uyari: kayıt başarılıysa yenilemeden sonra gösterilecek (engellemeyen) uyarı.
    """
    kilit = f"_kilit_{anahtar}"
    son = f"_son_{anahtar}"
    if st.session_state.get(kilit):
        st.warning("Kayıt sürüyor, lütfen bekleyin.")
        return None
    if imza is not None:
        onceki = st.session_state.get(son)
        if onceki and onceki[0] == imza and time.time() - onceki[1] < _TEKRAR_SURESI:
            st.info("Bu kayıt az önce kaydedildi; tekrar gönderilmedi.")
            return None

    st.session_state[kilit] = True
    try:
        sonuc = islem()
    except (IsKuraliHatasi, RepoHatasi) as e:
        st.error(str(e))
        return None
    except Exception:
        _log.exception("Beklenmeyen hata (%s)", anahtar)
        st.error("Beklenmeyen bir hata oluştu. Kayıt tamamlanmamış olabilir; "
                 "listeyi kontrol edip tekrar deneyin.")
        return None
    finally:
        st.session_state[kilit] = False

    if imza is not None:
        st.session_state[son] = (imza, time.time())
    mesaj = basari(sonuc) if callable(basari) else basari
    st.session_state["_bildirim"] = mesaj
    if uyari:
        st.session_state["_uyari"] = uyari
    if yenile:
        st.rerun()
    st.toast(mesaj, icon="✅")
    return sonuc


def metrik(kap, etiket: str, deger, alt: str | None = None) -> None:
    """st.metric + altında gri açıklama (delta oku olmadan; eski sürümlerle uyumlu)."""
    kap.metric(etiket, deger)
    if alt:
        kap.caption(alt)


def tutar_girisi(etiket: str, *, key: str, deger=0, yardim: str | None = None) -> Decimal:
    """TL tutarı girişi (st.number_input); Decimal olarak 2 haneye yuvarlanmış döner."""
    v = st.number_input(
        f"{etiket} (₺)", min_value=0.0, value=float(yuvarla(deger)), step=1.0,
        format="%.2f", key=key, help=yardim,
    )
    return yuvarla(v)


def adet_girisi(etiket: str, *, key: str, deger: int = 0, en_az: int = 0,
                yardim: str | None = None) -> int:
    return int(st.number_input(etiket, min_value=en_az, value=int(deger), step=1,
                               format="%d", key=key, help=yardim))
