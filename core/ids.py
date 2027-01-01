"""Kimlik üretimi: önek + tarih + kısa rastgele, ör. SAT-20261209-4F2A9C1B."""
from __future__ import annotations

import re
import secrets
from datetime import datetime

from utils.tarih import simdi

# Kayıt türü -> önek (tek kaynak)
ONEKLER = {
    "urun": "URN",
    "varyant": "VAR",
    "cari": "CAR",
    "SATIS": "SAT",
    "ALIS": "ALS",
    "TAHSILAT": "THS",
    "ODEME": "ODM",
    "GIDER": "GDR",
    "STOK_DUZELTME": "SYM",
    "ACILIS": "ACL",
    "VIRMAN": "VRM",
    "IADE": "IAD",
    "DEVIR": "DVR",
    "KART_ODEME": "KKO",
    "DEPO_CIKIS": "DCK",
    "DEPO_GIRIS": "DGR",
    "CARI_VIRMAN": "CVR",
    "SATIS_IADE": "SIA",
    "ALIS_IADE": "AIA",
    "kart": "KRT",
    "banka": "BNK",
    "kart_hareket": "KKH",
    "satir": "STR",
    "stok_hareket": "STH",
    "kasa_hareket": "KSH",
    "cari_hareket": "CRH",
    "taksit": "TKS",
    "teslimat": "TSL",
    "dagitim": "DGT",
    "iptal": "IPT",
    "urun_parca": "PRC",
    "siparis": "SPR",
    "siparis_satir": "SPS",
    "siparis_teslim": "SPT",
}

# 8 onaltılık hane (~4,3 milyar olasılık/gün) + aynı süreçte tekrar koruması.
RASTGELE_HANE = 8
_verilenler: set[str] = set()


def yeni_id(tur_veya_onek: str, zaman: datetime | None = None) -> str:
    onek = ONEKLER.get(tur_veya_onek, tur_veya_onek)
    if not onek or not onek.isalnum():
        raise ValueError(f"Geçersiz kimlik öneki: {tur_veya_onek!r}")
    zaman = zaman or simdi()
    while True:
        rastgele = secrets.token_hex(RASTGELE_HANE // 2).upper()
        kimlik = f"{onek.upper()}-{zaman:%Y%m%d}-{rastgele}"
        if kimlik not in _verilenler:
            _verilenler.add(kimlik)
            return kimlik


# ---------------------------------------------------------------------------
# Düzenlenen fatura: kimliği eskisinden türetilir (SAT-20261228-4F2A9C1B-D7C3E); ikisi
# aynı faturanın sürümleridir, fiş numaraları aynı kalır (services/dokum._fis_nolari).
# ---------------------------------------------------------------------------
_DUZENLEME_EKI = re.compile(r"-D[0-9A-F]{4}$")


def asil_id(islem_id: str) -> str:
    """Düzenlenmiş faturanın ilk sürümünün kimliği (düzenlenmemişse kendisi)."""
    return _DUZENLEME_EKI.sub("", str(islem_id))


def duzenleme_id(islem_id: str) -> str:
    """Faturanın bir sonraki sürümünün kimliği. Rastgele ek: iki kişi aynı anda düzenlerse
    ikincisi "zaten kayıtlı" sanılmaz, hata alır."""
    return f"{asil_id(islem_id)}-D{secrets.token_hex(2).upper()}"
