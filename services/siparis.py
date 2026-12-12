"""SİPARİŞ (tedarikçiye verilen sipariş) takibi.

- Sipariş kaydı stok, kasa ve cari bakiyesini ETKİLEMEZ; yalnızca "kime ne sipariş
  edildi" bilgisidir. Tedarikçi zorunlu; "kimin için" (müşteri) ve beklenen tarih
  isteğe bağlıdır. Her kalem: varyant, adet, birim fiyat (bilinmiyorsa 0), not.
- Mal gelince "teslim al": gelen adetler `siparis_teslimleri`'ne yazılır ve
  istenirse aynı atomik yazımda ALIŞ kaydı oluşturulur (stok +, tedarikçiye borç
  ya da peşin ödeme). Gelen adet SAKLANMAZ: teslim adetleri toplamıdır; bağlı alış
  iptal edilirse o teslim sayılmaz (kalem yeniden bekler).
- Kayıt silinmez: kalem ya da sipariş iptal edilir (iptal = 1). Teslim alınmış
  adetler iptalden etkilenmez.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import alis as alis_srv
from services import stok
from services.ortak import (
    SIFIR, IsKuraliHatasi, YazmaPaketi, aktif_mi, islem_servisi, kilitli, log_satiri, metin,
    tamsayi,
)
from services.ortak import tutar as tutar_dogrula
from utils.para import tl, yuvarla
from utils.tarih import bugun as bugun_, gosterim, iso_zaman, tarih_coz

DURUM_AD = {"BEKLIYOR": "Bekliyor", "KISMI": "Kısmen geldi", "GELDI": "Geldi",
            "IPTAL": "İptal", "ACIK": "Açık", "TAMAMLANDI": "Tamamlandı"}


@dataclass
class SiparisKalemi:
    satir_id: str
    siparis_id: str
    varyant_id: str
    urun: str
    adet: int
    birim_fiyat: Decimal
    notlar: str
    iptal: bool
    gelen: int = 0

    @property
    def kalan(self) -> int:
        return 0 if self.iptal else max(self.adet - self.gelen, 0)

    @property
    def durum(self) -> str:
        if self.gelen >= self.adet:
            return "GELDI"
        if self.iptal:
            return "IPTAL"
        return "KISMI" if self.gelen > 0 else "BEKLIYOR"

    @property
    def tutar(self) -> Decimal:
        return yuvarla(self.birim_fiyat * self.adet)


@dataclass
class Siparis:
    siparis_id: str
    tarih: str
    tedarikci_id: str
    tedarikci_ad: str
    musteri_id: str
    musteri_ad: str
    beklenen_tarih: date | None
    aciklama: str
    iptal: bool
    iptal_sebebi: str
    kalemler: list[SiparisKalemi] = field(default_factory=list)

    @property
    def acik(self) -> bool:
        return not self.iptal and any(k.kalan > 0 for k in self.kalemler)

    @property
    def durum(self) -> str:
        if self.iptal:
            return "IPTAL"
        return "ACIK" if self.acik else "TAMAMLANDI"

    def gecikmis(self, bugun: date | None = None) -> bool:
        return self.acik and self.beklenen_tarih is not None and \
            self.beklenen_tarih < (bugun or bugun_())

    @property
    def bekleyen_kalemler(self) -> list[SiparisKalemi]:
        return [k for k in self.kalemler if k.kalan > 0]

    @property
    def toplam(self) -> Decimal:
        return yuvarla(sum((k.tutar for k in self.kalemler if not k.iptal), SIFIR))

    @property
    def etiket(self) -> str:
        return (f"{self.tedarikci_ad} · {gosterim(self.tarih)} · {len(self.kalemler)} kalem"
                + (f" · {self.musteri_ad} için" if self.musteri_ad else ""))


# ---------------------------------------------------------------------------
# Okuma
# ---------------------------------------------------------------------------
def siparisler(repo: Repo, *, yalniz_acik: bool = False) -> list[Siparis]:
    """Tüm siparişler, en yeni önce. Kalemlerin gelen adedi teslimlerden hesaplanır."""
    cari_ad = {str(c["cari_id"]): metin(c["ad"]) for c in repo.read(schema.CARILER)}
    etiket = {v.varyant_id: " – ".join([v.urun_ad] + [x for x in (v.renk, v.ebat) if x])
              for v in stok.varyant_listesi(repo)}
    iptal_islem = {str(i["islem_id"]) for i in repo.read(schema.ISLEMLER) if aktif_mi(i["iptal"])}
    gelen: dict[str, int] = {}
    for t in repo.read(schema.SIPARIS_TESLIMLERI):
        if metin(t["islem_id"]) and str(t["islem_id"]) in iptal_islem:
            continue
        gelen[str(t["satir_id"])] = gelen.get(str(t["satir_id"]), 0) + int(t["adet"] or 0)
    kalemler: dict[str, list[SiparisKalemi]] = {}
    for s in repo.read(schema.SIPARIS_SATIRLARI):
        vid = str(s["varyant_id"])
        kalemler.setdefault(str(s["siparis_id"]), []).append(SiparisKalemi(
            satir_id=str(s["satir_id"]), siparis_id=str(s["siparis_id"]), varyant_id=vid,
            urun=etiket.get(vid, "(ürün bulunamadı)"), adet=int(s["adet"] or 0),
            birim_fiyat=yuvarla(s["birim_fiyat"] or 0), notlar=metin(s["notlar"]),
            iptal=aktif_mi(s["iptal"]), gelen=gelen.get(str(s["satir_id"]), 0)))
    sonuc = []
    for r in repo.read(schema.SIPARISLER):
        sid = str(r["siparis_id"])
        if aktif_mi(r["iptal"]):          # sipariş iptali bekleyen tüm kalemleri kapatır
            for k in kalemler.get(sid, []):
                k.iptal = True
        sonuc.append(Siparis(
            siparis_id=sid, tarih=str(r["tarih"]), tedarikci_id=str(r["tedarikci_id"]),
            tedarikci_ad=cari_ad.get(str(r["tedarikci_id"]), "(cari bulunamadı)"),
            musteri_id=metin(r["musteri_id"]), musteri_ad=cari_ad.get(metin(r["musteri_id"]), ""),
            beklenen_tarih=tarih_coz(r["beklenen_tarih"]) if metin(r["beklenen_tarih"]) else None,
            aciklama=metin(r["aciklama"]), iptal=aktif_mi(r["iptal"]),
            iptal_sebebi=metin(r["iptal_sebebi"]), kalemler=kalemler.get(sid, [])))
    sonuc.sort(key=lambda s: (s.tarih, s.siparis_id), reverse=True)
    return [s for s in sonuc if s.acik] if yalniz_acik else sonuc


def siparis(repo: Repo, siparis_id: str) -> Siparis:
    for s in siparisler(repo):
        if s.siparis_id == metin(siparis_id):
            return s
    raise IsKuraliHatasi("Sipariş bulunamadı.")


# ---------------------------------------------------------------------------
# Yazma
# ---------------------------------------------------------------------------
def _cari(repo: Repo, cari_id, tip: str, alan: str) -> dict:
    c = repo.find(schema.CARILER, metin(cari_id)) if metin(cari_id) else None
    if c is None:
        raise IsKuraliHatasi(f"{alan} bulunamadı.")
    if metin(c["tip"]) != tip:
        raise IsKuraliHatasi(f"{alan} olarak yalnızca "
                             f"{'tedarikçi' if tip == 'TEDARIKCI' else 'müşteri'} seçilebilir.")
    return c


@kilitli
def siparis_ver(repo: Repo, kullanici: str, *, tedarikci_id: str, kalemler,
                musteri_id: str | None = None, beklenen_tarih: date | None = None,
                aciklama: str = "", siparis_id: str | None = None,
                zaman: datetime | None = None) -> str:
    """Yeni sipariş. kalemler: [{varyant_id, adet, birim_fiyat (0 olabilir), notlar}]."""
    sid = metin(siparis_id) or yeni_id("siparis")
    if repo.find(schema.SIPARISLER, sid) is not None:
        return sid  # aynı kimlikle yeniden deneme: ikinci kez yazılmaz
    if not metin(tedarikci_id):
        raise IsKuraliHatasi("Siparişte tedarikçi seçmek zorunludur.")
    ted = _cari(repo, tedarikci_id, "TEDARIKCI", "Tedarikçi")
    mus = _cari(repo, musteri_id, "MUSTERI", "Müşteri") if metin(musteri_id) else None
    if not kalemler:
        raise IsKuraliHatasi("Siparişe en az bir kalem ekleyin.")
    varyantlar = {v.varyant_id: v for v in stok.varyant_listesi(repo)}
    tarih = iso_zaman(zaman) if zaman else iso_zaman()
    p = YazmaPaketi()
    p.ekle(schema.SIPARISLER, {
        "siparis_id": sid, "tarih": tarih, "tedarikci_id": ted["cari_id"],
        "musteri_id": mus["cari_id"] if mus else "",
        "beklenen_tarih": beklenen_tarih.isoformat() if beklenen_tarih else "",
        "aciklama": metin(aciklama), "kullanici": kullanici, "iptal": 0, "iptal_sebebi": "",
    })
    for i, k in enumerate(kalemler, start=1):
        vid = metin(k.get("varyant_id"))
        if vid not in varyantlar:
            raise IsKuraliHatasi(f"{i}. kalem: ürün bulunamadı.")
        adet = tamsayi(k.get("adet"), f"{i}. kalem adedi", en_az=1)
        fiyat = tutar_dogrula(k.get("birim_fiyat") or 0, f"{i}. kalem birim fiyatı",
                              sifir_olabilir=True)
        p.ekle(schema.SIPARIS_SATIRLARI, {
            "satir_id": yeni_id("siparis_satir"), "siparis_id": sid, "varyant_id": vid,
            "adet": adet, "birim_fiyat": fiyat, "notlar": metin(k.get("notlar")), "iptal": 0,
        })
    p.ekle(schema.LOG, log_satiri(
        kullanici, "SIPARIS", sid,
        f"{metin(ted['ad'])}: {len(kalemler)} kalem"
        + (f", {metin(mus['ad'])} için" if mus else "")))
    p.yaz(repo)
    return sid


def _teslim_hazirla(repo: Repo, siparis_id: str, gelenler: dict) -> tuple[Siparis, list]:
    """gelenler: {satir_id: adet}. Sıfır olanlar atlanır. (sipariş, [(kalem, adet)])"""
    s = siparis(repo, siparis_id)
    if s.iptal:
        raise IsKuraliHatasi("İptal edilmiş siparişe teslim alınamaz.")
    kmap = {k.satir_id: k for k in s.kalemler}
    secilen = []
    for satir_id, adet in (gelenler or {}).items():
        k = kmap.get(str(satir_id))
        if k is None:
            raise IsKuraliHatasi("Kalem bu siparişe ait değil.")
        adet = tamsayi(adet, f"{k.urun} gelen adedi", en_az=0)
        if adet == 0:
            continue
        if k.iptal:
            raise IsKuraliHatasi(f"{k.urun} kalemi iptal edilmiş.")
        if adet > k.kalan:
            raise IsKuraliHatasi(f"{k.urun}: gelen adet ({adet}) bekleyen adetten ({k.kalan}) "
                                 "fazla olamaz.")
        secilen.append((k, adet))
    if not secilen:
        raise IsKuraliHatasi("Gelen adet girin (en az bir kalemde 1 veya daha fazla).")
    return s, secilen


def _teslim_satirlari(p: YazmaPaketi, s: Siparis, secilen, tarih: str, islem_id: str) -> None:
    for k, adet in secilen:
        p.ekle(schema.SIPARIS_TESLIMLERI, {
            "teslim_id": yeni_id("siparis_teslim"), "tarih": tarih, "siparis_id": s.siparis_id,
            "satir_id": k.satir_id, "adet": adet, "islem_id": islem_id,
        })


@islem_servisi("ALIS")
def teslim_al_alisla(repo: Repo, kullanici: str, *, siparis_id: str, gelenler: dict,
                     fiyatlar: dict | None = None, pesin: bool = False,
                     odeme_hesabi: str | None = None, aciklama: str = "",
                     zaman: datetime | None = None, islem_id: str) -> str:
    """Gelen malı teslim alır ve AYNI atomik yazımda alış kaydeder (stok +, tedarikçi
    borcu ya da peşin ödeme). fiyatlar: {satir_id: birim fiyat}; verilmezse siparişteki."""
    s, secilen = _teslim_hazirla(repo, siparis_id, gelenler)
    fiyatlar = fiyatlar or {}
    satirlar = []
    for k, adet in secilen:
        fiyat = fiyatlar.get(k.satir_id, k.birim_fiyat)
        if yuvarla(fiyat or 0) <= 0:
            raise IsKuraliHatasi(f"{k.urun}: alış için birim fiyat girin.")
        satirlar.append({"varyant_id": k.varyant_id, "adet": adet, "birim_fiyat": fiyat})
    tarih = iso_zaman(zaman) if zaman else iso_zaman()
    p, toplam = alis_srv.alis_paketi(
        repo, kullanici, cari_id=s.tedarikci_id, satirlar=satirlar, pesin=pesin,
        odeme_hesabi=odeme_hesabi,
        aciklama=metin(aciklama) or f"Sipariş teslimi ({s.siparis_id})",
        zaman=zaman, islem_id=islem_id)
    _teslim_satirlari(p, s, secilen, tarih, islem_id)
    p.ekle(schema.LOG, log_satiri(
        kullanici, "SIPARIS_TESLIM", s.siparis_id,
        f"{sum(a for _, a in secilen)} adet teslim alındı, alış {islem_id} ({tl(toplam)})"))
    p.yaz(repo)
    return islem_id


@kilitli
def teslim_al(repo: Repo, kullanici: str, *, siparis_id: str, gelenler: dict,
              zaman: datetime | None = None) -> str:
    """Yalnızca "geldi" işaretler; alış YAZMAZ (alış ayrıca girilmişse kullanılır).
    Stok değişmez."""
    s, secilen = _teslim_hazirla(repo, siparis_id, gelenler)
    tarih = iso_zaman(zaman) if zaman else iso_zaman()
    p = YazmaPaketi()
    _teslim_satirlari(p, s, secilen, tarih, "")
    p.ekle(schema.LOG, log_satiri(
        kullanici, "SIPARIS_TESLIM", s.siparis_id,
        f"{sum(a for _, a in secilen)} adet geldi olarak işaretlendi (alış yazılmadı)"))
    p.yaz(repo)
    return s.siparis_id


@kilitli
def kalem_iptal(repo: Repo, kullanici: str, *, satir_id: str, sebep: str) -> None:
    sebep = metin(sebep)
    if not sebep:
        raise IsKuraliHatasi("İptal sebebi zorunludur.")
    k = repo.find(schema.SIPARIS_SATIRLARI, metin(satir_id))
    if k is None:
        raise IsKuraliHatasi("Kalem bulunamadı.")
    if aktif_mi(k["iptal"]):
        raise IsKuraliHatasi("Bu kalem zaten iptal edilmiş.")
    s = siparis(repo, str(k["siparis_id"]))
    kalem = next(x for x in s.kalemler if x.satir_id == str(k["satir_id"]))
    if kalem.kalan == 0:
        raise IsKuraliHatasi("Bu kalemin tamamı gelmiş; iptal edilecek adet yok.")
    p = YazmaPaketi()
    p.guncelle(schema.SIPARIS_SATIRLARI, kalem.satir_id, {"iptal": 1})
    p.ekle(schema.LOG, log_satiri(kullanici, "SIPARIS_KALEM_IPTAL", s.siparis_id,
                                  f"{kalem.urun}: {kalem.kalan} adet iptal. Sebep: {sebep}"))
    p.yaz(repo)


@kilitli
def siparis_iptal(repo: Repo, kullanici: str, *, siparis_id: str, sebep: str) -> None:
    """Siparişin bekleyen kalemlerini iptal eder; gelmiş adetler olduğu gibi kalır."""
    sebep = metin(sebep)
    if not sebep:
        raise IsKuraliHatasi("İptal sebebi zorunludur.")
    s = siparis(repo, siparis_id)
    if s.iptal:
        raise IsKuraliHatasi("Bu sipariş zaten iptal edilmiş.")
    if not s.acik:
        raise IsKuraliHatasi("Bu siparişin bekleyen kalemi yok; iptal edilecek bir şey kalmadı.")
    p = YazmaPaketi()
    p.guncelle(schema.SIPARISLER, s.siparis_id, {"iptal": 1, "iptal_sebebi": sebep})
    p.ekle(schema.LOG, log_satiri(kullanici, "SIPARIS_IPTAL", s.siparis_id, f"Sebep: {sebep}"))
    p.yaz(repo)


def tahmini_tutar(kalemler) -> Decimal:
    return yuvarla(sum((yuvarla(k.get("birim_fiyat") or 0) * int(k.get("adet") or 0)
                        for k in kalemler), SIFIR))

