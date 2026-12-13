"""DEVİR (DEVIR): programdan önceki cari bakiyelerin (eski borç/alacak) aktarılması.

CLAUDE.md §5 DEVİR:
- Kasa ve stok hareketi YAZMAZ; satış/kâr raporlarına girmez. Yalnızca cari hareketi.
- Yön carinin durumuna göredir:
    bize_borclu=True  → cari borç + tutar  (müşteri bize borçlu / tedarikçide avansımız)
    bize_borclu=False → cari alacak + tutar (müşteri avansı / tedarikçiye borcumuz)
- Bize borçlu MÜŞTERİDE isteğe bağlı taksit planı: kalan tutar taksit sayısına bölünür
  (kuruş farkı son taksite), vadeler aylık. Eski taksitler için ilk vade geçmiş bir tarih
  olabilir; o taksitler hemen "geciken" görünür. Tahsilatlar bu taksitlere de dağıtılır.
- Devir tarihi ileri olamaz; o günün 00:00'ına yazılır.
- İptal edilebilir: cari hareketi ters kaydı alınır, taksitler IPTAL olur.
"""
from __future__ import annotations

from datetime import date, datetime, time

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import taksit
from services.ortak import (
    IsKuraliHatasi, YazmaPaketi, aktif_mi, islem_servisi, log_satiri, metin, tamsayi, silinmis_cari_engeli,
)
from services.ortak import tutar as tutar_dogrula
from utils.para import tl
from utils.tarih import TZ, bugun, iso_zaman

YON_ADLARI = {
    ("MUSTERI", True): "Müşteri bize borçlu",
    ("MUSTERI", False): "Biz müşteriye borçluyuz",
    ("TEDARIKCI", True): "Tedarikçi bize borçlu",
    ("TEDARIKCI", False): "Tedarikçiye borcumuz",
}


def onceki_devirler(repo: Repo, cari_id: str) -> list[dict]:
    """Bu cariye girilmiş, iptal edilmemiş devirler (mükerrer giriş uyarısı için)."""
    return [i for i in repo.read(schema.ISLEMLER)
            if metin(i["tip"]) == "DEVIR" and str(i["cari_id"]) == metin(cari_id)
            and not aktif_mi(i["iptal"])]


def plan_onizleme(tutar, taksit_sayisi, ilk_vade: date) -> list[taksit.PlanSatiri]:
    return taksit.plan_olustur(tutar_dogrula(tutar, "Devir tutarı"), taksit_sayisi, ilk_vade)


@islem_servisi("DEVIR")
def devir(repo: Repo, kullanici: str, *, cari_id: str, tutar, bize_borclu: bool,
          tarih: date | None = None, taksit_sayisi=0, ilk_vade: date | None = None,
          aciklama: str = "", islem_id: str) -> str:
    """Cariye devir bakiyesi girer; taksit_sayisi > 0 ise (yalnızca bize borçlu müşteri)
    taksit planı da açılır."""
    c = repo.find(schema.CARILER, metin(cari_id)) if metin(cari_id) else None
    if c is None:
        raise IsKuraliHatasi("Cari seçin.")
    silinmis_cari_engeli(c)
    if metin(c["cari_id"]) == schema.PERAKENDE_CARI_ID:
        raise IsKuraliHatasi("Perakende Müşteri'ye devir girilemez; müşteriyi adıyla kaydedin.")
    tip = metin(c["tip"])
    miktar = tutar_dogrula(tutar, "Devir tutarı")
    gun = tarih or bugun()
    if gun > bugun():
        raise IsKuraliHatasi("Devir tarihi ileri bir tarih olamaz.")
    n = tamsayi(taksit_sayisi or 0, "Taksit sayısı", en_az=0)
    plan: list[taksit.PlanSatiri] = []
    if n > 0:
        if tip != "MUSTERI" or not bize_borclu:
            raise IsKuraliHatasi("Taksit planı yalnızca bize borçlu müşteri için açılabilir.")
        if ilk_vade is None:
            raise IsKuraliHatasi("İlk vade tarihini seçin.")
        plan = taksit.plan_olustur(miktar, n, ilk_vade)

    zaman = iso_zaman(datetime.combine(gun, time(0, 0), tzinfo=TZ))
    yon = YON_ADLARI[(tip, bool(bize_borclu))]
    cid = c["cari_id"]

    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": zaman, "tip": "DEVIR", "cari_id": cid,
        "ara_toplam": miktar, "indirim": 0, "toplam": miktar, "pesinat": 0,
        "odeme_hesabi": "YOK", "aciklama": metin(aciklama) or yon,
        "kullanici": kullanici, "iptal": 0,
    })
    p.ekle(schema.CARI_HAREKETLERI, {
        "hareket_id": yeni_id("cari_hareket"), "tarih": zaman, "cari_id": cid,
        "borc": miktar if bize_borclu else 0, "alacak": 0 if bize_borclu else miktar,
        "islem_id": islem_id, "aciklama": f"Devir: {yon}",
    })
    for ps in plan:
        p.ekle(schema.TAKSITLER, {
            "taksit_id": yeni_id("taksit"), "islem_id": islem_id, "cari_id": cid,
            "sira": ps.sira, "vade": ps.vade, "tutar": ps.tutar, "odenen": 0,
            "durum": "BEKLIYOR", "son_odeme_tarihi": "",
        })
    detay = f"{yon} {tl(miktar)}" + (f", {len(plan)} taksit" if plan else "")
    p.ekle(schema.LOG, log_satiri(kullanici, "DEVIR", islem_id, detay))
    p.yaz(repo)
    return islem_id
