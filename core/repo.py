"""Veri erişim katmanı.

- `Repo`: servislerin kullandığı soyut arayüz.
- `MemoryRepo`: sözlük tabanlı; testlerde ve APP_MODE=demo ile yerel denemede.
- `SheetsRepo`: Google Sheets (gspread + servis hesabı).

Kayıt silme yöntemi BİLEREK yoktur (CLAUDE.md §5: kayıt asla silinmez).
Servisler bu modülü değil, `Repo` örneğini parametre olarak alır.
"""
from __future__ import annotations

import copy
import json
import os
import time
from abc import ABC, abstractmethod
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable, Iterable

from core import schema
from utils.tarih import iso_tarih, iso_zaman, simdi


class RepoHatasi(Exception):
    """Veri katmanı hatası (mesajı Türkçe ve kullanıcıya gösterilebilir)."""


def demo_modu() -> bool:
    return os.environ.get("APP_MODE", "").strip().lower() == "demo"


# ---------------------------------------------------------------------------
# Ortak yardımcılar
# ---------------------------------------------------------------------------
def hucre_degeri(deger: Any) -> Any:
    """Python değerini Sheets'e yazılacak (ve MemoryRepo'da saklanacak) biçime çevirir.

    Decimal -> 2 haneye yuvarlanmış float (Sheets'e SAYI olarak yazılır),
    bool -> 0/1, date/datetime -> ISO metin, None -> "".
    """
    if deger is None:
        return ""
    if isinstance(deger, bool):
        return int(deger)
    if isinstance(deger, Decimal):
        d = deger.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return int(d) if d == d.to_integral_value() else float(d)
    if isinstance(deger, datetime):
        return iso_zaman(deger)
    if isinstance(deger, date):
        return iso_tarih(deger)
    if isinstance(deger, (int, float, str)):
        return deger
    raise RepoHatasi(f"Desteklenmeyen değer türü: {type(deger).__name__}")


def satir_hazirla(sekme: str, kayit: dict) -> list[Any]:
    """Sözlüğü sekmenin kolon sırasına göre listeye çevirir ve doğrular."""
    kolonlar = schema.kolonlar(sekme)
    bilinmeyen = set(kayit) - set(kolonlar)
    if bilinmeyen:
        raise RepoHatasi(
            f"'{sekme}' sekmesinde olmayan kolon(lar): {', '.join(sorted(bilinmeyen))}"
        )
    return [hucre_degeri(kayit.get(k)) for k in kolonlar]


def _id_kolonu(sekme: str) -> str:
    kolon = schema.ID_KOLONU.get(sekme)
    if not kolon:
        raise RepoHatasi(f"'{sekme}' sekmesindeki kayıtlar güncellenemez.")
    return kolon


# ---------------------------------------------------------------------------
# Arayüz
# ---------------------------------------------------------------------------
class Repo(ABC):
    @abstractmethod
    def read(self, sekme: str) -> list[dict]:
        """Sekmedeki tüm kayıtları (başlık hariç) sözlük listesi olarak döner."""

    @abstractmethod
    def append_rows(self, sekme: str, kayitlar: list[dict]) -> None:
        """Kayıtları sekmenin sonuna TEK çağrıda ekler. Eksik kolonlar boş yazılır."""

    @abstractmethod
    def update(self, sekme: str, kayit_id: str, degisiklikler: dict) -> None:
        """Kimliği verilen kaydın belirtilen alanlarını günceller."""

    @abstractmethod
    def sekme_hazirla(self, sekme: str) -> str:
        """Sekme yoksa oluşturur, başlık yoksa yazar. Mevcut veriye dokunmaz.

        Dönüş: "olusturuldu" | "baslik_yazildi" | "mevcut".
        Başlık şemadan farklıysa RepoHatasi fırlatır.
        """

    def find(self, sekme: str, kayit_id: str) -> dict | None:
        kolon = _id_kolonu(sekme)
        for kayit in self.read(sekme):
            if str(kayit.get(kolon)) == str(kayit_id):
                return kayit
        return None


# ---------------------------------------------------------------------------
# MemoryRepo
# ---------------------------------------------------------------------------
class MemoryRepo(Repo):
    def __init__(self, tum_sekmeler: bool = True):
        self._veri: dict[str, list[dict]] = {}
        if tum_sekmeler:
            for sekme in schema.SEKMELER:
                self._veri[sekme] = []

    def _sekme(self, sekme: str) -> list[dict]:
        schema.kolonlar(sekme)  # bilinmeyen sekmede KeyError
        if sekme not in self._veri:
            raise RepoHatasi(
                f"'{sekme}' sekmesi bulunamadı. Önce scripts/init_sheets.py çalıştırın."
            )
        return self._veri[sekme]

    def read(self, sekme: str) -> list[dict]:
        return copy.deepcopy(self._sekme(sekme))

    def append_rows(self, sekme: str, kayitlar: list[dict]) -> None:
        hedef = self._sekme(sekme)
        kolonlar = schema.kolonlar(sekme)
        hazir = [dict(zip(kolonlar, satir_hazirla(sekme, k))) for k in kayitlar]
        hedef.extend(hazir)  # doğrulama bitti, hepsi birden eklenir

    def update(self, sekme: str, kayit_id: str, degisiklikler: dict) -> None:
        kolon = _id_kolonu(sekme)
        if kolon in degisiklikler:
            raise RepoHatasi("Kayıt kimliği değiştirilemez.")
        satir_hazirla(sekme, degisiklikler)  # kolon doğrulaması
        for kayit in self._sekme(sekme):
            if str(kayit[kolon]) == str(kayit_id):
                for k, v in degisiklikler.items():
                    kayit[k] = hucre_degeri(v)
                return
        raise RepoHatasi(f"'{sekme}' içinde {kayit_id} bulunamadı.")

    def sekme_hazirla(self, sekme: str) -> str:
        schema.kolonlar(sekme)
        if sekme in self._veri:
            return "mevcut"
        self._veri[sekme] = []
        return "olusturuldu"


# ---------------------------------------------------------------------------
# SheetsRepo
# ---------------------------------------------------------------------------
# Google kotası dakikalıktır: 2+4+8+16+32 sn ≈ 1 dk boyunca 6 deneme yapılır.
_KOTA_DENEME = 6


def _kota_hatasi_mi(hata: Exception) -> bool:
    yanit = getattr(hata, "response", None)
    return getattr(yanit, "status_code", None) == 429 or getattr(hata, "code", None) == 429


def kota_ile_dene(islem: Callable[[], Any], bekle: Callable[[float], None] = time.sleep):
    """429 (kota) hatasında üstel bekleme ile en fazla 3 deneme."""
    for deneme in range(1, _KOTA_DENEME + 1):
        try:
            return islem()
        except Exception as hata:  # gspread.exceptions.APIError
            if not _kota_hatasi_mi(hata):
                raise
            if deneme == _KOTA_DENEME:
                raise RepoHatasi(
                    "Google Sheets kota sınırına ulaşıldı. Lütfen bir dakika sonra tekrar deneyin."
                ) from hata
            bekle(2 ** deneme)  # 2, 4, 8, 16, 32 sn


# st.cache_data ile sarılmış okuma fonksiyonu (ilk kullanımda oluşturulur)
_onbellekli_okuma = None


def _onbellekli_oku_fn():
    global _onbellekli_okuma
    if _onbellekli_okuma is None:
        import streamlit as st

        @st.cache_data(ttl=60, show_spinner=False)
        def _oku(spreadsheet_id: str, sekme: str, _repo: "SheetsRepo") -> list[dict]:
            return _repo._oku_ham(sekme)

        _onbellekli_okuma = _oku
    return _onbellekli_okuma


class SheetsRepo(Repo):
    def __init__(
        self,
        spreadsheet,
        *,
        onbellek: bool = False,
        bekle: Callable[[float], None] = time.sleep,
    ):
        self._ss = spreadsheet
        self._onbellek = onbellek
        self._bekle = bekle
        self._sayfalar: dict[str, Any] | None = None

    # --- bağlantı ---------------------------------------------------------
    @classmethod
    def baglan(cls, service_account_json: str, spreadsheet_id: str, **kw) -> "SheetsRepo":
        import gspread

        try:
            bilgi = json.loads(service_account_json)
        except json.JSONDecodeError as e:
            raise RepoHatasi("Servis hesabı JSON metni okunamadı (secrets kontrol edin).") from e
        istemci = gspread.service_account_from_dict(bilgi)
        return cls(istemci.open_by_key(spreadsheet_id), **kw)

    @classmethod
    def secretsten(cls, secrets, **kw) -> "SheetsRepo":
        return cls.baglan(
            secrets["gcp"]["service_account_json"], secrets["app"]["spreadsheet_id"], **kw
        )

    def _dene(self, islem):
        return kota_ile_dene(islem, self._bekle)

    def _sayfa_haritasi(self, yenile: bool = False) -> dict[str, Any]:
        if self._sayfalar is None or yenile:
            self._sayfalar = {ws.title: ws for ws in self._dene(self._ss.worksheets)}
        return self._sayfalar

    def _sayfa(self, sekme: str):
        schema.kolonlar(sekme)
        ws = self._sayfa_haritasi().get(sekme)
        if ws is None:
            raise RepoHatasi(
                f"'{sekme}' sekmesi bulunamadı. Önce scripts/init_sheets.py çalıştırın."
            )
        return ws

    def _onbellegi_temizle(self) -> None:
        if self._onbellek and _onbellekli_okuma is not None:
            _onbellekli_okuma.clear()

    # --- okuma ------------------------------------------------------------
    def _oku_ham(self, sekme: str) -> list[dict]:
        ws = self._sayfa(sekme)
        degerler = self._dene(
            lambda: ws.get_values(value_render_option="UNFORMATTED_VALUE")
        )
        kolonlar = schema.kolonlar(sekme)
        if not degerler:
            raise RepoHatasi(f"'{sekme}' sekmesinde başlık satırı yok.")
        baslik = [str(h).strip() for h in degerler[0]]
        if baslik[: len(kolonlar)] != kolonlar:
            raise RepoHatasi(
                f"'{sekme}' sekmesinin başlıkları şema ile uyuşmuyor. "
                "scripts/init_sheets.py çıktısını kontrol edin."
            )
        sonuc = []
        for satir in degerler[1:]:
            satir = list(satir) + [""] * (len(kolonlar) - len(satir))
            if all(h == "" for h in satir[: len(kolonlar)]):
                continue
            sonuc.append(dict(zip(kolonlar, satir[: len(kolonlar)])))
        return sonuc

    def read(self, sekme: str) -> list[dict]:
        if self._onbellek:
            return _onbellekli_oku_fn()(self._ss.id, sekme, self)
        return self._oku_ham(sekme)

    # --- yazma ------------------------------------------------------------
    def append_rows(self, sekme: str, kayitlar: list[dict]) -> None:
        if not kayitlar:
            return
        satirlar = [satir_hazirla(sekme, k) for k in kayitlar]  # önce hepsi doğrulanır
        ws = self._sayfa(sekme)
        try:
            self._dene(
                lambda: ws.append_rows(
                    satirlar, value_input_option="RAW", table_range="A1"
                )
            )
        finally:
            self._onbellegi_temizle()

    def update(self, sekme: str, kayit_id: str, degisiklikler: dict) -> None:
        from gspread.utils import rowcol_to_a1

        kolon = _id_kolonu(sekme)
        if kolon in degisiklikler:
            raise RepoHatasi("Kayıt kimliği değiştirilemez.")
        satir_hazirla(sekme, degisiklikler)
        kolonlar = schema.kolonlar(sekme)
        ws = self._sayfa(sekme)
        idler = self._dene(lambda: ws.col_values(1, value_render_option="UNFORMATTED_VALUE"))
        try:
            satir_no = [str(v) for v in idler].index(str(kayit_id)) + 1
        except ValueError:
            raise RepoHatasi(f"'{sekme}' içinde {kayit_id} bulunamadı.") from None
        if satir_no == 1:
            raise RepoHatasi("Başlık satırı güncellenemez.")
        guncellemeler = [
            {
                "range": rowcol_to_a1(satir_no, kolonlar.index(k) + 1),
                "values": [[hucre_degeri(v)]],
            }
            for k, v in degisiklikler.items()
        ]
        try:
            self._dene(lambda: ws.batch_update(guncellemeler, value_input_option="RAW"))
        finally:
            self._onbellegi_temizle()

    def sekme_hazirla(self, sekme: str) -> str:
        kolonlar = schema.kolonlar(sekme)
        ws = self._sayfa_haritasi(yenile=True).get(sekme)
        if ws is None:
            ws = self._dene(
                lambda: self._ss.add_worksheet(title=sekme, rows=1000, cols=len(kolonlar))
            )
            self._dene(lambda: ws.update([kolonlar], "A1", value_input_option="RAW"))
            self._sayfa_haritasi(yenile=True)
            return "olusturuldu"
        baslik = [str(h).strip() for h in self._dene(lambda: ws.row_values(1))]
        if not any(baslik):
            if self._dene(lambda: ws.get_values("A2:A2")):
                raise RepoHatasi(f"'{sekme}' sekmesinde başlık yok ama veri var; elle kontrol edin.")
            self._dene(lambda: ws.update([kolonlar], "A1", value_input_option="RAW"))
            return "baslik_yazildi"
        if baslik[: len(kolonlar)] != kolonlar:
            raise RepoHatasi(
                f"'{sekme}' sekmesinin başlıkları şemadan farklı.\n"
                f"  Beklenen: {kolonlar}\n  Bulunan:  {baslik}"
            )
        return "mevcut"


# ---------------------------------------------------------------------------
# Kurulum (idempotent) — scripts/init_sheets.py ve demo modu kullanır
# ---------------------------------------------------------------------------
def semayi_hazirla(repo: Repo, sekmeler: Iterable[str] | None = None) -> dict[str, str]:
    """Eksik sekmeleri oluşturur, başlıkları yazar, eksik varsayılan ayarları ve
    Perakende Müşteri carisini ekler.

    Mevcut veriye dokunmaz; tekrar tekrar çalıştırılabilir.
    """
    hedef = list(sekmeler or schema.SEKMELER)
    rapor = {s: repo.sekme_hazirla(s) for s in hedef}
    if schema.AYARLAR in hedef:
        mevcut = {str(a["anahtar"]) for a in repo.read(schema.AYARLAR)}
        eksik = [{"anahtar": k, "deger": v}
                 for k, v in schema.AYAR_VARSAYILANLARI.items() if k not in mevcut]
        if eksik:
            repo.append_rows(schema.AYARLAR, eksik)
        rapor["varsayilan_ayarlar"] = f"{len(eksik)} eklendi" if eksik else "mevcut"
    if repo.find(schema.CARILER, schema.PERAKENDE_CARI_ID) is None:
        repo.append_rows(
            schema.CARILER,
            [{
                "cari_id": schema.PERAKENDE_CARI_ID,
                "tip": "MUSTERI",
                "ad": schema.PERAKENDE_CARI_AD,
                "notlar": "Sabit cari: peşin satışta müşteri seçilmezse kullanılır.",
                "olusturma": simdi(),
            }],
        )
        rapor["perakende_cari"] = "eklendi"
    else:
        rapor["perakende_cari"] = "mevcut"
    return rapor


# ---------------------------------------------------------------------------
# Uygulama için repo seçimi
# ---------------------------------------------------------------------------
_repo_onbellegi = None


def get_repo() -> Repo:
    """APP_MODE=demo ise bellek içi repo, değilse st.secrets ile SheetsRepo.

    Sürecin ömrü boyunca tek örnek (st.cache_resource) kullanılır.
    """
    global _repo_onbellegi
    if _repo_onbellegi is None:
        import streamlit as st

        @st.cache_resource(show_spinner=False)
        def _repo(demo: bool) -> Repo:
            if demo:
                repo = MemoryRepo()
                semayi_hazirla(repo)
                return repo
            repo = SheetsRepo.secretsten(st.secrets, onbellek=True)
            # İlk açılışta eksik sekmeleri/başlıkları/varsayılanları kendisi hazırlar
            # (idempotent; mevcut veriye dokunmaz). Böylece init_sheets.py'yi elle
            # çalıştırmak zorunlu değildir. Süreç başına bir kez çalışır.
            semayi_hazirla(repo)
            return repo

        _repo_onbellegi = _repo
    return _repo_onbellegi(demo_modu())
