"""CARİ VİRMAN (CARI_VIRMAN, önek CVR): iki cari arasında bakiye aktarımı (mahsup).

Kasa, kart ve stok hareketi YAZMAZ; raporlarda gelir/gider sayılmaz.
- Kaynak cariye cari ALACAK + tutar (kaynağın bakiyesi tutar kadar azalır),
  hedef cariye cari BORÇ + tutar (hedefin bakiyesi tutar kadar artar).
  Örnek: müşteri bize 10.000 borçlu, biz tedarikçiye 10.000 borçluyuz; kaynak = müşteri,
  hedef = tedarikçi → ikisinin hesabı da kapanır.
- Kaynak ile hedef aynı olamaz; Perakende Müşteri seçilemez; açıklama zorunlu.
- İptal genel iptal kuralıyla iki cari hareketini birlikte ters kaydeder.
"""
from __future__ import annotations

from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import cari
from services.ortak import IsKuraliHatasi, YazmaPaketi, islem_servisi, log_satiri, metin
from services.ortak import silinmis_cari_engeli
from services.ortak import tutar as tutar_dogrula
from utils.para import tl
from utils.tarih import iso_zaman


def onizleme(repo: Repo, kaynak_id: str, hedef_id: str, tutar) -> dict[str, tuple[Decimal, Decimal]]:
    """{cari_id: (önceki bakiye, sonraki bakiye)} — ekranda kayıttan önce gösterilir."""
    t = tutar_dogrula(tutar, "Tutar")
    k, h = cari.bakiye(repo, kaynak_id), cari.bakiye(repo, hedef_id)
    return {kaynak_id: (k, k - t), hedef_id: (h, h + t)}


@islem_servisi("CARI_VIRMAN")
def cari_virman(repo: Repo, kullanici: str, *, kaynak_id: str, hedef_id: str, tutar,
                aciklama: str, islem_id: str) -> str:
    kaynak = repo.find(schema.CARILER, metin(kaynak_id)) if metin(kaynak_id) else None
    hedef = repo.find(schema.CARILER, metin(hedef_id)) if metin(hedef_id) else None
    if kaynak is None or hedef is None:
        raise IsKuraliHatasi("İki cariyi de seçin.")
    silinmis_cari_engeli(kaynak)
    silinmis_cari_engeli(hedef)
    kid, hid = metin(kaynak["cari_id"]), metin(hedef["cari_id"])
    if kid == hid:
        raise IsKuraliHatasi("Aynı cari seçilemez; iki farklı cari seçin.")
    if schema.PERAKENDE_CARI_ID in (kid, hid):
        raise IsKuraliHatasi("Perakende Müşteri ile virman yapılamaz.")
    miktar = tutar_dogrula(tutar, "Tutar")

    zaman = iso_zaman()
    k_ad, h_ad = metin(kaynak["ad"]), metin(hedef["ad"])
    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": zaman, "tip": "CARI_VIRMAN", "cari_id": kid,
        "ara_toplam": miktar, "indirim": 0, "toplam": miktar, "pesinat": 0,
        "odeme_hesabi": "YOK", "aciklama": metin(aciklama),
        "kullanici": kullanici, "iptal": 0,
    })
    p.ekle(schema.CARI_HAREKETLERI, {
        "hareket_id": yeni_id("cari_hareket"), "tarih": zaman, "cari_id": kid,
        "borc": 0, "alacak": miktar, "islem_id": islem_id,
        "aciklama": f"Cari virman → {h_ad}",
    })
    p.ekle(schema.CARI_HAREKETLERI, {
        "hareket_id": yeni_id("cari_hareket"), "tarih": zaman, "cari_id": hid,
        "borc": miktar, "alacak": 0, "islem_id": islem_id,
        "aciklama": f"Cari virman ← {k_ad}",
    })
    p.ekle(schema.LOG, log_satiri(kullanici, "CARI_VIRMAN", islem_id,
                                  f"{k_ad} → {h_ad} {tl(miktar)}"))
    p.yaz(repo)
    return islem_id
