"""MÜŞTERİYE İADE (IADE): alacaklı müşteriye para geri ödenir (CLAUDE.md §5).

Kasa − tutar, cari borç + tutar. Müşterinin alacağı (bakiyesi eksi olan kısım) aşılamaz.
Taksitlere dokunmaz. İptal ile ters kaydı alınabilir.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import aktarim, cari
from services.ortak import (
    SIFIR, IsKuraliHatasi, YazmaPaketi, islem_servisi, kasa_hesabi, log_satiri, metin, silinmis_cari_engeli,
)
from services.ortak import tutar as tutar_dogrula
from utils.para import tl, yuvarla
from utils.tarih import iso_zaman


def iade_edilebilir(repo: Repo, cari_id: str) -> Decimal:
    """Müşterinin alacağı: bakiye eksiyse mutlak değeri, değilse 0."""
    return yuvarla(max(-cari.bakiye(repo, metin(cari_id)), SIFIR))


def asim_uyarisi(repo: Repo, cari_id: str, tutar) -> str | None:
    """İade tutarı alacağı aşıyorsa kullanıcıya gösterilecek metin (kayıt engellenir)."""
    alacak = iade_edilebilir(repo, cari_id)
    if alacak <= 0:
        return "Bu müşterinin alacağı yok; iade yapılamaz."
    if yuvarla(tutar) > alacak:
        return (f"İade tutarı ({tl(tutar)}) müşterinin alacağını ({tl(alacak)}) aşamaz. "
                f"En fazla {tl(alacak)} iade edilebilir.")
    return None


@islem_servisi("IADE")
def iade(repo: Repo, kullanici: str, *, cari_id: str, tutar, odeme_hesabi: str,
         aciklama: str = "", aktarim_cari_id: str | None = None,
         zaman: datetime | None = None, islem_id: str) -> str:
    """odeme_hesabi = CARI: iadeyi başka bir cari yaptı / alacak başka cariye aktarıldı
    (karşı cariye alacak yazılır)."""
    if not metin(cari_id):
        raise IsKuraliHatasi("Müşteri seçin.")
    c = repo.find(schema.CARILER, metin(cari_id))
    if c is None:
        raise IsKuraliHatasi("Müşteri bulunamadı.")
    silinmis_cari_engeli(c)
    if metin(c["tip"]) != "MUSTERI":
        raise IsKuraliHatasi("İade yalnızca müşteriye yapılır.")
    miktar = tutar_dogrula(tutar, "İade tutarı")
    karsi = None
    if aktarim.aktarim_mi(odeme_hesabi):
        hesap = aktarim.CARI
        karsi = aktarim.karsi_cari(repo, aktarim_cari_id, haric=c["cari_id"])
    else:
        hesap = kasa_hesabi(odeme_hesabi)
    uyari = asim_uyarisi(repo, c["cari_id"], miktar)
    if uyari:
        raise IsKuraliHatasi(uyari)
    tarih = iso_zaman(zaman) if zaman else iso_zaman()

    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": "IADE", "cari_id": c["cari_id"],
        "ara_toplam": miktar, "indirim": 0, "toplam": miktar, "pesinat": 0,
        "odeme_hesabi": hesap, "aciklama": metin(aciklama), "kullanici": kullanici, "iptal": 0,
    })
    if karsi is None:
        p.ekle(schema.KASA_HAREKETLERI, {
            "hareket_id": yeni_id("kasa_hareket"), "tarih": tarih, "hesap": hesap,
            "tutar": -miktar, "islem_id": islem_id, "aciklama": "Müşteriye iade",
        })
    p.ekle(schema.CARI_HAREKETLERI, {
        "hareket_id": yeni_id("cari_hareket"), "tarih": tarih, "cari_id": c["cari_id"],
        "borc": miktar, "alacak": 0, "islem_id": islem_id,
        "aciklama": "İade" if karsi is None else f"İade ({metin(karsi['ad'])} hesabına aktarıldı)",
    })
    if karsi is not None:
        aktarim.hareket_ekle(p, karsi, giris=False, tutar=miktar, tarih=tarih, islem_id=islem_id,
                             aciklama=f"Cariye aktarım: {metin(c['ad'])} iadesi")
    yer = f"→ {metin(karsi['ad'])}" if karsi else f"({hesap})"
    p.ekle(schema.LOG, log_satiri(kullanici, "IADE", islem_id, f"{tl(miktar)} {yer}"))
    p.yaz(repo)
    return islem_id
