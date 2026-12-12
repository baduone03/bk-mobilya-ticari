"""MONTAJ ve ürün reçetesi.

Malzemeler (iskelet, sünger, kumaş, tabla, ayak…) ve monte edilen ürünler (sandalye,
masa, zigon sehpa…) Stok'ta aynı şekilde ürün/varyant olarak tutulur.

- REÇETE: 1 adet ürün için hangi malzemeden kaç adet gerektiği. Reçete değişince eski
  kalemler pasifleşir (aktif = 0), yenileri eklenir; kayıt silinmez. İşçilik (adet başı)
  isteğe bağlıdır ve yalnızca "tahmini tam maliyet" bilgisi içindir: işçi ücreti Gider
  (Maaş) olarak girilir, iki kez sayılmasın diye stok maliyetine EKLENMEZ.
- MONTAJ (işlem tipi MONTAJ, önek MNT): N adet ürün monte edildi. Reçetedeki malzemeler
  stoktan düşer (miktar × N), ürün stoğa + N girer; kasa/cari etkisi yoktur. Malzeme
  stoğu yetmezse kayıt ENGELLENİR (Ayarlar'da eksi stok izni açıksa engellenmez).
  Ürünün alış fiyatı (maliyet) = Σ malzeme alış fiyatı × miktar olarak güncellenir;
  satışta kâr bu maliyetle hesaplanır. İptal: genel iptal tüm stok hareketlerini ters
  çevirir (malzemeler geri gelir, ürün düşer).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import ayarlar, stok
from services.ortak import (
    SIFIR, IsKuraliHatasi, YazmaPaketi, aktif_mi, islem_servisi, kilitli, log_satiri, metin,
    tamsayi,
)
from services.ortak import tutar as tutar_dogrula
from utils.para import tl, yuvarla
from utils.tarih import iso_zaman


def ad(v: stok.VaryantSatiri) -> str:
    """'Ürün – Renk – Ebat' (stok adedi olmadan)."""
    return " – ".join([v.urun_ad] + [p for p in (v.renk, v.ebat) if p])


@dataclass
class Bilesen:
    varyant_id: str
    ad: str
    miktar: int              # 1 adet ürün için
    alis_fiyat: Decimal
    stok: int
    aktif: bool

    @property
    def maliyet(self) -> Decimal:
        return yuvarla(self.alis_fiyat * self.miktar)


@dataclass
class Recete:
    varyant_id: str
    ad: str
    bilesenler: list[Bilesen] = field(default_factory=list)
    iscilik: Decimal = SIFIR
    notlar: str = ""

    @property
    def malzeme_maliyeti(self) -> Decimal:
        """1 adet ürünün malzeme maliyeti (stok maliyeti budur)."""
        return yuvarla(sum((b.maliyet for b in self.bilesenler), SIFIR))

    @property
    def tam_maliyet(self) -> Decimal:
        """Bilgi amaçlı: malzeme + adet başı işçilik."""
        return yuvarla(self.malzeme_maliyeti + self.iscilik)

    @property
    def yapilabilir(self) -> int:
        """Eldeki malzemeyle en fazla kaç adet monte edilebilir."""
        if not self.bilesenler:
            return 0
        return max(0, min(b.stok // b.miktar for b in self.bilesenler))

    @property
    def fiyatsiz(self) -> list[Bilesen]:
        return [b for b in self.bilesenler if b.alis_fiyat <= 0]


@dataclass
class OnizlemeSatiri:
    bilesen: Bilesen
    gerekli: int

    @property
    def yeterli(self) -> bool:
        return self.bilesen.stok >= self.gerekli

    @property
    def eksik(self) -> int:
        return max(0, self.gerekli - self.bilesen.stok)


# ---------------------------------------------------------------------------
# Okuma
# ---------------------------------------------------------------------------
def receteler(repo: Repo) -> dict[str, Recete]:
    """Aktif kalemi olan tüm reçeteler: {ürün varyant_id: Recete}."""
    vmap = {v.varyant_id: v for v in stok.varyant_listesi(repo)}
    basliklar = {str(r["varyant_id"]): r for r in repo.read(schema.RECETELER)}
    sonuc: dict[str, Recete] = {}
    for s in repo.read(schema.RECETE_SATIRLARI):
        if not aktif_mi(s["aktif"]):
            continue
        mid, bid = str(s["varyant_id"]), str(s["bilesen_id"])
        if mid not in vmap or bid not in vmap:
            continue
        if mid not in sonuc:
            b = basliklar.get(mid, {})
            sonuc[mid] = Recete(varyant_id=mid, ad=ad(vmap[mid]),
                                iscilik=yuvarla(b.get("iscilik") or 0),
                                notlar=metin(b.get("notlar")))
        v = vmap[bid]
        sonuc[mid].bilesenler.append(Bilesen(
            varyant_id=bid, ad=ad(v), miktar=int(s["miktar"] or 0), alis_fiyat=v.alis_fiyat,
            stok=v.stok, aktif=v.aktif))
    return sonuc


def recete(repo: Repo, varyant_id: str) -> Recete | None:
    return receteler(repo).get(metin(varyant_id))


def onizleme(r: Recete, adet: int) -> list[OnizlemeSatiri]:
    return [OnizlemeSatiri(bilesen=b, gerekli=b.miktar * adet) for b in r.bilesenler]


# ---------------------------------------------------------------------------
# Reçete kaydetme
# ---------------------------------------------------------------------------
@kilitli
def recete_kaydet(repo: Repo, kullanici: str, *, varyant_id: str, bilesenler,
                  iscilik=0, notlar: str = "") -> None:
    """Ürünün reçetesini (yeniden) yazar. bilesenler: [{varyant_id, miktar}].
    Boş liste reçeteyi kaldırır (kalemler pasifleşir)."""
    vmap = {v.varyant_id: v for v in stok.varyant_listesi(repo)}
    mid = metin(varyant_id)
    if mid not in vmap:
        raise IsKuraliHatasi("Reçetesi yazılacak ürün bulunamadı.")
    toplu: dict[str, int] = {}
    for i, b in enumerate(bilesenler or [], start=1):
        bid = metin(b.get("varyant_id"))
        if bid not in vmap:
            raise IsKuraliHatasi(f"{i}. malzeme bulunamadı.")
        if bid == mid:
            raise IsKuraliHatasi("Ürün kendi reçetesinde malzeme olamaz.")
        toplu[bid] = toplu.get(bid, 0) + tamsayi(b.get("miktar"), f"{i}. malzeme miktarı", en_az=1)
    iscilik = tutar_dogrula(iscilik or 0, "İşçilik", sifir_olabilir=True)
    zaman = iso_zaman()

    p = YazmaPaketi()
    for s in repo.read(schema.RECETE_SATIRLARI):
        if str(s["varyant_id"]) == mid and aktif_mi(s["aktif"]):
            p.guncelle(schema.RECETE_SATIRLARI, str(s["satir_id"]), {"aktif": 0})
    for bid, miktar in toplu.items():
        p.ekle(schema.RECETE_SATIRLARI, {
            "satir_id": yeni_id("recete_satir"), "varyant_id": mid, "bilesen_id": bid,
            "miktar": miktar, "aktif": 1,
        })
    baslik = {"iscilik": iscilik, "notlar": metin(notlar), "guncelleme": zaman}
    if repo.find(schema.RECETELER, mid) is not None:
        p.guncelle(schema.RECETELER, mid, baslik)
    else:
        p.ekle(schema.RECETELER, {"varyant_id": mid, **baslik})
    detay = (", ".join(f"{ad(vmap[b])} ×{m}" for b, m in toplu.items())
             if toplu else "reçete kaldırıldı")
    p.ekle(schema.LOG, log_satiri(kullanici, "RECETE", mid, f"{ad(vmap[mid])}: {detay}"))
    p.yaz(repo)


# ---------------------------------------------------------------------------
# Montaj
# ---------------------------------------------------------------------------
@islem_servisi("MONTAJ")
def montaj(repo: Repo, kullanici: str, *, varyant_id: str, adet, aciklama: str = "",
           zaman: datetime | None = None, islem_id: str) -> str:
    """N adet ürünün montajı: malzemeler stoktan düşer, ürün stoğa girer."""
    r = recete(repo, varyant_id)
    if r is None or not r.bilesenler:
        raise IsKuraliHatasi("Bu ürünün reçetesi yok. Önce Montaj > Reçeteler'den "
                             "hangi malzemeden kaç adet gittiğini girin.")
    adet = tamsayi(adet, "Montaj adedi", en_az=1)
    satirlar = onizleme(r, adet)
    if not ayarlar.oku(repo).eksi_stok_izni:
        eksikler = [s for s in satirlar if not s.yeterli]
        if eksikler:
            raise IsKuraliHatasi(
                "Malzeme stoğu yetmiyor: "
                + "; ".join(f"{s.bilesen.ad} (gerekli {s.gerekli}, stokta {s.bilesen.stok})"
                            for s in eksikler)
                + f". Eldeki malzemeyle en fazla {r.yapilabilir} adet monte edilebilir.")
    birim = r.malzeme_maliyeti
    toplam = yuvarla(birim * adet)
    tarih = iso_zaman(zaman) if zaman else iso_zaman()

    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": "MONTAJ", "cari_id": "",
        "ara_toplam": toplam, "indirim": 0, "toplam": toplam, "pesinat": 0,
        "odeme_hesabi": "YOK", "aciklama": metin(aciklama), "kullanici": kullanici, "iptal": 0,
    })
    p.ekle(schema.ISLEM_SATIRLARI, {
        "satir_id": yeni_id("satir"), "islem_id": islem_id, "varyant_id": r.varyant_id,
        "adet": adet, "birim_fiyat": birim, "birim_maliyet": birim,
    })
    for s in satirlar:
        p.ekle(schema.STOK_HAREKETLERI, {
            "hareket_id": yeni_id("stok_hareket"), "tarih": tarih,
            "varyant_id": s.bilesen.varyant_id, "miktar": -s.gerekli, "islem_id": islem_id,
            "tip": "MONTAJ",
        })
    p.ekle(schema.STOK_HAREKETLERI, {
        "hareket_id": yeni_id("stok_hareket"), "tarih": tarih, "varyant_id": r.varyant_id,
        "miktar": adet, "islem_id": islem_id, "tip": "MONTAJ",
    })
    mevcut = next((v.alis_fiyat for v in stok.varyant_listesi(repo)
                   if v.varyant_id == r.varyant_id), None)
    if birim > 0 and mevcut != birim:
        p.guncelle(schema.VARYANTLAR, r.varyant_id, {"alis_fiyat": birim})
    p.ekle(schema.LOG, log_satiri(
        kullanici, "MONTAJ", islem_id,
        f"{r.ad}: {adet} adet monte edildi, malzeme maliyeti {tl(toplam)} "
        f"({len(satirlar)} çeşit malzeme)"))
    p.yaz(repo)
    return islem_id


@dataclass
class MontajKaydi:
    islem_id: str
    tarih: str
    urun: str
    adet: int
    birim_maliyet: Decimal
    toplam: Decimal
    aciklama: str
    kullanici: str
    iptal: bool


def montajlar(repo: Repo) -> list[MontajKaydi]:
    """Montaj işlemleri, en yeni önce."""
    vmap = {v.varyant_id: ad(v) for v in stok.varyant_listesi(repo)}
    satir = {str(s["islem_id"]): s for s in repo.read(schema.ISLEM_SATIRLARI)}
    sonuc = []
    for i in repo.read(schema.ISLEMLER):
        if metin(i["tip"]) != "MONTAJ":
            continue
        s = satir.get(str(i["islem_id"]), {})
        sonuc.append(MontajKaydi(
            islem_id=str(i["islem_id"]), tarih=str(i["tarih"]),
            urun=vmap.get(str(s.get("varyant_id")), "(ürün bulunamadı)"),
            adet=int(s.get("adet") or 0), birim_maliyet=yuvarla(s.get("birim_maliyet") or 0),
            toplam=yuvarla(i["toplam"] or 0), aciklama=metin(i["aciklama"]),
            kullanici=metin(i["kullanici"]), iptal=aktif_mi(i["iptal"])))
    sonuc.sort(key=lambda m: (m.tarih, m.islem_id), reverse=True)
    return sonuc
