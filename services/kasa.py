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
from services import banka, rapor
from services.ortak import (
    IsKuraliHatasi, YazmaPaketi, aktif_mi, islem_servisi, kasa_hesabi, log_satiri, metin,
)
from services.ortak import tutar as tutar_dogrula
from utils.para import tl, yuvarla
from utils.tarih import TZ, bugun, iso_zaman

HESAP_AD = {"NAKIT": "Nakit", "BANKA": "Banka", "POS": "POS"}


def acilis_anahtari(hesap: str, banka_id: str = "") -> str:
    """Açılış tekilliği anahtarı: NAKIT / POS / BANKA ya da BANKA:<banka_id>."""
    return f"{hesap}:{banka_id}" if hesap == "BANKA" and banka_id else hesap


def gecerli_acilislar(repo: Repo) -> dict[str, dict]:
    """Anahtar (bkz. acilis_anahtari) -> iptal edilmemiş ACILIS işlemi.
    Bankalarda her banka için ayrı açılış olur."""
    bankasi = {str(k["islem_id"]): metin(k.get("banka_id", ""))
               for k in repo.read(schema.KASA_HAREKETLERI)}
    sonuc: dict[str, dict] = {}
    for i in repo.read(schema.ISLEMLER):
        if metin(i["tip"]) == "ACILIS" and not aktif_mi(i["iptal"]):
            iid = str(i["islem_id"])
            sonuc[acilis_anahtari(metin(i["odeme_hesabi"]), bankasi.get(iid, ""))] = i
    return sonuc


def hesap_etiketi(repo: Repo, hesap: str, banka_id: str = "") -> str:
    """Nakit / POS / Banka ya da bankanın adı."""
    if hesap == "BANKA" and banka_id:
        return banka.banka_adi(repo, banka_id)
    return HESAP_AD.get(hesap, hesap)


@islem_servisi("ACILIS")
def acilis_bakiyesi(repo: Repo, kullanici: str, *, hesap: str, tutar, tarih: date | None = None,
                    aciklama: str = "", banka_id: str = "", islem_id: str) -> str:
    """Hesaba başlangıç bakiyesi girer. tarih verilirse o günün başına (00:00) yazılır;
    böylece aynı günün diğer hareketlerinden önce sıralanır."""
    hesap = kasa_hesabi(hesap)
    miktar = tutar_dogrula(tutar, "Açılış bakiyesi")
    gun = tarih or bugun()
    if gun > bugun():
        raise IsKuraliHatasi("Açılış tarihi ileri bir tarih olamaz.")
    bid = banka.hesap_bankasi(repo, hesap, banka_id)
    ad = hesap_etiketi(repo, hesap, bid)
    mevcut = gecerli_acilislar(repo).get(acilis_anahtari(hesap, bid))
    if mevcut is not None:
        raise IsKuraliHatasi(
            f"{ad} hesabının açılış bakiyesi zaten girilmiş "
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
        "tutar": miktar, "islem_id": islem_id, "aciklama": "Açılış bakiyesi", "banka_id": bid,
    })
    p.ekle(schema.LOG, log_satiri(kullanici, "ACILIS", islem_id, f"{ad} {tl(miktar)}"))
    p.yaz(repo)
    return islem_id


@islem_servisi("VIRMAN")
def virman(repo: Repo, kullanici: str, *, kaynak: str, hedef: str, tutar,
           aciklama: str = "", kaynak_banka_id: str = "", hedef_banka_id: str = "",
           zaman: datetime | None = None, islem_id: str) -> str:
    """Kaynak hesaptan hedef hesaba para aktarır (ör. POS → Banka, Nakit → Banka,
    bir bankadan diğerine)."""
    kaynak, hedef = kasa_hesabi(kaynak), kasa_hesabi(hedef)
    kb = banka.hesap_bankasi(repo, kaynak, kaynak_banka_id)
    hb = banka.hesap_bankasi(repo, hedef, hedef_banka_id)
    if (kaynak, kb) == (hedef, hb):
        raise IsKuraliHatasi("Kaynak ve hedef hesap aynı olamaz.")
    miktar = tutar_dogrula(tutar, "Tutar")
    tarih = iso_zaman(zaman) if zaman else iso_zaman()
    yon = f"{hesap_etiketi(repo, kaynak, kb)} → {hesap_etiketi(repo, hedef, hb)}"

    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": "VIRMAN", "cari_id": "",
        "ara_toplam": miktar, "indirim": 0, "toplam": miktar, "pesinat": 0,
        "odeme_hesabi": kaynak, "aciklama": metin(aciklama) or f"Virman: {yon}",
        "kullanici": kullanici, "iptal": 0,
    })
    for hesap, bid, isaret in ((kaynak, kb, -1), (hedef, hb, 1)):
        p.ekle(schema.KASA_HAREKETLERI, {
            "hareket_id": yeni_id("kasa_hareket"), "tarih": tarih, "hesap": hesap,
            "tutar": isaret * miktar, "islem_id": islem_id, "aciklama": f"Virman: {yon}",
            "banka_id": bid,
        })
    p.ekle(schema.LOG, log_satiri(kullanici, "VIRMAN", islem_id, f"{yon} {tl(miktar)}"))
    p.yaz(repo)
    return islem_id


def bakiye_uyarisi(repo: Repo, hesap: str, tutar, banka_id: str = "") -> str | None:
    """Hesaptan çıkacak tutar bakiyeyi aşıyorsa engellemeyen uyarı metni.
    banka_id verilirse o bankanın bakiyesine bakılır."""
    if hesap == "BANKA" and banka_id:
        b = banka.banka_bakiyeleri(repo).get(banka_id, Decimal(0))
    else:
        b = rapor.kasa_bakiyeleri(repo).get(hesap, Decimal(0))
    if yuvarla(tutar) > b:
        return (f"{hesap_etiketi(repo, hesap, banka_id)} bakiyesi ({tl(b)}) bu tutardan az; "
                "kayıttan sonra hesap eksiye düşer.")
    return None


