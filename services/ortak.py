"""Servislerin ortak yardımcıları (Streamlit'ten bağımsız)."""
from __future__ import annotations

import functools
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable

from core import schema
from core.ids import ONEKLER, yeni_id
from core.repo import Repo, RepoHatasi  # noqa: F401  (RepoHatasi dışarıya da sunulur)
from utils.para import yuvarla
from utils.tarih import iso_zaman


class IsKuraliHatasi(ValueError):
    """İş kuralı ihlali; mesajı Türkçe ve kullanıcıya doğrudan gösterilebilir."""


def log_satiri(kullanici: str, eylem: str, kayit_id: str, detay: str = "") -> dict:
    """`log` sekmesi için satır. Detaya telefon/adres YAZILMAZ."""
    return {
        "zaman": iso_zaman(),
        "kullanici": kullanici,
        "eylem": eylem,
        "kayit_id": kayit_id,
        "detay": detay,
    }


def aktif_mi(deger) -> bool:
    return str(deger).strip().lower() in ("1", "1.0", "true", "evet")


def metin(deger) -> str:
    return "" if deger is None else str(deger).strip()


def zorunlu(deger, alan: str) -> str:
    s = metin(deger)
    if not s:
        raise IsKuraliHatasi(f"{alan} boş bırakılamaz.")
    return s


def tamsayi(deger, alan: str, *, en_az: int | None = None) -> int:
    try:
        f = float(deger if deger not in (None, "") else 0)
    except (TypeError, ValueError):
        raise IsKuraliHatasi(f"{alan} sayı olmalı.") from None
    if f != int(f):
        raise IsKuraliHatasi(f"{alan} tam sayı olmalı.")
    n = int(f)
    if en_az is not None and n < en_az:
        raise IsKuraliHatasi(f"{alan} en az {en_az} olmalı.")
    return n


# ---------------------------------------------------------------------------
# İşlem yazma yardımcıları
# ---------------------------------------------------------------------------
SIFIR = Decimal("0.00")

# Yazma sırası (atomik yazımda yalnızca okunabilirlik için): önce işlem başlığı,
# sonra bağlı kayıtlar, en son log.
_YAZMA_SIRASI = (
    schema.ISLEMLER, schema.ISLEM_SATIRLARI, schema.STOK_HAREKETLERI,
    schema.KASA_HAREKETLERI, schema.KART_HAREKETLERI, schema.CARI_HAREKETLERI, schema.TAKSITLER,
    schema.TAHSILAT_DAGITIMLARI, schema.TESLIMATLAR,
    schema.SIPARISLER, schema.SIPARIS_SATIRLARI, schema.SIPARIS_TESLIMLERI,
)


@dataclass
class YazmaPaketi:
    """Bir işlemin tüm eklemeleri ve güncellemeleri önce burada toplanır, sonra
    `Repo.uygula` ile TEK atomik yazımda gönderilir (ya hepsi ya hiçbiri).

    kontrol: yanıt kaybolursa yazımın olup olmadığını taze okumayla söyler.
    Verilmezse ilk eklenen kimlikli kaydın (ör. işlem başlığı) varlığına bakılır.
    """

    satirlar: dict[str, list[dict]] = field(default_factory=dict)
    guncellemeler: list[tuple[str, str, dict]] = field(default_factory=list)
    kontrol: Callable[[Repo], bool] | None = None

    def ekle(self, sekme: str, kayit: dict) -> None:
        schema.kolonlar(sekme)
        self.satirlar.setdefault(sekme, []).append(kayit)

    def guncelle(self, sekme: str, kayit_id: str, degisiklikler: dict) -> None:
        schema.kolonlar(sekme)
        self.guncellemeler.append((sekme, str(kayit_id), dict(degisiklikler)))

    def _anahtar_kayit(self) -> tuple[str, str] | None:
        for sekme in (*_YAZMA_SIRASI, *self.satirlar):
            kolon = schema.ID_KOLONU.get(sekme)
            if kolon and self.satirlar.get(sekme):
                return sekme, str(self.satirlar[sekme][0][kolon])
        return None

    def kimlik(self) -> str:
        a = self._anahtar_kayit()
        return a[1] if a else ""

    def yaz(self, repo: Repo) -> None:
        sirali = {s: self.satirlar[s] for s in (*_YAZMA_SIRASI, schema.LOG, *self.satirlar)
                  if self.satirlar.get(s)}
        kontrol = self.kontrol
        if kontrol is None and (a := self._anahtar_kayit()):
            sekme, kid = a
            kontrol = lambda r: r.find(sekme, kid) is not None  # noqa: E731
        repo.uygula(sirali, self.guncellemeler, kontrol=kontrol, kimlik=self.kimlik())


# ---------------------------------------------------------------------------
# İşlem servisleri: kilit + aynı kimlikle güvenli yeniden deneme
# ---------------------------------------------------------------------------
def kayitli_islem(repo: Repo, islem_id: str) -> dict | None:
    return repo.find(schema.ISLEMLER, metin(islem_id)) if metin(islem_id) else None


def islem_servisi(tur: str, *, mevcut: Callable[[Repo, dict], Any] | None = None):
    """İşlem yazan servis fonksiyonları için süsleyici.

    - Fonksiyon süreç içi işlem kilidi altında çalışır: güncel veri okunur, doğrulanır
      ve yazılır; aynı anda gelen ikinci işlem birincinin sonucunu görür.
    - `islem_id` verilirse kayıt bu kimlikle yapılır. Bu kimlikte bir işlem zaten
      varsa (önceki deneme yazılmış ama yanıtı kaybolmuşsa) YENİDEN YAZILMAZ;
      mevcut kaydın sonucu döner. Böylece yeniden deneme çift kayıt üretmez.
    """
    onek = ONEKLER[tur]

    def suslu(fn):
        @functools.wraps(fn)
        def sarmal(repo: Repo, kullanici: str, *args, islem_id: str | None = None, **kw):
            kimlik = metin(islem_id)
            if kimlik and not kimlik.startswith(f"{onek}-"):
                raise IsKuraliHatasi("İşlem kimliği bu işlem türüne ait değil.")
            with repo.kilit():
                if kimlik:
                    onceki = kayitli_islem(repo, kimlik)
                    if onceki is not None:
                        return mevcut(repo, onceki) if mevcut else str(onceki["islem_id"])
                return fn(repo, kullanici, *args, islem_id=kimlik or yeni_id(tur), **kw)
        return sarmal
    return suslu


def kilitli(fn):
    """Kimlikli işlem açmayan yazma servisleri (ürün, cari, ayar...) için süreç içi kilit."""
    @functools.wraps(fn)
    def sarmal(repo: Repo, *args, **kw):
        with repo.kilit():
            return fn(repo, *args, **kw)
    return sarmal


def islem_durumu(repo: Repo, islem_id: str) -> dict | None:
    """Kimliği verilen işlem kaydedilmiş mi? Güncel veriyle bakar (önbellek değil)."""
    with repo.kilit():
        return kayitli_islem(repo, islem_id)


def tutar(deger, alan: str, *, sifir_olabilir: bool = False) -> Decimal:
    try:
        d = yuvarla(deger)
    except ValueError:
        raise IsKuraliHatasi(f"{alan} geçersiz.") from None
    if d < 0 or (d == 0 and not sifir_olabilir):
        raise IsKuraliHatasi(f"{alan} sıfırdan büyük olmalı." if not sifir_olabilir
                             else f"{alan} negatif olamaz.")
    return d


def kasa_hesabi(deger) -> str:
    hesap = metin(deger).upper()
    if hesap not in schema.KASA_HESAPLARI:
        raise IsKuraliHatasi("Ödeme hesabı Kasa, Banka veya POS olmalı.")
    return hesap


@dataclass
class SatirGirdisi:
    varyant_id: str
    adet: int
    birim_fiyat: Decimal
    parca_id: str = ""   # birlikte düşen parçanın varyantı (services/parca.py); boş = yok
    parca_adet: int = 0  # 1 üründe kaç parça; 0 = üründeki kayıtlı adet

    @property
    def tutar(self) -> Decimal:
        return yuvarla(self.birim_fiyat * self.adet)


def satirlari_coz(satirlar, *, fiyat_sifir_olabilir: bool) -> list[SatirGirdisi]:
    """Sözlük veya SatirGirdisi listesini doğrular. En az bir satır zorunlu."""
    sonuc = []
    for i, s in enumerate(satirlar or [], start=1):
        if isinstance(s, SatirGirdisi):
            s = {"varyant_id": s.varyant_id, "adet": s.adet, "birim_fiyat": s.birim_fiyat,
                 "parca_id": s.parca_id, "parca_adet": s.parca_adet}
        vid = metin(s.get("varyant_id"))
        if not vid:
            raise IsKuraliHatasi(f"{i}. satırda ürün seçilmedi.")
        sonuc.append(SatirGirdisi(
            varyant_id=vid,
            adet=tamsayi(s.get("adet"), f"{i}. satırın adedi", en_az=1),
            birim_fiyat=tutar(s.get("birim_fiyat"), f"{i}. satırın birim fiyatı",
                              sifir_olabilir=fiyat_sifir_olabilir),
            parca_id=metin(s.get("parca_id")),
            parca_adet=tamsayi(s.get("parca_adet") or 0, f"{i}. satırın ayak adedi", en_az=0),
        ))
    if not sonuc:
        raise IsKuraliHatasi("En az bir ürün satırı girin.")
    return sonuc


# ---------------------------------------------------------------------------
# Silinen cari (cariler.aktif = -1): kayıt tabloda kalır, yeni işlem girilemez
# ---------------------------------------------------------------------------
CARI_SILINDI = -1


def cari_silindi_mi(c) -> bool:
    """Perakende Müşteri kullanıcı isteğiyle kaldırıldı: tabloda işaretsiz kalsa da silinmiş sayılır."""
    if c is None:
        return False
    return (str(c.get("aktif", "")).strip() in ("-1", "-1.0")
            or metin(c.get("cari_id")) == schema.PERAKENDE_CARI_ID)


def silinmis_cari_engeli(c) -> None:
    """Silinmiş cariye yeni işlem girilmesini engeller (iptal etkilenmez)."""
    if cari_silindi_mi(c):
        raise IsKuraliHatasi(f"'{metin(c.get('ad'))}' silinmiş bir cari; yeni işlem girilemez.")
