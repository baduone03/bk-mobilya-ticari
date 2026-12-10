"""GİDER: kasa − tutar, gider_kategori zorunlu, cari yok (CLAUDE.md §5)."""
from __future__ import annotations

from datetime import datetime

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services.ortak import YazmaPaketi, islem_servisi, kasa_hesabi, log_satiri, metin, zorunlu
from services.ortak import tutar as tutar_dogrula
from utils.para import tl
from utils.tarih import iso_zaman


@islem_servisi("GIDER")
def gider(repo: Repo, kullanici: str, *, kategori: str, tutar, odeme_hesabi: str,
          aciklama: str = "", zaman: datetime | None = None, islem_id: str) -> str:
    kategori = zorunlu(kategori, "Gider kategorisi")
    miktar = tutar_dogrula(tutar, "Tutar")
    hesap = kasa_hesabi(odeme_hesabi)
    tarih = iso_zaman(zaman) if zaman else iso_zaman()

    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": "GIDER", "cari_id": "",
        "ara_toplam": miktar, "indirim": 0, "toplam": miktar, "pesinat": 0,
        "odeme_hesabi": hesap, "gider_kategori": kategori,
        "aciklama": metin(aciklama), "kullanici": kullanici, "iptal": 0,
    })
    p.ekle(schema.KASA_HAREKETLERI, {
        "hareket_id": yeni_id("kasa_hareket"), "tarih": tarih, "hesap": hesap,
        "tutar": -miktar, "islem_id": islem_id, "aciklama": f"Gider: {kategori}",
    })
    p.ekle(schema.LOG, log_satiri(kullanici, "GIDER", islem_id,
                                  f"{kategori} {tl(miktar)} ({hesap})"))
    p.yaz(repo)
    return islem_id
