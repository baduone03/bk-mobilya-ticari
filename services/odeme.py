"""ÖDEME (tedarikçiye para): kasa − tutar, cari borç + tutar (CLAUDE.md §5)."""
from __future__ import annotations

from datetime import datetime

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import aktarim, banka, kart
from services.ortak import IsKuraliHatasi, YazmaPaketi, islem_servisi, log_satiri, metin
from services.ortak import silinmis_cari_engeli
from services.ortak import tutar as tutar_dogrula
from utils.para import tl
from utils.tarih import iso_zaman


def _yer(repo: Repo, hesap: str, karsi: dict | None, banka_id: str = "") -> str:
    return (f"→ {metin(karsi['ad'])} hesabından" if karsi
            else kart.hesap_adi(repo, hesap, banka_id))


@islem_servisi("ODEME")
def odeme(repo: Repo, kullanici: str, *, cari_id: str, tutar, odeme_hesabi: str,
          aciklama: str = "", aktarim_cari_id: str | None = None, banka_id: str = "",
          zaman: datetime | None = None, islem_id: str) -> str:
    """odeme_hesabi = CARI: ödemeyi başka bir cari bizim yerimize yaptı (ona alacak yazılır)."""
    if not metin(cari_id):
        raise IsKuraliHatasi("Tedarikçi seçin.")
    c = repo.find(schema.CARILER, metin(cari_id))
    if c is None:
        raise IsKuraliHatasi("Tedarikçi bulunamadı.")
    silinmis_cari_engeli(c)
    if metin(c["tip"]) != "TEDARIKCI":
        raise IsKuraliHatasi("Ödeme yalnızca tedarikçiye yapılır; müşteriden para için Tahsilat'ı kullanın.")
    miktar = tutar_dogrula(tutar, "Tutar")
    karsi = None
    if aktarim.aktarim_mi(odeme_hesabi):
        hesap = aktarim.CARI
        karsi = aktarim.karsi_cari(repo, aktarim_cari_id, haric=c["cari_id"])
    else:
        hesap = kart.odeme_hesabi_coz(repo, odeme_hesabi, miktar)
    bid = "" if karsi else banka.hesap_bankasi(repo, hesap, banka_id)
    tarih = iso_zaman(zaman) if zaman else iso_zaman()

    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": "ODEME", "cari_id": c["cari_id"],
        "ara_toplam": miktar, "indirim": 0, "toplam": miktar, "pesinat": 0,
        "odeme_hesabi": hesap, "aciklama": metin(aciklama), "kullanici": kullanici,
        "iptal": 0,
    })
    if karsi is None:
        kart.cikis_ekle(p, hesap, miktar, tarih=tarih, islem_id=islem_id,
                        aciklama=f"Tedarikçiye ödeme: {metin(c['ad'])}", banka_id=bid)
    p.ekle(schema.CARI_HAREKETLERI, {
        "hareket_id": yeni_id("cari_hareket"), "tarih": tarih, "cari_id": c["cari_id"],
        "borc": miktar, "alacak": 0, "islem_id": islem_id,
        "aciklama": "Ödeme" if karsi is None else f"Ödeme ({metin(karsi['ad'])} hesabından)",
    })
    if karsi is not None:
        aktarim.hareket_ekle(p, karsi, giris=False, tutar=miktar, tarih=tarih, islem_id=islem_id,
                             aciklama=f"Cariye aktarım: {metin(c['ad'])} ödemesi")
    p.ekle(schema.LOG, log_satiri(kullanici, "ODEME", islem_id, f"{tl(miktar)} ({_yer(repo, hesap, karsi, bid)})"))
    p.yaz(repo)
    return islem_id
