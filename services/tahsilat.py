"""TAHSİLAT (müşteriden para).

CLAUDE.md §5:
- Kasa + tutar, cari alacak + tutar.
- Müşterinin açık taksitleri varsa tutar EN ESKİ vadeden başlayarak dağıtılır
  (odenen artar, durum KISMI/ODENDI olur). Kullanıcı belirli bir taksiti de seçebilir.

Belirli taksit seçilirse önce o taksite uygulanır; artan kısım kalan açık taksitlere
yine en eski vadeden başlayarak dağıtılır. Tüm taksitleri aşan kısım dağıtılmaz;
cari alacağa yazılır (müşteri avansı) ve sonuçta bildirilir.

Dağılım `tahsilat_dagitimlari` sekmesine (taksit başına bir satır) yazılır;
işlem iptali (Faz 5) buradan okuyup taksitlerin `odenen` değerini geri alır.
Log'a yalnızca insan okuyacağı özet yazılır.

CARİYE AKTARIM (odeme_hesabi = "CARI"): müşterinin parası kasaya girmeden başka bir
cariye gider (ör. Suat'ın ödemesi doğrudan tedarikçi Anka Metal'e). Kasa hareketi
YAZILMAZ; müşteriye cari alacak + tutar (taksit dağıtımı aynen), hedef cariye
cari borç + tutar (tedarikçiye borcumuz azalır). Tek işlemdir: iptal edilince iki
cari hareketi de birlikte geri alınır. `aktarim_odeme_sekli` (Kredi kartı / Havale/EFT)
yalnızca bilgidir: iki carinin ekstresinde "Suat → Anka Metal (Kredi kartı)" yazar.

POS KOMİSYONU (yalnızca odeme_hesabi = POS): komisyon_orani > 0 ise müşterinin
hesabından tutarın TAMAMI düşer (cari alacak + tutar, kasa POS + tutar) ve
tutar × oran / 100 kadar komisyon, aynı atomik yazımda bağlı bir GİDER işlemi olarak
yazılır (kategori "POS komisyonu", kasa POS − komisyon). Gider kimliği tahsilattan
türetilir (THS-… → GDR-…-K); tahsilat iptal edilince bu gider de iptal edilir.

POS TAHSİLATINI CARİYE AKTARMA (yalnızca odeme_hesabi = POS, `pos_aktarim_cari_id`):
müşteri kartı bizim POS'umuzdan çeker, paranın TAMAMI bir cariye (ör. tedarikçiye)
aktarılır. Aynı atomik yazımda tahsilat + komisyon gideri + bağlı bir ÖDEME işlemi
yazılır: kimlik tahsilattan türetilir (THS-… → ODM-…-A), kasa POS − tutar, hedef cariye
cari borç + tutar (tedarikçiye borcumuz azalır). POS hesabında giriş ve çıkış görünür;
komisyon bizden düşer (POS'ta −komisyon kalır). Tahsilat iptal edilince bağlı ödeme de
iptal edilir; ödeme tek başına da iptal edilebilir.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import banka as banka_srv
from services import taksit as taksit_srv
from services.ortak import (
    SIFIR, IsKuraliHatasi, YazmaPaketi, islem_servisi, kasa_hesabi, log_satiri, metin, silinmis_cari_engeli,
)
from services.ortak import tutar as tutar_dogrula
from utils.para import tl, yuvarla

POS_KOMISYON_KATEGORI = "POS komisyonu"


def komisyon_gider_id(tahsilat_id: str) -> str:
    """Tahsilata bağlı POS komisyonu giderinin kimliği (tahsilattan türetilir)."""
    kimlik = metin(tahsilat_id)
    govde = kimlik.split("-", 1)[1] if "-" in kimlik else kimlik
    return f"GDR-{govde}-K"


def pos_aktarim_id(tahsilat_id: str) -> str:
    """POS tahsilatının cariye aktarıldığı bağlı ÖDEME işleminin kimliği."""
    kimlik = metin(tahsilat_id)
    govde = kimlik.split("-", 1)[1] if "-" in kimlik else kimlik
    return f"ODM-{govde}-A"


def komisyon_orani_coz(oran) -> Decimal:
    """Oran (%): 0 ≤ oran < 100, en çok 2 ondalık."""
    try:
        o = Decimal(str(oran if oran not in (None, "") else 0).replace(",", "."))
    except Exception:
        raise IsKuraliHatasi("Komisyon oranı sayı olmalı.") from None
    if not o.is_finite() or o < 0 or o >= 100:
        raise IsKuraliHatasi("Komisyon oranı 0 ile 100 arasında olmalı.")
    return yuvarla(o)


def oran_metni(oran) -> str:
    """%2,5 biçimi (gereksiz sıfırlar atılır)."""
    o = komisyon_orani_coz(oran)
    m = f"{o:.2f}".rstrip("0").rstrip(".")
    return "%" + m.replace(".", ",")


def komisyon_hesapla(miktar, oran) -> Decimal:
    """Komisyon tutarı = tutar × oran / 100 (2 hane, ROUND_HALF_UP)."""
    return yuvarla(yuvarla(miktar) * komisyon_orani_coz(oran) / 100)
from utils.tarih import iso_tarih, iso_zaman, simdi, sonraki_is_gunu, tarih_coz


@dataclass
class Uygulama:
    taksit: taksit_srv.TaksitSatiri
    tutar: Decimal

    @property
    def yeni_odenen(self) -> Decimal:
        return yuvarla(self.taksit.odenen + self.tutar)

    @property
    def yeni_durum(self) -> str:
        return taksit_srv.durum_hesapla(self.taksit.tutar, self.yeni_odenen)


@dataclass
class Dagitim:
    uygulamalar: list[Uygulama] = field(default_factory=list)
    dagitilmayan: Decimal = SIFIR


def dagitim_hesapla(acik: list[taksit_srv.TaksitSatiri], miktar: Decimal,
                    secili_taksit_id: str | None = None) -> Dagitim:
    """Saf hesap (yazma yok): hangi taksite ne kadar uygulanacağı."""
    sira = sorted(acik, key=lambda t: (t.vade, t.islem_id, t.sira))
    if secili_taksit_id:
        secili = [t for t in sira if t.taksit_id == secili_taksit_id]
        if not secili:
            raise IsKuraliHatasi("Seçilen taksit bu müşteriye ait açık bir taksit değil.")
        sira = secili + [t for t in sira if t.taksit_id != secili_taksit_id]
    d = Dagitim()
    kalan = yuvarla(miktar)
    for t in sira:
        if kalan <= 0:
            break
        uygula = min(kalan, t.kalan)
        if uygula > 0:
            d.uygulamalar.append(Uygulama(taksit=t, tutar=uygula))
            kalan -= uygula
    d.dagitilmayan = yuvarla(kalan)
    return d


def _musteri(repo: Repo, cari_id: str) -> dict:
    if not metin(cari_id):
        raise IsKuraliHatasi("Müşteri seçin.")
    if metin(cari_id) == schema.PERAKENDE_CARI_ID:
        raise IsKuraliHatasi(f"'{schema.PERAKENDE_CARI_AD}' için tahsilat girilemez.")
    c = repo.find(schema.CARILER, metin(cari_id))
    if c is None:
        raise IsKuraliHatasi("Müşteri bulunamadı.")
    silinmis_cari_engeli(c)
    if metin(c["tip"]) != "MUSTERI":
        raise IsKuraliHatasi("Tahsilat yalnızca müşteriden alınır; tedarikçiye ödeme için Ödeme'yi kullanın.")
    return c


def _hedef_cari(repo: Repo, hedef_cari_id: str | None, musteri: dict) -> dict:
    hid = metin(hedef_cari_id)
    if not hid:
        raise IsKuraliHatasi("Paranın aktarıldığı cariyi seçin.")
    if hid == schema.PERAKENDE_CARI_ID:
        raise IsKuraliHatasi(f"'{schema.PERAKENDE_CARI_AD}' carisine aktarım yapılamaz.")
    if hid == str(musteri["cari_id"]):
        raise IsKuraliHatasi("Para aynı cariye aktarılamaz; başka bir cari seçin.")
    h = repo.find(schema.CARILER, hid)
    if h is None:
        raise IsKuraliHatasi("Aktarılacak cari bulunamadı.")
    silinmis_cari_engeli(h)
    return h


def onizleme(repo: Repo, cari_id: str, miktar, secili_taksit_id: str | None = None) -> Dagitim:
    _musteri(repo, cari_id)
    return dagitim_hesapla(taksit_srv.acik_taksitler(repo, cari_id),
                           tutar_dogrula(miktar, "Tutar"), secili_taksit_id)


def dagitimlar(repo: Repo, islem_id: str) -> list[dict]:
    """Bir tahsilat işleminin taksitlere dağılımı (iptal için)."""
    return [d for d in repo.read(schema.TAHSILAT_DAGITIMLARI) if str(d["islem_id"]) == islem_id]


@dataclass
class TahsilatSonucu:
    islem_id: str
    dagitim: Dagitim
    taksit_sayisi: int = 0
    komisyon: Decimal = SIFIR
    aktarilan: Decimal = SIFIR   # POS tahsilatından cariye aktarılan (bağlı ÖDEME)
    aktarim_cari_ad: str = ""
    banka_ad: str = ""           # para hangi bankaya geçti (Banka ya da QNBpay → banka)
    banka_gunu: date | None = None  # QNBpay parasının bankaya geçeceği gün (1 iş günü sonra)
    zaten_kayitli: bool = False  # aynı kimlikle önceki deneme yazılmıştı


def _mevcut_tahsilat(repo: Repo, islem: dict) -> TahsilatSonucu:
    iid = str(islem["islem_id"])
    kom = repo.find(schema.ISLEMLER, komisyon_gider_id(iid))
    akt = repo.find(schema.ISLEMLER, pos_aktarim_id(iid))
    hedef = repo.find(schema.CARILER, str(akt["cari_id"])) if akt else None
    kasa_h = next((k for k in repo.read(schema.KASA_HAREKETLERI)
                   if str(k["islem_id"]) == iid and metin(k.get("banka_id", ""))), {})
    bid = metin(kasa_h.get("banka_id", ""))
    qnbpay = bool(bid) and metin(islem["odeme_hesabi"]) == "POS"
    return TahsilatSonucu(islem_id=iid, dagitim=Dagitim(), zaten_kayitli=True,
                          taksit_sayisi=len(dagitimlar(repo, iid)),
                          komisyon=yuvarla(kom["toplam"]) if kom else SIFIR,
                          aktarilan=yuvarla(akt["toplam"]) if akt else SIFIR,
                          aktarim_cari_ad=metin(hedef["ad"]) if hedef else "",
                          banka_ad=banka_srv.banka_adi(repo, bid) if bid else "",
                          banka_gunu=tarih_coz(kasa_h["tarih"]) if qnbpay else None)


@islem_servisi("TAHSILAT", mevcut=_mevcut_tahsilat)
def tahsilat(repo: Repo, kullanici: str, *, cari_id: str, tutar, odeme_hesabi: str,
             taksit_id: str | None = None, aciklama: str = "", hedef_cari_id: str | None = None,
             komisyon_orani=0, pos_taksit: int = 0, pos_aktarim_cari_id: str | None = None,
             banka_id: str = "", aktarim_odeme_sekli: str = "", zaman: datetime | None = None,
             islem_id: str) -> TahsilatSonucu:
    """Kilit altında çalışır: açık taksitler güncel okunur, dağıtılır ve kasa, cari,
    dağılım ve taksit güncellemeleri TEK atomik yazımda kaydedilir."""
    musteri = _musteri(repo, cari_id)
    miktar = tutar_dogrula(tutar, "Tutar")
    if metin(odeme_hesabi) == schema.CARI_AKTARIM:
        hesap = schema.CARI_AKTARIM
        hedef = _hedef_cari(repo, hedef_cari_id, musteri)
    else:
        hesap = kasa_hesabi(odeme_hesabi)
        hedef = None
    sekil = metin(aktarim_odeme_sekli)
    if sekil and hedef is None:
        raise IsKuraliHatasi("Ödeme şekli yalnızca cariye aktarımda seçilir.")
    if sekil and sekil not in schema.AKTARIM_ODEME_SEKILLERI:
        raise IsKuraliHatasi("Geçersiz ödeme şekli.")
    sekil_ek = f" ({schema.AKTARIM_ODEME_SEKILLERI[sekil]})" if sekil else ""
    komisyon = komisyon_hesapla(miktar, komisyon_orani)
    if komisyon > 0 and hesap != "POS":
        raise IsKuraliHatasi("Komisyon yalnızca POS ile tahsilatta girilir.")
    if komisyon >= miktar and komisyon > 0:
        raise IsKuraliHatasi("Komisyon tahsilat tutarından küçük olmalı.")
    pos_hedef = None
    if metin(pos_aktarim_cari_id):
        if hesap != "POS":
            raise IsKuraliHatasi("Parayı cariye aktarma yalnızca POS ile tahsilatta seçilir.")
        pos_hedef = _hedef_cari(repo, pos_aktarim_cari_id, musteri)
    # Kasa hareketlerinin yazıldığı hesap. QNBpay (POS) tahsilatı bir bankaya
    # aktarılırsa para (ve komisyon kesintisi) o bankada görünür; işlem yine POS'tur.
    kasa_h, bid = hesap, ""
    if hesap == "POS" and metin(banka_id):
        if pos_hedef is not None:
            raise IsKuraliHatasi("POS tahsilatı aynı anda hem bankaya hem cariye aktarılamaz.")
        kasa_h, bid = "BANKA", banka_srv.banka_dogrula(repo, banka_id)
    elif hesap != schema.CARI_AKTARIM:
        bid = banka_srv.hesap_bankasi(repo, hesap, banka_id)
    elif metin(banka_id):
        raise IsKuraliHatasi("Cariye aktarımda banka seçilmez.")
    banka_ad = banka_srv.banka_adi(repo, bid) if bid else ""
    dagitim = dagitim_hesapla(taksit_srv.acik_taksitler(repo, musteri["cari_id"]),
                              miktar, taksit_id or None)
    an = zaman or simdi()
    tarih = iso_zaman(an)
    # QNBpay parası bankaya 1 iş günü sonra geçer: banka hareketi ve komisyon gideri o güne
    # yazılır (o gün gelene kadar bakiyede ve giderlerde görünmez, bkz. rapor). Müşterinin
    # borcu tahsilat günü düşer.
    banka_gunu = sonraki_is_gunu(an.date()) if hesap == "POS" and kasa_h == "BANKA" else None
    kasa_tarih = f"{iso_tarih(banka_gunu)} 00:00:00" if banka_gunu else tarih

    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": "TAHSILAT",
        "cari_id": musteri["cari_id"], "ara_toplam": miktar, "indirim": 0,
        "toplam": miktar, "pesinat": 0, "odeme_hesabi": hesap,
        "aciklama": metin(aciklama), "kullanici": kullanici, "iptal": 0,
        "fis_odeme_sekli": sekil,
    })
    if hedef is None:
        p.ekle(schema.KASA_HAREKETLERI, {
            "hareket_id": yeni_id("kasa_hareket"), "tarih": kasa_tarih, "hesap": kasa_h,
            "tutar": miktar, "islem_id": islem_id,
            "aciklama": "Tahsilat (QNBpay)" if kasa_h != hesap else "Tahsilat",
            "banka_id": bid,
        })
    p.ekle(schema.CARI_HAREKETLERI, {
        "hareket_id": yeni_id("cari_hareket"), "tarih": tarih,
        "cari_id": musteri["cari_id"], "borc": 0, "alacak": miktar,
        "islem_id": islem_id,
        "aciklama": "Tahsilat" if hedef is None else f"Tahsilat → {metin(hedef['ad'])} hesabına aktarıldı{sekil_ek}",
    })
    if hedef is not None:
        p.ekle(schema.CARI_HAREKETLERI, {
            "hareket_id": yeni_id("cari_hareket"), "tarih": tarih,
            "cari_id": hedef["cari_id"], "borc": miktar, "alacak": 0,
            "islem_id": islem_id,
            "aciklama": f"Cariden aktarım: {metin(musteri['ad'])} tahsilatı{sekil_ek}",
        })
    for u in dagitim.uygulamalar:
        p.ekle(schema.TAHSILAT_DAGITIMLARI, {
            "dagitim_id": yeni_id("dagitim"), "islem_id": islem_id,
            "taksit_id": u.taksit.taksit_id, "tutar": u.tutar,
        })
    if komisyon > 0:
        gid = komisyon_gider_id(islem_id)
        om = oran_metni(komisyon_orani)
        if pos_taksit:  # ör. "3 taksit %7,98"
            om = ("Tek çekim " if int(pos_taksit) == 1 else f"{int(pos_taksit)} taksit ") + om
        p.ekle(schema.ISLEMLER, {
            "islem_id": gid, "tarih": kasa_tarih, "tip": "GIDER", "cari_id": "",
            "ara_toplam": komisyon, "indirim": 0, "toplam": komisyon, "pesinat": 0,
            "odeme_hesabi": hesap, "gider_kategori": POS_KOMISYON_KATEGORI,
            "aciklama": f"{om} POS komisyonu ({metin(musteri['ad'])} tahsilatı {islem_id})",
            "kullanici": kullanici, "iptal": 0,
        })
        p.ekle(schema.KASA_HAREKETLERI, {
            "hareket_id": yeni_id("kasa_hareket"), "tarih": kasa_tarih, "hesap": kasa_h,
            "tutar": -komisyon, "islem_id": gid, "aciklama": f"Gider: {POS_KOMISYON_KATEGORI}",
            "banka_id": bid,
        })
        p.ekle(schema.LOG, log_satiri(kullanici, "GIDER", gid,
                                      f"{POS_KOMISYON_KATEGORI} {tl(komisyon)} ({om}, {islem_id})"))
    if pos_hedef is not None:
        oid = pos_aktarim_id(islem_id)
        hedef_ad, musteri_ad = metin(pos_hedef["ad"]), metin(musteri["ad"])
        p.ekle(schema.ISLEMLER, {
            "islem_id": oid, "tarih": tarih, "tip": "ODEME", "cari_id": pos_hedef["cari_id"],
            "ara_toplam": miktar, "indirim": 0, "toplam": miktar, "pesinat": 0,
            "odeme_hesabi": hesap,
            "aciklama": f"POS tahsilatı aktarıldı ({musteri_ad} tahsilatı {islem_id})",
            "kullanici": kullanici, "iptal": 0,
        })
        p.ekle(schema.KASA_HAREKETLERI, {
            "hareket_id": yeni_id("kasa_hareket"), "tarih": tarih, "hesap": hesap,
            "tutar": -miktar, "islem_id": oid, "aciklama": f"Cariye aktarım: {hedef_ad}",
        })
        p.ekle(schema.CARI_HAREKETLERI, {
            "hareket_id": yeni_id("cari_hareket"), "tarih": tarih,
            "cari_id": pos_hedef["cari_id"], "borc": miktar, "alacak": 0, "islem_id": oid,
            "aciklama": f"Ödeme (POS tahsilatından: {musteri_ad})",
        })
        p.ekle(schema.LOG, log_satiri(kullanici, "ODEME", oid,
                                      f"{tl(miktar)} (POS → {hedef_ad}, tahsilat {islem_id})"))
    yer = f"→ {metin(hedef['ad'])} hesabına{sekil_ek}" if hedef is not None else f"({hesap})"
    if banka_ad:
        yer = f"({hesap} → {banka_ad})" if kasa_h != hesap else f"(Banka: {banka_ad})"
    detay = f"{tl(miktar)} {yer}, {len(dagitim.uygulamalar)} taksite dağıtıldı"
    if komisyon > 0:
        detay += f", POS komisyonu {tl(komisyon)} gider yazıldı"
    if pos_hedef is not None:
        detay += f", tamamı {metin(pos_hedef['ad'])} hesabına aktarıldı"
    if dagitim.dagitilmayan > 0:
        detay += f", {tl(dagitim.dagitilmayan)} fazla ödeme (müşteriye borcumuz)"
    p.ekle(schema.LOG, log_satiri(kullanici, "TAHSILAT", islem_id, detay))
    for u in dagitim.uygulamalar:
        p.guncelle(schema.TAKSITLER, u.taksit.taksit_id, {
            "odenen": u.yeni_odenen, "durum": u.yeni_durum,
            "son_odeme_tarihi": iso_tarih(an.date()),
        })
    p.yaz(repo)
    return TahsilatSonucu(islem_id=islem_id, dagitim=dagitim,
                          taksit_sayisi=len(dagitim.uygulamalar), komisyon=komisyon,
                          aktarilan=miktar if pos_hedef is not None else SIFIR,
                          aktarim_cari_ad=metin(pos_hedef["ad"]) if pos_hedef is not None else "",
                          banka_ad=banka_ad, banka_gunu=banka_gunu)


def aktarim_hedefi(repo: Repo, islem: dict) -> dict | None:
    """Cariye aktarımlı tahsilatta paranın gittiği cari (yoksa None)."""
    if metin(islem.get("odeme_hesabi")) != schema.CARI_AKTARIM:
        return None
    iid, kaynak = str(islem["islem_id"]), str(islem["cari_id"])
    for h in repo.read(schema.CARI_HAREKETLERI):
        if str(h["islem_id"]) == iid and str(h["cari_id"]) != kaynak:
            return repo.find(schema.CARILER, str(h["cari_id"]))
    return None
