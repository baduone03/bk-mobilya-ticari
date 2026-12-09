"""SATIŞ (Faz 2: peşin satış). Taksitli / açık hesap Faz 3'te eklenecek.

CLAUDE.md §5 SATIŞ:
1. Satırlar: varyant, adet, birim fiyat (varsayılan satis_fiyat). İndirim tutar olarak.
2. Adet > mevcut stok ise kayıt ENGELLENİR (eksi stok izni yoksa).
3. Her satır için stok_hareketleri −adet; birim_maliyet = o anki alis_fiyat.
4. PEŞİN: müşteri opsiyonel (boşsa Perakende Müşteri); kasa + toplam.
5. Teslimat istenirse teslimatlar kaydı açılır.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import stok
from services.ortak import (
    SIFIR, IsKuraliHatasi, SatirGirdisi, YazmaPaketi, kasa_hesabi, log_satiri, metin,
    satirlari_coz, tutar,
)
from utils.para import tl, yuvarla
from utils.tarih import iso_zaman, tarih_coz


@dataclass
class TeslimatGirdisi:
    planlanan_tarih: date
    adres: str = ""          # boşsa carinin adresi kullanılır
    montaj: bool = False
    notlar: str = ""


@dataclass
class SatisOzeti:
    ara_toplam: Decimal
    indirim: Decimal
    toplam: Decimal


def ozet_hesapla(satirlar: list[SatirGirdisi], indirim) -> SatisOzeti:
    ara = yuvarla(sum((s.tutar for s in satirlar), SIFIR))
    ind = tutar(indirim, "İndirim", sifir_olabilir=True)
    if ind > ara:
        raise IsKuraliHatasi(f"İndirim ({tl(ind)}) ara toplamdan ({tl(ara)}) büyük olamaz.")
    return SatisOzeti(ara_toplam=ara, indirim=ind, toplam=yuvarla(ara - ind))


def stok_kontrolu(repo: Repo, satirlar: list[SatirGirdisi], *,
                  eksi_stok_izni: bool = False) -> dict[str, stok.VaryantSatiri]:
    """Varyantların varlığını/aktifliğini ve yeterli stoğu kontrol eder.

    Aynı varyant birden çok satırda geçiyorsa adetler toplanarak kontrol edilir.
    """
    varyantlar = {v.varyant_id: v for v in stok.varyant_listesi(repo)}
    istenen: dict[str, int] = defaultdict(int)
    for s in satirlar:
        v = varyantlar.get(s.varyant_id)
        if v is None:
            raise IsKuraliHatasi("Seçilen ürün bulunamadı.")
        if not v.aktif:
            raise IsKuraliHatasi(f"{v.etiket} pasif; satışı yapılamaz.")
        istenen[s.varyant_id] += s.adet
    if not eksi_stok_izni:
        eksikler = [
            f"{varyantlar[vid].urun_ad} {varyantlar[vid].renk} {varyantlar[vid].ebat}".strip()
            + f": istenen {adet}, stokta {varyantlar[vid].stok}"
            for vid, adet in istenen.items() if adet > varyantlar[vid].stok
        ]
        if eksikler:
            raise IsKuraliHatasi("Yetersiz stok — kayıt yapılmadı. " + "; ".join(eksikler))
    return varyantlar


def _musteri(repo: Repo, cari_id: str | None) -> dict:
    cid = metin(cari_id) or schema.PERAKENDE_CARI_ID
    c = repo.find(schema.CARILER, cid)
    if c is None:
        raise IsKuraliHatasi("Müşteri bulunamadı.")
    if metin(c["tip"]) != "MUSTERI":
        raise IsKuraliHatasi("Satışta yalnızca müşteri tipindeki cariler seçilebilir.")
    return c


def pesin_satis(repo: Repo, kullanici: str, *, satirlar, odeme_hesabi: str,
                indirim=0, cari_id: str | None = None, aciklama: str = "",
                teslimat: TeslimatGirdisi | None = None, eksi_stok_izni: bool = False,
                zaman: datetime | None = None) -> str:
    """Peşin satış kaydeder; işlem kimliğini döner."""
    hesap = kasa_hesabi(odeme_hesabi)
    girdiler = satirlari_coz(satirlar, fiyat_sifir_olabilir=True)
    ozet = ozet_hesapla(girdiler, indirim)
    musteri = _musteri(repo, cari_id)
    varyantlar = stok_kontrolu(repo, girdiler, eksi_stok_izni=eksi_stok_izni)
    tarih = iso_zaman(zaman) if zaman else iso_zaman()

    islem_id = yeni_id("SATIS")
    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": "SATIS",
        "cari_id": musteri["cari_id"], "ara_toplam": ozet.ara_toplam,
        "indirim": ozet.indirim, "toplam": ozet.toplam, "pesinat": 0,
        "odeme_hesabi": hesap, "aciklama": metin(aciklama), "kullanici": kullanici,
        "iptal": 0,
    })
    for s in girdiler:
        p.ekle(schema.ISLEM_SATIRLARI, {
            "satir_id": yeni_id("satir"), "islem_id": islem_id,
            "varyant_id": s.varyant_id, "adet": s.adet, "birim_fiyat": s.birim_fiyat,
            "birim_maliyet": varyantlar[s.varyant_id].alis_fiyat,  # anlık görüntü
        })
        p.ekle(schema.STOK_HAREKETLERI, {
            "hareket_id": yeni_id("stok_hareket"), "tarih": tarih,
            "varyant_id": s.varyant_id, "miktar": -s.adet, "islem_id": islem_id,
            "tip": "SATIS",
        })
    if ozet.toplam > 0:
        p.ekle(schema.KASA_HAREKETLERI, {
            "hareket_id": yeni_id("kasa_hareket"), "tarih": tarih, "hesap": hesap,
            "tutar": ozet.toplam, "islem_id": islem_id, "aciklama": "Peşin satış",
        })
    if teslimat is not None:
        p.ekle(schema.TESLIMATLAR, _teslimat_kaydi(teslimat, islem_id, musteri))
    p.ekle(schema.LOG, log_satiri(
        kullanici, "SATIS", islem_id,
        f"Peşin {tl(ozet.toplam)} ({hesap}), {len(girdiler)} kalem"))
    p.yaz(repo)
    return islem_id


def _teslimat_kaydi(t: TeslimatGirdisi, islem_id: str, musteri: dict) -> dict:
    planlanan = tarih_coz(t.planlanan_tarih)
    if planlanan is None:
        raise IsKuraliHatasi("Teslimat tarihi seçin.")
    adres = metin(t.adres) or metin(musteri.get("adres"))
    if not adres:
        raise IsKuraliHatasi("Teslimat için adres girin (müşterinin kayıtlı adresi yok).")
    return {
        "teslimat_id": yeni_id("teslimat"), "islem_id": islem_id,
        "cari_id": musteri["cari_id"], "planlanan_tarih": planlanan, "adres": adres,
        "montaj": int(bool(t.montaj)), "durum": "BEKLIYOR", "notlar": metin(t.notlar),
    }
