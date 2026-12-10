"""KASA işlemleri: açılış bakiyesi ve virman (CLAUDE.md §5).

AÇILIŞ (ACILIS): hesabın başlangıç bakiyesi; yalnızca kasa hareketi (+) yazar.
  Her hesap için aynı anda tek geçerli açılış olur; değiştirmek için önce iptal edilir.
VİRMAN (VIRMAN): hesaplar arası aktarım; kaynak hesaba −, hedef hesaba + iki kasa
  hareketi. Toplam kasa değişmez; raporlarda gelir/gider sayılmaz.
İkisi de cari ve stok hareketi yazmaz ve İptal ile ters kaydı alınabilir.
"""
from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import rapor
from services.ortak import (
    IsKuraliHatasi, YazmaPaketi, aktif_mi, islem_servisi, kasa_hesabi, log_satiri, metin,
)
from services.ortak import tutar as tutar_dogrula
from utils.para import tl, yuvarla
from utils.tarih import TZ, bugun, iso_zaman

HESAP_AD = {"NAKIT": "Nakit", "BANKA": "Banka", "POS": "POS"}


def gecerli_acilislar(repo: Repo) -> dict[str, dict]:
    """Hesap -> iptal edilmemiş ACILIS işlemi."""
    sonuc: dict[str, dict] = {}
    for i in repo.read(schema.ISLEMLER):
        if metin(i["tip"]) == "ACILIS" and not aktif_mi(i["iptal"]):
            sonuc[metin(i["odeme_hesabi"])] = i
    return sonuc


@islem_servisi("ACILIS")
def acilis_bakiyesi(repo: Repo, kullanici: str, *, hesap: str, tutar, tarih: date | None = None,
                    aciklama: str = "", islem_id: str) -> str:
    """Hesaba başlangıç bakiyesi girer. tarih verilirse o günün başına (00:00) yazılır;
    böylece aynı günün diğer hareketlerinden önce sıralanır."""
    hesap = kasa_hesabi(hesap)
    miktar = tutar_dogrula(tutar, "Açılış bakiyesi")
    gun = tarih or bugun()
    if gun > bugun():
        raise IsKuraliHatasi("Açılış tarihi ileri bir tarih olamaz.")
    mevcut = gecerli_acilislar(repo).get(hesap)
    if mevcut is not None:
        raise IsKuraliHatasi(
            f"{HESAP_AD[hesap]} hesabının açılış bakiyesi zaten girilmiş "
            f"({tl(mevcut['toplam'])}, {mevcut['islem_id']}). Değiştirmek için önce "
            "Ayarlar > İşlem iptali ekranından o kaydı iptal edin.")
    zaman = iso_zaman(datetime.combine(gun, time(0, 0), tzinfo=TZ)) if tarih else iso_zaman()

    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": zaman, "tip": "ACILIS", "cari_id": "",
        "ara_toplam": miktar, "indirim": 0, "toplam": miktar, "pesinat": 0,
        "odeme_hesabi": hesap, "aciklama": metin(aciklama), "kullanici": kullanici, "iptal": 0,
    })
    p.ekle(schema.KASA_HAREKETLERI, {
        "hareket_id": yeni_id("kasa_hareket"), "tarih": zaman, "hesap": hesap,
        "tutar": miktar, "islem_id": islem_id, "aciklama": "Açılış bakiyesi",
    })
    p.ekle(schema.LOG, log_satiri(kullanici, "ACILIS", islem_id, f"{HESAP_AD[hesap]} {tl(miktar)}"))
    p.yaz(repo)
    return islem_id


@islem_servisi("VIRMAN")
def virman(repo: Repo, kullanici: str, *, kaynak: str, hedef: str, tutar,
           aciklama: str = "", zaman: datetime | None = None, islem_id: str) -> str:
    """Kaynak hesaptan hedef hesaba para aktarır (ör. POS → Banka, Nakit → Banka)."""
    kaynak, hedef = kasa_hesabi(kaynak), kasa_hesabi(hedef)
    if kaynak == hedef:
        raise IsKuraliHatasi("Kaynak ve hedef hesap aynı olamaz.")
    miktar = tutar_dogrula(tutar, "Tutar")
    tarih = iso_zaman(zaman) if zaman else iso_zaman()
    yon = f"{HESAP_AD[kaynak]} → {HESAP_AD[hedef]}"

    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": "VIRMAN", "cari_id": "",
        "ara_toplam": miktar, "indirim": 0, "toplam": miktar, "pesinat": 0,
        "odeme_hesabi": kaynak, "aciklama": metin(aciklama) or f"Virman: {yon}",
        "kullanici": kullanici, "iptal": 0,
    })
    for hesap, isaret in ((kaynak, -1), (hedef, 1)):
        p.ekle(schema.KASA_HAREKETLERI, {
            "hareket_id": yeni_id("kasa_hareket"), "tarih": tarih, "hesap": hesap,
            "tutar": isaret * miktar, "islem_id": islem_id, "aciklama": f"Virman: {yon}",
        })
    p.ekle(schema.LOG, log_satiri(kullanici, "VIRMAN", islem_id, f"{yon} {tl(miktar)}"))
    p.yaz(repo)
    return islem_id


def bakiye_uyarisi(repo: Repo, hesap: str, tutar) -> str | None:
    """Hesaptan çıkacak tutar bakiyeyi aşıyorsa engellemeyen uyarı metni."""
    b = rapor.kasa_bakiyeleri(repo).get(hesap, Decimal(0))
    if yuvarla(tutar) > b:
        return (f"{HESAP_AD.get(hesap, hesap)} bakiyesi ({tl(b)}) bu tutardan az; "
                "kayıttan sonra hesap eksiye düşer.")
    return None


