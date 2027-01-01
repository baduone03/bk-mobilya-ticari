"""Cari hesap dökümü: bir müşteri/tedarikçiyle yapılan TÜM işlemlerin ayrıntılı dökümü.

Hesap ekstresinden (services.cari.ekstre) farkı:
- Peşin satış/alış gibi cari bakiyesini etkilemeyen işlemler de görünür.
- Her işlemin ürün satırları (ürün, renk, ebat, adet, birim fiyat), indirimi, ödeme
  hesapları (Nakit/Banka/POS), taksit planı ve hangi taksitlere ödeme yapıldığı yer alır.
- Yazdırılabilir HTML (telefondan "Yazdır → PDF") ve Excel olarak dışa aktarılır.

Bu belge bilgi amaçlıdır; yasal fatura yerine geçmez (fatura GİB portalından kesilir).
Kullanıcı metinleri HTML'de kaçışlanır, Excel'de metin hücresi olarak yazılır.
"""
from __future__ import annotations

import html
import io
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from core import schema
from core.ids import asil_id
from core.repo import Repo
from services import ayarlar, stok
from services.aktarim import GIRIS_TIPLERI
from services.iptal import IPTAL_ONEKI
from services.ortak import SIFIR, IsKuraliHatasi, aktif_mi, metin, tamsayi
from utils.marka import marka_html
from utils.para import tl, yuvarla
from utils.tarih import bugun, gosterim, iso_zaman, tarih_coz

HESAP_AD = {"NAKIT": "Kasa", "BANKA": "Banka", "POS": "POS (kart)"}
TIP_AD = dict(schema.ISLEM_TIP_ADLARI)
CARI_TIP_AD = {"MUSTERI": "Müşteri", "TEDARIKCI": "Tedarikçi"}
KART_ETIKETI = "Kredi kartı"
UYARI = "Bu belge bilgi amaçlı hesap dökümüdür; fatura yerine geçmez."


@dataclass
class UrunSatiri:
    urun: str
    adet: int
    birim_fiyat: Decimal

    @property
    def tutar(self) -> Decimal:
        return yuvarla(self.birim_fiyat * self.adet)


@dataclass
class TaksitDurumu:
    sira: int
    taksit_sayisi: int
    vade: date | None
    tutar: Decimal
    odenen: Decimal
    durum: str

    @property
    def kalan(self) -> Decimal:
        return max(yuvarla(self.tutar - self.odenen), SIFIR) if self.durum != "IPTAL" else SIFIR


@dataclass
class DokumIslemi:
    islem_id: str
    tarih: str
    tip: str
    tip_ad: str
    odeme_sekli: str
    aciklama: str
    toplam: Decimal
    ara_toplam: Decimal
    indirim: Decimal
    urunler: list[UrunSatiri] = field(default_factory=list)
    odemeler: dict[str, Decimal] = field(default_factory=dict)   # hesap -> tutar (+giriş/−çıkış)
    taksitler: list[TaksitDurumu] = field(default_factory=list)
    dagitim: list[str] = field(default_factory=list)              # tahsilatın uygulandığı taksitler
    borc: Decimal = SIFIR       # carinin hesabına etkisi (iptal ters kayıtları hariç)
    alacak: Decimal = SIFIR
    bakiye: Decimal = SIFIR     # bu işlemden sonraki cari bakiye
    iptal: bool = False
    iptal_ref: str = ""
    fis_no: str = ""            # satış/alış/iade fişinin sıra numarası ("0012")
    vade_gun: int = 0           # satış fişinde yazan ödeme vadesi (gün); 0 = yazmaz
    fis_odeme_sekli: str = ""   # satışta seçilen ödeme şeklinin adı ("Nakit"); bilgi amaçlı
    # Cariye aktarılan tahsilat: [("Kime / virman", …), ("Ödeme şekli", …)]; fişte yazar
    aktarim: list[tuple[str, str]] = field(default_factory=list)
    fis_adi: str = ""           # fişteki tutar şeridi: "Tahsilat / QNBpay" (yoksa tip_ad)


@dataclass
class Dokum:
    cari_id: str
    cari_ad: str
    cari_tip: str
    telefon: str
    adres: str
    baslangic: date | None
    bitis: date | None
    devir: Decimal
    islemler: list[DokumIslemi]
    son_bakiye: Decimal
    alisveris_toplami: Decimal          # müşteride satış, tedarikçide alış (iptaller hariç)
    odeme_toplamlari: dict[str, Decimal]  # hesap -> net kasa etkisi (iptaller hariç)
    acik_taksitler: list[TaksitDurumu]
    duzenleme: str

    @property
    def bakiye_metni(self) -> str:
        return bakiye_metni(self.son_bakiye, self.cari_tip)


def bakiye_metni(bakiye: Decimal, tip: str) -> str:
    if bakiye == 0:
        return "Hesap kapalı (borç/alacak yok)"
    if tip == "MUSTERI":
        return (f"Müşterinin bize borcu: {tl(bakiye)}" if bakiye > 0
                else f"Müşteriye borcumuz: {tl(-bakiye)}")
    return (f"Tedarikçinin bize borcu: {tl(bakiye)}" if bakiye > 0
            else f"Tedarikçiye borcumuz: {tl(-bakiye)}")


def _odeme_sekli(tip: str, taksit_sayisi: int, odemeler: dict[str, Decimal]) -> str:
    hesaplar = ", ".join(HESAP_AD.get(h, h) for h in odemeler) or "—"
    if tip == "SATIS":
        if taksit_sayisi > 1:
            return f"Taksitli ({taksit_sayisi} taksit)"
        if taksit_sayisi == 1:
            return "Açık hesap (veresiye)"
        return f"Peşin — {hesaplar}"
    if tip == "ALIS":
        return f"Peşin — {hesaplar}" if odemeler else "Veresiye (cariye borç)"
    if tip == "DEVIR":
        return f"Devir — {taksit_sayisi} taksit" if taksit_sayisi else "Devir"
    if odemeler:
        return hesaplar
    return "—"


def fis_numaralari(repo: Repo) -> dict[str, str]:
    """İşlem kimliği → fiş numarası ("0001"…). Satış, alış ve iadeler ayrı ayrı, kayıt
    sırasıyla numaralanır. Saklanmaz: kayıtlar silinmediği ve hep sona eklendiği için
    numara değişmez; iptal edilen fişin numarası başkasına verilmez. Ayarlar'dan satış
    ya da alış fişi numarası sıfırlandıysa öncekiler "Eski-0012" olarak ayrılır."""
    return _fis_nolari(repo)[0]


def siradaki_fis_no(repo: Repo, tip: str = "SATIS") -> str:
    """Şimdi kaydedilecek satışın / alışın alacağı fiş numarası (fatura önizlemesi)."""
    return f"{_fis_nolari(repo)[1].get(tip, 0) + 1:04d}"


def _fis_nolari(repo: Repo) -> tuple[dict[str, str], dict[str, int]]:
    """(işlem → fiş no, tip → yürürlükteki dizide verilmiş son numara)"""
    sinirlar = {t: ayarlar.fis_no_sifirlamalari(repo, t) for t in schema.AYAR_FIS_NO_SIFIRLAMA}
    sira: dict[str, int] = defaultdict(int)
    nolar: dict[str, str] = {}
    donem: dict[str, list[str]] = defaultdict(list)   # son sıfırlamadan sonraki işlemler
    kacinci: dict[str, int] = defaultdict(int)
    duzenlenen: dict[str, str] = {}
    for i in repo.read(schema.ISLEMLER):
        tip = metin(i["tip"])
        if tip not in ALISVERIS_TIPLERI:
            continue
        iid = str(i["islem_id"])
        if asil_id(iid) in nolar:   # düzenlenmiş fatura: ilk halinin numarasını taşır
            duzenlenen[iid] = asil_id(iid)
        else:
            sira[tip] += 1
            nolar[iid] = f"{sira[tip]:04d}"
            donem[tip].append(iid)
        if iid in sinirlar.get(tip, ()):   # buraya kadarkiler eski dizide kalır
            kacinci[tip] += 1
            onek = "Eski-" if kacinci[tip] == 1 else f"Eski{kacinci[tip]}-"
            nolar.update({x: onek + nolar[x] for x in donem[tip]})
            donem[tip], sira[tip] = [], 0
    nolar.update({iid: nolar[asil] for iid, asil in duzenlenen.items()})
    return nolar, sira


_TAHSILAT_YERI = {"NAKIT": "Kasa", "BANKA": "Banka", "POS": "QNBpay"}


def tahsilat_adi(odeme_hesabi: str) -> str:
    """Fişte ve önizlemede tahsilatın nereden alındığı: "Tahsilat / QNBpay" (cariye
    aktarımda yalnızca "Tahsilat"; kime aktarıldığı altında yazar)."""
    yer = _TAHSILAT_YERI.get(metin(odeme_hesabi), "")
    return TIP_AD["TAHSILAT"] + (f" / {yer}" if yer else "")


def aktarim_bilgisi(karsi: str, sekil: str = "", *, gelen: bool = False) -> list[tuple[str, str]]:
    """Cariye aktarılan tahsilatın fişte ve önizlemede yazan satırları. Fişin sahibi zaten
    üstte yazdığı için yalnızca karşı taraf: müşteride "Kime / virman", paranın gittiği
    caride (gelen) "Kimden / virman"."""
    return [("Kimden / virman" if gelen else "Kime / virman", karsi)] + ([("Ödeme şekli", sekil)] if sekil else [])


def cari_dokumu(repo: Repo, cari_id: str, baslangic: date | None = None,
                bitis: date | None = None, *, iptalleri_goster: bool = True) -> Dokum:
    """Carinin [baslangic, bitis] aralığındaki işlemleri; öncesi 'devir' bakiyesi olur."""
    c = repo.find(schema.CARILER, metin(cari_id)) if metin(cari_id) else None
    if c is None:
        raise IsKuraliHatasi("Cari bulunamadı.")
    if baslangic and bitis and baslangic > bitis:
        raise IsKuraliHatasi("Başlangıç tarihi bitiş tarihinden sonra olamaz.")
    cid = str(c["cari_id"])

    # Carinin kendi işlemleri + başka carinin işleminden bu cariye gelen hareketler
    # (ör. müşteri tahsilatının bu tedarikçiye aktarılması).
    tum_cari_h = repo.read(schema.CARI_HAREKETLERI)
    dokunan = {str(h["islem_id"]) for h in tum_cari_h if str(h["cari_id"]) == cid}
    # Aynı saniyedekiler kayıt sırasıyla kalır (kimliğin rastgele ekine göre değil)
    islemler = sorted((i for i in repo.read(schema.ISLEMLER)
                       if str(i["cari_id"]) == cid or str(i["islem_id"]) in dokunan),
                      key=lambda i: str(i["tarih"]))
    cari_ad = {str(x["cari_id"]): metin(x["ad"]) for x in repo.read(schema.CARILER)}
    idler = {str(i["islem_id"]) for i in islemler}

    def grupla(sekme: str) -> dict[str, list[dict]]:
        g: dict[str, list[dict]] = defaultdict(list)
        for k in repo.read(sekme):
            if str(k["islem_id"]) in idler:
                g[str(k["islem_id"])].append(k)
        return g

    satirlar, kasa, cari_h = (grupla(schema.ISLEM_SATIRLARI), grupla(schema.KASA_HAREKETLERI),
                              grupla(schema.CARI_HAREKETLERI))
    kart_h = grupla(schema.KART_HAREKETLERI)
    kart_ad = {str(k["kart_id"]): metin(k["ad"]) for k in repo.read(schema.KREDI_KARTLARI)}
    banka_ad = {str(b["banka_id"]): metin(b["ad"]) for b in repo.read(schema.BANKALAR)}

    def kasa_etiketi(h: dict, islem: dict) -> str:
        """NAKIT/BANKA/POS; bankası seçilmiş hareket "Banka (Ad)", QNBpay → banka
        "QNBpay → Ad"."""
        hesap, bid = metin(h["hesap"]), metin(h.get("banka_id", ""))
        if hesap != "BANKA" or not bid:
            return hesap
        ad = banka_ad.get(bid, "?")
        if metin(islem.get("odeme_hesabi")) == "POS":
            return f"QNBpay → {ad}"
        return f"Banka ({ad})"

    taksit_kayit = grupla(schema.TAKSITLER)
    dagitimlar = grupla(schema.TAHSILAT_DAGITIMLARI)
    varyant_ad = {v.varyant_id: " – ".join(x for x in (v.urun_ad, v.renk, v.ebat) if x)
                  for v in stok.varyant_listesi(repo)}
    taksit_bilgi = {str(t["taksit_id"]): t for t in repo.read(schema.TAKSITLER)}
    taksit_adet = defaultdict(int)
    for t in taksit_bilgi.values():
        taksit_adet[str(t["islem_id"])] += 1

    def taksit_durumu(t: dict) -> TaksitDurumu:
        return TaksitDurumu(
            sira=tamsayi(t["sira"], "sıra"), taksit_sayisi=taksit_adet[str(t["islem_id"])],
            vade=tarih_coz(t["vade"]), tutar=yuvarla(t["tutar"]), odenen=yuvarla(t["odenen"]),
            durum=metin(t["durum"]))

    fis_nolari = fis_numaralari(repo)
    devir = SIFIR
    bakiye = SIFIR
    sonuc: list[DokumIslemi] = []
    odeme_toplam: dict[str, Decimal] = defaultdict(lambda: SIFIR)
    alisveris = SIFIR
    ilk = True
    for i in islemler:
        iid, tip = str(i["islem_id"]), metin(i["tip"])
        iptal = aktif_mi(i["iptal"])
        # Carinin hesabına net etki: iptal edilmişse ters kayıtlarla birlikte 0'dır.
        bu_cari = [h for h in cari_h[iid] if str(h["cari_id"]) == cid]
        net = yuvarla(sum((yuvarla(h["borc"]) - yuvarla(h["alacak"]) for h in bu_cari), SIFIR))
        gelen = str(i["cari_id"]) != cid          # başka carinin işleminden gelen aktarım
        gun = tarih_coz(i["tarih"])
        if baslangic and gun and gun < baslangic:
            devir += net
            continue
        if bitis and gun and gun > bitis:
            continue
        if ilk:
            bakiye, ilk = devir, False
        bakiye += net
        asil_cari = [h for h in bu_cari if not metin(h["aciklama"]).startswith(IPTAL_ONEKI)]
        diger = [str(h["cari_id"]) for h in cari_h[iid]
                 if str(h["cari_id"]) != cid and not metin(h["aciklama"]).startswith(IPTAL_ONEKI)]
        odemeler: dict[str, Decimal] = defaultdict(lambda: SIFIR)
        for h in kasa[iid]:
            if not metin(h["aciklama"]).startswith(IPTAL_ONEKI):
                odemeler[kasa_etiketi(h, i)] += yuvarla(h["tutar"])
        for h in kart_h[iid]:   # kartla ödeme: kart borcu +, işletmeden çıkış −
            if not metin(h["aciklama"]).startswith(IPTAL_ONEKI):
                odemeler[f"{KART_ETIKETI} ({kart_ad.get(str(h['kart_id']), '?')})"] -= \
                    yuvarla(h["tutar"])
        odemeler = {k: yuvarla(v) for k, v in odemeler.items() if v}
        taksitler = sorted((taksit_durumu(t) for t in taksit_kayit[iid]), key=lambda t: t.sira)
        dagitim = []
        for d in ([] if gelen else dagitimlar[iid]):
            if yuvarla(d["tutar"]) <= 0:
                continue
            t = taksit_bilgi.get(str(d["taksit_id"]))
            if t is not None:
                td = taksit_durumu(t)
                dagitim.append(f"{td.sira}/{td.taksit_sayisi}. taksit ({gosterim(td.vade)}): "
                               f"{tl(d['tutar'])}")
        if not iptal:
            for h, v in odemeler.items():
                odeme_toplam[h] += v
            if (tip == "SATIS" and metin(c["tip"]) == "MUSTERI") or \
                    (tip == "ALIS" and metin(c["tip"]) == "TEDARIKCI"):
                alisveris += yuvarla(i["toplam"])
        if iptal and not iptalleri_goster:
            continue
        odeme_sekli = _odeme_sekli(tip, len(taksitler), odemeler)
        tip_ad = TIP_AD.get(tip, tip)
        toplam_g, urunler_g, taksitler_g = yuvarla(i["toplam"]), satirlar[iid], taksitler
        aktarim = []
        if metin(i.get("odeme_hesabi")) == schema.CARI_AKTARIM:
            karsi_ad = ", ".join(cari_ad.get(x, "?") for x in diger)
            giris = tip in GIRIS_TIPLERI
            if gelen:
                # Başka carinin işleminden bu cariye gelen aktarım: yalnızca bu cariye etkisi
                kaynak = cari_ad.get(str(i["cari_id"]), "") or metin(i.get("gider_kategori"))
                tip_ad = "Cariden aktarım" if giris else "Cariye aktarım"
                odeme_sekli = {
                    "SATIS": f"{kaynak} {'peşinatından' if taksitler else 'satışından'}",
                    "ODEME": f"{kaynak} ödemesi (bizim yerimize)",
                    "GIDER": f"{kaynak} gideri (bizim yerimize)",
                    "ALIS": f"{kaynak} alışı (bizim yerimize)",
                    "IADE": f"{kaynak} iadesi (bizim yerimize)",
                }.get(tip, kaynak)
                toplam_g = yuvarla(sum((yuvarla(h["borc"]) + yuvarla(h["alacak"])
                                        for h in asil_cari), SIFIR))
                urunler_g, taksitler_g = [], []
            elif tip == "SATIS" and taksitler:
                odeme_sekli += f" · peşinat → {karsi_ad}"
            elif giris:
                odeme_sekli = "Cariye aktarıldı → " + karsi_ad
            else:
                odeme_sekli = f"{karsi_ad} hesabından ödendi"
            if tip == "TAHSILAT":
                # İki carinin ekstresinde de aynı: kimden → kime (nasıl ödendi)
                kimden = cari_ad.get(str(i["cari_id"]), "?")
                kime = metin(c["ad"]) if gelen else karsi_ad
                sekil = schema.AKTARIM_ODEME_SEKILLERI.get(metin(i.get("fis_odeme_sekli")), "")
                odeme_sekli = f"{kimden} → {kime}" + (f" ({sekil})" if sekil else "")
                aktarim = aktarim_bilgisi(kimden if gelen else kime, sekil, gelen=gelen)
        if tip == "CARI_VIRMAN":
            odeme_sekli = (f"{cari_ad.get(str(i['cari_id']), '?')} hesabından aktarıldı" if gelen
                           else ", ".join(cari_ad.get(x, "?") for x in diger)
                           + " hesabına aktarıldı")
        sonuc.append(DokumIslemi(
            islem_id=iid, tarih=str(i["tarih"]), tip=tip, tip_ad=tip_ad,
            odeme_sekli=odeme_sekli,
            aciklama=metin(i.get("aciklama")) or metin(i.get("gider_kategori")),
            toplam=toplam_g, ara_toplam=yuvarla(i["ara_toplam"]) if urunler_g else toplam_g,
            indirim=yuvarla(i["indirim"]) if urunler_g else SIFIR,
            urunler=[UrunSatiri(urun=varyant_ad.get(str(s["varyant_id"]), "(ürün bulunamadı)"),
                                adet=tamsayi(s["adet"], "adet"),
                                birim_fiyat=yuvarla(s["birim_fiyat"])) for s in urunler_g],
            odemeler=odemeler, taksitler=taksitler_g, dagitim=dagitim,
            borc=yuvarla(sum((yuvarla(h["borc"]) for h in asil_cari), SIFIR)),
            alacak=yuvarla(sum((yuvarla(h["alacak"]) for h in asil_cari), SIFIR)),
            bakiye=yuvarla(bakiye), iptal=iptal, iptal_ref=metin(i.get("iptal_ref")),
            fis_no=fis_nolari.get(iid, "") if urunler_g else "",
            vade_gun=tamsayi(i.get("vade_gun"), "vade") if urunler_g else 0,
            fis_odeme_sekli=schema.FIS_ODEME_ADLARI.get(
                metin(i.get("fis_odeme_sekli")), "") if urunler_g else "",
            aktarim=aktarim,
            fis_adi=(tahsilat_adi(i.get("odeme_hesabi")) if tip == "TAHSILAT" and not gelen
                     else tip_ad),
        ))
    son = bakiye if not ilk else devir
    acik = sorted((taksit_durumu(t) for t in taksit_bilgi.values()
                   if str(t["cari_id"]) == cid and metin(t["durum"]) in ("BEKLIYOR", "KISMI")),
                  key=lambda t: (t.vade or date.max, t.sira))
    return Dokum(
        cari_id=cid, cari_ad=metin(c["ad"]), cari_tip=metin(c["tip"]),
        telefon=metin(c.get("telefon")), adres=metin(c.get("adres")),
        baslangic=baslangic, bitis=bitis, devir=yuvarla(devir), islemler=sonuc,
        son_bakiye=yuvarla(son), alisveris_toplami=yuvarla(alisveris),
        odeme_toplamlari={k: yuvarla(v) for k, v in odeme_toplam.items() if v},
        acik_taksitler=acik, duzenleme=iso_zaman())


# ---------------------------------------------------------------------------
# Yazdırılabilir HTML
# ---------------------------------------------------------------------------
_CSS = """
*{box-sizing:border-box} body{font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;
color:#222;margin:0;padding:16px;font-size:13px;line-height:1.4}
.ust{display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;border-bottom:2px solid #8b5a2b;
padding-bottom:8px;margin-bottom:12px} h1{font-size:20px;margin:0;color:#8b5a2b} h2{font-size:15px;margin:18px 0 6px}
.kutu{border:1px solid #ddd;border-radius:6px;padding:8px 10px;margin-bottom:10px;page-break-inside:avoid;overflow-x:auto}
.islem-bas{display:flex;justify-content:space-between;flex-wrap:wrap;gap:4px;font-weight:600}
.iptal{opacity:.55} .iptal .islem-bas{text-decoration:line-through}
.etiket{display:inline-block;background:#f3e9df;border-radius:4px;padding:0 6px;font-size:11px;font-weight:600}
.etiket.kirmizi{background:#fde2e2;color:#a00}
table{width:100%;border-collapse:collapse;margin-top:6px} th,td{padding:3px 4px;border-bottom:1px solid #eee;text-align:left}
th{font-size:11px;color:#666;font-weight:600} td.s,th.s{text-align:right;white-space:nowrap}
.ozet td{border:none;padding:2px 4px} .ozet td:first-child{width:50%} .buyuk{font-size:16px;font-weight:700}
.alt{margin-top:16px;color:#777;font-size:11px;border-top:1px solid #ddd;padding-top:6px}
.kucuk{color:#666;font-size:12px}
@media print{body{padding:0} .yazdir{display:none} @page{size:A4;margin:12mm}}
.yazdir{margin:8px 0;padding:8px 14px;border:0;border-radius:6px;background:#8b5a2b;color:#fff;font-size:14px}
"""


def _e(s) -> str:
    return html.escape("" if s is None else str(s))


def _islem_kutusu(i: DokumIslemi) -> str:
    """Tek işlemin kutusu: ürünler, ödemeler, taksitler, hesaba etkisi."""
    p: list[str] = []
    p.append(f"<div class='kutu{' iptal' if i.iptal else ''}'>")
    p.append(f"<div class='islem-bas'><span>{_e(gosterim(i.tarih))} · {_e(i.tip_ad)}</span>"
             f"<span>{tl(i.toplam)}</span></div>")
    bilgi = f"İşlem no: {_e(i.islem_id)} · {_e(i.odeme_sekli)}"
    if i.iptal:
        bilgi += f" <span class='etiket kirmizi'>İPTAL EDİLDİ {_e(i.iptal_ref)}</span>"
    p.append(f"<div class='kucuk'>{bilgi}</div>")
    if i.aciklama:
        p.append(f"<div class='kucuk'>Açıklama: {_e(i.aciklama)}</div>")
    if i.urunler:
        p.append("<table><tr><th>Ürün</th><th class='s'>Adet</th><th class='s'>Birim fiyat</th>"
                 "<th class='s'>Tutar</th></tr>")
        for u in i.urunler:
            p.append(f"<tr><td>{_e(u.urun)}</td><td class='s'>{u.adet}</td>"
                     f"<td class='s'>{tl(u.birim_fiyat)}</td><td class='s'>{tl(u.tutar)}</td></tr>")
        if i.indirim:
            p.append(f"<tr><td colspan='3'>Ara toplam</td><td class='s'>{tl(i.ara_toplam)}</td></tr>"
                     f"<tr><td colspan='3'>İndirim</td><td class='s'>−{tl(i.indirim)}</td></tr>")
        p.append(f"<tr><td colspan='3'><b>Toplam</b></td><td class='s'><b>{tl(i.toplam)}</b></td></tr>"
                 "</table>")
    if i.odemeler:
        ode = " · ".join(f"{_e(HESAP_AD.get(h, h))}: {tl(abs(v))}" for h, v in i.odemeler.items())
        etiket = "Peşinat" if i.tip == "SATIS" and i.taksitler else "Ödeme"
        p.append(f"<div class='kucuk'>{etiket}: {ode}</div>")
    if i.dagitim:
        p.append("<div class='kucuk'>Ödenen taksitler: " + _e("; ".join(i.dagitim)) + "</div>")
    if i.taksitler:
        p.append("<table><tr><th>Taksit</th><th>Vade</th><th class='s'>Tutar</th>"
                 "<th class='s'>Ödenen</th><th>Durum</th></tr>")
        for t in i.taksitler:
            p.append(f"<tr><td>{t.sira}/{t.taksit_sayisi}</td><td>{_e(gosterim(t.vade))}</td>"
                     f"<td class='s'>{tl(t.tutar)}</td><td class='s'>{tl(t.odenen)}</td>"
                     f"<td>{_e(_DURUM_AD.get(t.durum, t.durum))}</td></tr>")
        p.append("</table>")
    if not i.iptal and (i.borc or i.alacak):
        parca = ([f"borç {tl(i.borc)}"] if i.borc else []) + \
                ([f"alacak {tl(i.alacak)}"] if i.alacak else [])
        p.append(f"<div class='kucuk'>Hesaba etkisi: {' · '.join(parca)} · "
                 f"işlem sonrası bakiye {tl(i.bakiye)}</div>")
    p.append("</div>")
    return "".join(p)


def dokum_html(d: Dokum, *, iletisim: bool = False) -> str:
    aralik = (f"{gosterim(d.baslangic) if d.baslangic else 'İlk kayıt'} – "
              f"{gosterim(d.bitis) if d.bitis else gosterim(bugun())}")
    p: list[str] = [
        "<!DOCTYPE html><html lang='tr'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>Hesap dökümü — {_e(d.cari_ad)}</title><style>{_CSS}</style></head><body>",
        "<div class='ust'><div>",
        f"<h1>{marka_html('20px', '44px')}</h1><div class='kucuk'>Cari hesap dökümü</div></div>",
        f"<div style='text-align:right'><div><b>{_e(d.cari_ad)}</b> "
        f"<span class='etiket'>{_e(CARI_TIP_AD.get(d.cari_tip, d.cari_tip))}</span></div>",
    ]
    if iletisim:
        if d.telefon:
            p.append(f"<div class='kucuk'>{_e(d.telefon)}</div>")
        if d.adres:
            p.append(f"<div class='kucuk'>{_e(d.adres)}</div>")
    p.append(f"<div class='kucuk'>Dönem: {_e(aralik)}<br>Düzenleme: {_e(gosterim(d.duzenleme))}</div>"
             "</div></div>")
    p.append("<button class='yazdir' onclick='window.print()'>🖨 Yazdır / PDF kaydet</button>")

    # Özet
    p.append("<div class='kutu'><table class='ozet'>")
    alisveris_ad = "Toplam alışveriş (satış)" if d.cari_tip == "MUSTERI" else "Toplam alış"
    p.append(f"<tr><td>{alisveris_ad}</td><td class='s'>{tl(d.alisveris_toplami)}</td></tr>")
    for h, v in d.odeme_toplamlari.items():
        yon = ("tahsil edilen" if v > 0 else "ödenen") if d.cari_tip == "MUSTERI" else \
              ("ödenen" if v < 0 else "alınan")
        p.append(f"<tr><td>{_e(HESAP_AD.get(h, h))} ile {yon}</td><td class='s'>{tl(abs(v))}</td></tr>")
    if d.baslangic:
        p.append(f"<tr><td>Dönem başı (devreden) bakiye</td><td class='s'>{tl(d.devir)}</td></tr>")
    p.append(f"<tr><td class='buyuk'>Güncel durum</td><td class='s buyuk'>{_e(d.bakiye_metni)}</td></tr>")
    p.append("</table></div>")

    p.append("<h2>İşlemler</h2>")
    if not d.islemler:
        p.append("<p class='kucuk'>Bu dönemde işlem yok.</p>")
    for i in d.islemler:
        p.append(_islem_kutusu(i))
    if d.acik_taksitler:
        p.append("<h2>Açık taksitler</h2><div class='kutu'><table><tr><th>Taksit</th><th>Vade</th>"
                 "<th class='s'>Kalan</th><th>Durum</th></tr>")
        g = bugun()
        for t in d.acik_taksitler:
            durum = "Gecikmiş" if t.vade and t.vade < g else _DURUM_AD.get(t.durum, t.durum)
            p.append(f"<tr><td>{t.sira}/{t.taksit_sayisi}</td><td>{_e(gosterim(t.vade))}</td>"
                     f"<td class='s'>{tl(t.kalan)}</td><td>{_e(durum)}</td></tr>")
        toplam_kalan = yuvarla(sum((t.kalan for t in d.acik_taksitler), SIFIR))
        p.append(f"<tr><td colspan='2'><b>Toplam kalan</b></td><td class='s'><b>{tl(toplam_kalan)}</b>"
                 "</td><td></td></tr></table></div>")
    p.append(f"<div class='alt'>{_e(UYARI)} Bakiye = borç − alacak; pozitif ise cari bize borçludur.</div>")
    p.append("</body></html>")
    return "".join(p)


# ---------------------------------------------------------------------------
# Tek işlemin özeti (ekstrede satıra dokununca)
# ---------------------------------------------------------------------------
def islem_ozeti(repo: Repo, cari_id: str, islem_id: str) -> tuple[Dokum, DokumIslemi]:
    """Carinin dökümünden tek işlemi döner (işlem sonrası bakiye dahil)."""
    d = cari_dokumu(repo, cari_id, iptalleri_goster=True)
    for i in d.islemler:
        if i.islem_id == metin(islem_id):
            return d, i
    raise IsKuraliHatasi("İşlem bu caride bulunamadı.")


def islem_ozet_html(d: Dokum, i: DokumIslemi, *, iletisim: bool = False) -> str:
    """Tek işlem için yazdırılabilir özet (fatura görünümlü; fatura yerine geçmez)."""
    p: list[str] = [
        "<!DOCTYPE html><html lang='tr'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>{_e(i.tip_ad)} özeti — {_e(i.islem_id)}</title><style>{_CSS}</style></head><body>",
        "<div class='ust'><div>",
        f"<h1>{marka_html('20px', '44px')}</h1><div class='kucuk'>{_e(i.tip_ad)} özeti</div></div>",
        f"<div style='text-align:right'><div><b>{_e(d.cari_ad)}</b> "
        f"<span class='etiket'>{_e(CARI_TIP_AD.get(d.cari_tip, d.cari_tip))}</span></div>",
    ]
    if iletisim:
        if d.telefon:
            p.append(f"<div class='kucuk'>{_e(d.telefon)}</div>")
        if d.adres:
            p.append(f"<div class='kucuk'>{_e(d.adres)}</div>")
    p.append(f"<div class='kucuk'>Tarih: {_e(gosterim(i.tarih))}<br>İşlem no: {_e(i.islem_id)}"
             "</div></div></div>")
    p.append("<button class='yazdir' onclick='window.print()'>🖨 Yazdır / PDF kaydet</button>")
    p.append(_islem_kutusu(i))
    p.append(f"<div class='kutu'><table class='ozet'><tr><td class='buyuk'>Güncel durum</td>"
             f"<td class='s buyuk'>{_e(d.bakiye_metni)}</td></tr></table></div>")
    p.append(f"<div class='alt'>{_e(UYARI)}</div></body></html>")
    return "".join(p)


def islem_dosya_adi(i: DokumIslemi) -> str:
    guvenli = "".join(ch if ch.isascii() and (ch.isalnum() or ch == "-") else "-"
                      for ch in i.islem_id)
    return f"islem-ozeti-{guvenli or 'islem'}.html"


# ---------------------------------------------------------------------------
# Günlük dille hesap hareketleri (Cariler > Hesap ekstresi)
# ---------------------------------------------------------------------------
@dataclass
class HesapSatiri:
    islem_id: str
    tarih: str
    islem: str          # "Satış", "Tahsilat"…
    icerik: str         # ürünler ve adetleri ya da açıklama
    nasil: str          # ödeme şekli (peşin/Nakit, taksitli, veresiye…)
    sol: Decimal        # müşteride: satış/borç · tedarikçide: aldığımız mal/borcumuz
    sag: Decimal        # müşteride: aldığımız para · tedarikçide: ödediğimiz para
    kalan: Decimal      # işlemden sonraki bakiye (borç − alacak)
    iptal: bool = False
    fis_no: str = ""


@dataclass
class HesapHareketleri:
    cari_ad: str
    cari_tip: str
    sol_baslik: str
    sag_baslik: str
    devir: Decimal
    satirlar: list[HesapSatiri]
    toplam_sol: Decimal
    toplam_sag: Decimal
    kalan: Decimal
    donem_var: bool


_FIIL = {
    "SATIS": "Satış", "ALIS": "Alış", "TAHSILAT": "Tahsilat", "ODEME": "Ödeme",
    "IADE": "İade", "DEVIR": "Devir",
    "CARI_VIRMAN": "Cari virman",
    "SATIS_IADE": "Satış iadesi", "ALIS_IADE": "Alış iadesi",
}


def kalan_metni(bakiye: Decimal) -> str:
    """Bakiyeyi müşteri/tedarikçi fark etmeksizin günlük dille yazar."""
    if bakiye > 0:
        return f"Bize borçlu {tl(bakiye)}"
    if bakiye < 0:
        return f"Biz borçluyuz {tl(-bakiye)}"
    return "Hesap kapalı"


def durum_metni(bakiye: Decimal) -> str:
    """Ekstre "Durum" sütunu: Bize borçlu / Biz borçluyuz / Kapalı."""
    if bakiye > 0:
        return "Bize borçlu"
    if bakiye < 0:
        return "Biz borçluyuz"
    return "Kapalı"


def guncel_bakiye_metni(bakiye: Decimal) -> str:
    """Güncel bakiye: "31.650,00 ₺ (Bize borçlu)"."""
    return f"{tl(abs(bakiye))} ({durum_metni(bakiye)})" if bakiye else f"{tl(0)} (Kapalı)"


_PARA_ISLEMLERI = ("Tahsilat", "Ödeme", "İade", "Cariden aktarım")


def satir_aciklamasi(s: "HesapSatiri") -> str:
    """Ekstre "Açıklama" sütunu: satış/alış/iadede fiş numarası ("0012 nolu satış"; ürünler
    fişte yazar), diğerlerinde açıklama; para hareketinde nereden/nereye önde
    (cariye aktarılan tahsilatta iki caride de "Suat → Anka Metal (Kredi kartı)")."""
    if s.fis_no:
        return f"{s.fis_no} nolu {s.islem.split(' · ')[-1].lower()}"
    icerik = s.icerik
    if s.nasil and s.islem.split(" · ")[-1] in _PARA_ISLEMLERI and s.nasil not in icerik:
        return f"{s.nasil} — {icerik}" if icerik else s.nasil
    return icerik


def hesap_hareketleri(repo: Repo, cari_id: str, baslangic: date | None = None,
                      bitis: date | None = None, *, iptaller: bool = False) -> HesapHareketleri:
    """Carinin aldı-verdisi, günlük dille. Peşin satış/alış da görünür (mal ve para aynı
    satırda). İptal edilen işlemler varsayılan olarak gizlenir; gösterilirse tutarları
    toplama girmez. Kalan = işlemden sonraki bakiye (pozitif: cari bize borçlu)."""
    d = cari_dokumu(repo, cari_id, baslangic, bitis, iptalleri_goster=True)
    musteri = d.cari_tip == "MUSTERI"
    satirlar: list[HesapSatiri] = []
    t_sol = t_sag = SIFIR
    for i in d.islemler:
        if i.iptal and not iptaller:
            continue
        # Cari hareketinin yönü: müşteride borç = sattık, tedarikçide alacak = aldık
        sol, sag = (i.borc, i.alacak) if musteri else (i.alacak, i.borc)
        if i.tip in ("SATIS", "ALIS") and i.urunler and not i.borc and not i.alacak:
            sol = sag = i.toplam            # peşin: mal ve para aynı anda
        fiil = _FIIL.get(i.tip, i.tip_ad)
        if i.tip_ad in ("Cariden aktarım", "Cariye aktarım"):
            fiil = i.tip_ad
        icerik = "; ".join(f"{u.urun} ({u.adet} adet)" for u in i.urunler) or i.aciklama
        if i.iptal:
            fiil = f"❌ İptal edildi · {fiil}"
            icerik = f"{icerik} — {tl(i.toplam)}".strip(" —")
            sol = sag = SIFIR
        else:
            t_sol += sol
            t_sag += sag
        satirlar.append(HesapSatiri(
            islem_id=i.islem_id, tarih=i.tarih, islem=fiil, icerik=icerik, nasil=i.odeme_sekli,
            sol=yuvarla(sol), sag=yuvarla(sag), kalan=i.bakiye, iptal=i.iptal,
            fis_no=i.fis_no))
    return HesapHareketleri(
        cari_ad=d.cari_ad, cari_tip=d.cari_tip,
        sol_baslik="Satış / borç" if musteri else "Alış / borç",
        sag_baslik="Tahsilat" if musteri else "Ödeme",
        devir=d.devir, satirlar=satirlar, toplam_sol=yuvarla(t_sol), toplam_sag=yuvarla(t_sag),
        kalan=d.son_bakiye, donem_var=baslangic is not None)


# ---------------------------------------------------------------------------
# Alışveriş geçmişi ve sade fiş (ne, ne zaman, ne kadar)
# ---------------------------------------------------------------------------
ALISVERIS_TIPLERI = ("SATIS", "ALIS", "SATIS_IADE", "ALIS_IADE")
IADE_TIPLERI = ("SATIS_IADE", "ALIS_IADE")


def alisverisler(repo: Repo, cari_id: str) -> tuple[Dokum, list[DokumIslemi]]:
    """Carinin iptal edilmemiş satış/alış işlemleri, en yeni önce.

    Başka carinin işleminden bu cariye gelen aktarımlar (ürünsüz) dahil edilmez."""
    d = cari_dokumu(repo, cari_id, iptalleri_goster=False)
    liste = [i for i in d.islemler
             if i.tip in ALISVERIS_TIPLERI and i.urunler and not i.iptal]
    liste.sort(key=lambda i: (str(i.tarih), i.islem_id), reverse=True)
    return d, liste


def son_alisveris(repo: Repo, cari_id: str) -> tuple[Dokum, DokumIslemi | None]:
    d, liste = alisverisler(repo, cari_id)
    return d, (liste[0] if liste else None)


def urun_ozeti(i: DokumIslemi) -> str:
    return "; ".join(f"{u.urun} ({u.adet} adet)" for u in i.urunler)


FIS_BASLIKLARI = {"SATIS": "Satış fişi", "ALIS": "Alış fişi", "SATIS_IADE": "Satış iade fişi",
                  "ALIS_IADE": "Alış iade fişi"}


def fis_basligi(i: DokumIslemi) -> str:
    return FIS_BASLIKLARI.get(i.tip, i.tip_ad)


def fis_html(d: Dokum, i: DokumIslemi) -> str:
    """Sade fiş: yalnızca ne alındı/satıldı, ne zaman ve bedeli.

    İşlem no, taksit, vade, bakiye ve iletişim bilgisi YAZILMAZ."""
    baslik = fis_basligi(i)
    p: list[str] = [
        "<!DOCTYPE html><html lang='tr'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>{_e(baslik)} — {_e(d.cari_ad)}</title><style>{_CSS}</style></head><body>",
        f"<div class='ust'><div><h1>{marka_html('20px', '44px')}</h1><div class='kucuk'>{_e(baslik)}</div></div>",
        f"<div style='text-align:right'><div><b>{_e(d.cari_ad)}</b></div>",
        f"<div class='kucuk'>{_e(gosterim(i.tarih))}</div>",
        f"<div class='kucuk'>Fiş no: {_e(i.fis_no)}</div>" if i.fis_no else "",
        "</div></div>",
        "<button class='yazdir' onclick='window.print()'>🖨 Yazdır / PDF kaydet</button>",
        f"<div class='kutu{' iptal' if i.iptal else ''}'>",
    ]
    if i.iptal:
        p.append("<div class='kucuk'><span class='etiket kirmizi'>İPTAL EDİLDİ</span></div>")
    if i.urunler:
        p.append("<table><tr><th>Ürün</th><th class='s'>Adet</th><th class='s'>Birim fiyat</th>"
                 "<th class='s'>Tutar</th></tr>")
        for u in i.urunler:
            p.append(f"<tr><td>{_e(u.urun)}</td><td class='s'>{u.adet}</td>"
                     f"<td class='s'>{tl(u.birim_fiyat)}</td><td class='s'>{tl(u.tutar)}</td></tr>")
        if i.indirim:
            p.append(f"<tr><td colspan='3'>İndirim</td><td class='s'>−{tl(i.indirim)}</td></tr>")
        p.append(f"<tr><td colspan='3' class='buyuk'>Toplam</td>"
                 f"<td class='s buyuk'>{tl(i.toplam)}</td></tr></table>")
    else:
        p.append(f"<table class='ozet'><tr><td class='buyuk'>{_e(i.fis_adi or i.tip_ad)}</td>"
                 f"<td class='s buyuk'>{tl(i.toplam)}</td></tr>"
                 + "".join(f"<tr><td>{_e(k)}</td><td class='s' style='white-space:normal'>{_e(v)}"
                           "</td></tr>" for k, v in i.aktarim) + "</table>")
    p.append("</div>")
    p.append("</body></html>")
    return "".join(p)


def fis_dosya_adi(d: Dokum, i: DokumIslemi) -> str:
    """İşlem türüyle başlar: satis-fis-…, tahsilat-fis-…, alis-iade-fis-…"""
    tur = i.tip.lower().replace("_", "-")
    ad = d.cari_ad.translate(_ASCII)
    guvenli = "-".join("".join(ch if ch.isascii() and ch.isalnum() else " " for ch in ad).split())
    tarih = str(i.tarih)[:10].replace(":", "-")
    return f"{tur}-fis-{guvenli[:40].strip('-') or 'cari'}-{tarih}.html"


_DURUM_AD = {"BEKLIYOR": "Bekliyor", "KISMI": "Kısmi ödendi", "ODENDI": "Ödendi", "IPTAL": "İptal"}


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------
def dokum_excel(d: Dokum) -> bytes:
    """Tek sayfa: her ürün satırı ayrı satır. Metinler metin hücresi (formül olmaz)."""
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Hesap dökümü"

    def yaz(r: int, degerler: list) -> None:
        for j, v in enumerate(degerler, start=1):
            if v is None or v == "":
                continue
            if isinstance(v, (Decimal, int, float)) and not isinstance(v, bool):
                ws.cell(row=r, column=j, value=float(v) if isinstance(v, Decimal) else v)
            else:
                c = ws.cell(row=r, column=j)
                c.value = str(v)
                c.data_type = "s"
                c.number_format = "@"

    yaz(1, ["Cari", d.cari_ad, CARI_TIP_AD.get(d.cari_tip, d.cari_tip)])
    yaz(2, ["Dönem", gosterim(d.baslangic) if d.baslangic else "İlk kayıt",
            gosterim(d.bitis) if d.bitis else gosterim(bugun())])
    yaz(3, ["Güncel durum", d.bakiye_metni])
    yaz(4, ["Not", UYARI])
    basliklar = ["Tarih", "İşlem no", "İşlem", "Ödeme şekli", "Ürün", "Adet", "Birim fiyat",
                 "Satır tutarı", "İndirim", "İşlem toplamı", "Kasa", "Banka", "POS",
                 "Kredi kartı",
                 "Borç", "Alacak", "Bakiye", "Durum", "Açıklama"]
    yaz(6, basliklar)
    r = 7
    for i in d.islemler:
        durum = f"İptal ({i.iptal_ref})" if i.iptal else ""
        ortak = [gosterim(i.tarih), i.islem_id, i.tip_ad, i.odeme_sekli]
        son = [i.indirim or None, i.toplam, i.odemeler.get("NAKIT"), i.odemeler.get("BANKA"),
               i.odemeler.get("POS"),
               sum((v for h, v in i.odemeler.items() if h.startswith(KART_ETIKETI)), SIFIR) or None,
               i.borc or None, i.alacak or None,
               None if i.iptal else i.bakiye, durum, i.aciklama]
        if i.urunler:
            for k, u in enumerate(i.urunler):
                yaz(r, ortak + [u.urun, u.adet, u.birim_fiyat, u.tutar]
                    + (son if k == 0 else [None] * 9 + [durum, ""]))
                r += 1
        else:
            yaz(r, ortak + [None, None, None, None] + son)
            r += 1
    for j, g in enumerate([11, 24, 14, 22, 30, 6, 12, 12, 10, 13, 11, 11, 11, 13, 11, 11, 12, 18, 30],
                          start=1):
        ws.column_dimensions[get_column_letter(j)].width = g
    ws.freeze_panes = "A7"
    tampon = io.BytesIO()
    wb.save(tampon)
    return tampon.getvalue()


_ASCII = str.maketrans("çğıöşüÇĞİÖŞÜâîû", "cgiosuCGIOSUaiu")


def dosya_adi(d: Dokum, uzanti: str) -> str:
    # Yalnızca ASCII: Türkçe harf içeren ad bazı tarayıcılarda dosyayı "download" adıyla,
    # uzantısız indirtir.
    ad = d.cari_ad.translate(_ASCII)
    guvenli = "-".join("".join(ch if ch.isascii() and ch.isalnum() else " " for ch in ad).split())
    guvenli = guvenli[:40].strip("-") or "cari"
    return f"hesap-dokumu-{guvenli}-{bugun().isoformat()}.{uzanti}"


def islem_carisi(repo: Repo, islem_idleri: list[str]) -> tuple[str | None, str]:
    """Seçilen işlemlerin ekstresi açılacak carisi: (cari_id, "") ya da (None, neden).

    Tek bir (silinmemiş) cari olmalı; gider, virman, açılış gibi carisiz işlemlerde yoktur."""
    from services.ortak import cari_silindi_mi
    cidler = list(dict.fromkeys(
        metin(i["cari_id"]) for iid in islem_idleri
        if (i := repo.find(schema.ISLEMLER, iid)) is not None and metin(i["cari_id"])))
    if not cidler:
        return None, "Seçilen işlemde cari yok (gider, virman, açılış…)."
    if len(cidler) > 1:
        return None, "Ekstre için tek bir carinin işlemlerini seçin."
    if cari_silindi_mi(repo.find(schema.CARILER, cidler[0])) or \
            repo.find(schema.CARILER, cidler[0]) is None:
        return None, "Bu işlemin carisi silinmiş."
    return cidler[0], ""
