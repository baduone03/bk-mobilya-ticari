"""Servislerin ortak yardımcıları (Streamlit'ten bağımsız)."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from core import schema
from core.repo import Repo, RepoHatasi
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

# Yazma sırası: önce işlem başlığı (yarıda kalırsa iptal edilebilir görünsün),
# sonra bağlı kayıtlar, en son log.
_YAZMA_SIRASI = (
    schema.ISLEMLER, schema.ISLEM_SATIRLARI, schema.STOK_HAREKETLERI,
    schema.KASA_HAREKETLERI, schema.CARI_HAREKETLERI, schema.TAKSITLER,
    schema.TAHSILAT_DAGITIMLARI, schema.TESLIMATLAR, schema.LOG,
)


@dataclass
class YazmaPaketi:
    """Bir işlemin tüm satırları önce burada toplanır, sonra sekme başına
    TEK `append_rows` çağrısıyla yazılır."""

    satirlar: dict[str, list[dict]] = field(default_factory=dict)

    def ekle(self, sekme: str, kayit: dict) -> None:
        schema.kolonlar(sekme)
        self.satirlar.setdefault(sekme, []).append(kayit)

    def yaz(self, repo: Repo) -> None:
        yazilan: list[str] = []
        for sekme in _YAZMA_SIRASI:
            if not self.satirlar.get(sekme):
                continue
            try:
                repo.append_rows(sekme, self.satirlar[sekme])
            except RepoHatasi as e:
                if not yazilan:
                    raise  # hiçbir şey yazılmadı; işlem hiç oluşmadı
                islem_id = next((str(k.get("islem_id")) for k in self.satirlar.get(schema.ISLEMLER, [])
                                 if k.get("islem_id")), "")
                raise RepoHatasi(
                    f"{e} İŞLEM YARIM KALDI"
                    + (f" ({islem_id})" if islem_id else "")
                    + ": bazı kayıtlar yazıldı, bazıları yazılamadı. Tekrar girmeden önce "
                      "Ayarlar → İşlem iptali'nden bu işlemi iptal edin, sonra yeniden girin."
                ) from e
            yazilan.append(sekme)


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
        raise IsKuraliHatasi("Ödeme hesabı Nakit, Banka veya POS olmalı.")
    return hesap


@dataclass
class SatirGirdisi:
    varyant_id: str
    adet: int
    birim_fiyat: Decimal

    @property
    def tutar(self) -> Decimal:
        return yuvarla(self.birim_fiyat * self.adet)


def satirlari_coz(satirlar, *, fiyat_sifir_olabilir: bool) -> list[SatirGirdisi]:
    """Sözlük veya SatirGirdisi listesini doğrular. En az bir satır zorunlu."""
    sonuc = []
    for i, s in enumerate(satirlar or [], start=1):
        if isinstance(s, SatirGirdisi):
            s = {"varyant_id": s.varyant_id, "adet": s.adet, "birim_fiyat": s.birim_fiyat}
        vid = metin(s.get("varyant_id"))
        if not vid:
            raise IsKuraliHatasi(f"{i}. satırda ürün seçilmedi.")
        sonuc.append(SatirGirdisi(
            varyant_id=vid,
            adet=tamsayi(s.get("adet"), f"{i}. satırın adedi", en_az=1),
            birim_fiyat=tutar(s.get("birim_fiyat"), f"{i}. satırın birim fiyatı",
                              sifir_olabilir=fiyat_sifir_olabilir),
        ))
    if not sonuc:
        raise IsKuraliHatasi("En az bir ürün satırı girin.")
    return sonuc
