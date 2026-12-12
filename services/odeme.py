"""ÖDEME (tedarikçiye para): kasa − tutar, cari borç + tutar (CLAUDE.md §5)."""
from __future__ import annotations

from datetime import datetime

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import kart
from services.ortak import IsKuraliHatasi, YazmaPaketi, islem_servisi, log_satiri, metin
from services.ortak import tutar as tutar_dogrula
from utils.para import tl
from utils.tarih import iso_zaman


@islem_servisi("ODEME")
def odeme(repo: Repo, kullanici: str, *, cari_id: str, tutar, odeme_hesabi: str,
          aciklama: str = "", zaman: datetime | None = None, islem_id: str) -> str:
    if not metin(cari_id):
        raise IsKuraliHatasi("Tedarikçi seçin.")
    c = repo.find(schema.CARILER, metin(cari_id))
    if c is None:
        raise IsKuraliHatasi("Tedarikçi bulunamadı.")
    if metin(c["tip"]) != "TEDARIKCI":
        raise IsKuraliHatasi("Ödeme yalnızca tedarikçiye yapılır; müşteriden para için Tahsilat'ı kullanın.")
    miktar = tutar_dogrula(tutar, "Tutar")
    hesap = kart.odeme_hesabi_coz(repo, odeme_hesabi, miktar)
    tarih = iso_zaman(zaman) if zaman else iso_zaman()

    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": "ODEME", "cari_id": c["cari_id"],
        "ara_toplam": miktar, "indirim": 0, "toplam": miktar, "pesinat": 0,
        "odeme_hesabi": hesap, "aciklama": metin(aciklama), "kullanici": kullanici,
        "iptal": 0,
    })
    kart.cikis_ekle(p, hesap, miktar, tarih=tarih, islem_id=islem_id,
                    aciklama=f"Tedarikçiye ödeme: {metin(c['ad'])}")
    p.ekle(schema.CARI_HAREKETLERI, {
        "hareket_id": yeni_id("cari_hareket"), "tarih": tarih, "cari_id": c["cari_id"],
        "borc": miktar, "alacak": 0, "islem_id": islem_id, "aciklama": "Ödeme",
    })
    p.ekle(schema.LOG, log_satiri(kullanici, "ODEME", islem_id, f"{tl(miktar)} ({kart.hesap_adi(repo, hesap)})"))
    p.yaz(repo)
    return islem_id
