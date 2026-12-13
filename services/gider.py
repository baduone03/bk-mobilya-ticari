"""GİDER: kasa − tutar, gider_kategori zorunlu, cari yok (CLAUDE.md §5)."""
from __future__ import annotations

from datetime import datetime

from core import schema
from core.repo import Repo
from services import aktarim, banka, kart
from services.ortak import YazmaPaketi, islem_servisi, log_satiri, metin, zorunlu
from services.ortak import tutar as tutar_dogrula
from utils.para import tl
from utils.tarih import iso_zaman


@islem_servisi("GIDER")
def gider(repo: Repo, kullanici: str, *, kategori: str, tutar, odeme_hesabi: str,
          aciklama: str = "", aktarim_cari_id: str | None = None, banka_id: str = "",
          zaman: datetime | None = None, islem_id: str) -> str:
    """odeme_hesabi = CARI: gideri bir cari bizim yerimize ödedi (ona alacak yazılır)."""
    kategori = zorunlu(kategori, "Gider kategorisi")
    miktar = tutar_dogrula(tutar, "Tutar")
    karsi = None
    if aktarim.aktarim_mi(odeme_hesabi):
        hesap = aktarim.CARI
        karsi = aktarim.karsi_cari(repo, aktarim_cari_id)
    else:
        hesap = kart.odeme_hesabi_coz(repo, odeme_hesabi, miktar)
    bid = "" if karsi else banka.hesap_bankasi(repo, hesap, banka_id)
    tarih = iso_zaman(zaman) if zaman else iso_zaman()

    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": "GIDER", "cari_id": "",
        "ara_toplam": miktar, "indirim": 0, "toplam": miktar, "pesinat": 0,
        "odeme_hesabi": hesap, "gider_kategori": kategori,
        "aciklama": metin(aciklama), "kullanici": kullanici, "iptal": 0,
    })
    if karsi is None:
        kart.cikis_ekle(p, hesap, miktar, tarih=tarih, islem_id=islem_id,
                        aciklama=f"Gider: {kategori}", banka_id=bid)
    else:
        aktarim.hareket_ekle(p, karsi, giris=False, tutar=miktar, tarih=tarih, islem_id=islem_id,
                             aciklama=f"Cariye aktarım: {kategori} gideri")
    yer = f"→ {metin(karsi['ad'])} hesabından" if karsi else kart.hesap_adi(repo, hesap, bid)
    p.ekle(schema.LOG, log_satiri(kullanici, "GIDER", islem_id,
                                  f"{kategori} {tl(miktar)} ({yer})"))
    p.yaz(repo)
    return islem_id
