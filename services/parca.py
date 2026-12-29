"""BİRLİKTE DÜŞEN PARÇA: ör. sandalye satılınca stoktan bacak da düşer, fişte yazmaz.

CLAUDE.md §5 BİRLİKTE DÜŞEN PARÇA:
- Bağ ürün kaydındadır (tüm renkler için ortak): ürün → parça ürünü + 1 üründe kaç adet.
  Bir ürüne birden çok parça ürünü bağlanabilir; satışta bunların aktif renklerinden BİRİ
  seçilir (`parca_id`), hiçbiri seçilmezse parça düşmez.
- Satışta bağlı olmayan bir ayak da adediyle (`parca_adet`) seçilebilir; seçim ürüne
  bağlanır ve sonraki satışta hazır gelir (`secimleri_hatirla`).
- Parça yalnızca `stok_hareketleri`'ne (tip PARCA) yazılır; `islem_satirlari`'na YAZILMAZ.
  Bu yüzden fişte, PDF'te, cari ekstresinde ve raporlarda ayrı kalem olarak görünmez.
- Parçanın maliyeti ürünün `birim_maliyet`ine eklenir (parça alış fiyatı × 1 üründe kaç
  adet); parçanın alış fiyatı 0 ise ürünün alış fiyatı parçayı içeriyor demektir.
- Masa ayağı TAKIM sayılır (1 masa = 1 takım, adet sorulmaz); sandalye ayağı tane sayılır
  (`takim_mi`).
- Parça stoğu yetmezse kayıt ENGELLENMEZ (ekranda uyarı), stok eksiye düşer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import stok
from services.ortak import (
    SIFIR, IsKuraliHatasi, SatirGirdisi, YazmaPaketi, aktif_mi, kilitli, log_satiri, metin,
    tamsayi,
)
from utils.para import yuvarla


@dataclass
class ParcaBagi:
    parca_id: str
    urun_id: str
    parca_urun_id: str
    parca_ad: str
    adet: int          # 1 üründe kaç adet (takımsa 1)
    takim: bool = False


@dataclass
class ParcaSecenegi:
    varyant: stok.VaryantSatiri
    adet: int          # 1 üründe kaç adet (takımsa 1)
    takim: bool = False

    @property
    def maliyet(self) -> Decimal:
        """1 ürüne düşen parça maliyeti."""
        return yuvarla(self.varyant.alis_fiyat * self.adet)

    @property
    def satis(self) -> Decimal:
        """1 ürünün satış fiyatına eklenen parça fiyatı."""
        return yuvarla(self.varyant.satis_fiyat * self.adet)


def ayakli_fiyat(mevcut: Decimal, eski_ek: Decimal, yeni_ek: Decimal) -> Decimal:
    """Ayak seçimi değişince ürünün birim satış fiyatı: önceki ayağın fiyatı çıkar, yenisi
    eklenir (elle verilen indirim korunur). Fiyatı girilmemiş (0) üründe ekleme yapılmaz:
    yalnızca ayak fiyatına satılmasın; elle yazılan fiyat son fiyattır."""
    ham = yuvarla(mevcut - eski_ek)
    return yuvarla(ham + yeni_ek) if mevcut > 0 and ham > 0 else mevcut


def takim_mi(ayak_ad: str, urun_ad: str = "") -> bool:
    """Masa ayağı takım sayılır: 1 masanın ayaklarının tamamı = 1 takım. Hangi ürünün ayağı
    olduğu ayağın adından, anlaşılmıyorsa ("Demir ayak") verildiği üründen bulunur."""
    grup = stok.urun_grubu(ayak_ad)
    return (stok.urun_grubu(urun_ad) if grup == "Diğer" else grup) == "Masalar"


def baglar(repo: Repo, urun_id: str | None = None) -> list[ParcaBagi]:
    """Geçerli bağlar; parça ürünü silinmişse gösterilmez."""
    adlar = {str(u["urun_id"]): metin(u["ad"]) for u in stok.urunler(repo)}
    sonuc = []
    for b in repo.read(schema.URUN_PARCALARI):
        uid, puid = str(b["urun_id"]), str(b["parca_urun_id"])
        if aktif_mi(b["aktif"]) and puid in adlar and urun_id in (None, uid):
            takim = takim_mi(adlar[puid], adlar.get(uid, ""))
            sonuc.append(ParcaBagi(str(b["parca_id"]), uid, puid, adlar[puid],
                                   1 if takim else tamsayi(b["adet"], "adet"), takim))
    return sonuc


def secenekler(repo: Repo) -> dict[str, list[ParcaSecenegi]]:
    """urun_id → satışta seçilebilecek parçalar (bağlı ürünlerin aktif renkleri)."""
    renkler: dict[str, list] = {}
    for v in stok.varyant_listesi(repo, sadece_aktif=True):
        renkler.setdefault(v.urun_id, []).append(v)
    sonuc: dict[str, list[ParcaSecenegi]] = {}
    for b in baglar(repo):
        for v in renkler.get(b.parca_urun_id, []):
            sonuc.setdefault(b.urun_id, []).append(ParcaSecenegi(v, b.adet, b.takim))
    return sonuc


@kilitli
def parca_bagla(repo: Repo, kullanici: str, *, urun_id: str, parca_urun_id: str, adet) -> str:
    """Ürüne parça bağlar; aynı parça zaten bağlıysa adedini günceller."""
    n = tamsayi(adet, "Adet", en_az=1)
    adlar = {str(u["urun_id"]): metin(u["ad"]) for u in stok.urunler(repo)}
    if urun_id not in adlar or parca_urun_id not in adlar:
        raise IsKuraliHatasi("Ürün bulunamadı.")
    if urun_id == parca_urun_id:
        raise IsKuraliHatasi("Ürün kendisine parça olarak bağlanamaz.")
    if takim_mi(adlar[parca_urun_id], adlar[urun_id]):
        n = 1
    p = YazmaPaketi()
    mevcut = next((b for b in baglar(repo, urun_id) if b.parca_urun_id == parca_urun_id), None)
    if mevcut:
        pid = mevcut.parca_id
        p.guncelle(schema.URUN_PARCALARI, pid, {"adet": n})
    else:
        pid = yeni_id("urun_parca")
        p.ekle(schema.URUN_PARCALARI, {
            "parca_id": pid, "urun_id": urun_id, "parca_urun_id": parca_urun_id,
            "adet": n, "aktif": 1})
    p.ekle(schema.LOG, log_satiri(kullanici, "PARCA_BAGLA", pid,
                                  f"{adlar[urun_id]}: 1 adette {n} × {adlar[parca_urun_id]}"))
    p.yaz(repo)
    return pid


@kilitli
def parca_kaldir(repo: Repo, kullanici: str, parca_id: str) -> None:
    """Bağı kaldırır (aktif = 0; kayıt silinmez). Eski satışlar değişmez."""
    b = next((x for x in baglar(repo) if x.parca_id == parca_id), None)
    if b is None:
        raise IsKuraliHatasi("Parça bağı bulunamadı.")
    p = YazmaPaketi()
    p.guncelle(schema.URUN_PARCALARI, parca_id, {"aktif": 0})
    p.ekle(schema.LOG, log_satiri(kullanici, "PARCA_KALDIR", parca_id, b.parca_ad))
    p.yaz(repo)


# Adında bu sözcükler geçen ürün satışta ayak olarak önerilir ("Ayaklı masa", "Demir masa" değil)
_AYAK_ADI = re.compile(r"\b(aya(k|ğı|klar|kları)|baca(k|ğı|klar|kları)|demir(i|ler|leri))\b|\bdemir$")


def ayak_mi(ad: str) -> bool:
    return bool(_AYAK_ADI.search(ad.replace("I", "ı").replace("İ", "i").lower().strip()))


def ayaklar(repo: Repo) -> list[ParcaSecenegi]:
    """Satışta ayak olarak seçilebilecek tüm aktif ürünler: bir ürüne bağlı olanlar ve adından
    ayak/bacak/demir olduğu anlaşılanlar. `adet`: başka üründe kayıtlı adet, yoksa 1."""
    kayitli = {b.parca_urun_id: b for b in baglar(repo)}
    return [ParcaSecenegi(v, kayitli[v.urun_id].adet, kayitli[v.urun_id].takim)
            if v.urun_id in kayitli else ParcaSecenegi(v, 1, takim_mi(v.urun_ad))
            for v in stok.varyant_listesi(repo, sadece_aktif=True)
            if v.urun_id in kayitli
            or ayak_mi(v.urun_ad)]


def _secilenler(repo: Repo, girdiler: list[SatirGirdisi]) -> list[ParcaSecenegi | None]:
    """Her satırda seçilen parça (yoksa None). Ürüne bağlı olmayan parça ancak adediyle
    (`parca_adet`) birlikte verilirse kabul edilir."""
    if not any(s.parca_id for s in girdiler):
        return [None] * len(girdiler)
    vmap = {v.varyant_id: v for v in stok.varyant_listesi(repo)}
    secenek = secenekler(repo)
    sonuc: list[ParcaSecenegi | None] = []
    for s in girdiler:
        if not s.parca_id:
            sonuc.append(None)
            continue
        urun, v = vmap.get(s.varyant_id), vmap.get(s.parca_id)
        uid = urun.urun_id if urun else ""
        o = next((x for x in secenek.get(uid, []) if x.varyant.varyant_id == s.parca_id), None)
        if s.parca_adet and v is not None and not v.silindi and v.urun_id != uid:
            takim = takim_mi(v.urun_ad, urun.urun_ad if urun else "")
            o = ParcaSecenegi(v, 1 if takim else s.parca_adet, takim)
        if o is None:
            raise IsKuraliHatasi("Seçilen parça bu ürüne bağlı değil; parçayı yeniden seçin.")
        sonuc.append(o)
    return sonuc


def secimleri_hatirla(repo: Repo, p: YazmaPaketi, girdiler: list[SatirGirdisi]) -> None:
    """Satışta seçilen ayağı ürüne bağlar (adedi değiştiyse günceller): sonraki satışta hazır gelir."""
    vmap = {v.varyant_id: v for v in stok.varyant_listesi(repo)}
    istenen = {(vmap[s.varyant_id].urun_id, o.varyant.urun_id): o.adet
               for s, o in zip(girdiler, _secilenler(repo, girdiler)) if o}
    mevcut = {(b.urun_id, b.parca_urun_id): b for b in baglar(repo)} if istenen else {}
    for (uid, puid), n in istenen.items():
        b = mevcut.get((uid, puid))
        if b is None:
            p.ekle(schema.URUN_PARCALARI, {
                "parca_id": yeni_id("urun_parca"), "urun_id": uid, "parca_urun_id": puid,
                "adet": n, "aktif": 1})
        elif b.adet != n:
            p.guncelle(schema.URUN_PARCALARI, b.parca_id, {"adet": n})


def ek_maliyetler(repo: Repo, girdiler: list[SatirGirdisi]) -> list[Decimal]:
    """Satır başına, 1 ürünün maliyetine eklenecek parça maliyeti."""
    return [o.maliyet if o else SIFIR for o in _secilenler(repo, girdiler)]


def hareketleri_ekle(repo: Repo, p: YazmaPaketi, girdiler: list[SatirGirdisi], *, yon: int,
                     tarih: str, islem_id: str) -> None:
    """Satırlarda seçilen parçaların stok hareketlerini pakete ekler (yon: −1 satış,
    +1 satış iadesi). Aynı parça tek harekette toplanır."""
    toplam: dict[str, int] = {}
    for s, o in zip(girdiler, _secilenler(repo, girdiler)):
        if o:
            toplam[s.parca_id] = toplam.get(s.parca_id, 0) + s.adet * o.adet
    for vid, n in toplam.items():
        p.ekle(schema.STOK_HAREKETLERI, {
            "hareket_id": yeni_id("stok_hareket"), "tarih": tarih, "varyant_id": vid,
            "miktar": yon * n, "islem_id": islem_id, "tip": schema.STOK_PARCA_TIPI})
