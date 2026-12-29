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
import logging
import os
import threading
import time
from abc import ABC, abstractmethod
from contextlib import contextmanager
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable, Iterable

from core import schema
from utils.tarih import iso_tarih, iso_zaman, simdi


_log = logging.getLogger(__name__)


class RepoHatasi(Exception):
    """Veri katmanı hatası (mesajı Türkçe ve kullanıcıya gösterilebilir)."""


class BelirsizKayitHatasi(RepoHatasi):
    """Yazım isteği gönderildi ama sonucu doğrulanamadı (bağlantı koptu).

    Kayıt yapılmış da olabilir, yapılmamış da. Aynı işlem kimliğiyle durum
    sorgulanmalı; aynı kimlikle tekrar kaydetmek çift kayıt üretmez.
    """

    def __init__(self, mesaj: str, kimlik: str = ""):
        super().__init__(mesaj)
        self.kimlik = kimlik


# Tek süreç içindeki tüm oturumların "oku → doğrula → yaz" adımlarını sıraya koyar.
# Streamlit Community Cloud bir uygulamayı tek süreçte çalıştırır; birden çok süreç
# (ör. elle çalıştırılan betik) aynı anda yazarsa bu kilit onları kapsamaz.
_ISLEM_KILIDI = threading.RLock()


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

        Dönüş: "olusturuldu" | "baslik_yazildi" | "kolon_eklendi" | "mevcut".
        Şemaya sonradan eklenen kolonlar mevcut başlığın sonuna eklenir.
        Başlık şemadan farklıysa RepoHatasi fırlatır.
        """

    @abstractmethod
    def uygula(self, eklemeler: dict[str, list[dict]],
               guncellemeler: list[tuple[str, str, dict]] = (), *,
               kontrol: Callable[["Repo"], bool] | None = None,
               kimlik: str = "") -> None:
        """Eklemeleri ve güncellemeleri TEK atomik yazımda uygular: ya hepsi ya hiçbiri.

        kontrol: yanıt kaybolursa yazımın gerçekleşip gerçekleşmediğini (taze okumayla)
        söyleyen fonksiyon; True ise yazım başarılı sayılır, tekrar gönderilmez.
        """

    @contextmanager
    def kilit(self):
        """Süreç içi işlem kilidi; içindeki okumalar önbelleği atlar (güncel veri)."""
        with _ISLEM_KILIDI:
            yield self

    def sekmeleri_hazirla(self, sekmeler: list[str]) -> dict[str, str]:
        """Sekmeleri hazırlar (bkz. sekme_hazirla); alt sınıflar toplu kontrol yapabilir."""
        return {s: self.sekme_hazirla(s) for s in sekmeler}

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
        self._ic_kilit = threading.RLock()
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
        with self._ic_kilit:
            return copy.deepcopy(self._sekme(sekme))

    def uygula(self, eklemeler, guncellemeler=(), *, kontrol=None, kimlik="") -> None:
        with self._ic_kilit:
            # 1) Her şey doğrulanır ve hazırlanır (veriye dokunmadan)
            hazir_ekle = {}
            for sekme, kayitlar in eklemeler.items():
                self._sekme(sekme)
                kolonlar = schema.kolonlar(sekme)
                hazir_ekle[sekme] = [dict(zip(kolonlar, satir_hazirla(sekme, k))) for k in kayitlar]
            hazir_gun = []
            for sekme, kayit_id, degisiklikler in guncellemeler:
                kolon = _id_kolonu(sekme)
                if kolon in degisiklikler:
                    raise RepoHatasi("Kayıt kimliği değiştirilemez.")
                satir_hazirla(sekme, degisiklikler)
                yeni_mi = any(str(k[kolon]) == str(kayit_id) for k in hazir_ekle.get(sekme, []))
                hedef = next((k for k in self._sekme(sekme) if str(k[kolon]) == str(kayit_id)), None)
                if hedef is None and not yeni_mi:
                    raise RepoHatasi(f"'{sekme}' içinde {kayit_id} bulunamadı.")
                hazir_gun.append((sekme, kolon, str(kayit_id), degisiklikler))
            # 2) Hepsi birden uygulanır
            for sekme, satirlar in hazir_ekle.items():
                self._veri[sekme].extend(satirlar)
            for sekme, kolon, kayit_id, degisiklikler in hazir_gun:
                for k in self._veri[sekme]:
                    if str(k[kolon]) == kayit_id:
                        for a, v in degisiklikler.items():
                            k[a] = hucre_degeri(v)
                        break

    def append_rows(self, sekme: str, kayitlar: list[dict]) -> None:
        self.uygula({sekme: list(kayitlar)})

    def update(self, sekme: str, kayit_id: str, degisiklikler: dict) -> None:
        self.uygula({}, [(sekme, kayit_id, degisiklikler)])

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


def _kesin_red_mi(hata: Exception) -> bool:
    """4xx (429 hariç) hataları: istek işlenmeden reddedildi, yazım olmadı."""
    yanit = getattr(hata, "response", None)
    kod = getattr(yanit, "status_code", None) or getattr(hata, "code", None)
    return isinstance(kod, int) and 400 <= kod < 500 and kod != 429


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


# Önbellek süreleri (sn). Uygulamanın kendi yazımları önbelleğe anında işlenir; süreler yalnızca
# tabloya ELLE yapılan değişikliklerin ekranda ne zaman görüneceğini belirler.
ONBELLEK_TAZE = 300          # bu süre içinde Google'a gidilmez
ONBELLEK_EN_COK = 12 * 3600  # aradaki sürede eldeki veri hemen verilir, arka planda yenilenir


_IDLER = "#idler"   # kilit anlık görüntüsünde: {sekme: 1. kolon, satır sırasıyla}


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
        self._surum = 0                  # her yazımda artar
        self._yerel = threading.local()  # kilit içindeki taze okuma anlık görüntüsü
        # Süreç içi önbellek (tüm oturumlar ortak): {sekme: kayıtlar}. Listeler ve satırlar
        # yerinde DEĞİŞTİRİLMEZ, yenisiyle değiştirilir; okuyan kopya alır (_sekmeden).
        self._bellek: dict[str, Any] | None = None
        self._bellek_zamani = 0.0
        self._bellek_kilidi = threading.Lock()   # kısa: yalnızca alan ataması
        self._okuma_kilidi = threading.Lock()    # aynı anda tek ağ okuması
        self._yenileme: threading.Thread | None = None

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

    def _onbellegi_temizle(self, yeni: dict[str, Any] | None = None) -> None:
        """Her yazımdan sonra çağrılır. `yeni`: yazımın işlendiği güncel veri (varsa);
        böylece kayıttan sonra tüm tablo yeniden indirilmez."""
        with self._bellek_kilidi:
            self._surum += 1   # yazımdan önce başlamış okumalar artık önbelleğe giremez
            self._bellek = yeni if self._onbellek else None
            self._bellek_zamani = time.monotonic()
        anlik = getattr(self._yerel, "anlik", None)
        if anlik is not None:
            anlik.clear()

    def _bellege_koy(self, veri: dict[str, Any], surum: int) -> None:
        with self._bellek_kilidi:
            if self._onbellek and self._surum == surum:
                self._bellek = {s: v for s, v in veri.items() if s in schema.SEKMELER}
                self._bellek_zamani = time.monotonic()

    def _yazimi_isle(self, veri: dict[str, Any], eklemeler, guncellemeler) -> dict[str, Any] | None:
        """Kilit içinde taze okunan `veri`ye az önce yazılan değişiklikleri işler.
        Sonuç, tablonun yeniden okunmasıyla aynıdır. Emin olunamazsa None (yeniden okunur)."""
        def deger(v):
            v = hucre_degeri(v)
            return int(v) if isinstance(v, float) and v.is_integer() else v

        yeni = {s: v for s, v in veri.items() if s in schema.SEKMELER}
        for sekme, kayitlar in eklemeler.items():
            if sekme not in yeni:
                continue       # ör. log: önbellekte yok, istendiğinde okunur
            if isinstance(yeni[sekme], RepoHatasi):
                return None
            kolonlar = schema.kolonlar(sekme)
            yeni[sekme] = yeni[sekme] + [{k: deger(kayit.get(k)) for k in kolonlar}
                                         for kayit in kayitlar]
        siralar: dict[str, dict[str, int]] = {}
        for sekme, kayit_id, degisiklikler in guncellemeler:
            if isinstance(yeni.get(sekme), (RepoHatasi, type(None))):
                return None
            if sekme not in siralar:
                kolon = _id_kolonu(sekme)
                siralar[sekme] = {}
                for n, k in enumerate(yeni[sekme]):
                    siralar[sekme].setdefault(str(k[kolon]), n)
                yeni[sekme] = list(yeni[sekme])
            n = siralar[sekme].get(str(kayit_id))
            if n is None:
                return None
            yeni[sekme][n] = {**yeni[sekme][n], **{k: deger(v) for k, v in degisiklikler.items()}}
        return yeni

    @contextmanager
    def kilit(self):
        """Kilit içinde her sekme Sheets'ten taze okunur (önbellek atlanır) ve
        kilit süresince bir kez okunur; her yazımda anlık görüntü sıfırlanır."""
        with _ISLEM_KILIDI:
            onceki = getattr(self._yerel, "anlik", None)
            if onceki is None:
                self._yerel.anlik = {}
            try:
                yield self
            finally:
                if onceki is None:
                    self._yerel.anlik = None

    # --- okuma ------------------------------------------------------------
    def _oku_ham(self, sekme: str) -> list[dict]:
        ws = self._sayfa(sekme)
        degerler = self._dene(
            lambda: ws.get_values(value_render_option="UNFORMATTED_VALUE")
        )
        return self._ayristir(sekme, degerler)

    def _toplu_oku(self, sekmeler: Iterable[str] | None = None,
                   idler: dict[str, list[str]] | None = None) -> dict[str, Any]:
        """Sekmeleri tek API isteğiyle okur: {sekme: kayıtlar}. Varsayılan: log dışındaki
        hepsi (log en hızlı büyüyen sekmedir ve yalnızca Ayarlar'da gerekir).
        `idler` verilirse her sekmenin 1. kolonu, boş satırlar dahil sırasıyla oraya yazılır.

        Tabloda olmayan bir sekme için değer RepoHatasi olur; o sekme okunmak
        istendiğinde fırlatılır (diğer sekmeler etkilenmez)."""
        harita = self._sayfa_haritasi()
        sonuc: dict[str, Any] = {}
        istenen = list(sekmeler or (s for s in schema.SEKMELER if s != schema.LOG))
        mevcut = [s for s in istenen if s in harita]
        for s in istenen:
            if s not in harita:
                sonuc[s] = RepoHatasi(
                    f"'{s}' sekmesi bulunamadı. Önce scripts/init_sheets.py çalıştırın.")
        if mevcut:
            yanit = self._dene(lambda: self._ss.values_batch_get(
                [f"'{s}'" for s in mevcut],
                params={"valueRenderOption": "UNFORMATTED_VALUE"}))
            araliklar = yanit.get("valueRanges", [])
            if len(araliklar) != len(mevcut):
                raise RepoHatasi("Google Sheets beklenmeyen yanıt verdi; sayfayı yenileyin.")
            for s, ar in zip(mevcut, araliklar):
                degerler = ar.get("values", [])
                if idler is not None:
                    idler[s] = [str(r[0]) if r else "" for r in degerler]
                try:
                    sonuc[s] = self._ayristir(s, degerler)
                except RepoHatasi as e:
                    sonuc[s] = e
        return sonuc

    @staticmethod
    def _sekmeden(hepsi: dict[str, Any], sekme: str) -> list[dict]:
        schema.kolonlar(sekme)
        deger = hepsi.get(sekme)
        if isinstance(deger, RepoHatasi):
            raise deger
        # Hücre değerleri değişmez türler (metin/sayı): satır başına sığ kopya yeterli ve
        # büyük tablolarda deepcopy'den ~10 kat hızlı. Çağıran satırı değiştirse de önbellek bozulmaz.
        return [dict(k) for k in deger]

    @staticmethod
    def _ayristir(sekme: str, degerler: list[list]) -> list[dict]:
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
        anlik = getattr(self._yerel, "anlik", None)
        if anlik is not None:  # kilit içinde: taze okuma (tüm sekmeler tek istekte)
            if not anlik:
                surum, idler = self._surum, {}
                veri = self._toplu_oku(idler=idler)
                anlik.update(veri)
                anlik[_IDLER] = idler
                self._bellege_koy(veri, surum)
            if sekme in schema.SEKMELER and sekme not in anlik:
                anlik.update(self._toplu_oku([sekme]))
            return self._sekmeden(anlik, sekme)
        if self._onbellek:
            return self._sekmeden(self._bellekten(sekme), sekme)
        return self._oku_ham(sekme)

    def _bellekten(self, sekme: str) -> dict[str, Any]:
        """Önbellekteki veri; gerekirse Google'dan okur. Eskimişse eldekini hemen verir ve
        arka planda yeniler (kayıtlar bundan etkilenmez: kilit içinde hep taze okunur)."""
        schema.kolonlar(sekme)
        bellek, yas = self._bellek, time.monotonic() - self._bellek_zamani
        if bellek is not None and sekme in bellek:
            if yas < ONBELLEK_TAZE:
                return bellek
            if yas < ONBELLEK_EN_COK:
                self._arka_planda_yenile()
                return bellek
        with self._okuma_kilidi:
            surum, bellek = self._surum, self._bellek   # beklerken başkası okumuş olabilir
            yas = time.monotonic() - self._bellek_zamani
            if bellek is None or yas >= ONBELLEK_EN_COK:
                bellek = self._toplu_oku()
                self._bellege_koy(bellek, surum)
            if sekme not in bellek:      # log: istendiğinde okunur
                ek = self._toplu_oku([sekme])
                with self._bellek_kilidi:
                    if self._bellek is not None and self._surum == surum:
                        self._bellek = {**self._bellek, **ek}
                bellek = {**bellek, **ek}
            return bellek

    def _arka_planda_yenile(self) -> None:
        with self._bellek_kilidi:
            if self._yenileme is not None and self._yenileme.is_alive():
                return
            surum = self._surum

            def yenile():
                try:
                    self._bellege_koy(self._toplu_oku(), surum)
                except Exception:
                    _log.warning("Arka plan yenilemesi yapılamadı; sonraki açılışta denenecek.")

            self._yenileme = threading.Thread(target=yenile, daemon=True)
            self._yenileme.start()

    def taze_oku(self, sekme: str) -> list[dict]:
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

    @staticmethod
    def _hucre(deger) -> dict:
        """Hücre değeri: metin her zaman metin olarak yazılır (formül olarak yorumlanmaz)."""
        v = hucre_degeri(deger)
        if v == "":
            return {}
        if isinstance(v, (int, float)):
            return {"userEnteredValue": {"numberValue": v}}
        return {"userEnteredValue": {"stringValue": str(v)}}

    def _istekler(self, eklemeler, guncellemeler) -> list[dict]:
        istekler: list[dict] = []
        for sekme, kayitlar in eklemeler.items():
            if not kayitlar:
                continue
            satirlar = [satir_hazirla(sekme, k) for k in kayitlar]  # önce hepsi doğrulanır
            ws = self._sayfa(sekme)
            istekler.append({"appendCells": {
                "sheetId": ws.id, "fields": "userEnteredValue",
                "rows": [{"values": [self._hucre(v) for v in satir]} for satir in satirlar],
            }})
        # Kilit içinde az önce taze okunan satır sıraları (varsa ayrıca istek atılmaz)
        satir_nolari: dict[str, list[str]] = dict(
            (getattr(self._yerel, "anlik", None) or {}).get(_IDLER, {}))
        for sekme, kayit_id, degisiklikler in guncellemeler:
            kolon = _id_kolonu(sekme)
            if kolon in degisiklikler:
                raise RepoHatasi("Kayıt kimliği değiştirilemez.")
            satir_hazirla(sekme, degisiklikler)
            ws = self._sayfa(sekme)
            if sekme not in satir_nolari:
                # Satırlar hiç silinmediği için satır numarası yazıma kadar değişmez.
                satir_nolari[sekme] = [str(v) for v in self._dene(
                    lambda: ws.col_values(1, value_render_option="UNFORMATTED_VALUE"))]
            try:
                satir_no = satir_nolari[sekme].index(str(kayit_id)) + 1
            except ValueError:
                raise RepoHatasi(f"'{sekme}' içinde {kayit_id} bulunamadı.") from None
            if satir_no == 1:
                raise RepoHatasi("Başlık satırı güncellenemez.")
            kolonlar = schema.kolonlar(sekme)
            for k, v in degisiklikler.items():
                istekler.append({"updateCells": {
                    "start": {"sheetId": ws.id, "rowIndex": satir_no - 1,
                              "columnIndex": kolonlar.index(k)},
                    "rows": [{"values": [self._hucre(v)]}], "fields": "userEnteredValue",
                }})
        return istekler

    def _kontrol_et(self, kontrol) -> bool | None:
        """Yazım gerçekleşti mi? Taze okumayla; okunamazsa None."""
        if kontrol is None:
            return None
        try:
            with self.kilit():
                anlik = self._yerel.anlik
                anlik.clear()
                return bool(kontrol(self))
        except Exception:
            return None

    def uygula(self, eklemeler, guncellemeler=(), *, kontrol=None, kimlik="") -> None:
        istekler = self._istekler(eklemeler, guncellemeler)
        if not istekler:
            return
        govde = {"requests": istekler}
        anlik = dict(getattr(self._yerel, "anlik", None) or {})   # kilitteki taze okuma
        yeni = None
        try:
            for deneme in range(2):
                try:
                    # batchUpdate atomiktir: isteklerden biri bile uygulanamazsa hiçbiri uygulanmaz.
                    self._dene(lambda: self._ss.batch_update(govde))
                    if anlik and deneme == 0:   # kesinti olduysa tablo yeniden okunur
                        yeni = self._yazimi_isle(anlik, eklemeler, guncellemeler)
                    return
                except RepoHatasi:
                    raise  # kota: yazılmadı
                except Exception as hata:
                    if _kesin_red_mi(hata):
                        raise RepoHatasi(
                            "Google Sheets kaydı reddetti; hiçbir şey yazılmadı. "
                            f"({str(hata)[:120]})") from hata
                    # Bağlantı koptu / zaman aşımı / sunucu hatası: yazım olmuş olabilir.
                    self._bekle(2)
                    durum = self._kontrol_et(kontrol)
                    if durum is True:
                        return  # yazılmış; tekrar gönderme
                    if durum is None or deneme == 1:
                        raise BelirsizKayitHatasi(
                            "Bağlantı koptu; kaydın yapılıp yapılmadığı doğrulanamadı. "
                            "'İşlemin durumunu kontrol et' ile sorgulayın; aynı işlemi "
                            "tekrar kaydetmek çift kayıt oluşturmaz.", kimlik) from hata
                    # yazılmadığı doğrulandı: aynı istek bir kez daha gönderilir
        finally:
            self._onbellegi_temizle(yeni)

    def sekmeleri_hazirla(self, sekmeler: list[str]) -> dict[str, str]:
        """Hızlı yol: sekme listesi + tüm başlık satırları 2 istekte kontrol edilir.
        Yalnızca eksik/hatalı sekmeler için tek tek (yavaş) hazırlama yapılır."""
        harita = self._sayfa_haritasi(yenile=True)
        mevcut = [s for s in sekmeler if s in harita]
        basliklar: dict[str, list[str]] = {}
        if mevcut:
            yanit = self._dene(lambda: self._ss.values_batch_get([f"'{s}'!1:1" for s in mevcut]))
            for s, ar in zip(mevcut, yanit.get("valueRanges", [])):
                satir = (ar.get("values") or [[]])[0]
                basliklar[s] = [str(h).strip() for h in satir]
        rapor = {}
        for s in sekmeler:
            if basliklar.get(s, [])[: len(schema.kolonlar(s))] == schema.kolonlar(s):
                rapor[s] = "mevcut"
            else:
                rapor[s] = self.sekme_hazirla(s)
        return rapor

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
        dolu = list(baslik)
        while dolu and not dolu[-1]:
            dolu.pop()
        if len(dolu) < len(kolonlar) and dolu == kolonlar[: len(dolu)]:
            # Şemaya sonradan eklenen kolonlar (ör. cariler.aktif): yalnızca başlık
            # satırının sonuna eklenir; mevcut satırlar ve değerleri değişmez.
            if getattr(ws, "col_count", len(kolonlar)) < len(kolonlar):
                self._dene(lambda: ws.add_cols(len(kolonlar) - ws.col_count))
            self._dene(lambda: ws.update([kolonlar], "A1", value_input_option="RAW"))
            return "kolon_eklendi"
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
    """Eksik sekmeleri oluşturur, başlıkları yazar, eksik varsayılan ayarları ekler;
    eski tablolardaki Perakende Müşteri carisini "silindi" işaretler.

    Mevcut veriye dokunmaz; tekrar tekrar çalıştırılabilir.
    """
    hedef = list(sekmeler or schema.SEKMELER)
    rapor = repo.sekmeleri_hazirla(hedef)
    if schema.AYARLAR in hedef:
        mevcut = {str(a["anahtar"]) for a in repo.read(schema.AYARLAR)}
        eksik = [{"anahtar": k, "deger": v}
                 for k, v in schema.AYAR_VARSAYILANLARI.items() if k not in mevcut]
        if eksik:
            repo.append_rows(schema.AYARLAR, eksik)
        rapor["varsayilan_ayarlar"] = f"{len(eksik)} eklendi" if eksik else "mevcut"
    # "Perakende Müşteri" kullanıcı isteğiyle sistemden kaldırıldı: artık oluşturulmaz.
    # Eski tablolarda varsa kayıt silinmez, bir kez "silindi" (aktif = -1) işaretlenir.
    if schema.CARILER in hedef:
        pc = repo.find(schema.CARILER, schema.PERAKENDE_CARI_ID)
        if pc is None:
            rapor["perakende_cari"] = "yok"
        elif str(pc.get("aktif", "")).strip() in ("-1", "-1.0"):
            rapor["perakende_cari"] = "silinmiş"
        else:
            repo.uygula(
                {schema.LOG: [{"zaman": iso_zaman(), "kullanici": "sistem", "eylem": "CARI_SIL",
                               "kayit_id": schema.PERAKENDE_CARI_ID,
                               "detay": schema.PERAKENDE_CARI_AD}]},
                [(schema.CARILER, schema.PERAKENDE_CARI_ID, {"aktif": -1})],
            )
            rapor["perakende_cari"] = "silindi"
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
