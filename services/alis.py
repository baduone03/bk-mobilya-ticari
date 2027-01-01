"""ALIŞ (tedarikçiden mal alımı).

CLAUDE.md §5 ALIŞ:
- Tedarikçi zorunlu. Her satır stok_hareketleri +adet.
- Varyantın alis_fiyat alanı son alış fiyatıyla güncellenir.
- Peşin ödendiyse kasa − toplam; değilse cari alacak + toplam (tedarikçiye borçlandık).
"""
from __future__ import annotations

from datetime import datetime

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import aktarim, banka, kart, stok
from services.ortak import (
    SIFIR, IsKuraliHatasi, YazmaPaketi, islem_servisi, log_satiri, metin, satirlari_coz, silinmis_cari_engeli,
)
from utils.para import tl, yuvarla
from utils.tarih import iso_zaman


def _tedarikci(repo: Repo, cari_id: str | None) -> dict:
    if not metin(cari_id):
        raise IsKuraliHatasi("Alışta tedarikçi seçmek zorunludur.")
    c = repo.find(schema.CARILER, metin(cari_id))
    if c is None:
        raise IsKuraliHatasi("Tedarikçi bulunamadı.")
    silinmis_cari_engeli(c)
    if metin(c["tip"]) != "TEDARIKCI":
        raise IsKuraliHatasi("Alışta yalnızca tedarikçi tipindeki cariler seçilebilir.")
    return c


@islem_servisi("ALIS")
def alis(repo: Repo, kullanici: str, *, cari_id: str, satirlar, pesin: bool,
         odeme_hesabi: str | None = None, aciklama: str = "",
         aktarim_cari_id: str | None = None, banka_id: str = "",
         zaman: datetime | None = None, islem_id: str) -> str:
    """Alış kaydeder; işlem kimliğini döner.

    pesin=True  → odeme_hesabi (NAKIT/BANKA/POS) zorunlu, kasa − toplam.
    pesin=False → cari alacak + toplam, odeme_hesabi = YOK.
    """
    p, _ = alis_paketi(repo, kullanici, cari_id=cari_id, satirlar=satirlar, pesin=pesin,
                       odeme_hesabi=odeme_hesabi, aciklama=aciklama,
                       aktarim_cari_id=aktarim_cari_id, banka_id=banka_id, zaman=zaman,
                       islem_id=islem_id)
    p.yaz(repo)
    return islem_id


def alis_paketi(repo: Repo, kullanici: str, *, cari_id: str, satirlar, pesin: bool,
                odeme_hesabi: str | None = None, aciklama: str = "",
                aktarim_cari_id: str | None = None, banka_id: str = "",
                zaman: datetime | None = None, duzenlenen=None,
                islem_id: str) -> tuple[YazmaPaketi, object]:
    """Alışın tüm satırlarını bellekte hazırlar (yazmaz). (paket, toplam) döner.

    Sipariş teslim alımı gibi alışı başka kayıtlarla aynı atomik yazımda göndermek
    isteyen servisler kullanır; çağıran repo.kilit() altında olmalıdır.

    duzenlenen (fatura_duzenle.Fatura): eski faturanın tarihi, ödeme hesabı ve bankası aynen
    kalır; faturadaki ürün sonradan pasifleşmiş ya da silinmiş olabilir."""
    tedarikci = _tedarikci(repo, cari_id)
    karsi = None
    if pesin and aktarim.aktarim_mi(odeme_hesabi):
        hesap = aktarim.CARI   # peşin bedeli başka bir cari bizim yerimize ödedi
        karsi = aktarim.karsi_cari(repo, aktarim_cari_id, haric=tedarikci["cari_id"])
    elif duzenlenen is not None:
        hesap = duzenlenen.odeme_hesabi
    else:
        hesap = kart.odeme_hesabi_coz(repo, odeme_hesabi) if pesin else "YOK"
    bid = duzenlenen.banka_id if duzenlenen is not None else banka.hesap_bankasi(repo, hesap, banka_id) if pesin and karsi is None else ""
    girdiler = satirlari_coz(satirlar, fiyat_sifir_olabilir=False)
    varyantlar = {v.varyant_id: v for v in stok.varyant_listesi(repo)}
    for s in girdiler:
        v = varyantlar.get(s.varyant_id)
        if v is None:
            raise IsKuraliHatasi("Seçilen ürün bulunamadı.")
        if not v.aktif and not (duzenlenen and s.varyant_id in duzenlenen.geri):
            raise IsKuraliHatasi(f"{v.etiket} pasif; önce Stok ekranından aktifleştirin.")

    toplam = yuvarla(sum((s.tutar for s in girdiler), SIFIR))
    if pesin and karsi is None and kart.kart_mi(hesap) and duzenlenen is None:
        kart.odeme_hesabi_coz(repo, hesap, toplam)   # kart limiti kontrolü
    tarih = (duzenlenen.tarih if duzenlenen is not None
             else iso_zaman(zaman) if zaman else iso_zaman())

    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": "ALIS",
        "cari_id": tedarikci["cari_id"], "ara_toplam": toplam, "indirim": 0,
        "toplam": toplam, "pesinat": 0, "odeme_hesabi": hesap,
        "aciklama": metin(aciklama), "kullanici": kullanici, "iptal": 0,
    })
    son_fiyat: dict[str, object] = {}
    for s in girdiler:
        p.ekle(schema.ISLEM_SATIRLARI, {
            "satir_id": yeni_id("satir"), "islem_id": islem_id,
            "varyant_id": s.varyant_id, "adet": s.adet, "birim_fiyat": s.birim_fiyat,
            "birim_maliyet": s.birim_fiyat,
        })
        p.ekle(schema.STOK_HAREKETLERI, {
            "hareket_id": yeni_id("stok_hareket"), "tarih": tarih,
            "varyant_id": s.varyant_id, "miktar": s.adet, "islem_id": islem_id,
            "tip": "ALIS",
        })
        son_fiyat[s.varyant_id] = s.birim_fiyat  # aynı varyant birden çok satırdaysa sonuncusu
    if pesin and karsi is not None:
        aktarim.hareket_ekle(p, karsi, giris=False, tutar=toplam, tarih=tarih, islem_id=islem_id,
                             aciklama=f"Cariye aktarım: {metin(tedarikci['ad'])} alışı")
    elif pesin:
        kart.cikis_ekle(p, hesap, toplam, tarih=tarih, islem_id=islem_id,
                        aciklama=f"Peşin alış: {metin(tedarikci['ad'])}", banka_id=bid)
    else:
        p.ekle(schema.CARI_HAREKETLERI, {
            "hareket_id": yeni_id("cari_hareket"), "tarih": tarih,
            "cari_id": tedarikci["cari_id"], "borc": 0, "alacak": toplam,
            "islem_id": islem_id, "aciklama": "Alış (veresiye)",
        })
    if not pesin:
        yer = ""
    elif karsi is not None:
        yer = f" (→ {metin(karsi['ad'])} hesabından)"
    else:
        yer = f" ({kart.hesap_adi(repo, hesap, bid)})"
    p.ekle(schema.LOG, log_satiri(
        kullanici, "ALIS", islem_id,
        f"{'Peşin' if pesin else 'Veresiye'} {tl(toplam)}{yer}, {len(girdiler)} kalem"))
    # Son alış fiyatı varyanta işlenir (fiyat değişmediyse yazılmaz); aynı atomik yazımda.
    for vid, fiyat in son_fiyat.items():
        if duzenlenen is not None and not duzenlenen.alis_fiyati_islenir(repo, vid, fiyat):
            continue
        if varyantlar[vid].alis_fiyat != fiyat:
            p.guncelle(schema.VARYANTLAR, vid, {"alis_fiyat": fiyat})
    return p, toplam
