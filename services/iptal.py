"""İŞLEM İPTALİ ve ters kayıt (CLAUDE.md §5 İPTAL).

- islemler.iptal = 1, islemler.iptal_ref = iptal kimliği (IPT-...).
- Bağlı stok/kasa hareketlerinin işareti ters çevrilmiş kopyaları eklenir;
  cari hareketlerinde borç ve alacak yer değiştirir (bakiye etkisi aynı: ters işaret).
  Ters kayıtlar aynı islem_id ile yazılır; böylece işlem bazında toplamlar sıfırlanır.
- SATIŞ: bağlı taksitler IPTAL; bekleyen teslimatlar IPTAL.
- TAHSİLAT: tahsilat_dagitimlari okunur, ilgili taksitlerin `odenen` değeri geri alınır
  ve dağılımın eksi işaretli kopyaları yazılır (her taksitte odenen = Σ dağılım kalır).
- Kayıt SİLİNMEZ.

Tüm iptal yazımı tek atomik istektir. Eski sürümlerde yarım kalmış bir iptal yeniden
denendiğinde ters kayıtlar asıl hareketlerle tek tek eşlenir: yalnızca eksik olanlar
yazılır, var olanlar tekrar oluşmaz.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import ayarlar, stok
from services import tahsilat as tahsilat_srv
from services import taksit as taksit_srv
from services.ortak import (
    SIFIR, IsKuraliHatasi, YazmaPaketi, aktif_mi, kilitli, log_satiri, metin, tamsayi,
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


def _ters_mi(sekme: str, h: dict) -> bool:
    if sekme == schema.STOK_HAREKETLERI:
        return metin(h["tip"]) == STOK_IPTAL_TIPI
    return metin(h["aciklama"]).startswith(IPTAL_ONEKI)


def _iptal_ref_bul(hareketler: list[dict]) -> str | None:
    """Önceki (yarım kalmış) denemenin iptal kimliği: 'İptal (IPT-...)' açıklamasından."""
    for h in hareketler:
        a = metin(h.get("aciklama"))
        if a.startswith(f"{IPTAL_ONEKI} (") and ")" in a:
            return a[len(IPTAL_ONEKI) + 2:a.index(")")]
    return None


def eksik_tersler(sekme: str, hareketler: list[dict]) -> list[dict]:
    """Ters kaydı henüz yazılmamış asıl hareketler.

    Ters kayıtlar asıl hareketlerle çok-küme olarak eşlenir (stok: varyant + miktar,
    kasa: hesap + tutar, cari: cari + borç/alacak yer değiştirmiş, dağılım: taksit +
    tutar). Her ters kayıt yalnızca bir asıl hareketi karşılar; böylece yarım kalan bir
    iptal yeniden denendiğinde yalnızca eksik olanlar yazılır, hiçbiri iki kez yazılmaz.
    """
    def anahtar(h, ters: bool):
        if sekme == schema.STOK_HAREKETLERI:
            m = tamsayi(h["miktar"], "miktar")
            return (str(h["varyant_id"]), -m if ters else m)
        if sekme == schema.KASA_HAREKETLERI:
            t = yuvarla(h["tutar"])
            return (metin(h["hesap"]), metin(h.get("banka_id", "")), -t if ters else t)
        if sekme == schema.KART_HAREKETLERI:
            t = yuvarla(h["tutar"])
            return (str(h["kart_id"]), -t if ters else t)
        if sekme == schema.CARI_HAREKETLERI:
            b, a = yuvarla(h["borc"]), yuvarla(h["alacak"])
            return (str(h["cari_id"]), a, b) if ters else (str(h["cari_id"]), b, a)
        t = yuvarla(h["tutar"])  # tahsilat_dagitimlari
        return (str(h["taksit_id"]), -t if ters else t)

    if sekme == schema.TAHSILAT_DAGITIMLARI:
        asil = [h for h in hareketler if yuvarla(h["tutar"]) > 0]
        tersler = [h for h in hareketler if yuvarla(h["tutar"]) < 0]
    else:
        asil = [h for h in hareketler if not _ters_mi(sekme, h)]
        tersler = [h for h in hareketler if _ters_mi(sekme, h)]
    karsilanan: dict = defaultdict(int)
    for h in tersler:
        karsilanan[anahtar(h, ters=True)] += 1
    eksik = []
    for h in asil:
        k = anahtar(h, ters=False)
        if karsilanan[k] > 0:
            karsilanan[k] -= 1
        else:
            eksik.append(h)
    return eksik


def _stok_etkisi(stok_h: list[dict]) -> dict[str, int]:
    """İptal sonrası her varyantın stoğuna eklenecek miktar (yalnız eksik tersler)."""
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

    if tip in ("SATIS", "DEVIR"):
        odenen = yuvarla(sum((yuvarla(t["odenen"]) for t in taksitler), SIFIR))
        if odenen > 0:
            taksit_idler = {str(t["taksit_id"]) for t in taksitler}
            tahsilatlar = sorted({
                str(d["islem_id"]) for d in repo.read(schema.TAHSILAT_DAGITIMLARI)
                if str(d["taksit_id"]) in taksit_idler and yuvarla(d["tutar"]) > 0})
            o.uyarilar.append(
                f"Bu işlemin taksitlerine {tl(odenen)} ödeme alınmış"
                + (f" (tahsilat: {', '.join(tahsilatlar)})" if tahsilatlar else "")
                + f". {TIP_AD.get(tip, tip)} iptal edilince bu tutar müşterinin hesabında kalır (biz müşteriye borçlu oluruz); "
                  "para geri verilirse İşlem Gir > Müşteriye iade ile kaydedin.")
        if tip == "SATIS" and any(metin(t["durum"]) == "TESLIM_EDILDI" for t in teslimatlar):
            o.uyarilar.append("Ürün teslim edilmiş görünüyor; iptalde stok geri eklenecek.")
    if tip == "ALIS":
        o.uyarilar.append("Varyantların alış fiyatı bu alıştan önceki değere otomatik dönmez; "
                          "gerekirse Stok ekranından düzeltin.")
    if tip == "ACILIS":
        o.uyarilar.append("Hesabın açılış bakiyesi kaldırılır; doğrusunu Kasa > Açılış bakiyesi "
                          "sekmesinden yeniden girebilirsiniz.")
    if tip == "TAHSILAT":
        n = len({str(d["taksit_id"]) for d in eksik_tersler(
            schema.TAHSILAT_DAGITIMLARI, _bagli(repo, schema.TAHSILAT_DAGITIMLARI, iid))})
        if n:
            o.uyarilar.append(f"{n} taksitin ödenen tutarı geri alınacak.")
        for k in _bagli_islemler(repo, i):
            ad = "POS komisyonu gideri" if metin(k["tip"]) == "GIDER" else "cariye aktarılan ödemesi"
            o.uyarilar.append(f"Bu tahsilatın {ad} ({tl(k['toplam'])}, "
                              f"{k['islem_id']}) de iptal edilecek.")

    # Stoktan düşen iptaller (alış, artı sayım) eksi stoğa yol açabilir
    # (birlikte düşen parça hariç: onun stoğu eksiye düşebilir)
    etki = _stok_etkisi([h for h in eksik_tersler(schema.STOK_HAREKETLERI, stok_h)
                         if metin(h["tip"]) != schema.STOK_PARCA_TIPI])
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
def _bagli_islemler(repo: Repo, i: dict) -> list[dict]:
    """Tahsilata bağlı, iptal edilmemiş işlemler: POS komisyonu gideri ve POS
    tahsilatının cariye aktarıldığı ödeme (tahsilatla birlikte iptal edilir)."""
    if metin(i["tip"]) != "TAHSILAT":
        return []
    iid = str(i["islem_id"])
    bagli = []
    for kimlik in (tahsilat_srv.komisyon_gider_id(iid), tahsilat_srv.pos_aktarim_id(iid)):
        k = repo.find(schema.ISLEMLER, kimlik)
        if k is not None and not aktif_mi(k["iptal"]):
            bagli.append(k)
    return bagli


def iptal_paketle(repo: Repo, p: YazmaPaketi, i: dict, kullanici: str, sebep: str,
                   zaman: str, iptal_ref: str | None = None) -> str:
    """Bir işlemin tüm ters kayıtlarını, durum güncellemelerini ve log satırını pakete ekler."""
    iid, tip = str(i["islem_id"]), metin(i["tip"])

    hareketler = {sekme: _bagli(repo, sekme, iid) for sekme in (
        schema.STOK_HAREKETLERI, schema.KASA_HAREKETLERI, schema.CARI_HAREKETLERI,
        schema.KART_HAREKETLERI)}
    dagitimlar = _bagli(repo, schema.TAHSILAT_DAGITIMLARI, iid) if tip == "TAHSILAT" else []
    iptal_ref = iptal_ref or (_iptal_ref_bul(hareketler[schema.KASA_HAREKETLERI]
                                + hareketler[schema.CARI_HAREKETLERI]
                                + hareketler[schema.KART_HAREKETLERI]) or yeni_id("iptal"))
    not_ = f"{IPTAL_ONEKI} ({iptal_ref})"

    for h in eksik_tersler(schema.STOK_HAREKETLERI, hareketler[schema.STOK_HAREKETLERI]):
        p.ekle(schema.STOK_HAREKETLERI, {
            "hareket_id": yeni_id("stok_hareket"), "tarih": zaman,
            "varyant_id": h["varyant_id"], "miktar": -tamsayi(h["miktar"], "miktar"),
            "islem_id": iid, "tip": STOK_IPTAL_TIPI,
        })
    for h in eksik_tersler(schema.KASA_HAREKETLERI, hareketler[schema.KASA_HAREKETLERI]):
        p.ekle(schema.KASA_HAREKETLERI, {
            "hareket_id": yeni_id("kasa_hareket"),
            # Bankaya henüz geçmemiş QNBpay parası: ters kayıt da o güne (bakiye eksiye düşmesin)
            "tarih": max(zaman, str(h["tarih"])), "hesap": h["hesap"],
            "tutar": -yuvarla(h["tutar"]), "islem_id": iid,
            "aciklama": f"{not_}: {metin(h['aciklama'])}",
            "banka_id": metin(h.get("banka_id", "")),
        })
    for h in eksik_tersler(schema.KART_HAREKETLERI, hareketler[schema.KART_HAREKETLERI]):
        p.ekle(schema.KART_HAREKETLERI, {
            "hareket_id": yeni_id("kart_hareket"), "tarih": zaman, "kart_id": h["kart_id"],
            "tutar": -yuvarla(h["tutar"]), "islem_id": iid,
            "aciklama": f"{not_}: {metin(h['aciklama'])}",
        })
    for h in eksik_tersler(schema.CARI_HAREKETLERI, hareketler[schema.CARI_HAREKETLERI]):
        p.ekle(schema.CARI_HAREKETLERI, {
            "hareket_id": yeni_id("cari_hareket"), "tarih": zaman, "cari_id": h["cari_id"],
            "borc": yuvarla(h["alacak"]), "alacak": yuvarla(h["borc"]), "islem_id": iid,
            "aciklama": f"{not_}: {metin(h['aciklama'])}",
        })
    yeni_dagitim = []
    for d in eksik_tersler(schema.TAHSILAT_DAGITIMLARI, dagitimlar):
        k = {"dagitim_id": yeni_id("dagitim"), "islem_id": iid,
             "taksit_id": d["taksit_id"], "tutar": -yuvarla(d["tutar"])}
        yeni_dagitim.append(k)
        p.ekle(schema.TAHSILAT_DAGITIMLARI, k)

    # Taksit geri alma (tahsilat): odenen = o taksitin tüm dağılımlarının toplamı
    # (bu yazımdaki ters satırlar dahil). Azaltma değil yeniden hesap: tekrar güvenli.
    if tip == "TAHSILAT":
        etkilenen = {str(d["taksit_id"]) for d in dagitimlar}
        toplamlar: dict[str, Decimal] = defaultdict(lambda: SIFIR)
        for d in repo.read(schema.TAHSILAT_DAGITIMLARI) + yeni_dagitim:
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
            p.guncelle(schema.TAKSITLER, tid, degisiklik)
    if tip in ("SATIS", "DEVIR"):
        for t in _bagli(repo, schema.TAKSITLER, iid):
            if metin(t["durum"]) != "IPTAL":
                p.guncelle(schema.TAKSITLER, str(t["taksit_id"]), {"durum": "IPTAL"})
        for t in _bagli(repo, schema.TESLIMATLAR, iid):
            if metin(t["durum"]) == "BEKLIYOR":
                p.guncelle(schema.TESLIMATLAR, str(t["teslimat_id"]), {"durum": "IPTAL"})

    p.guncelle(schema.ISLEMLER, iid, {"iptal": 1, "iptal_ref": iptal_ref})
    p.ekle(schema.LOG, log_satiri(
        kullanici, "IPTAL", iid,
        f"{TIP_AD.get(tip, tip)} {tl(i['toplam'])} iptal edildi ({iptal_ref}). Sebep: {sebep}"))
    return iptal_ref


@kilitli
def iptal_et(repo: Repo, kullanici: str, islem_id: str, sebep: str) -> str:
    """İşlemi iptal eder; iptal kimliğini (IPT-...) döner.

    Ters kayıtlar, taksit/teslimat durumları ve `islemler.iptal` işareti TEK atomik
    yazımda kaydedilir. Eski sürümlerden kalmış yarım bir iptal varsa yalnızca eksik
    ters kayıtlar yazılır (önceki iptal kimliği kullanılır).
    """
    sebep = metin(sebep) or "—"
    o = onizleme(repo, islem_id)
    if o.engel:
        raise IsKuraliHatasi(o.engel)
    i = o.islem
    iid = str(i["islem_id"])
    zaman = iso_zaman()
    p = YazmaPaketi()
    iptal_ref = iptal_paketle(repo, p, i, kullanici, sebep, zaman)
    for bagli in _bagli_islemler(repo, i):  # komisyon gideri ve cariye aktarılan ödeme
        iptal_paketle(repo, p, bagli, kullanici, f"{sebep} (tahsilat {iid} iptali)",
                       zaman, iptal_ref)
    # Yanıt kaybolursa: işlem bu iptal kimliğiyle işaretlenmiş mi?
    p.kontrol = lambda r: metin((r.find(schema.ISLEMLER, iid) or {}).get("iptal_ref")) == iptal_ref
    p.yaz(repo)
    return iptal_ref


def iptal_edilebilir_islemler(repo: Repo) -> list[dict]:
    """İptal edilmemiş işlemler, en yeni önce."""
    return sorted(
        (i for i in repo.read(schema.ISLEMLER)
         if not aktif_mi(i["iptal"]) and metin(i["tip"]) in IPTAL_EDILEBILIR),
        key=lambda i: str(i["tarih"]), reverse=True)
