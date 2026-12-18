"""Testler için ortak kurulum ve hesaplama yardımcıları."""
from collections import defaultdict
from decimal import Decimal

from core import schema
from services import cari, stok

K = "test@example.com"


def kasa(repo) -> dict:
    t = defaultdict(lambda: Decimal("0"))
    for h in repo.read(schema.KASA_HAREKETLERI):
        t[h["hesap"]] += Decimal(str(h["tutar"]))
    return dict(t)


def katalog(repo, *, stoklar=(5, 1)):
    """Bir ürün, iki varyant (A: alış 1000/satış 1500, B: alış 400/satış 650)."""
    uid = stok.urun_ekle(repo, K, ad="Koltuk Takımı", kategori="Salon")
    a = stok.varyant_ekle(repo, K, urun_id=uid, renk="Gri", ebat="3+3+1",
                          alis_fiyat=1000, satis_fiyat=1500, acilis_stogu=stoklar[0])
    b = stok.varyant_ekle(repo, K, urun_id=uid, renk="Krem", ebat="3+2",
                          alis_fiyat=400, satis_fiyat=650, acilis_stogu=stoklar[1])
    return uid, a, b


def eski_perakende(repo):
    """Eski tablolardaki 'Perakende Müşteri' satırı (artık oluşturulmuyor)."""
    repo.append_rows(schema.CARILER, [{
        "cari_id": schema.PERAKENDE_CARI_ID, "tip": "MUSTERI", "ad": schema.PERAKENDE_CARI_AD}])
    return schema.PERAKENDE_CARI_ID


def musteri(repo, ad="Ayşe Yılmaz", tel="05321234567", adres="Atakum, Samsun"):
    return cari.cari_ekle(repo, K, tip="MUSTERI", ad=ad, telefon=tel, adres=adres)


def tedarikci(repo, ad="Kaya Mobilya"):
    return cari.cari_ekle(repo, K, tip="TEDARIKCI", ad=ad)
