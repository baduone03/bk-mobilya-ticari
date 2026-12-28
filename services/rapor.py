"""Hesaplanan özetler: kasa bakiyeleri, kasa hareketleri, gün sonu, günlük özet.

Türetilen değerler SAKLANMAZ; hepsi hareket sekmelerinden hesaplanır.
İptal edilen işlemlerin ters kayıtları da kasa hareketi olduğundan bakiyeler
iptalden sonra kendiliğinden doğru kalır.
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from core import schema
from core.repo import Repo
from services import kart, parca, stok
from services.ortak import SIFIR, IsKuraliHatasi, aktif_mi, metin
from services.tahsilat import komisyon_gider_id
from utils.para import tl, yuvarla
from utils.tarih import bugun as bugun_, tarih_coz

ISLEM_TIP_AD = schema.ISLEM_TIP_ADLARI


# ---------------------------------------------------------------------------
# Kasa
# ---------------------------------------------------------------------------
def kasa_bakiyeleri(repo: Repo, *, tarihe_kadar: date | None = None) -> dict[str, Decimal]:
    """Hesap -> bakiye (NAKIT/BANKA/POS her zaman döner). tarihe_kadar dahil (varsayılan
    bugün: bankaya henüz geçmemiş QNBpay parası sayılmaz)."""
    tarihe_kadar = tarihe_kadar or bugun_()
    b = {h: SIFIR for h in schema.KASA_HESAPLARI}
    for k in repo.read(schema.KASA_HAREKETLERI):
        if tarih_coz(k["tarih"]) > tarihe_kadar:
            continue
        hesap = metin(k["hesap"])
        b[hesap] = b.get(hesap, SIFIR) + yuvarla(k["tutar"])
    return {h: yuvarla(v) for h, v in b.items()}


@dataclass
class KasaHareketi:
    hareket_id: str
    tarih: str
    hesap: str
    tutar: Decimal
    islem_id: str
    islem_tipi: str
    cari_ad: str
    aciklama: str
    bakiye: Decimal | None = None  # tek hesap süzüldüğünde yürüyen bakiye
    banka_id: str = ""
    banka_ad: str = ""             # hesap BANKA ise bankanın adı


@dataclass
class KasaDokumu:
    devir: Decimal
    hareketler: list[KasaHareketi]
    giris: Decimal
    cikis: Decimal

    @property
    def net(self) -> Decimal:
        return yuvarla(self.giris + self.cikis)

    @property
    def kapanis(self) -> Decimal:
        return yuvarla(self.devir + self.net)


def kasa_dokumu(repo: Repo, *, hesap: str | None = None, baslangic: date | None = None,
                bitis: date | None = None, iptaller: bool = True,
                banka: str | None = None, qnbpay_net: bool = False) -> KasaDokumu:
    """Tarih aralığındaki kasa hareketleri; aralıktan öncekiler devir olur.

    hesap verilirse her satırda yürüyen bakiye hesaplanır. Hesap verilmezse virman
    satırları listelenir ama giriş/çıkış toplamlarına katılmaz.
    iptaller=False: iptal edilmiş işlemlerin asıl ve ters (iptal) hareketleri listelenmez ve
    giriş/çıkışa katılmaz. Tutarları devire eklenir; böylece dönem sonu bakiyesi değişmez
    (ikisi aralıktaysa birbirini sıfırlar).
    banka verilirse yalnızca o bankanın hareketleri ("" = banka seçilmemiş eski kayıtlar).
    qnbpay_net=True: QNBpay tahsilatı ile komisyon kesintisi, bankanın yatırdığı gibi tek
    satırda net tutarla gösterilir (yalnızca görünüm; kayıtlar ve bakiye aynı).
    Bugünden sonraki günlere yazılmış hareketler (yoldaki QNBpay parası) listelenmez.
    """
    if baslangic and bitis and baslangic > bitis:
        raise IsKuraliHatasi("Başlangıç tarihi bitiş tarihinden sonra olamaz.")
    bitis = min(bitis or bugun_(), bugun_())
    islemler = {str(i["islem_id"]): i for i in repo.read(schema.ISLEMLER)}
    cariler = {str(c["cari_id"]): metin(c["ad"]) for c in repo.read(schema.CARILER)}
    banka_ad = {str(b["banka_id"]): metin(b["ad"]) for b in repo.read(schema.BANKALAR)}
    kayitlar = sorted(repo.read(schema.KASA_HAREKETLERI), key=lambda k: str(k["tarih"]))

    devir = giris = cikis = SIFIR
    hareketler: list[KasaHareketi] = []
    for k in kayitlar:
        if hesap and metin(k["hesap"]) != hesap:
            continue
        bid = metin(k.get("banka_id", ""))
        if banka is not None and (metin(k["hesap"]) != "BANKA" or bid != banka):
            continue
        gun = tarih_coz(k["tarih"])
        tutar = yuvarla(k["tutar"])
        if baslangic and gun < baslangic:
            devir += tutar
            continue
        if gun > bitis:
            continue
        i = islemler.get(str(k["islem_id"]), {})
        if not iptaller and aktif_mi(i.get("iptal", 0)):
            devir += tutar
            continue
        hareketler.append(KasaHareketi(
            hareket_id=str(k["hareket_id"]), tarih=str(k["tarih"]), hesap=metin(k["hesap"]),
            tutar=tutar, islem_id=str(k["islem_id"]),
            islem_tipi=ISLEM_TIP_AD.get(metin(i.get("tip")), metin(i.get("tip"))),
            cari_ad=cariler.get(str(i.get("cari_id", "")), ""), aciklama=metin(k["aciklama"]),
            banka_id=bid,
            banka_ad=(banka_ad.get(bid, bid) if bid else "Banka (seçilmemiş)")
            if metin(k["hesap"]) == "BANKA" else "",
        ))
        # Virman hesaplar arası aktarımdır: tek hesapta giriş/çıkıştır ama tüm
        # hesaplar birlikte bakıldığında gelir/gider değildir (net etkisi sıfır).
        if not hesap and metin(i.get("tip")) == "VIRMAN":
            continue
        if tutar >= 0:
            giris += tutar
        else:
            cikis += tutar
    if qnbpay_net:
        kesinti = {h.islem_id: h for h in hareketler}
        for h in list(hareketler):
            k = kesinti.get(komisyon_gider_id(h.islem_id)) if h.tutar > 0 else None
            if k is None or k.banka_id != h.banka_id:
                continue
            h.aciklama = _net_aciklama(h.tutar, -k.tutar, islemler.get(k.islem_id, {}))
            h.tutar = yuvarla(h.tutar + k.tutar)
            giris += k.tutar
            cikis -= k.tutar
            hareketler.remove(k)
    if hesap:
        b = devir
        for h in hareketler:
            b += h.tutar
            h.bakiye = yuvarla(b)
    return KasaDokumu(devir=yuvarla(devir), hareketler=hareketler,
                      giris=yuvarla(giris), cikis=yuvarla(cikis))


def _net_aciklama(brut: Decimal, komisyon: Decimal, gider: dict) -> str:
    """"QNBpay 18.500,00 ₺ − komisyon 2.166,35 ₺ (5 taksit %11,71)"."""
    oran = metin(gider.get("aciklama")).split(" POS komisyonu")[0]
    return f"QNBpay {tl(brut)} − komisyon {tl(komisyon)}" + (f" ({oran})" if oran else "")


@dataclass
class YoldakiPara:
    islem_id: str
    gun: date            # bankaya geçeceği gün
    cari_ad: str
    banka_id: str
    banka_ad: str
    net: Decimal
    aciklama: str


def yoldaki_para(repo: Repo) -> list[YoldakiPara]:
    """Bankaya henüz geçmemiş QNBpay tahsilatları (komisyon düşülmüş), en yakın gün önce."""
    son = bugun_()
    bekleyen = [k for k in repo.read(schema.KASA_HAREKETLERI)
                if metin(k["hesap"]) == "BANKA" and tarih_coz(k["tarih"]) > son]
    if not bekleyen:
        return []
    islemler = {str(i["islem_id"]): i for i in repo.read(schema.ISLEMLER)}
    cariler = {str(c["cari_id"]): metin(c["ad"]) for c in repo.read(schema.CARILER)}
    banka_ad = {str(b["banka_id"]): metin(b["ad"]) for b in repo.read(schema.BANKALAR)}
    sonuc = []
    for k in bekleyen:
        i = islemler.get(str(k["islem_id"]), {})
        if metin(i.get("tip")) != "TAHSILAT" or aktif_mi(i.get("iptal", 0)):
            continue
        g = islemler.get(komisyon_gider_id(str(k["islem_id"])), {})
        brut = yuvarla(k["tutar"])
        kom = yuvarla(g["toplam"]) if g and not aktif_mi(g["iptal"]) else SIFIR
        bid = metin(k.get("banka_id", ""))
        sonuc.append(YoldakiPara(
            islem_id=str(k["islem_id"]), gun=tarih_coz(k["tarih"]),
            cari_ad=cariler.get(str(i["cari_id"]), ""), banka_id=bid,
            banka_ad=banka_ad.get(bid, ""), net=yuvarla(brut - kom),
            aciklama=_net_aciklama(brut, kom, g) if kom else f"QNBpay {tl(brut)}"))
    sonuc.sort(key=lambda y: y.gun)
    return sonuc


@dataclass
class GunSonuHesap:
    hesap: str
    acilis: Decimal
    giris: Decimal
    cikis: Decimal

    @property
    def kapanis(self) -> Decimal:
        return yuvarla(self.acilis + self.giris + self.cikis)


@dataclass
class GunSonu:
    gun: date
    hesaplar: list[GunSonuHesap]
    tip_bazinda: dict[str, Decimal] = field(default_factory=dict)  # işlem tipi -> net
    toplam_giris: Decimal = Decimal(0)   # virman hariç
    toplam_cikis: Decimal = Decimal(0)   # virman hariç

    @property
    def toplam_kapanis(self) -> Decimal:
        return yuvarla(sum((h.kapanis for h in self.hesaplar), SIFIR))


def gun_sonu(repo: Repo, gun: date | None = None) -> GunSonu:
    """Seçilen gün için hesap bazında açılış / giriş / çıkış / kapanış ve
    işlem tipine göre net hareket."""
    g = gun or bugun_()
    hesaplar = []
    for h in schema.KASA_HESAPLARI:
        d = kasa_dokumu(repo, hesap=h, baslangic=g, bitis=g)
        hesaplar.append(GunSonuHesap(hesap=h, acilis=d.devir, giris=d.giris, cikis=d.cikis))
    tip: dict[str, Decimal] = defaultdict(lambda: SIFIR)
    tum = kasa_dokumu(repo, baslangic=g, bitis=g)
    for k in tum.hareketler:
        tip[k.islem_tipi or "Diğer"] += k.tutar
    return GunSonu(gun=g, hesaplar=hesaplar, tip_bazinda={k: yuvarla(v) for k, v in tip.items()},
                   toplam_giris=tum.giris, toplam_cikis=tum.cikis)


# ---------------------------------------------------------------------------
# Günlük özet (Ana Sayfa)
# ---------------------------------------------------------------------------
@dataclass
class GunlukOzet:
    satis_sayisi: int
    satis_toplami: Decimal
    tahsilat_sayisi: int
    tahsilat_toplami: Decimal


def gunluk_ozet(repo: Repo, gun: date | None = None) -> GunlukOzet:
    """Günün iptal edilmemiş satışları (tüm ödeme şekilleri, indirim sonrası toplam)
    ve tahsilatları."""
    g = gun or bugun_()
    satis = [i for i in repo.read(schema.ISLEMLER)
             if not aktif_mi(i["iptal"]) and tarih_coz(i["tarih"]) == g]
    s = [i for i in satis if metin(i["tip"]) == "SATIS"]
    t = [i for i in satis if metin(i["tip"]) == "TAHSILAT"]
    return GunlukOzet(
        satis_sayisi=len(s), satis_toplami=yuvarla(sum((yuvarla(i["toplam"]) for i in s), SIFIR)),
        tahsilat_sayisi=len(t),
        tahsilat_toplami=yuvarla(sum((yuvarla(i["toplam"]) for i in t), SIFIR)),
    )


# ---------------------------------------------------------------------------
# Satış / kâr raporları (Faz 5)
# ---------------------------------------------------------------------------
def _gecerli_islemler(repo: Repo, tip: str, baslangic: date | None, bitis: date | None) -> list[dict]:
    """İptal edilmemiş, verilen tipteki ve tarih aralığındaki işlemler.

    Gideri ileri günde olan QNBpay komisyonu, o gün gelene kadar sayılmaz."""
    if tip == "GIDER":
        bitis = min(bitis or bugun_(), bugun_())
    sonuc = []
    for i in repo.read(schema.ISLEMLER):
        if metin(i["tip"]) != tip or aktif_mi(i["iptal"]):
            continue
        gun = tarih_coz(i["tarih"])
        if (baslangic and gun < baslangic) or (bitis and gun > bitis):
            continue
        sonuc.append(i)
    return sonuc


@dataclass
class DonemOzeti:
    baslangic: date
    bitis: date
    satis_sayisi: int
    satis: Decimal          # indirim sonrası satış toplamı
    maliyet: Decimal        # Σ birim_maliyet × adet
    gider: Decimal

    @property
    def brut_kar(self) -> Decimal:
        return yuvarla(self.satis - self.maliyet)

    @property
    def net(self) -> Decimal:
        return yuvarla(self.brut_kar - self.gider)


def donem_ozeti(repo: Repo, baslangic: date, bitis: date) -> DonemOzeti:
    """Brüt kâr = satış (indirim sonrası) − Σ birim_maliyet × adet; net = brüt − gider.

    Satış iadeleri satıştan ve maliyetten düşülür."""
    satislar = _gecerli_islemler(repo, "SATIS", baslangic, bitis)
    iadeler = _gecerli_islemler(repo, "SATIS_IADE", baslangic, bitis)
    isaret = {str(i["islem_id"]): 1 for i in satislar}
    isaret.update({str(i["islem_id"]): -1 for i in iadeler})
    maliyet = sum((isaret[str(s["islem_id"])] * yuvarla(s["birim_maliyet"])
                   * int(float(s["adet"] or 0))
                   for s in repo.read(schema.ISLEM_SATIRLARI) if str(s["islem_id"]) in isaret),
                  SIFIR)
    giderler = _gecerli_islemler(repo, "GIDER", baslangic, bitis)
    return DonemOzeti(
        baslangic=baslangic, bitis=bitis, satis_sayisi=len(satislar),
        satis=yuvarla(sum((yuvarla(i["toplam"]) for i in satislar), SIFIR)
                      - sum((yuvarla(i["toplam"]) for i in iadeler), SIFIR)),
        maliyet=yuvarla(maliyet),
        gider=yuvarla(sum((yuvarla(i["toplam"]) for i in giderler), SIFIR)),
    )


def ay_araligi(yil: int, ay: int) -> tuple[date, date]:
    return date(yil, ay, 1), date(yil, ay, calendar.monthrange(yil, ay)[1])


def aylik_ozet(repo: Repo, yil: int) -> list[DonemOzeti]:
    return [donem_ozeti(repo, *ay_araligi(yil, ay)) for ay in range(1, 13)]


def gider_kirilimi(repo: Repo, baslangic: date, bitis: date) -> dict[str, Decimal]:
    k: dict[str, Decimal] = defaultdict(lambda: SIFIR)
    for i in _gecerli_islemler(repo, "GIDER", baslangic, bitis):
        k[metin(i["gider_kategori"]) or "Diğer"] += yuvarla(i["toplam"])
    return dict(sorted(((a, yuvarla(b)) for a, b in k.items()), key=lambda x: -x[1]))


@dataclass
class CokSatan:
    varyant_id: str
    etiket: str
    adet: int
    ciro: Decimal      # Σ adet × birim_fiyat (işlem indirimi dağıtılmaz)
    maliyet: Decimal

    @property
    def brut_kar(self) -> Decimal:
        return yuvarla(self.ciro - self.maliyet)


def en_cok_satanlar(repo: Repo, baslangic: date | None = None, bitis: date | None = None,
                    limit: int = 10) -> list[CokSatan]:
    """Adede göre (eşitlikte ciroya göre) en çok satan varyantlar."""
    isaret = {str(i["islem_id"]): 1 for i in _gecerli_islemler(repo, "SATIS", baslangic, bitis)}
    isaret.update({str(i["islem_id"]): -1
                   for i in _gecerli_islemler(repo, "SATIS_IADE", baslangic, bitis)})
    varyantlar = {str(v["varyant_id"]): v for v in repo.read(schema.VARYANTLAR)}
    urunler = {str(u["urun_id"]): metin(u["ad"]) for u in repo.read(schema.URUNLER)}
    toplam: dict[str, list] = defaultdict(lambda: [0, SIFIR, SIFIR])
    for s in repo.read(schema.ISLEM_SATIRLARI):
        if str(s["islem_id"]) not in isaret:
            continue
        adet = isaret[str(s["islem_id"])] * int(float(s["adet"] or 0))
        t = toplam[str(s["varyant_id"])]
        t[0] += adet
        t[1] += yuvarla(s["birim_fiyat"]) * adet
        t[2] += yuvarla(s["birim_maliyet"]) * adet
    sonuc = []
    for vid, (adet, ciro, maliyet) in toplam.items():
        if adet <= 0:
            continue   # yalnızca iadesi olan / tamamı iade edilen ürün
        v = varyantlar.get(vid, {})
        etiket = " – ".join(p for p in (urunler.get(str(v.get("urun_id")), "(silinmiş)"),
                                         metin(v.get("renk")), metin(v.get("ebat"))) if p)
        sonuc.append(CokSatan(vid, etiket, adet, yuvarla(ciro), yuvarla(maliyet)))
    sonuc.sort(key=lambda c: (-c.adet, -c.ciro, c.etiket))
    return sonuc[:limit]


@dataclass
class FavoriUrun:
    ad: str
    adet: int
    ciro: Decimal
    brut_kar: Decimal
    renkler: list[tuple[str, int]]   # (renk, adet), çok satandan aza; renksizde boş


@dataclass
class Favoriler:
    urunler: list[FavoriUrun]                  # adede göre
    renkler: list[tuple[str, int]]             # tüm ürünlerde (renk, adet)
    musteriler: list[tuple[str, Decimal, int]]  # (ad, alışveriş tutarı, satış sayısı)
    gun: tuple[date, Decimal, int] | None      # en çok satış yapılan gün (tutar, satış sayısı)

    @property
    def en_karli(self) -> FavoriUrun | None:
        u = max(self.urunler, key=lambda x: x.brut_kar, default=None)
        return u if u and u.brut_kar > 0 else None


def favoriler(repo: Repo, baslangic: date, bitis: date) -> Favoriler:
    """Dönemin favorileri: ürün (renkleri birlikte), renk, müşteri, gün.

    Satış iadeleri düşülür (gün hariç); iptal edilenler sayılmaz."""
    varyantlar = {str(v["varyant_id"]): v for v in repo.read(schema.VARYANTLAR)}
    adlar = {str(u["urun_id"]): metin(u["ad"]) for u in repo.read(schema.URUNLER)}
    urunler: dict[str, FavoriUrun] = {}
    urun_renk: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    renkler: dict[str, tuple[str, int]] = {}   # büyük/küçük harf farkı tek renk sayılır
    for c in en_cok_satanlar(repo, baslangic, bitis, limit=10**6):
        v = varyantlar.get(c.varyant_id, {})
        uid, renk = str(v.get("urun_id")), metin(v.get("renk"))
        u = urunler.setdefault(uid, FavoriUrun(adlar.get(uid, "(silinmiş)"), 0, SIFIR, SIFIR, []))
        u.adet += c.adet
        u.ciro += c.ciro
        u.brut_kar += c.brut_kar
        if renk:
            urun_renk[uid][renk] += c.adet
            ad, n = renkler.get(renk.casefold(), (renk, 0))
            renkler[renk.casefold()] = (ad, n + c.adet)
    for uid, u in urunler.items():
        u.renkler = sorted(urun_renk[uid].items(), key=lambda x: (-x[1], x[0]))

    cari_ad = {str(c["cari_id"]): metin(c["ad"]) for c in repo.read(schema.CARILER)}
    musteri: dict[str, list] = defaultdict(lambda: [SIFIR, 0])
    gunler: dict[date, list] = defaultdict(lambda: [SIFIR, 0])
    for tip, isaret in (("SATIS", 1), ("SATIS_IADE", -1)):
        for i in _gecerli_islemler(repo, tip, baslangic, bitis):
            tutar, cid = yuvarla(i["toplam"]), metin(i["cari_id"])
            if cid in cari_ad:
                musteri[cid][0] += isaret * tutar
                musteri[cid][1] += isaret == 1
            if isaret == 1 and (gun := tarih_coz(i["tarih"])):
                gunler[gun][0] += tutar
                gunler[gun][1] += 1
    en_gun = max(gunler.items(), key=lambda x: (x[1][0], x[0]), default=None)
    return Favoriler(
        urunler=sorted(urunler.values(), key=lambda u: (-u.adet, -u.ciro, u.ad)),
        renkler=sorted(renkler.values(), key=lambda x: (-x[1], x[0])),
        musteriler=sorted(((cari_ad[c], t, n) for c, (t, n) in musteri.items() if t > 0),
                          key=lambda x: (-x[1], x[0])),
        gun=(en_gun[0], *en_gun[1]) if en_gun else None)


@dataclass
class TahsilatOrani:
    vadesi_gelen: Decimal   # vadesi bugün veya önce olan taksitlerin tutarı
    tahsil_edilen: Decimal  # bunlardan ödenen
    taksit_sayisi: int

    @property
    def oran(self) -> Decimal | None:
        if self.vadesi_gelen <= 0:
            return None
        return (self.tahsil_edilen / self.vadesi_gelen * 100).quantize(Decimal("0.1"))


def taksit_tahsilat_orani(repo: Repo, baslangic: date | None = None, bitis: date | None = None,
                          bugun: date | None = None) -> TahsilatOrani:
    """Vadesi (aralık içinde ve bugüne kadar) gelmiş, iptal edilmemiş taksitlerin
    ne kadarının tahsil edildiği."""
    g = bugun or bugun_()
    son = min(bitis, g) if bitis else g
    vadeli = tahsil = SIFIR
    n = 0
    for t in repo.read(schema.TAKSITLER):
        if metin(t["durum"]) == "IPTAL":
            continue
        vade = tarih_coz(t["vade"])
        if vade > son or (baslangic and vade < baslangic):
            continue
        tutar = yuvarla(t["tutar"])
        vadeli += tutar
        tahsil += min(yuvarla(t["odenen"]), tutar)
        n += 1
    return TahsilatOrani(vadesi_gelen=yuvarla(vadeli), tahsil_edilen=yuvarla(tahsil), taksit_sayisi=n)


# ---------------------------------------------------------------------------
# Excel dışa aktarma
# ---------------------------------------------------------------------------
def _excel_sayi(deger):
    """Sayısal kolon değeri: sayıya çevrilebiliyorsa sayı, değilse None."""
    if isinstance(deger, bool):
        return int(deger)
    if isinstance(deger, (int, float, Decimal)):
        f = float(deger)
    else:
        s = str(deger).strip()
        if not s:
            return None
        try:
            f = float(s.replace(",", "."))
        except ValueError:
            return None
    return int(f) if f == int(f) else f


def excel_disa_aktar(repo: Repo) -> bytes:
    """Tüm sekmeler tek .xlsx dosyasında (sekme başına bir sayfa, başlıklar şema sırasıyla).

    Para/adet kolonları (schema.SAYISAL_KOLONLAR) sayı hücresi olarak yazılır. Diğer
    tüm değerler (müşteri adı, açıklama, telefon, tarih...) METİN hücresi olarak yazılır:
    "=..." ile başlayan bir kullanıcı metni Excel'de formüle dönüşmez.
    """
    import io

    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    for sekme, kolonlar in schema.SEKMELER.items():
        ws = wb.create_sheet(title=sekme[:31])
        # Okuma hatası yutulmaz: eksik yedek sessizce indirilmesin.
        kayitlar = repo.read(sekme)
        genislik = [len(k) for k in kolonlar]
        for j, kolon in enumerate(kolonlar, start=1):
            h = ws.cell(row=1, column=j, value=kolon)
            h.data_type = "s"
        for i, kayit in enumerate(kayitlar, start=2):
            for j, kolon in enumerate(kolonlar, start=1):
                ham = kayit.get(kolon, "")
                sayi = _excel_sayi(ham) if kolon in schema.SAYISAL_KOLONLAR else None
                if sayi is not None:
                    ws.cell(row=i, column=j, value=sayi)
                    continue
                metin_ = "" if ham is None else str(ham)
                if metin_ == "":
                    continue
                c = ws.cell(row=i, column=j)
                c.value = metin_
                c.data_type = "s"          # formül olarak yorumlanmasın
                c.number_format = "@"
                if i <= 201:
                    genislik[j - 1] = max(genislik[j - 1], len(metin_))
        for j, g in enumerate(genislik, start=1):
            ws.column_dimensions[get_column_letter(j)].width = min(g + 2, 50)
        ws.freeze_panes = "A2"
    tampon = io.BytesIO()
    wb.save(tampon)
    return tampon.getvalue()


# ---------------------------------------------------------------------------
# Gider listesi (Kasa > Giderler)
# ---------------------------------------------------------------------------
@dataclass
class GiderSatiri:
    islem_id: str
    tarih: str
    kategori: str
    tutar: Decimal
    nasil: str          # Nakit / Banka / POS / 💳 Kart / Cari adı
    aciklama: str
    hesap: str = ""     # odeme_hesabi (NAKIT / BANKA / POS / CARI / kart kimliği)


def gider_listesi(repo: Repo, baslangic: date | None = None,
                  bitis: date | None = None) -> list[GiderSatiri]:
    """İptal edilmemiş tüm GİDER işlemleri (POS komisyonları dahil), en yeni önce.

    Ödeme şekli ne olursa olsun (kasa, kredi kartı, cariye aktarım) listelenir.
    """
    if baslangic and bitis and baslangic > bitis:
        raise IsKuraliHatasi("Başlangıç tarihi bitiş tarihinden sonra olamaz.")
    giderler = _gecerli_islemler(repo, "GIDER", baslangic, bitis)
    aktarim_cari: dict[str, str] = {}
    if any(metin(i["odeme_hesabi"]) == schema.CARI_AKTARIM for i in giderler):
        cari_ad = {str(c["cari_id"]): metin(c["ad"]) for c in repo.read(schema.CARILER)}
        for h in repo.read(schema.CARI_HAREKETLERI):
            aktarim_cari.setdefault(str(h["islem_id"]), cari_ad.get(str(h["cari_id"]), ""))
    # Bankadan ödenen giderde bankanın adı (QNBpay komisyonu bankaya geçtiyse "QNBpay → Ad")
    banka_ad = {str(b["banka_id"]): metin(b["ad"]) for b in repo.read(schema.BANKALAR)}
    bankasi = {str(k["islem_id"]): metin(k.get("banka_id", ""))
               for k in repo.read(schema.KASA_HAREKETLERI) if metin(k.get("banka_id", ""))}
    sonuc = []
    for i in giderler:
        iid, hesap = str(i["islem_id"]), metin(i["odeme_hesabi"])
        bid = bankasi.get(iid, "")
        if hesap == schema.CARI_AKTARIM:
            nasil = f"Cari: {aktarim_cari.get(iid, '')}"
        elif bid and hesap == "POS":
            nasil = f"QNBpay → {banka_ad.get(bid, '?')}"
        elif bid:
            nasil = f"Banka ({banka_ad.get(bid, '?')})"
        else:
            nasil = kart.hesap_adi(repo, hesap)
        sonuc.append(GiderSatiri(
            islem_id=iid, tarih=str(i["tarih"]), kategori=metin(i["gider_kategori"]) or "Diğer",
            tutar=yuvarla(i["toplam"]), nasil=nasil, aciklama=metin(i["aciklama"]),
            hesap=hesap))
    sonuc.sort(key=lambda g: g.tarih, reverse=True)
    return sonuc


# ---------------------------------------------------------------------------
# Yıl sonu devir bakiyesi (bilgi amaçlı; kayıt yazmaz)
# ---------------------------------------------------------------------------
@dataclass
class DevirCari:
    cari_id: str
    ad: str
    tip: str
    bakiye: Decimal  # + bize borçlu, − biz borçluyuz


@dataclass
class YilSonuDevri:
    yil: int
    tarih: date                       # bakiyelerin alındığı gün (yıl sonu ya da bugün)
    bitti: bool                       # yıl tamamlandı mı
    hesaplar: list[tuple[str, Decimal]]  # (hesap adı, bakiye) — Nakit, POS, her banka
    kasa_toplam: Decimal
    cariler: list[DevirCari]          # bakiyesi 0 olmayanlar
    bize_borclu: Decimal
    biz_borcluyuz: Decimal
    stok_adet: int
    stok_degeri: Decimal              # adet × güncel alış fiyatı


def yil_sonu_devri(repo: Repo, yil: int, *, bugun: date | None = None) -> YilSonuDevri:
    """`yil` sonundan bir sonraki yıla devreden kasa/banka, cari ve stok bakiyeleri.

    Yıl henüz bitmediyse bugüne kadarki bakiyeler verilir. İptal edilen işlemlerin
    asıl ve ters hareketleri birbirini sıfırladığı için ayrıca süzülmez."""
    from services import banka

    bugun = bugun or bugun_()
    yil_sonu = date(yil, 12, 31)
    bitti = bugun > yil_sonu
    son = yil_sonu if bitti else bugun

    def dahil(h) -> bool:
        t = tarih_coz(h["tarih"])
        return t is not None and t <= son

    kasa: dict[str, Decimal] = defaultdict(lambda: SIFIR)
    bankalar: dict[str, Decimal] = defaultdict(lambda: SIFIR)
    for k in repo.read(schema.KASA_HAREKETLERI):
        if not dahil(k):
            continue
        hesap = metin(k["hesap"])
        if hesap == "BANKA":
            bankalar[metin(k.get("banka_id", ""))] += yuvarla(k["tutar"])
        else:
            kasa[hesap] += yuvarla(k["tutar"])
    adlar = banka.banka_adlari(repo)
    hesaplar = [("Kasa", yuvarla(kasa["NAKIT"])), ("QNBpay (POS)", yuvarla(kasa["POS"]))]
    for bid, ad in adlar.items():
        hesaplar.append((ad, yuvarla(bankalar.get(bid, SIFIR))))
    if bankalar.get("", SIFIR) or not adlar:
        hesaplar.append((banka.SECILMEMIS_AD if adlar else "Banka", yuvarla(bankalar.get("", SIFIR))))
    kasa_toplam = yuvarla(sum((b for _, b in hesaplar), SIFIR))

    cb: dict[str, Decimal] = defaultdict(lambda: SIFIR)
    for h in repo.read(schema.CARI_HAREKETLERI):
        if dahil(h):
            cb[str(h["cari_id"])] += yuvarla(h["borc"]) - yuvarla(h["alacak"])
    cariler = []
    for c in repo.read(schema.CARILER):
        b = yuvarla(cb.get(str(c["cari_id"]), SIFIR))
        if b != 0:
            cariler.append(DevirCari(str(c["cari_id"]), metin(c["ad"]), metin(c["tip"]), b))
    cariler.sort(key=lambda c: (-c.bakiye, c.ad.casefold()))

    adet: dict[str, int] = defaultdict(int)
    for h in repo.read(schema.STOK_HAREKETLERI):
        if dahil(h):
            adet[str(h["varyant_id"])] += int(Decimal(str(h["miktar"] or 0)))
    fiyat = {str(v["varyant_id"]): yuvarla(v["alis_fiyat"] or 0) for v in repo.read(schema.VARYANTLAR)}
    stok_adet = sum(a for a in adet.values() if a > 0)
    stok_degeri = yuvarla(sum((fiyat.get(v, SIFIR) * a for v, a in adet.items() if a > 0), SIFIR))

    return YilSonuDevri(
        yil=yil, tarih=son, bitti=bitti, hesaplar=hesaplar, kasa_toplam=kasa_toplam,
        cariler=cariler,
        bize_borclu=yuvarla(sum((c.bakiye for c in cariler if c.bakiye > 0), SIFIR)),
        biz_borcluyuz=yuvarla(sum((-c.bakiye for c in cariler if c.bakiye < 0), SIFIR)),
        stok_adet=stok_adet, stok_degeri=stok_degeri,
    )


# ---------------------------------------------------------------------------
# Stok raporu (Stok > Rapor): model model kalan adet, renk dağılımı ve durum
# ---------------------------------------------------------------------------
STOK_GRUPLARI = ("Masalar", "Sandalyeler", "Zigon sehpa", "Ayaklar", "Diğer")
AZALIYOR_KATI = 2   # stok, kritik seviyenin 2 katına inince "azalıyor"


@dataclass
class RenkStogu:
    ad: str
    stok: int
    kritik_seviye: int
    durum: str          # KRITIK / AZALIYOR / YETERLI / SEVIYESIZ (kritik seviye girilmemiş)


@dataclass
class ModelStogu:
    ad: str
    grup: str
    stok: int           # renklerin toplamı
    durum: str          # en kötü rengin durumu
    renkler: list[RenkStogu]
    takim: bool = False  # masa ayağı: stok takım sayılır


def stok_durumu(adet: int, seviye: int) -> str:
    if stok.kritik_mi(adet, seviye) or adet <= 0:
        return "KRITIK"
    if seviye <= 0:
        return "SEVIYESIZ"
    return "AZALIYOR" if adet <= seviye * AZALIYOR_KATI else "YETERLI"


def stok_raporu(repo: Repo) -> list[ModelStogu]:
    """Aktif ürünler; adında ölçü olanlar küçükten büyüğe (70x70, 70x80, 80x130…), sonra
    ölçüsüzler: acil olan (kritik, sonra azalan, sonra az kalan) önce."""
    ayaklar = {o.varyant.urun_id: o.takim for o in parca.ayaklar(repo)}
    urunler: dict[str, list] = defaultdict(list)
    for v in stok.varyant_listesi(repo, sadece_aktif=True):
        urunler[v.urun_id].append(v)
    sonuc = []
    for uid, g in urunler.items():
        grup = "Ayaklar" if uid in ayaklar else stok.urun_grubu(g[0].urun_ad)
        renkler = [RenkStogu(" – ".join(x for x in (v.renk, v.ebat) if x) or "Renksiz", v.stok,
                             v.kritik_seviye, stok_durumu(v.stok, v.kritik_seviye)) for v in g]
        renkler.sort(key=lambda r: (-r.stok, r.ad))
        toplam = sum(r.stok for r in renkler)
        # Seviyesi girilmemiş bir rengin bitmesi modeli kritik yapmaz (toplam bittiyse yapar)
        durumlar = {r.durum for r in renkler if r.kritik_seviye > 0}
        durum = "KRITIK" if toplam <= 0 else next(
            (d for d in ("KRITIK", "AZALIYOR", "YETERLI") if d in durumlar), "SEVIYESIZ")
        ebat = g[0].ebat if len({v.ebat for v in g}) == 1 else ""
        sonuc.append(ModelStogu(" – ".join(x for x in (g[0].urun_ad, ebat) if x), grup, toplam,
                                durum, renkler, ayaklar.get(uid, False)))
    sira = {"KRITIK": 0, "AZALIYOR": 1, "YETERLI": 2, "SEVIYESIZ": 2}
    def anahtar(m: ModelStogu):
        o = stok.olcu(m.ad)
        return (0, *o, m.ad.casefold()) if o else (1, sira[m.durum], m.stok, m.ad.casefold())
    return sorted(sonuc, key=anahtar)
