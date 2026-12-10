"""Teslimat / montaj takibi.

Teslimat kaydı satışla birlikte açılır (services/satis.py). Burada listeleme ve
"teslim edildi" işareti var. Log'a adres/telefon YAZILMAZ.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from core import schema
from core.repo import Repo
from services.ortak import IsKuraliHatasi, YazmaPaketi, aktif_mi, kilitli, log_satiri, metin
from utils.tarih import bugun as bugun_, tarih_coz

DURUM_AD = {"BEKLIYOR": "Bekliyor", "TESLIM_EDILDI": "Teslim edildi", "IPTAL": "İptal"}


@dataclass
class TeslimatSatiri:
    teslimat_id: str
    islem_id: str
    cari_id: str
    cari_ad: str
    telefon: str
    planlanan_tarih: date
    adres: str
    montaj: bool
    durum: str
    notlar: str

    @property
    def bekliyor(self) -> bool:
        return self.durum == "BEKLIYOR"

    def gecikmis(self, bugun: date) -> bool:
        return self.bekliyor and self.planlanan_tarih < bugun


def teslimatlar(repo: Repo, *, durum: str | None = None) -> list[TeslimatSatiri]:
    """Teslimatlar planlanan tarih sırasıyla (en yakın/geçmiş önce)."""
    cariler = {str(c["cari_id"]): c for c in repo.read(schema.CARILER)}
    sonuc = []
    for t in repo.read(schema.TESLIMATLAR):
        if durum and metin(t["durum"]) != durum:
            continue
        c = cariler.get(str(t["cari_id"]), {})
        sonuc.append(TeslimatSatiri(
            teslimat_id=str(t["teslimat_id"]), islem_id=str(t["islem_id"]),
            cari_id=str(t["cari_id"]), cari_ad=metin(c.get("ad")) or "(cari bulunamadı)",
            telefon=metin(c.get("telefon")), planlanan_tarih=tarih_coz(t["planlanan_tarih"]),
            adres=metin(t["adres"]), montaj=aktif_mi(t["montaj"]), durum=metin(t["durum"]),
            notlar=metin(t["notlar"]),
        ))
    sonuc.sort(key=lambda t: (t.planlanan_tarih or date.max, t.teslimat_id))
    return sonuc


def bekleyenler(repo: Repo) -> list[TeslimatSatiri]:
    return teslimatlar(repo, durum="BEKLIYOR")


def bu_haftaki_teslimatlar(repo: Repo, bugun: date | None = None) -> list[TeslimatSatiri]:
    """Bekleyen ve planlanan tarihi bugünden itibaren 7 gün içinde olanlar;
    tarihi geçmiş ama hâlâ bekleyenler de (gecikmiş olarak) dahildir."""
    g = bugun or bugun_()
    return [t for t in bekleyenler(repo) if t.planlanan_tarih <= g + timedelta(days=6)]


@kilitli
def teslim_edildi(repo: Repo, kullanici: str, teslimat_id: str) -> None:
    t = repo.find(schema.TESLIMATLAR, teslimat_id)
    if t is None:
        raise IsKuraliHatasi("Teslimat bulunamadı.")
    if metin(t["durum"]) != "BEKLIYOR":
        raise IsKuraliHatasi(
            f"Bu teslimat zaten '{DURUM_AD.get(metin(t['durum']), t['durum'])}' durumunda.")
    p = YazmaPaketi()
    p.guncelle(schema.TESLIMATLAR, teslimat_id, {"durum": "TESLIM_EDILDI"})
    p.ekle(schema.LOG, log_satiri(
        kullanici, "TESLIM_EDILDI", teslimat_id,
        f"İşlem {t['islem_id']}" + (" (montajlı)" if aktif_mi(t["montaj"]) else "")))
    p.yaz(repo)
