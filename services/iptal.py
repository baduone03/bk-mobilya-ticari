"""İŞLEM İPTALİ ve ters kayıt (CLAUDE.md §5 İPTAL).

- islemler.iptal = 1, islemler.iptal_ref = iptal kimliği (IPT-...).
- Bağlı stok/kasa hareketlerinin işareti ters çevrilmiş kopyaları eklenir;
  cari hareketlerinde borç ve alacak yer değiştirir (bakiye etkisi aynı: ters işaret).
  Ters kayıtlar aynı islem_id ile yazılır; böylece işlem bazında toplamlar sıfırlanır.
- SATIŞ: bağlı taksitler IPTAL; bekleyen teslimatlar IPTAL.
- TAHSİLAT: tahsilat_dagitimlari okunur, ilgili taksitlerin `odenen` değeri geri alınır
  ve dağılımın eksi işaretli kopyaları yazılır (her taksitte odenen = Σ dağılım kalır).
- Kayıt SİLİNMEZ.

Yarıda kalan iptal tekrar çalıştırılırsa ters kayıtlar ikinci kez yazılmaz.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import ayarlar, stok
from services import taksit as taksit_srv
from services.ortak import (
    SIFIR, IsKuraliHatasi, YazmaPaketi, aktif_mi, log_satiri, metin, tamsayi,
)
from utils.para import tl, yuvarla
from utils.tarih import iso_zaman

IPTAL_EDILEBILIR = schema.ISLEM_TIPLERI
TIP_AD = schema.ISLEM_TIP_ADLARI
STOK_IPTAL_TIPI = "IPTAL"
IPTAL_ONEKI = "İptal"


def _islem(repo: Repo, islem_id: str) -> dict:
    i = repo.find(schema.ISLEMLER, metin(islem_id))
    if i is None:
        raise IsKuraliHatasi("İşlem bulunamadı.")
    if aktif_mi(i["iptal"]):
        raise IsKuraliHatasi(f"Bu işlem zaten iptal edilmiş ({metin(i['iptal_ref'])}).")
    if metin(i["tip"]) not in IPTAL_EDILEBILIR:
        raise IsKuraliHatasi("Bu işlem tipi iptal edilemez.")
    return i


def _bagli(repo: Repo, sekme: str, islem_id: str) -> list[dict]:
    return [k for k in repo.read(sekme) if str(k["islem_id"]) == islem_id]


def _ters_kayit_var(stok_h, kasa_h, cari_h) -> bool:
    return (any(metin(h["tip"]) == STOK_IPTAL_TIPI for h in stok_h)
            or any(metin(h["aciklama"]).startswith(IPTAL_ONEKI) for h in kasa_h + cari_h))


def _stok_etkisi(stok_h: list[dict]) -> dict[str, int]:
    """İptal sonrası her varyantın stoğuna eklenecek miktar."""
    etki: dict[str, int] = defaultdict(int)
    for h in stok_h:
        etki[str(h["varyant_id"])] -= tamsayi(h["miktar"], "miktar")
    return dict(etki)


# ---------------------------------------------------------------------------
# Önizleme / uyarılar
# ---------------------------------------------------------------------------
@dataclass
class IptalOnizleme:
    islem: dict
    stok_hareketi: int
    kasa_hareketi: int
    cari_hareketi: int
    taksit: int
    teslimat: int
    uyarilar: list[str] = field(default_factory=list)
    engel: str | None = None  # varsa iptal yapılamaz


def onizleme(repo: Repo, islem_id: str) -> IptalOnizleme:
    """İptalin ne yapacağını ve kullanıcıya gösterilecek uyarıları döner (yazma yok)."""
    i = _islem(repo, islem_id)
    iid, tip = str(i["islem_id"]), metin(i["tip"])
    stok_h = _bagli(repo, schema.STOK_HAREKETLERI, iid)
    kasa_h = _bagli(repo, schema.KASA_HAREKETLERI, iid)
    cari_h = _bagli(repo, schema.CARI_HAREKETLERI, iid)
    taksitler = [t for t in _bagli(repo, schema.TAKSITLER, iid) if metin(t["durum"]) != "IPTAL"]
    teslimatlar = _bagli(repo, schema.TESLIMATLAR, iid)
    o = IptalOnizleme(islem=i, stok_hareketi=len(stok_h), kasa_hareketi=len(kasa_h),
                      cari_hareketi=len(cari_h), taksit=len(taksitler),
                      teslimat=sum(metin(t["durum"]) == "BEKLIYOR" for t in teslimatlar))

    if tip == "SATIS":
        odenen = yuvarla(sum((yuvarla(t["odenen"]) for t in taksitler), SIFIR))
        if odenen > 0:
            taksit_idler = {str(t["taksit_id"]) for t in taksitler}
            tahsilatlar = sorted({
                str(d["islem_id"]) for d in repo.read(schema.TAHSILAT_DAGITIMLARI)
                if str(d["taksit_id"]) in taksit_idler and yuvarla(d["tutar"]) > 0})
            o.uyarilar.append(
                f"Bu satışın taksitlerine {tl(odenen)} ödeme alınmış"
                + (f" (tahsilat: {', '.join(tahsilatlar)})" if tahsilatlar else "")
                + ". Satış iptal edilince bu tutar müşterinin hesabında avans olarak kalır; "
                  "para geri verilirse İşlem Gir > Müşteriye iade ile kaydedin.")
        if any(metin(t["durum"]) == "TESLIM_EDILDI" for t in teslimatlar):
            o.uyarilar.append("Ürün teslim edilmiş görünüyor; iptalde stok geri eklenecek.")
    if tip == "ALIS":
        o.uyarilar.append("Varyantların alış fiyatı bu alıştan önceki değere otomatik dönmez; "
                          "gerekirse Stok ekranından düzeltin.")
    if tip == "ACILIS":
        o.uyarilar.append("Hesabın açılış bakiyesi kaldırılır; doğrusunu Kasa > Açılış bakiyesi "
                          "sekmesinden yeniden girebilirsiniz.")
    if tip == "TAHSILAT":
        n = len({str(d["taksit_id"]) for d in _bagli(repo, schema.TAHSILAT_DAGITIMLARI, iid)})
        if n:
            o.uyarilar.append(f"{n} taksitin ödenen tutarı geri alınacak.")

    # Stoktan düşen iptaller (alış, artı sayım) eksi stoğa yol açabilir
    etki = _stok_etkisi(stok_h)
    if any(v < 0 for v in etki.values()) and not ayarlar.oku(repo).eksi_stok_izni:
        mevcut = stok.stok_adetleri(repo)
        eksi = [vid for vid, v in etki.items() if mevcut.get(vid, 0) + v < 0]
        if eksi:
            o.engel = ("İptal stoğu eksiye düşürür (ürünler satılmış olabilir). "
                       "Önce sayım düzeltmesi yapın veya Ayarlar'dan eksi stok iznini açın.")
    return o


# ---------------------------------------------------------------------------
# İptal
# ---------------------------------------------------------------------------
def iptal_et(repo: Repo, kullanici: str, islem_id: str, sebep: str) -> str:
    """İşlemi iptal eder; iptal kimliğini (IPT-...) döner."""
    sebep = metin(sebep)
    if not sebep:
        raise IsKuraliHatasi("İptal sebebi yazın.")
    o = onizleme(repo, islem_id)
    if o.engel:
        raise IsKuraliHatasi(o.engel)
    i = o.islem
    iid, tip = str(i["islem_id"]), metin(i["tip"])
    iptal_ref = yeni_id("iptal")
    zaman = iso_zaman()
    not_ = f"{IPTAL_ONEKI} ({iptal_ref})"

    stok_h = _bagli(repo, schema.STOK_HAREKETLERI, iid)
    kasa_h = _bagli(repo, schema.KASA_HAREKETLERI, iid)
    cari_h = _bagli(repo, schema.CARI_HAREKETLERI, iid)
    dagitimlar = _bagli(repo, schema.TAHSILAT_DAGITIMLARI, iid) if tip == "TAHSILAT" else []

    p = YazmaPaketi()
    if not _ters_kayit_var(stok_h, kasa_h, cari_h):
        for h in stok_h:
            p.ekle(schema.STOK_HAREKETLERI, {
                "hareket_id": yeni_id("stok_hareket"), "tarih": zaman,
                "varyant_id": h["varyant_id"], "miktar": -tamsayi(h["miktar"], "miktar"),
                "islem_id": iid, "tip": STOK_IPTAL_TIPI,
            })
        for h in kasa_h:
            p.ekle(schema.KASA_HAREKETLERI, {
                "hareket_id": yeni_id("kasa_hareket"), "tarih": zaman, "hesap": h["hesap"],
                "tutar": -yuvarla(h["tutar"]), "islem_id": iid,
                "aciklama": f"{not_}: {metin(h['aciklama'])}",
            })
        for h in cari_h:
            p.ekle(schema.CARI_HAREKETLERI, {
                "hareket_id": yeni_id("cari_hareket"), "tarih": zaman, "cari_id": h["cari_id"],
                "borc": yuvarla(h["alacak"]), "alacak": yuvarla(h["borc"]), "islem_id": iid,
                "aciklama": f"{not_}: {metin(h['aciklama'])}",
            })
        for d in dagitimlar:
            p.ekle(schema.TAHSILAT_DAGITIMLARI, {
                "dagitim_id": yeni_id("dagitim"), "islem_id": iid,
                "taksit_id": d["taksit_id"], "tutar": -yuvarla(d["tutar"]),
            })
    p.ekle(schema.LOG, log_satiri(
        kullanici, "IPTAL", iid,
        f"{TIP_AD.get(tip, tip)} {tl(i['toplam'])} iptal edildi ({iptal_ref}). Sebep: {sebep}"))
    p.yaz(repo)

    # Taksit geri alma (tahsilat) / iptal (satış)
    if tip == "TAHSILAT":
        # odenen = o taksite ait tüm dağılım satırlarının toplamı (ters satırlar dahil).
        # Azaltma yerine yeniden hesaplandığı için tekrar çalıştırmak güvenlidir.
        etkilenen = {str(d["taksit_id"]) for d in dagitimlar}
        toplamlar: dict[str, Decimal] = defaultdict(lambda: SIFIR)
        for d in repo.read(schema.TAHSILAT_DAGITIMLARI):
            if str(d["taksit_id"]) in etkilenen:
                toplamlar[str(d["taksit_id"])] += yuvarla(d["tutar"])
        for tid in sorted(etkilenen):
            t = repo.find(schema.TAKSITLER, tid)
            if t is None:
                continue
            yeni = max(yuvarla(toplamlar[tid]), SIFIR)
            degisiklik = {"odenen": yeni}
            if metin(t["durum"]) != "IPTAL":
                degisiklik["durum"] = taksit_srv.durum_hesapla(yuvarla(t["tutar"]), yeni)
            if yeni == 0:
                degisiklik["son_odeme_tarihi"] = ""
            repo.update(schema.TAKSITLER, tid, degisiklik)
    if tip == "SATIS":
        for t in _bagli(repo, schema.TAKSITLER, iid):
            if metin(t["durum"]) != "IPTAL":
                repo.update(schema.TAKSITLER, str(t["taksit_id"]), {"durum": "IPTAL"})
        for t in _bagli(repo, schema.TESLIMATLAR, iid):
            if metin(t["durum"]) == "BEKLIYOR":
                repo.update(schema.TESLIMATLAR, str(t["teslimat_id"]), {"durum": "IPTAL"})

    # En son işlem işaretlenir: yarıda kalırsa iptal tekrar denenebilir.
    repo.update(schema.ISLEMLER, iid, {"iptal": 1, "iptal_ref": iptal_ref})
    return iptal_ref


def iptal_edilebilir_islemler(repo: Repo) -> list[dict]:
    """İptal edilmemiş işlemler, en yeni önce."""
    return sorted(
        (i for i in repo.read(schema.ISLEMLER)
         if not aktif_mi(i["iptal"]) and metin(i["tip"]) in IPTAL_EDILEBILIR),
        key=lambda i: str(i["tarih"]), reverse=True)
