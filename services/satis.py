"""SATIŞ: peşin, taksitli ve açık hesap (veresiye).

CLAUDE.md §5 SATIŞ:
1. Satırlar: varyant, adet, birim fiyat (varsayılan satis_fiyat). İndirim tutar olarak.
2. Adet > mevcut stok ise kayıt ENGELLENİR (eksi stok izni yoksa).
3. Her satır için stok_hareketleri −adet; birim_maliyet = o anki alis_fiyat (+ birlikte
   düşen parçanın maliyeti).
4. PEŞİN: kasa + toplam. TAKSİTLİ/AÇIK HESAP: müşteri zorunlu, cari borç + toplam,
   peşinat kasaya ve cari alacağa, kalan taksitlere.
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
from services import aktarim, ayarlar, parca, stok, taksit
from services.ortak import (
    SIFIR, IsKuraliHatasi, SatirGirdisi, YazmaPaketi, kasa_hesabi, log_satiri, metin,
    islem_servisi, satirlari_coz, tutar, silinmis_cari_engeli,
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
                  eksi_stok_izni: bool | None = None,
                  pasif_serbest: bool = False,
                  geri: dict[str, int] | None = None) -> dict[str, stok.VaryantSatiri]:
    """Varyantların varlığını/aktifliğini ve yeterli stoğu kontrol eder.

    eksi_stok_izni None ise Ayarlar'daki değer kullanılır (varsayılan kapalı).

    Aynı varyant birden çok satırda geçiyorsa adetler toplanarak kontrol edilir.
    geri: düzenlenen faturadan stoğa dönecek adetler; o ürünler sonradan pasifleşmiş ya da
    silinmiş olsa da faturada kalabilir.
    """
    geri = geri or {}
    varyantlar = {v.varyant_id: v for v in stok.varyant_listesi(repo)}
    istenen: dict[str, int] = defaultdict(int)
    for s in satirlar:
        v = varyantlar.get(s.varyant_id)
        if v is None:
            raise IsKuraliHatasi("Seçilen ürün bulunamadı.")
        if not v.aktif and not pasif_serbest and s.varyant_id not in geri:
            raise IsKuraliHatasi(f"{v.etiket} pasif; satışı yapılamaz.")
        istenen[s.varyant_id] += s.adet
    if eksi_stok_izni is None:
        eksi_stok_izni = ayarlar.oku(repo).eksi_stok_izni
    if not eksi_stok_izni:
        eksikler = [
            f"{varyantlar[vid].urun_ad} {varyantlar[vid].renk} {varyantlar[vid].ebat}".strip()
            + f": istenen {adet}, stokta {varyantlar[vid].stok + geri.get(vid, 0)}"
            for vid, adet in istenen.items() if adet > varyantlar[vid].stok + geri.get(vid, 0)
        ]
        if eksikler:
            raise IsKuraliHatasi("Yetersiz stok — kayıt yapılmadı. " + "; ".join(eksikler))
    return varyantlar


def _musteri(repo: Repo, cari_id: str | None) -> dict:
    cid = metin(cari_id)
    if not cid:
        raise IsKuraliHatasi("Satışta müşteri seçmek zorunludur.")
    c = repo.find(schema.CARILER, cid)
    if c is None:
        raise IsKuraliHatasi("Müşteri bulunamadı.")
    silinmis_cari_engeli(c)
    if metin(c["tip"]) != "MUSTERI":
        raise IsKuraliHatasi("Satışta yalnızca müşteri tipindeki cariler seçilebilir.")
    return c


def _musteri_istege_bagli(repo: Repo, cari_id: str | None) -> dict:
    """Peşin satışta müşteri isteğe bağlıdır; seçilmezse işlem carisiz yazılır
    (Perakende Müşteri kullanıcı isteğiyle kaldırıldı)."""
    if not metin(cari_id):
        return {"cari_id": "", "ad": "Müşterisiz satış", "adres": ""}
    return _musteri(repo, cari_id)


def _musteri_zorunlu(repo: Repo, cari_id: str | None) -> dict:
    if not metin(cari_id) or metin(cari_id) == schema.PERAKENDE_CARI_ID:
        raise IsKuraliHatasi("Taksitli / açık hesap satışta müşteri seçmek zorunludur.")
    return _musteri(repo, cari_id)


def satis_paketi(repo: Repo, kullanici: str, *, girdiler: list[SatirGirdisi],
                  ozet: SatisOzeti, musteri: dict, odeme_hesabi: str, pesinat: Decimal,
                  aciklama: str, teslimat: TeslimatGirdisi | None,
                  eksi_stok_izni: bool | None, tarih: str, islem_id: str, vade_gun: int = 0,
                  fis_odeme_sekli: str = "", geri: dict[str, int] | None = None,
                  maliyet: dict[str, Decimal] | None = None) -> tuple[str, YazmaPaketi]:
    """Her satış türünde ortak olan kayıtlar: işlem, satırlar, stok, teslimat.

    Fatura düzenlemede (services/fatura_duzenle.py) `geri`: eski halinden stoğa dönecek
    adetler, `maliyet`: satış günündeki birim maliyeti korunacak ürünler."""
    varyantlar = stok_kontrolu(repo, girdiler, eksi_stok_izni=eksi_stok_izni, geri=geri)
    maliyet = maliyet or {}
    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": "SATIS",
        "cari_id": musteri["cari_id"], "ara_toplam": ozet.ara_toplam,
        "indirim": ozet.indirim, "toplam": ozet.toplam, "pesinat": pesinat,
        "odeme_hesabi": odeme_hesabi, "aciklama": metin(aciklama), "kullanici": kullanici,
        "iptal": 0, "vade_gun": vade_gun or "",
        "fis_odeme_sekli": fis_odeme_sekli,
    })
    for s, ek in zip(girdiler, parca.ek_maliyetler(repo, girdiler)):
        p.ekle(schema.ISLEM_SATIRLARI, {
            "satir_id": yeni_id("satir"), "islem_id": islem_id,
            "varyant_id": s.varyant_id, "adet": s.adet, "birim_fiyat": s.birim_fiyat,
            # anlık görüntü (+ parça)
            "birim_maliyet": maliyet.get(s.varyant_id,
                                         varyantlar[s.varyant_id].alis_fiyat + ek),
        })
        p.ekle(schema.STOK_HAREKETLERI, {
            "hareket_id": yeni_id("stok_hareket"), "tarih": tarih,
            "varyant_id": s.varyant_id, "miktar": -s.adet, "islem_id": islem_id,
            "tip": "SATIS",
        })
    parca.hareketleri_ekle(repo, p, girdiler, yon=-1, tarih=tarih, islem_id=islem_id)
    parca.secimleri_hatirla(repo, p, girdiler)
    if teslimat is not None:
        p.ekle(schema.TESLIMATLAR, _teslimat_kaydi(teslimat, islem_id, musteri))
    return islem_id, p


@islem_servisi("SATIS")
def pesin_satis(repo: Repo, kullanici: str, *, satirlar, odeme_hesabi: str,
                indirim=0, cari_id: str | None = None, aciklama: str = "",
                teslimat: TeslimatGirdisi | None = None, eksi_stok_izni: bool | None = None,
                aktarim_cari_id: str | None = None,
                zaman: datetime | None = None, islem_id: str) -> str:
    """PEŞİN: müşteri opsiyonel (boşsa işlem carisiz yazılır); kasa + toplam.

    odeme_hesabi = CARI: müşterinin parası doğrudan başka bir cariye gitti; kasa yerine
    o cariye borç + toplam yazılır."""
    girdiler = satirlari_coz(satirlar, fiyat_sifir_olabilir=True)
    ozet = ozet_hesapla(girdiler, indirim)
    musteri = _musteri_istege_bagli(repo, cari_id)
    karsi = None
    if aktarim.aktarim_mi(odeme_hesabi):
        hesap = aktarim.CARI
        karsi = aktarim.karsi_cari(repo, aktarim_cari_id, haric=musteri["cari_id"])
    else:
        hesap = kasa_hesabi(odeme_hesabi)
    tarih = iso_zaman(zaman) if zaman else iso_zaman()
    islem_id, p = satis_paketi(
        repo, kullanici, girdiler=girdiler, ozet=ozet, musteri=musteri,
        odeme_hesabi=hesap, pesinat=SIFIR, aciklama=aciklama, teslimat=teslimat,
        eksi_stok_izni=eksi_stok_izni, tarih=tarih, islem_id=islem_id)
    if ozet.toplam > 0 and karsi is not None:
        aktarim.hareket_ekle(p, karsi, giris=True, tutar=ozet.toplam, tarih=tarih,
                             islem_id=islem_id,
                             aciklama=f"Cariden aktarım: {metin(musteri['ad'])} satışı")
    elif ozet.toplam > 0:
        p.ekle(schema.KASA_HAREKETLERI, {
            "hareket_id": yeni_id("kasa_hareket"), "tarih": tarih, "hesap": hesap,
            "tutar": ozet.toplam, "islem_id": islem_id, "aciklama": "Peşin satış",
        })
    yer = f"→ {metin(karsi['ad'])}" if karsi else f"({hesap})"
    p.ekle(schema.LOG, log_satiri(
        kullanici, "SATIS", islem_id,
        f"Peşin {tl(ozet.toplam)} {yer}, {len(girdiler)} kalem"))
    p.yaz(repo)
    return islem_id


def odeme_plani_onizleme(satirlar, *, indirim=0, pesinat=0, taksit_sayisi,
                         ilk_vade: date) -> list[taksit.PlanSatiri]:
    """Kaydetmeden önce gösterilecek ödeme planı (taksitli satışla aynı hesap)."""
    ozet = ozet_hesapla(satirlari_coz(satirlar, fiyat_sifir_olabilir=True), indirim)
    pes = _pesinat_dogrula(pesinat, ozet.toplam)
    return taksit.plan_olustur(ozet.toplam - pes, taksit_sayisi, ilk_vade)


def _pesinat_dogrula(pesinat, toplam: Decimal) -> Decimal:
    pes = tutar(pesinat, "Peşinat", sifir_olabilir=True)
    if pes >= toplam:
        raise IsKuraliHatasi(
            f"Peşinat ({tl(pes)}) toplamdan ({tl(toplam)}) küçük olmalı; "
            "tamamı ödeniyorsa Peşin satış seçin.")
    return pes


@islem_servisi("SATIS")
def taksitli_satis(repo: Repo, kullanici: str, *, satirlar, cari_id: str,
                   taksit_sayisi, ilk_vade: date, indirim=0, pesinat=0,
                   pesinat_hesabi: str | None = None, aciklama: str = "",
                   teslimat: TeslimatGirdisi | None = None, eksi_stok_izni: bool | None = None,
                   aktarim_cari_id: str | None = None,
                   zaman: datetime | None = None, _tur: str = "Taksitli",
                   vade_gun: int = 0, fis_odeme_sekli: str = "",
                   islem_id: str) -> str:
    """TAKSİTLİ: müşteri ZORUNLU; cari borç + toplam.

    Peşinat > 0 ise kasa + peşinat ve cari alacak + peşinat. Kalan tutar taksit
    sayısına eşit bölünür; kuruş farkı son taksite eklenir; vadeler aylık.
    """
    girdiler = satirlari_coz(satirlar, fiyat_sifir_olabilir=True)
    ozet = ozet_hesapla(girdiler, indirim)
    musteri = _musteri_zorunlu(repo, cari_id)
    pes = _pesinat_dogrula(pesinat, ozet.toplam)
    karsi = None
    if pes > 0 and aktarim.aktarim_mi(pesinat_hesabi):
        hesap = aktarim.CARI   # peşinat doğrudan başka bir cariye gitti
        karsi = aktarim.karsi_cari(repo, aktarim_cari_id, haric=musteri["cari_id"])
    else:
        hesap = kasa_hesabi(pesinat_hesabi) if pes > 0 else "YOK"
    plan = taksit.plan_olustur(ozet.toplam - pes, taksit_sayisi, ilk_vade)
    tarih = iso_zaman(zaman) if zaman else iso_zaman()

    islem_id, p = satis_paketi(
        repo, kullanici, girdiler=girdiler, ozet=ozet, musteri=musteri,
        odeme_hesabi=hesap, pesinat=pes, aciklama=aciklama, teslimat=teslimat,
        eksi_stok_izni=eksi_stok_izni, tarih=tarih, islem_id=islem_id,
        vade_gun=vade_gun, fis_odeme_sekli=fis_odeme_sekli)
    cid = musteri["cari_id"]
    p.ekle(schema.CARI_HAREKETLERI, {
        "hareket_id": yeni_id("cari_hareket"), "tarih": tarih, "cari_id": cid,
        "borc": ozet.toplam, "alacak": 0, "islem_id": islem_id,
        "aciklama": f"{_tur} satış",
    })
    if pes > 0 and karsi is not None:
        aktarim.hareket_ekle(p, karsi, giris=True, tutar=pes, tarih=tarih, islem_id=islem_id,
                             aciklama=f"Cariden aktarım: {metin(musteri['ad'])} peşinatı")
    elif pes > 0:
        p.ekle(schema.KASA_HAREKETLERI, {
            "hareket_id": yeni_id("kasa_hareket"), "tarih": tarih, "hesap": hesap,
            "tutar": pes, "islem_id": islem_id, "aciklama": "Satış peşinatı",
        })
    if pes > 0:
        p.ekle(schema.CARI_HAREKETLERI, {
            "hareket_id": yeni_id("cari_hareket"), "tarih": tarih, "cari_id": cid,
            "borc": 0, "alacak": pes, "islem_id": islem_id,
            "aciklama": "Peşinat" if karsi is None else f"Peşinat → {metin(karsi['ad'])} hesabına",
        })
    for ps in plan:
        p.ekle(schema.TAKSITLER, {
            "taksit_id": yeni_id("taksit"), "islem_id": islem_id, "cari_id": cid,
            "sira": ps.sira, "vade": ps.vade, "tutar": ps.tutar, "odenen": 0,
            "durum": "BEKLIYOR", "son_odeme_tarihi": "",
        })
    detay = f"{_tur} {tl(ozet.toplam)}"
    if pes > 0:
        detay += (f", peşinat {tl(pes)} → {metin(karsi['ad'])}" if karsi
                  else f", peşinat {tl(pes)} ({hesap})")
    detay += f", {len(plan)} taksit, {len(girdiler)} kalem"
    p.ekle(schema.LOG, log_satiri(kullanici, "SATIS", islem_id, detay))
    p.yaz(repo)
    return islem_id


def acik_hesap_satis(repo: Repo, kullanici: str, *, satirlar, cari_id: str, vade: date,
                     indirim=0, pesinat=0, pesinat_hesabi: str | None = None,
                     aciklama: str = "", teslimat: TeslimatGirdisi | None = None,
                     eksi_stok_izni: bool | None = None, zaman: datetime | None = None,
                     aktarim_cari_id: str | None = None, vade_gun: int = 0,
                     fis_odeme_sekli: str = "",
                     islem_id: str | None = None) -> str:
    """AÇIK HESAP / VERESİYE: taksitli ile aynı, tek taksit.

    vade_gun: fişte yazacak ödeme vadesi (gün); 0 ise fişte vade yazmaz.
    fis_odeme_sekli: fişte yazacak anlaşılan ödeme şekli (schema.FIS_ODEME_SEKILLERI);
    yalnızca bilgidir, kasa/banka/kart hareketi yazmaz."""
    if fis_odeme_sekli and fis_odeme_sekli not in schema.FIS_ODEME_SEKILLERI:
        raise IsKuraliHatasi("Geçersiz ödeme şekli.")
    return taksitli_satis(
        repo, kullanici, satirlar=satirlar, cari_id=cari_id, taksit_sayisi=1,
        ilk_vade=vade, indirim=indirim, pesinat=pesinat, pesinat_hesabi=pesinat_hesabi,
        aciklama=aciklama, teslimat=teslimat, eksi_stok_izni=eksi_stok_izni,
        aktarim_cari_id=aktarim_cari_id, zaman=zaman, _tur="Açık hesap", vade_gun=vade_gun,
        fis_odeme_sekli=fis_odeme_sekli,
        islem_id=islem_id)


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
