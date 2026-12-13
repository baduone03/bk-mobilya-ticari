"""Cariler (müşteri/tedarikçi), bakiye ve hesap ekstresi.

Bakiye SAKLANMAZ: Σborç − Σalacak (pozitif: cari bize borçlu).
Müşteriden yalnızca ad, telefon, adres tutulur.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services.ortak import (
    CARI_SILINDI, IsKuraliHatasi, YazmaPaketi, cari_silindi_mi, kilitli, log_satiri, metin, zorunlu,
)
from utils import telefon
from utils.para import tl, yuvarla
from utils.tarih import iso_zaman, tarih_coz

SIFIR = Decimal("0.00")


def _tel(deger) -> str:
    try:
        return telefon.normalize(deger)
    except ValueError as e:
        raise IsKuraliHatasi(str(e)) from None


def _tip(deger) -> str:
    tip = metin(deger).upper()
    if tip not in schema.CARI_TIPLERI:
        raise IsKuraliHatasi("Cari tipi Müşteri veya Tedarikçi olmalı.")
    return tip


def sabit_mi(cari_id: str) -> bool:
    return cari_id == schema.PERAKENDE_CARI_ID


# ---------------------------------------------------------------------------
# Okuma / hesaplama
# ---------------------------------------------------------------------------
def bakiyeler(repo: Repo) -> dict[str, Decimal]:
    """cari_id -> Σborç − Σalacak."""
    toplam: dict[str, Decimal] = defaultdict(lambda: SIFIR)
    for h in repo.read(schema.CARI_HAREKETLERI):
        toplam[str(h["cari_id"])] += yuvarla(h["borc"]) - yuvarla(h["alacak"])
    return {k: yuvarla(v) for k, v in toplam.items()}


def bakiye(repo: Repo, cari_id: str) -> Decimal:
    return bakiyeler(repo).get(cari_id, SIFIR)


@dataclass
class CariSatiri:
    cari_id: str
    tip: str
    ad: str
    telefon: str
    adres: str
    notlar: str
    bakiye: Decimal

    @property
    def etiket(self) -> str:
        return cari_etiketi(self.ad, self.telefon)


@dataclass
class BakiyeOzeti:
    """Cari tipine göre ayrılmış toplamlar (hepsi pozitif tutar)."""
    musteri_alacagimiz: Decimal      # müşteriler bize borçlu (bakiye > 0)
    musteri_avanslari: Decimal       # müşteriye borçluyuz: fazla ödeme/avans (bakiye < 0)
    tedarikci_borcumuz: Decimal      # tedarikçiye borçluyuz (bakiye < 0)
    tedarikci_avanslari: Decimal     # tedarikçiye fazla ödedik (bakiye > 0)


def bakiye_ozeti(satirlar: list["CariSatiri"]) -> BakiyeOzeti:
    """Bakiyeler cari TİPİNE göre ayrı toplanır: müşteri avansı tedarikçi borcuna,
    tedarikçi avansı müşteri alacağına karışmaz."""
    def topla(tip: str, pozitif: bool) -> Decimal:
        return yuvarla(sum((abs(c.bakiye) for c in satirlar
                            if c.tip == tip and (c.bakiye > 0 if pozitif else c.bakiye < 0)),
                           Decimal(0)))
    return BakiyeOzeti(
        musteri_alacagimiz=topla("MUSTERI", True), musteri_avanslari=topla("MUSTERI", False),
        tedarikci_borcumuz=topla("TEDARIKCI", False), tedarikci_avanslari=topla("TEDARIKCI", True))


def cari_etiketi(ad, tel) -> str:
    """Seçim listeleri için: 'Ad (…4567)'; telefon yoksa yalnızca ad."""
    ad = metin(ad)
    rakam = "".join(ch for ch in metin(tel) if ch.isdigit())
    return f"{ad} (…{rakam[-4:]})" if len(rakam) >= 4 else ad


def cari_listesi(repo: Repo, tip: str | None = None, *,
                 silinenler: bool = False) -> list[CariSatiri]:
    """Perakende Müşteri en başta, diğerleri ada göre sıralı. Silinen cariler varsayılan
    olarak verilmez (geçmiş işlemlerde adları görünmeye devam eder)."""
    b = bakiyeler(repo)
    sonuc = [
        CariSatiri(
            cari_id=str(c["cari_id"]), tip=metin(c["tip"]), ad=metin(c["ad"]),
            telefon=metin(c["telefon"]), adres=metin(c["adres"]), notlar=metin(c["notlar"]),
            bakiye=b.get(str(c["cari_id"]), SIFIR),
        )
        for c in repo.read(schema.CARILER)
        if (tip is None or metin(c["tip"]) == tip) and (silinenler or not cari_silindi_mi(c))
    ]
    sonuc.sort(key=lambda c: (not sabit_mi(c.cari_id), c.ad.casefold()))
    return sonuc


@dataclass
class EkstreSatiri:
    tarih: str
    aciklama: str
    islem_id: str
    borc: Decimal
    alacak: Decimal
    bakiye: Decimal
    tur: str = ""       # işlem türü: Satış, Tahsilat, İptal…
    icerik: str = ""    # alınan/satılan ürünler ("Koltuk – Gri (2 adet)") veya işlem notu


@dataclass
class Ekstre:
    devir: Decimal
    satirlar: list[EkstreSatiri]
    toplam_borc: Decimal
    toplam_alacak: Decimal
    son_bakiye: Decimal


_IPTAL_ONEKI = "İptal"   # services.iptal.IPTAL_ONEKI (döngüsel içe aktarmayı önlemek için)


def _islem_bilgileri(repo: Repo, cari_id: str,
                     idler: set[str]) -> tuple[dict[str, str], dict[str, str]]:
    """İşlem kimliği -> (tür adı, içerik). İçerik: ürünler varsa "Ürün – Renk – Ebat (N adet)",
    yoksa kullanıcının işlem notu / gider kategorisi."""
    if not idler:
        return {}, {}
    urun_ad = {str(u["urun_id"]): metin(u["ad"]) for u in repo.read(schema.URUNLER)}
    cari_ad = {str(c["cari_id"]): metin(c["ad"]) for c in repo.read(schema.CARILER)}
    varyant_ad = {
        str(v["varyant_id"]): " – ".join(
            x for x in (urun_ad.get(str(v["urun_id"]), ""), metin(v["renk"]), metin(v["ebat"])) if x)
        for v in repo.read(schema.VARYANTLAR)
    }
    urunler: dict[str, list[str]] = defaultdict(list)
    for sat in repo.read(schema.ISLEM_SATIRLARI):
        iid = str(sat["islem_id"])
        if iid in idler:
            try:
                adet = int(Decimal(str(sat["adet"])))
            except Exception:
                adet = 0
            urunler[iid].append(f"{varyant_ad.get(str(sat['varyant_id']), '(ürün bulunamadı)')} "
                                f"({adet} adet)")
    tur: dict[str, str] = {}
    icerik: dict[str, str] = {}
    for i in repo.read(schema.ISLEMLER):
        iid = str(i["islem_id"])
        if iid not in idler:
            continue
        tip = metin(i["tip"])
        ad = schema.ISLEM_TIP_ADLARI.get(tip, tip)
        if metin(i.get("odeme_hesabi")) == schema.CARI_AKTARIM and str(i["cari_id"]) != cari_id:
            # Başka carinin işleminden bu cariye aktarım: kimin hangi işlemi olduğu yazılır
            tur[iid] = "Cariden aktarım" if tip in ("TAHSILAT", "SATIS") else "Cariye aktarım"
            kaynak = cari_ad.get(str(i["cari_id"]), "") or metin(i.get("gider_kategori"))
            icerik[iid] = f"{ad}: {kaynak}" if kaynak else ad
            continue
        tur[iid] = ad
        icerik[iid] = ", ".join(urunler[iid]) or metin(i.get("aciklama")) \
            or metin(i.get("gider_kategori"))
    return tur, icerik


def ekstre(repo: Repo, cari_id: str, baslangic: date | None = None,
           bitis: date | None = None) -> Ekstre:
    """Tarih aralıklı hesap ekstresi; aralıktan önceki hareketler 'devir' olur."""
    if baslangic and bitis and baslangic > bitis:
        raise IsKuraliHatasi("Başlangıç tarihi bitiş tarihinden sonra olamaz.")
    hareketler = [h for h in repo.read(schema.CARI_HAREKETLERI) if str(h["cari_id"]) == cari_id]
    hareketler.sort(key=lambda h: str(h["tarih"]))
    tur, icerik = _islem_bilgileri(repo, cari_id, {metin(h["islem_id"]) for h in hareketler})
    devir = SIFIR
    satirlar: list[EkstreSatiri] = []
    toplam_borc = toplam_alacak = SIFIR
    bakiye_ = SIFIR
    for h in hareketler:
        gun = tarih_coz(h["tarih"])
        borc, alacak = yuvarla(h["borc"]), yuvarla(h["alacak"])
        if baslangic and gun and gun < baslangic:
            devir += borc - alacak
            continue
        if bitis and gun and gun > bitis:
            continue
        if not satirlar:
            bakiye_ = devir
        bakiye_ += borc - alacak
        toplam_borc += borc
        toplam_alacak += alacak
        iid, aciklama = metin(h["islem_id"]), metin(h["aciklama"])
        satirlar.append(EkstreSatiri(
            tarih=str(h["tarih"]), aciklama=aciklama,
            islem_id=iid, borc=borc, alacak=alacak, bakiye=bakiye_,
            tur="İptal" if aciklama.startswith(_IPTAL_ONEKI) else tur.get(iid, ""),
            icerik=icerik.get(iid, ""),
        ))
    son = satirlar[-1].bakiye if satirlar else devir
    return Ekstre(devir=yuvarla(devir), satirlar=satirlar, toplam_borc=toplam_borc,
                  toplam_alacak=toplam_alacak, son_bakiye=yuvarla(son))


# ---------------------------------------------------------------------------
# Yazma
# ---------------------------------------------------------------------------
def ayni_adli_cariler(repo: Repo, tip: str, ad: str, haric: str | None = None) -> list[dict]:
    """Aynı tipte, adı (büyük/küçük harf ve boşluk farkı gözetmeden) aynı olan cariler."""
    hedef = metin(ad).casefold()
    return [
        c for c in repo.read(schema.CARILER)
        if metin(c["tip"]) == tip and metin(c["ad"]).casefold() == hedef
        and str(c["cari_id"]) != haric and not cari_silindi_mi(c)
    ]


def _cift_kayit_kontrolu(repo: Repo, tip: str, ad: str, tel: str,
                         haric: str | None = None) -> None:
    """Aynı ad VE aynı telefon (ikisi de boş dahil) varsa engeller."""
    for c in ayni_adli_cariler(repo, tip, ad, haric):
        try:
            mevcut_tel = telefon.normalize(c["telefon"])
        except ValueError:
            mevcut_tel = metin(c["telefon"])
        if mevcut_tel == tel:
            if tel:
                raise IsKuraliHatasi(f"'{ad}' adında ve aynı telefonla kayıtlı bir cari zaten var.")
            raise IsKuraliHatasi(
                f"'{ad}' adında telefonsuz bir cari zaten var. Ayırt etmek için telefon girin."
            )


def ayni_ad_uyarisi(repo: Repo, tip: str, ad: str, haric: str | None = None) -> str | None:
    """Aynı adlı başka cari varsa (kayda engel olmayan) uyarı metni; yoksa None."""
    tip_kod = metin(tip).upper()
    digerleri = ayni_adli_cariler(repo, tip_kod, ad, haric) if metin(ad) else []
    if not digerleri:
        return None
    etiketler = ", ".join(cari_etiketi(c["ad"], c["telefon"]) for c in digerleri)
    return (f"Dikkat: aynı adda {len(digerleri)} cari daha var: {etiketler}. "
            "Seçim listelerinde telefonun son 4 hanesiyle ayırt edebilirsiniz.")


@kilitli
def cari_ekle(repo: Repo, kullanici: str, *, tip: str, ad: str, telefon: str = "",
              adres: str = "", notlar: str = "") -> str:
    tip = _tip(tip)
    ad = zorunlu(ad, "Ad")
    tel = _tel(telefon)
    _cift_kayit_kontrolu(repo, tip, ad, tel)
    cari_id = yeni_id("cari")
    p = YazmaPaketi()
    p.ekle(schema.CARILER, {
        "cari_id": cari_id, "tip": tip, "ad": ad, "telefon": tel,
        "adres": metin(adres), "notlar": metin(notlar), "olusturma": iso_zaman(), "aktif": 1,
    })
    # Log'a telefon/adres YAZILMAZ.
    p.ekle(schema.LOG, log_satiri(kullanici, "CARI_EKLE", cari_id, f"{tip}: {ad}"))
    p.yaz(repo)
    return cari_id


def islemi_var_mi(repo: Repo, cari_id: str) -> bool:
    """Cariye bağlı herhangi bir kayıt (iptal edilmiş olsa da) var mı?

    cari_id kolonu olan tüm sekmelere bakılır (islemler, cari_hareketleri, taksitler,
    teslimatlar…). İptal edilen işlemler de sayılır: ters kayıtları cariye bağlıdır.
    """
    for sekme, kolonlar in schema.SEKMELER.items():
        if sekme == schema.CARILER or "cari_id" not in kolonlar:
            continue
        if any(metin(r.get("cari_id")) == cari_id for r in repo.read(sekme)):
            return True
    return False


def tip_degisebilir_mi(repo: Repo, cari_id: str) -> bool:
    return not sabit_mi(cari_id) and not islemi_var_mi(repo, cari_id)


@kilitli
def cari_guncelle(repo: Repo, kullanici: str, cari_id: str, *, ad: str,
                  telefon: str = "", adres: str = "", notlar: str = "",
                  tip: str | None = None) -> None:
    """Ad/telefon/adres/not günceller.

    Tip (müşteri/tedarikçi) yalnızca cariye hiç işlem girilmemişse değiştirilebilir;
    işlemi olan carinin tipi değişirse borç/alacak hareketlerinin anlamı bozulurdu.
    """
    mevcut = repo.find(schema.CARILER, cari_id)
    if mevcut is None:
        raise IsKuraliHatasi("Cari bulunamadı.")
    if sabit_mi(cari_id):
        raise IsKuraliHatasi(f"'{schema.PERAKENDE_CARI_AD}' sabit caridir, düzenlenemez.")
    if cari_silindi_mi(mevcut):
        raise IsKuraliHatasi("Bu cari silinmiş; düzenlenemez.")
    eski_tip = metin(mevcut["tip"])
    yeni_tip = eski_tip if tip is None else _tip(tip)
    if yeni_tip != eski_tip and islemi_var_mi(repo, cari_id):
        raise IsKuraliHatasi(
            "Bu cariye işlem girilmiş; müşteri/tedarikçi tipi değiştirilemez. "
            "Yeni tipte ayrı bir cari açın.")
    ad = zorunlu(ad, "Ad")
    tel = _tel(telefon)
    _cift_kayit_kontrolu(repo, yeni_tip, ad, tel, haric=cari_id)
    p = YazmaPaketi()
    degisen = {"ad": ad, "telefon": tel, "adres": metin(adres), "notlar": metin(notlar)}
    if yeni_tip != eski_tip:
        degisen["tip"] = yeni_tip
    p.guncelle(schema.CARILER, cari_id, degisen)
    detay = ad if yeni_tip == eski_tip else f"{ad} (tip: {eski_tip} → {yeni_tip})"
    p.ekle(schema.LOG, log_satiri(kullanici, "CARI_GUNCELLE", cari_id, detay))
    p.yaz(repo)


# ---------------------------------------------------------------------------
# Silme (kayıt tabloda kalır: aktif = -1)
# ---------------------------------------------------------------------------
def silme_engeli(repo: Repo, cari_id: str) -> str | None:
    """Cari silinemiyorsa nedeni; silinebilirse None.

    Hesabı açık (bakiye ≠ 0), ödenmemiş taksiti veya açık siparişi olan cari silinemez:
    önce hesap kapatılır ya da yanlış işlemler silinir (iptal)."""
    from services import siparis  # döngüsel içe aktarmayı önlemek için

    c = repo.find(schema.CARILER, metin(cari_id))
    if c is None:
        return "Cari bulunamadı."
    ad = metin(c["ad"])
    if sabit_mi(cari_id):
        return f"'{schema.PERAKENDE_CARI_AD}' sabit caridir, silinemez."
    if cari_silindi_mi(c):
        return f"'{ad}' zaten silinmiş."
    b = bakiye(repo, cari_id)
    if b != 0:
        yon = "bize borçlu" if b > 0 else "biz borçluyuz"
        return (f"'{ad}' hesabı kapalı değil ({yon}: {tl(abs(b))}). "
                "Önce hesabı kapatın ya da yanlış girilen işlemleri silin.")
    for t in repo.read(schema.TAKSITLER):
        if metin(t["cari_id"]) == cari_id and metin(t["durum"]) in ("BEKLIYOR", "KISMI"):
            return f"'{ad}' carisinin ödenmemiş taksiti var."
    for s in siparis.siparisler(repo, yalniz_acik=True):
        if cari_id in (s.tedarikci_id, s.musteri_id):
            return f"'{ad}' carisinin açık siparişi var; önce siparişi teslim alın ya da iptal edin."
    return None


@kilitli
def cari_sil(repo: Repo, kullanici: str, cari_id: str) -> None:
    """Cariyi siler: listelerden ve seçim kutularından kalkar. Kayıt silinmez (CLAUDE.md):
    aktif = -1 yazılır; geçmiş işlemlerde, fişlerde ve ekstrelerde adı görünmeye devam eder."""
    engel = silme_engeli(repo, cari_id)
    if engel:
        raise IsKuraliHatasi(engel)
    c = repo.find(schema.CARILER, metin(cari_id))
    p = YazmaPaketi()
    p.guncelle(schema.CARILER, metin(cari_id), {"aktif": CARI_SILINDI})
    p.ekle(schema.LOG, log_satiri(kullanici, "CARI_SIL", metin(cari_id), metin(c["ad"])))
    p.yaz(repo)
