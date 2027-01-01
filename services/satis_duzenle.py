"""FATURA DÜZENLEME: kesilmiş satış faturasını iade girmeden değiştirmek (CLAUDE.md §5).

Kayıt silinmez ve eski satırlar değiştirilmez: eski satış iptal edilir (ters kayıt), düzeltilmiş
hali yeni satış olarak yazılır; ikisi TEK atomik yazımdır. Yeni satış eskisinin tarihini,
vadesini ve fiş numarasını taşır (kimliği eskisinden türetilir, bkz. core/ids.py). Eski
faturaya sayılmış tahsilatlar yenisine aktarılır.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from core import schema
from core.ids import asil_id, yeni_id
from core.repo import Repo
from services import dokum, iptal, parca, satis, stok, taksit
from services.ortak import (
    SIFIR, IsKuraliHatasi, YazmaPaketi, aktif_mi, islem_servisi, log_satiri, metin,
    satirlari_coz, silinmis_cari_engeli, tamsayi,
)
from utils.para import tl, yuvarla
from utils.tarih import iso_zaman, tarih_coz

ESKI_USUL = ("Bu satış eski usulle (peşin, taksitli, indirimli ya da teslimatlı) girilmiş; "
             "düzenlenemez. Silip yeniden girebilirsiniz.")
DEGISMIS = ("Bu fatura bu arada değiştirilmiş ya da silinmiş; Cariler'den güncel halini açıp "
            "yeniden deneyin.")


@dataclass
class Fatura:
    """Düzenlenecek satışın sepete konacak hali."""
    islem_id: str
    cari_id: str
    tarih: str
    fis_no: str
    toplam: Decimal
    onceki_bakiye: Decimal     # bu satıştan hemen önceki cari bakiyesi (fişte "Önceki borcu")
    vade: date
    vade_gun: int
    fis_odeme_sekli: str
    aciklama: str
    satirlar: list[dict]       # varyant_id, adet, birim_fiyat, birim_maliyet, parca_id, parca_adet
    taksit: dict
    geri: dict[str, int] = field(default_factory=dict)   # varyant/parça → stoğa dönecek adet
    ayak_kesin: bool = True    # hangi üründe hangi ayağın verildiği kesin bulundu mu


def oku(repo: Repo, islem_id: str) -> Fatura:
    """Düzenlenecek satış; düzenlenemiyorsa nedeniyle birlikte IsKuraliHatasi."""
    i = repo.find(schema.ISLEMLER, metin(islem_id))
    if i is None or aktif_mi(i["iptal"]):
        raise IsKuraliHatasi(DEGISMIS)
    if metin(i["tip"]) != "SATIS":
        raise IsKuraliHatasi("Yalnızca satış faturaları düzenlenebilir.")
    iid = str(i["islem_id"])

    def bagli(sekme: str) -> list[dict]:
        return [k for k in repo.read(sekme) if str(k["islem_id"]) == iid]

    taksitler = [t for t in bagli(schema.TAKSITLER) if metin(t["durum"]) != "IPTAL"]
    kayitlar = bagli(schema.ISLEM_SATIRLARI)
    if (len(taksitler) != 1 or yuvarla(i["indirim"]) or yuvarla(i["pesinat"])
            or bagli(schema.KASA_HAREKETLERI) or bagli(schema.TESLIMATLAR)
            or len({str(s["varyant_id"]) for s in kayitlar}) != len(kayitlar)):
        raise IsKuraliHatasi(ESKI_USUL)
    silinmis_cari_engeli(repo.find(schema.CARILER, str(i["cari_id"])))

    geri: dict[str, int] = defaultdict(int)
    ayaklar: dict[str, int] = defaultdict(int)
    for h in bagli(schema.STOK_HAREKETLERI):
        n = -tamsayi(h["miktar"], "miktar")
        geri[str(h["varyant_id"])] += n
        if metin(h["tip"]) == schema.STOK_PARCA_TIPI:
            ayaklar[str(h["varyant_id"])] += n
    satirlar = [{"varyant_id": str(s["varyant_id"]), "adet": tamsayi(s["adet"], "adet"),
                 "birim_fiyat": yuvarla(s["birim_fiyat"]),
                 "birim_maliyet": yuvarla(s["birim_maliyet"])} for s in kayitlar]
    kesin = _ayaklari_bul(repo, satirlar, dict(ayaklar))
    _, d = dokum.islem_ozeti(repo, str(i["cari_id"]), iid)
    return Fatura(
        islem_id=iid, cari_id=str(i["cari_id"]), tarih=str(i["tarih"]), fis_no=d.fis_no,
        toplam=yuvarla(i["toplam"]), onceki_bakiye=yuvarla(d.bakiye - d.borc + d.alacak),
        vade=tarih_coz(taksitler[0]["vade"]), vade_gun=tamsayi(i.get("vade_gun"), "vade"),
        fis_odeme_sekli=metin(i.get("fis_odeme_sekli")), aciklama=metin(i.get("aciklama")),
        satirlar=satirlar, taksit=taksitler[0], geri=dict(geri), ayak_kesin=kesin)


_EN_COK_DENEME = 20_000


def _ayaklari_bul(repo: Repo, satirlar: list[dict], ayaklar: dict[str, int]) -> bool:
    """Ayaklar stokta toplam adetle durur (satırda yazmaz): hangi ürünle hangi ayağın verildiği
    ürünlerin ayak bağlarından ve adetlerden bulunur, satırlara `parca_id`/`parca_adet` yazılır.
    Tek bir dağılım tutuyorsa True; birden çoksa ilki yazılır, hiç yoksa boş kalır: False."""
    for s in satirlar:
        s["parca_id"], s["parca_adet"] = "", 0
    if not ayaklar:
        return True
    vmap = {v.varyant_id: v for v in stok.varyant_listesi(repo)}
    bag = {(b.urun_id, b.parca_urun_id): b.adet for b in parca.baglar(repo)}
    secenek = []
    for s in satirlar:
        uid = vmap[s["varyant_id"]].urun_id
        secenek.append([(p, n) for p in ayaklar if (n := bag.get((uid, vmap[p].urun_id)))])
    bulunan: list[list] = []
    deneme = 0

    def dene(k: int, kalan: dict[str, int], secim: list) -> None:
        nonlocal deneme
        deneme += 1
        if len(bulunan) > 1 or deneme > _EN_COK_DENEME:
            return
        if k == len(satirlar):
            if not any(kalan.values()):
                bulunan.append(list(secim))
            return
        for p, n in secenek[k]:
            gereken = satirlar[k]["adet"] * n
            if gereken <= kalan[p]:
                dene(k + 1, {**kalan, p: kalan[p] - gereken}, [*secim, (p, n)])
        dene(k + 1, kalan, [*secim, ("", 0)])

    dene(0, ayaklar, [])
    if not bulunan:
        return False
    for s, (p, n) in zip(satirlar, bulunan[0]):
        s["parca_id"], s["parca_adet"] = p, n
    aktif = all(vmap[p].aktif for p in ayaklar)
    return len(bulunan) == 1 and deneme <= _EN_COK_DENEME and aktif


def _ayni_mi(f: Fatura, girdiler, sekil: str, aciklama: str) -> bool:
    def ozet(x):
        return sorted((str(a), int(b), yuvarla(c), str(d), int(e)) for a, b, c, d, e in x)
    return (f.ayak_kesin and sekil == f.fis_odeme_sekli and metin(aciklama) == f.aciklama
            and ozet((s["varyant_id"], s["adet"], s["birim_fiyat"], s["parca_id"],
                      s["parca_adet"]) for s in f.satirlar)
            == ozet((s.varyant_id, s.adet, s.birim_fiyat, s.parca_id,
                     s.parca_adet if s.parca_id else 0) for s in girdiler))


def _odemeleri_aktar(repo: Repo, p: YazmaPaketi, f: Fatura, yeni_taksit: dict) -> None:
    """Eski faturaya sayılmış tahsilatları yenisine aktarır; fatura küçüldüyse artan kısım
    müşterinin diğer açık borçlarına sayılır, o da yoksa alacağında kalır."""
    eski_tid = str(f.taksit["taksit_id"])
    tahsilatlar: dict[str, list[dict]] = defaultdict(list)
    for d in repo.read(schema.TAHSILAT_DAGITIMLARI):
        tahsilatlar[str(d["islem_id"])].append(d)
    diger = [t for t in taksit.acik_taksitler(repo, f.cari_id) if t.islem_id != f.islem_id]
    hedefler = [[str(yeni_taksit["taksit_id"]), yuvarla(yeni_taksit["tutar"])],
                *([t.taksit_id, t.kalan] for t in diger)]
    eklenen: dict[str, Decimal] = defaultdict(lambda: SIFIR)
    son_odeme: dict[str, str] = {}
    for tid, satirlar in tahsilatlar.items():
        gerialinan = iptal.eksik_tersler(
            schema.TAHSILAT_DAGITIMLARI, [d for d in satirlar if str(d["taksit_id"]) == eski_tid])
        if not gerialinan:
            continue
        th = repo.find(schema.ISLEMLER, tid) or {}
        # Daha önceki düzenlemede artıp hiçbir borca sayılmamış kısım da yeniden dağıtılır
        kalan = yuvarla(th.get("toplam")) - sum(
            (yuvarla(d["tutar"]) for d in satirlar), SIFIR)
        kalan = max(kalan, SIFIR)
        for d in gerialinan:
            p.ekle(schema.TAHSILAT_DAGITIMLARI, {
                "dagitim_id": yeni_id("dagitim"), "islem_id": tid, "taksit_id": eski_tid,
                "tutar": -yuvarla(d["tutar"])})
            kalan += yuvarla(d["tutar"])
        for h in hedefler:
            uygula = min(kalan, h[1])
            if uygula <= 0:
                continue
            p.ekle(schema.TAHSILAT_DAGITIMLARI, {
                "dagitim_id": yeni_id("dagitim"), "islem_id": tid, "taksit_id": h[0],
                "tutar": uygula})
            h[1] -= uygula
            kalan -= uygula
            eklenen[h[0]] += uygula
            son_odeme[h[0]] = str(th.get("tarih", ""))[:10]
    if yuvarla(f.taksit["odenen"]):
        p.guncelle(schema.TAKSITLER, eski_tid, {"odenen": 0, "son_odeme_tarihi": ""})
    yid = str(yeni_taksit["taksit_id"])
    yeni_taksit.update(
        odenen=eklenen[yid], son_odeme_tarihi=son_odeme.get(yid, ""),
        durum=taksit.durum_hesapla(yuvarla(yeni_taksit["tutar"]), eklenen[yid]))
    for t in diger:
        if eklenen[t.taksit_id]:
            odenen = yuvarla(t.odenen + eklenen[t.taksit_id])
            p.guncelle(schema.TAKSITLER, t.taksit_id, {
                "odenen": odenen, "durum": taksit.durum_hesapla(t.tutar, odenen),
                "son_odeme_tarihi": son_odeme[t.taksit_id]})


@islem_servisi("SATIS")
def satis_duzenle(repo: Repo, kullanici: str, eski_id: str, *, satirlar,
                  fis_odeme_sekli: str, aciklama: str = "",
                  eksi_stok_izni: bool | None = None, islem_id: str) -> str:
    """Satış faturasını düzeltilmiş haliyle yeniden yazar; yeni işlem kimliğini döner.

    `islem_id` core.ids.duzenleme_id(eski_id) ile üretilmelidir (fiş no oradan bulunur)."""
    if asil_id(islem_id) != asil_id(eski_id) or islem_id == asil_id(islem_id):
        raise IsKuraliHatasi("Düzenleme kimliği bu faturaya ait değil.")
    f = oku(repo, eski_id)
    sekil = metin(fis_odeme_sekli)
    if sekil not in schema.FIS_ODEME_SEKILLERI:
        raise IsKuraliHatasi("Ödeme şeklini seçin.")
    girdiler = satirlari_coz(satirlar, fiyat_sifir_olabilir=True)
    ozet = satis.ozet_hesapla(girdiler, 0)
    if ozet.toplam <= 0:
        raise IsKuraliHatasi("Fatura toplamı sıfır olamaz; fiyatları girin.")
    if _ayni_mi(f, girdiler, sekil, aciklama):
        raise IsKuraliHatasi("Faturada bir değişiklik yapmadınız.")

    # Değişmeyen ürünün maliyeti satış günündeki gibi kalır; yeni ürününki bugünküdür
    eskiler = {s["varyant_id"]: s for s in f.satirlar}
    maliyet = {s.varyant_id: e["birim_maliyet"] for s in girdiler
               if (e := eskiler.get(s.varyant_id)) and e["parca_id"] == s.parca_id
               and (not s.parca_id or e["parca_adet"] == s.parca_adet)}
    _, p = satis.satis_paketi(
        repo, kullanici, girdiler=girdiler, ozet=ozet,
        musteri=repo.find(schema.CARILER, f.cari_id), odeme_hesabi="YOK", pesinat=SIFIR,
        aciklama=aciklama, teslimat=None, eksi_stok_izni=eksi_stok_izni, tarih=f.tarih,
        islem_id=islem_id, vade_gun=f.vade_gun, fis_odeme_sekli=sekil,
        geri=f.geri, maliyet=maliyet)
    p.ekle(schema.CARI_HAREKETLERI, {
        "hareket_id": yeni_id("cari_hareket"), "tarih": f.tarih, "cari_id": f.cari_id,
        "borc": ozet.toplam, "alacak": 0, "islem_id": islem_id,
        "aciklama": "Açık hesap satış"})
    yeni_taksit = {
        "taksit_id": yeni_id("taksit"), "islem_id": islem_id, "cari_id": f.cari_id, "sira": 1,
        "vade": f.vade, "tutar": ozet.toplam, "odenen": 0, "durum": "BEKLIYOR",
        "son_odeme_tarihi": ""}
    _odemeleri_aktar(repo, p, f, yeni_taksit)
    p.ekle(schema.TAKSITLER, yeni_taksit)
    iptal.iptal_paketle(repo, p, repo.find(schema.ISLEMLER, f.islem_id), kullanici,
                        f"fatura düzenlendi → {islem_id}", iso_zaman())
    p.ekle(schema.LOG, log_satiri(
        kullanici, "FATURA_DUZENLE", islem_id,
        f"{f.fis_no} nolu satış: {tl(f.toplam)} → {tl(ozet.toplam)}, {len(girdiler)} kalem"))
    p.kontrol = lambda r: r.find(schema.ISLEMLER, islem_id) is not None
    p.yaz(repo)
    return islem_id
