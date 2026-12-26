"""BİRLİKTE DÜŞEN PARÇA: ör. sandalye satılınca stoktan bacak da düşer, fişte yazmaz.

CLAUDE.md §5 BİRLİKTE DÜŞEN PARÇA:
- Bağ ürün kaydındadır (tüm renkler için ortak): ürün → parça ürünü + 1 üründe kaç adet.
  Bir ürüne birden çok parça ürünü bağlanabilir; satışta bunların aktif renklerinden BİRİ
  seçilir (`parca_id`), hiçbiri seçilmezse parça düşmez.
- Parça yalnızca `stok_hareketleri`'ne (tip PARCA) yazılır; `islem_satirlari`'na YAZILMAZ.
  Bu yüzden fişte, PDF'te, cari ekstresinde ve raporlarda görünmez, tutarı/maliyeti yoktur
  (ürünün alış fiyatı parçayı içerir).
- Parça stoğu yetmezse kayıt ENGELLENMEZ (ekranda uyarı), stok eksiye düşer.
"""
from __future__ import annotations

from dataclasses import dataclass

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import stok
from services.ortak import (
    IsKuraliHatasi, SatirGirdisi, YazmaPaketi, aktif_mi, kilitli, log_satiri, metin, tamsayi,
)


@dataclass
class ParcaBagi:
    parca_id: str
    urun_id: str
    parca_urun_id: str
    parca_ad: str
    adet: int          # 1 üründe kaç adet


@dataclass
class ParcaSecenegi:
    varyant: stok.VaryantSatiri
    adet: int          # 1 üründe kaç adet


def baglar(repo: Repo, urun_id: str | None = None) -> list[ParcaBagi]:
    """Geçerli bağlar; parça ürünü silinmişse gösterilmez."""
    adlar = {str(u["urun_id"]): metin(u["ad"]) for u in stok.urunler(repo)}
    return [ParcaBagi(str(b["parca_id"]), str(b["urun_id"]), str(b["parca_urun_id"]),
                      adlar[str(b["parca_urun_id"])], tamsayi(b["adet"], "adet"))
            for b in repo.read(schema.URUN_PARCALARI)
            if aktif_mi(b["aktif"]) and str(b["parca_urun_id"]) in adlar
            and (urun_id is None or str(b["urun_id"]) == urun_id)]


def secenekler(repo: Repo) -> dict[str, list[ParcaSecenegi]]:
    """urun_id → satışta seçilebilecek parçalar (bağlı ürünlerin aktif renkleri)."""
    renkler: dict[str, list] = {}
    for v in stok.varyant_listesi(repo, sadece_aktif=True):
        renkler.setdefault(v.urun_id, []).append(v)
    sonuc: dict[str, list[ParcaSecenegi]] = {}
    for b in baglar(repo):
        for v in renkler.get(b.parca_urun_id, []):
            sonuc.setdefault(b.urun_id, []).append(ParcaSecenegi(v, b.adet))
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


def hareketleri_ekle(repo: Repo, p: YazmaPaketi, girdiler: list[SatirGirdisi], *, yon: int,
                     tarih: str, islem_id: str) -> None:
    """Satırlarda seçilen parçaların stok hareketlerini pakete ekler (yon: −1 satış,
    +1 satış iadesi). Aynı parça tek harekette toplanır."""
    if not any(s.parca_id for s in girdiler):
        return
    urun = {v.varyant_id: v.urun_id for v in stok.varyant_listesi(repo)}
    secenek = secenekler(repo)
    toplam: dict[str, int] = {}
    for s in girdiler:
        if not s.parca_id:
            continue
        o = next((x for x in secenek.get(urun.get(s.varyant_id, ""), [])
                  if x.varyant.varyant_id == s.parca_id), None)
        if o is None:
            raise IsKuraliHatasi("Seçilen parça bu ürüne bağlı değil; parçayı yeniden seçin.")
        toplam[s.parca_id] = toplam.get(s.parca_id, 0) + s.adet * o.adet
    for vid, n in toplam.items():
        p.ekle(schema.STOK_HAREKETLERI, {
            "hareket_id": yeni_id("stok_hareket"), "tarih": tarih, "varyant_id": vid,
            "miktar": yon * n, "islem_id": islem_id, "tip": schema.STOK_PARCA_TIPI})
