"""KREDİ KARTLARI: işletmenin kendi (ticari) kredi kartları.

- Kart tanımı `kredi_kartlari` sekmesindedir: ad, limit, hesap kesim günü, son ödeme günü.
  Kart numarası, CVV vb. TUTULMAZ.
- Kartla yapılan ödeme / gider / peşin alış: kasa hareketi YAZILMAZ; `kart_hareketleri`'ne
  + tutar (kart borcu artar) yazılır. İşlemin `odeme_hesabi` alanı kartın kimliğidir.
- Kart borcu ödemesi (KART_ODEME): Nakit/Banka'dan kasa − tutar, kart hareketi − tutar.
  Gelir/gider sayılmaz (gider, kartla yapıldığı anda zaten gider olmuştur).
- Açılış borcu (ACILIS, odeme_hesabi = kart): programdan önceki kart borcu; kart + tutar.
- Türetilen değerler saklanmaz: borç = Σ kart_hareketleri.tutar; kalan limit = limit − borç.
- İptal: kart hareketlerinin işareti ters kopyası yazılır (services.iptal).
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services.ortak import (
    SIFIR, IsKuraliHatasi, YazmaPaketi, aktif_mi, islem_servisi, kasa_hesabi, kilitli,
    log_satiri, metin, tamsayi, zorunlu,
)
from services.ortak import tutar as tutar_dogrula
from utils.para import tl, yuvarla
from utils.tarih import TZ, bugun, iso_zaman, tarih_coz

KASA_AD = {"NAKIT": "Kasa", "BANKA": "Banka", "POS": "POS"}


def kart_mi(hesap) -> bool:
    return metin(hesap).upper().startswith(schema.KART_ONEKI)


# ---------------------------------------------------------------------------
# Okuma
# ---------------------------------------------------------------------------
@dataclass
class KartOzeti:
    kart_id: str
    ad: str
    limit: Decimal
    kesim_gunu: int | None
    son_odeme_gunu: int | None
    aktif: bool
    borc: Decimal                     # güncel toplam kart borcu
    son_kesim: date | None = None     # son hesap kesim tarihi
    donem_borcu: Decimal = SIFIR      # son kesimde çıkan borçtan kalan (ödenecek ekstre)
    son_odeme_tarihi: date | None = None
    donem_harcamasi: Decimal = SIFIR  # son kesimden sonraki harcamalar (sonraki ekstreye)

    @property
    def kalan_limit(self) -> Decimal:
        return yuvarla(self.limit - self.borc)

    @property
    def kullanim_orani(self) -> float:
        if self.limit <= 0:
            return 0.0
        return float(min(max(self.borc / self.limit, Decimal(0)), Decimal(1)))

    @property
    def gecikmis(self) -> bool:
        return bool(self.son_odeme_tarihi and self.son_odeme_tarihi < bugun()
                    and self.donem_borcu > 0)

    @property
    def etiket(self) -> str:
        return f"💳 {self.ad}"


def _gun(yil: int, ay: int, gun: int) -> date:
    return date(yil, ay, min(gun, calendar.monthrange(yil, ay)[1]))


def _ay_ekle(yil: int, ay: int, n: int) -> tuple[int, int]:
    t = yil * 12 + (ay - 1) + n
    return t // 12, t % 12 + 1


def son_kesim_tarihi(kesim_gunu: int, bugun_: date) -> date:
    """Bugün dahil, en son hesap kesim tarihi (ay sonu taşmasında ayın son günü)."""
    bu_ay = _gun(bugun_.year, bugun_.month, kesim_gunu)
    if bu_ay <= bugun_:
        return bu_ay
    y, a = _ay_ekle(bugun_.year, bugun_.month, -1)
    return _gun(y, a, kesim_gunu)


def son_odeme_tarihi(kesim: date, kesim_gunu: int, son_odeme_gunu: int) -> date:
    """Kesimden sonraki son ödeme günü: gün kesim gününden büyükse aynı ay, değilse ertesi ay."""
    if son_odeme_gunu > kesim_gunu:
        return _gun(kesim.year, kesim.month, son_odeme_gunu)
    y, a = _ay_ekle(kesim.year, kesim.month, 1)
    return _gun(y, a, son_odeme_gunu)


def _gun_degeri(deger) -> int | None:
    if deger in (None, ""):
        return None
    try:
        g = int(float(deger))
    except (TypeError, ValueError):
        return None
    return g if 1 <= g <= 31 else None


def kartlar(repo: Repo, *, yalniz_aktif: bool = False, bugun_: date | None = None) -> list[KartOzeti]:
    """Kartlar ve hesaplanan borç/limit/ekstre bilgileri (ada göre sıralı)."""
    g = bugun_ or bugun()
    hareketler: dict[str, list[dict]] = defaultdict(list)
    for h in repo.read(schema.KART_HAREKETLERI):
        hareketler[str(h["kart_id"])].append(h)
    sonuc = []
    for k in repo.read(schema.KREDI_KARTLARI):
        aktif = aktif_mi(k["aktif"])
        if yalniz_aktif and not aktif:
            continue
        kid = str(k["kart_id"])
        hs = hareketler[kid]
        borc = yuvarla(sum((yuvarla(h["tutar"]) for h in hs), SIFIR))
        o = KartOzeti(kart_id=kid, ad=metin(k["ad"]), limit=yuvarla(k["limit"] or 0),
                      kesim_gunu=_gun_degeri(k["kesim_gunu"]),
                      son_odeme_gunu=_gun_degeri(k["son_odeme_gunu"]), aktif=aktif, borc=borc)
        if o.kesim_gunu:
            kesim = son_kesim_tarihi(o.kesim_gunu, g)
            o.son_kesim = kesim
            kesimde = SIFIR
            sonra_odenen = SIFIR
            sonra_harcanan = SIFIR
            for h in hs:
                t = yuvarla(h["tutar"])
                gun = tarih_coz(h["tarih"])
                if gun is None or gun <= kesim:
                    kesimde += t
                elif t < 0:
                    sonra_odenen += t
                else:
                    sonra_harcanan += t
            o.donem_borcu = yuvarla(max(kesimde + sonra_odenen, SIFIR))
            o.donem_harcamasi = yuvarla(sonra_harcanan)
            if o.son_odeme_gunu:
                o.son_odeme_tarihi = son_odeme_tarihi(kesim, o.kesim_gunu, o.son_odeme_gunu)
        sonuc.append(o)
    sonuc.sort(key=lambda o: (not o.aktif, o.ad.casefold()))
    return sonuc


def kart(repo: Repo, kart_id: str) -> KartOzeti | None:
    for o in kartlar(repo):
        if o.kart_id == metin(kart_id):
            return o
    return None


def hesap_adi(repo: Repo, hesap, banka_id="") -> str:
    """Ödeme hesabının ekranda gösterilecek adı: Nakit/Banka/POS veya '💳 Kart adı'.
    banka_id verilirse Banka yerine bankanın adı ("Banka (Ziraat)")."""
    h = metin(hesap)
    if metin(banka_id):
        from services import banka
        return f"Banka ({banka.banka_adi(repo, banka_id)})"
    if kart_mi(h):
        k = repo.find(schema.KREDI_KARTLARI, h)
        return f"💳 {metin(k['ad'])}" if k else "💳 Kredi kartı"
    return KASA_AD.get(h.upper(), h)


@dataclass
class KartHareketi:
    tarih: str
    islem_id: str
    tur: str
    kime: str          # tedarikçi adı / gider kategorisi
    aciklama: str
    tutar: Decimal     # + harcama, − ödeme
    borc: Decimal      # hareket sonrası kart borcu


def hareketler(repo: Repo, kart_id: str, baslangic: date | None = None,
               bitis: date | None = None) -> tuple[Decimal, list[KartHareketi]]:
    """(dönem başı borç, hareketler). Tarih sırasıyla, yürüyen borçla."""
    kid = metin(kart_id)
    islemler = {str(i["islem_id"]): i for i in repo.read(schema.ISLEMLER)}
    cari_ad = {str(c["cari_id"]): metin(c["ad"]) for c in repo.read(schema.CARILER)}
    kayitlar = sorted((h for h in repo.read(schema.KART_HAREKETLERI) if str(h["kart_id"]) == kid),
                      key=lambda h: str(h["tarih"]))
    devir = SIFIR
    borc = None
    sonuc = []
    for h in kayitlar:
        t = yuvarla(h["tutar"])
        gun = tarih_coz(h["tarih"])
        if baslangic and gun and gun < baslangic:
            devir += t
            continue
        if bitis and gun and gun > bitis:
            continue
        borc = (devir if borc is None else borc) + t
        i = islemler.get(str(h["islem_id"]), {})
        tip = metin(i.get("tip"))
        aciklama = metin(h["aciklama"])
        tur = "İptal" if aciklama.startswith("İptal") else schema.ISLEM_TIP_ADLARI.get(tip, tip)
        kime = cari_ad.get(str(i.get("cari_id", "")), "") or metin(i.get("gider_kategori"))
        if tip == "KART_ODEME":
            kime = KASA_AD.get(metin(i.get("odeme_hesabi")), "")
        sonuc.append(KartHareketi(tarih=str(h["tarih"]), islem_id=metin(h["islem_id"]), tur=tur,
                                  kime=kime, aciklama=metin(i.get("aciklama")) or aciklama,
                                  tutar=t, borc=yuvarla(borc)))
    return yuvarla(devir), sonuc


# ---------------------------------------------------------------------------
# İşlem servislerinin kullandığı yardımcılar
# ---------------------------------------------------------------------------
def odeme_hesabi_coz(repo: Repo, deger, tutar: Decimal | None = None) -> str:
    """Nakit/Banka/POS veya aktif bir kart kimliği döner. Kartta limit kontrolü yapar."""
    if not kart_mi(deger):
        return kasa_hesabi(deger)
    kid = metin(deger)
    k = kart(repo, kid)
    if k is None:
        raise IsKuraliHatasi("Seçilen kredi kartı bulunamadı.")
    if not k.aktif:
        raise IsKuraliHatasi(f"{k.ad} kartı pasif; Banka > Kartlar'dan aktifleştirin.")
    if tutar is not None and yuvarla(tutar) > k.kalan_limit:
        raise IsKuraliHatasi(
            f"{k.ad} kartının kalan limiti ({tl(max(k.kalan_limit, SIFIR))}) bu tutara "
            f"({tl(tutar)}) yetmiyor. Başka hesap seçin veya kart limitini güncelleyin.")
    return kid


def limit_uyarisi(repo: Repo, kart_id: str, tutar) -> str | None:
    """Ekranda gösterilecek limit bilgisi/uyarısı (kayıt engeli servis tarafında)."""
    k = kart(repo, kart_id)
    if k is None:
        return None
    if yuvarla(tutar) > k.kalan_limit:
        return (f"{k.ad}: kalan limit {tl(max(k.kalan_limit, SIFIR))}, bu tutar limiti aşıyor; "
                "kayıt yapılamaz.")
    return None


def cikis_ekle(p: YazmaPaketi, hesap: str, miktar: Decimal, *, tarih: str, islem_id: str,
               aciklama: str, banka_id: str = "") -> None:
    """Ödeme hesabından çıkış: kasa hesabına − tutar ya da karta + harcama."""
    if kart_mi(hesap):
        p.ekle(schema.KART_HAREKETLERI, {
            "hareket_id": yeni_id("kart_hareket"), "tarih": tarih, "kart_id": hesap,
            "tutar": miktar, "islem_id": islem_id, "aciklama": aciklama,
        })
    else:
        p.ekle(schema.KASA_HAREKETLERI, {
            "hareket_id": yeni_id("kasa_hareket"), "tarih": tarih, "hesap": hesap,
            "tutar": -miktar, "islem_id": islem_id, "aciklama": aciklama,
            "banka_id": banka_id,
        })


# ---------------------------------------------------------------------------
# Kart tanımı
# ---------------------------------------------------------------------------
def _alanlar(ad, limit, kesim_gunu, son_odeme_gunu) -> dict:
    ad = zorunlu(ad, "Kart adı")
    if sum(ch.isdigit() for ch in ad) > 6:
        raise IsKuraliHatasi("Kart adına kart numarası yazmayın; ör. 'Ziraat Ticari' veya "
                             "'Garanti …1234' yeterli.")
    lim = tutar_dogrula(limit, "Kart limiti")
    gunler = {}
    for alan, deger, etiket in (("kesim_gunu", kesim_gunu, "Hesap kesim günü"),
                                ("son_odeme_gunu", son_odeme_gunu, "Son ödeme günü")):
        if deger in (None, "", 0):
            gunler[alan] = ""
        else:
            g = tamsayi(deger, etiket, en_az=1)
            if g > 31:
                raise IsKuraliHatasi(f"{etiket} 1 ile 31 arasında olmalı.")
            gunler[alan] = g
    if bool(gunler["kesim_gunu"]) != bool(gunler["son_odeme_gunu"]):
        raise IsKuraliHatasi("Hesap kesim günü ve son ödeme günü birlikte girilmeli "
                             "(ya ikisi de boş kalır).")
    return {"ad": ad, "limit": lim, **gunler}


def _ayni_ad(repo: Repo, ad: str, haric: str | None = None) -> None:
    for k in repo.read(schema.KREDI_KARTLARI):
        if metin(k["ad"]).casefold() == ad.casefold() and str(k["kart_id"]) != haric:
            raise IsKuraliHatasi(f"'{ad}' adında bir kart zaten var.")


@kilitli
def kart_ekle(repo: Repo, kullanici: str, *, ad: str, limit, kesim_gunu=None,
              son_odeme_gunu=None) -> str:
    a = _alanlar(ad, limit, kesim_gunu, son_odeme_gunu)
    _ayni_ad(repo, a["ad"])
    kid = yeni_id("kart")
    p = YazmaPaketi()
    p.ekle(schema.KREDI_KARTLARI, {"kart_id": kid, **a, "aktif": 1, "olusturma": iso_zaman()})
    p.ekle(schema.LOG, log_satiri(kullanici, "KART_EKLE", kid, f"{a['ad']} limit {tl(a['limit'])}"))
    p.yaz(repo)
    return kid


@kilitli
def kart_guncelle(repo: Repo, kullanici: str, kart_id: str, *, ad: str, limit, kesim_gunu=None,
                  son_odeme_gunu=None, aktif: bool = True) -> None:
    k = repo.find(schema.KREDI_KARTLARI, metin(kart_id))
    if k is None:
        raise IsKuraliHatasi("Kart bulunamadı.")
    a = _alanlar(ad, limit, kesim_gunu, son_odeme_gunu)
    _ayni_ad(repo, a["ad"], haric=str(k["kart_id"]))
    p = YazmaPaketi()
    p.guncelle(schema.KREDI_KARTLARI, str(k["kart_id"]), {**a, "aktif": 1 if aktif else 0})
    p.ekle(schema.LOG, log_satiri(
        kullanici, "KART_GUNCELLE", str(k["kart_id"]),
        f"{a['ad']} limit {tl(a['limit'])}{'' if aktif else ' (pasif)'}"))
    p.yaz(repo)


# ---------------------------------------------------------------------------
# Kart borcu ödemesi ve açılış borcu
# ---------------------------------------------------------------------------
def _kart_zorunlu(repo: Repo, kart_id) -> KartOzeti:
    k = kart(repo, kart_id) if metin(kart_id) else None
    if k is None:
        raise IsKuraliHatasi("Kredi kartı seçin.")
    return k


@islem_servisi("KART_ODEME")
def kart_borcu_ode(repo: Repo, kullanici: str, *, kart_id: str, tutar, odeme_hesabi: str,
                   aciklama: str = "", banka_id: str = "", zaman: datetime | None = None,
                   islem_id: str) -> str:
    """Kart borcunu Nakit/Banka/POS'tan öder: kasa − tutar, kart borcu − tutar.
    Hesap Banka ise banka_id (banka tanımlıysa zorunlu, bkz. banka.hesap_bankasi)."""
    from services import banka
    k = _kart_zorunlu(repo, kart_id)
    hesap = kasa_hesabi(odeme_hesabi)
    bid = banka.hesap_bankasi(repo, hesap, banka_id)
    miktar = tutar_dogrula(tutar, "Tutar")
    tarih = iso_zaman(zaman) if zaman else iso_zaman()
    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": "KART_ODEME", "cari_id": "",
        "ara_toplam": miktar, "indirim": 0, "toplam": miktar, "pesinat": 0,
        "odeme_hesabi": hesap, "aciklama": metin(aciklama) or f"{k.ad} kart borcu ödemesi",
        "kullanici": kullanici, "iptal": 0,
    })
    p.ekle(schema.KASA_HAREKETLERI, {
        "hareket_id": yeni_id("kasa_hareket"), "tarih": tarih, "hesap": hesap,
        "tutar": -miktar, "islem_id": islem_id, "aciklama": f"Kart borcu ödemesi: {k.ad}",
        **({"banka_id": bid} if bid else {}),
    })
    p.ekle(schema.KART_HAREKETLERI, {
        "hareket_id": yeni_id("kart_hareket"), "tarih": tarih, "kart_id": k.kart_id,
        "tutar": -miktar, "islem_id": islem_id, "aciklama": f"Ödeme ({KASA_AD[hesap]})",
    })
    p.ekle(schema.LOG, log_satiri(kullanici, "KART_ODEME", islem_id,
                                  f"{k.ad} {tl(miktar)} ({KASA_AD[hesap]})"))
    p.yaz(repo)
    return islem_id


def gecerli_acilis(repo: Repo, kart_id: str) -> dict | None:
    for i in repo.read(schema.ISLEMLER):
        if (metin(i["tip"]) == "ACILIS" and not aktif_mi(i["iptal"])
                and metin(i["odeme_hesabi"]) == metin(kart_id)):
            return i
    return None


@islem_servisi("ACILIS")
def kart_acilis_borcu(repo: Repo, kullanici: str, *, kart_id: str, tutar,
                      tarih: date | None = None, aciklama: str = "", islem_id: str) -> str:
    """Programdan önceki kart borcu. Kasaya dokunmaz; kart borcu + tutar. Kart başına tek."""
    k = _kart_zorunlu(repo, kart_id)
    miktar = tutar_dogrula(tutar, "Kart borcu")
    gun = tarih or bugun()
    if gun > bugun():
        raise IsKuraliHatasi("Tarih ileri bir tarih olamaz.")
    if (mevcut := gecerli_acilis(repo, k.kart_id)) is not None:
        raise IsKuraliHatasi(
            f"{k.ad} kartının başlangıç borcu zaten girilmiş ({tl(mevcut['toplam'])}, "
            f"{mevcut['islem_id']}). Değiştirmek için önce Banka > Kartlar'daki tablodan silin.")
    zaman = iso_zaman(datetime.combine(gun, time(0, 0), tzinfo=TZ))
    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": zaman, "tip": "ACILIS", "cari_id": "",
        "ara_toplam": miktar, "indirim": 0, "toplam": miktar, "pesinat": 0,
        "odeme_hesabi": k.kart_id, "aciklama": metin(aciklama) or f"{k.ad} başlangıç borcu",
        "kullanici": kullanici, "iptal": 0,
    })
    p.ekle(schema.KART_HAREKETLERI, {
        "hareket_id": yeni_id("kart_hareket"), "tarih": zaman, "kart_id": k.kart_id,
        "tutar": miktar, "islem_id": islem_id, "aciklama": "Başlangıç borcu",
    })
    p.ekle(schema.LOG, log_satiri(kullanici, "ACILIS", islem_id, f"{k.ad} kart borcu {tl(miktar)}"))
    p.yaz(repo)
    return islem_id
