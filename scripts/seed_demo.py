"""SAHTE demo verisi üretir (gerçek müşteri bilgisi içermez).

Kullanım (repo kökünden):
    python scripts/seed_demo.py --kuru        # hiçbir yere yazmaz, yalnızca özet gösterir
    python scripts/seed_demo.py               # .streamlit/secrets.toml'daki TEST tablosuna yazar
                                              # (önce tablo adını gösterir ve onay ister)

Demo modunda örnek veriyle açmak için:
    APP_MODE=demo DEMO_VERI=1 streamlit run app.py

UYARI: Gerçek işletme tablosuna çalıştırmayın; ayrı bir test tablosu kullanın.
"""
from __future__ import annotations

import argparse
import sys
import tomllib
from datetime import timedelta
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
if str(KOK) not in sys.path:
    sys.path.insert(0, str(KOK))

from core import schema  # noqa: E402
from core.repo import MemoryRepo, Repo, SheetsRepo, semayi_hazirla  # noqa: E402
from services import alis, cari, gider, montaj, satis, stok, tahsilat  # noqa: E402
from utils.tarih import bugun  # noqa: E402

KULLANICI = "demo-veri"


def demo_veri_yukle(repo: Repo) -> dict[str, int]:
    """Sahte ürün, cari ve işlemler ekler. Boş olmayan tabloda çalışmaz."""
    if repo.read(schema.URUNLER) or repo.read(schema.ISLEMLER):
        raise SystemExit("Tabloda zaten veri var; demo verisi yalnızca boş tabloya yüklenir.")
    g = bugun()
    k = KULLANICI
    koltuk = stok.urun_ekle(repo, k, ad="Koltuk Takımı Örnek", kategori="Salon")
    yatak = stok.urun_ekle(repo, k, ad="Yatak Odası Örnek", kategori="Yatak Odası")
    masa = stok.urun_ekle(repo, k, ad="Yemek Masası Örnek", kategori="Yemek Odası")
    v = {
        "koltuk_gri": stok.varyant_ekle(repo, k, urun_id=koltuk, renk="Gri", ebat="3+3+1",
                                        alis_fiyat=15000, satis_fiyat=24500, kritik_seviye=2),
        "koltuk_krem": stok.varyant_ekle(repo, k, urun_id=koltuk, renk="Krem", ebat="3+2",
                                         alis_fiyat=12000, satis_fiyat=19900, kritik_seviye=2),
        "yatak": stok.varyant_ekle(repo, k, urun_id=yatak, renk="Ceviz", ebat="160x200",
                                   alis_fiyat=22000, satis_fiyat=36000, kritik_seviye=1),
        "masa": stok.varyant_ekle(repo, k, urun_id=masa, renk="Beyaz", ebat="6 kişilik",
                                  alis_fiyat=6000, satis_fiyat=9800, kritik_seviye=3),
    }
    # Telefonlar 0555 000 00 xx: gerçek kişilere ait olmadığı varsayılan sahte numaralar
    m1 = cari.cari_ekle(repo, k, tip="MUSTERI", ad="Örnek Müşteri A", telefon="05550000001",
                        adres="Örnek Mah. Deneme Sk. No:1")
    m2 = cari.cari_ekle(repo, k, tip="MUSTERI", ad="Örnek Müşteri B", telefon="05550000002",
                        adres="Örnek Mah. Deneme Sk. No:2")
    t1 = cari.cari_ekle(repo, k, tip="TEDARIKCI", ad="Örnek Tedarikçi")

    alis.alis(repo, k, cari_id=t1, pesin=False, satirlar=[
        {"varyant_id": v["koltuk_gri"], "adet": 4, "birim_fiyat": 15000},
        {"varyant_id": v["koltuk_krem"], "adet": 3, "birim_fiyat": 12000},
        {"varyant_id": v["yatak"], "adet": 2, "birim_fiyat": 22000},
        {"varyant_id": v["masa"], "adet": 4, "birim_fiyat": 6000}])
    satis.pesin_satis(repo, k, odeme_hesabi="POS", satirlar=[
        {"varyant_id": v["masa"], "adet": 1, "birim_fiyat": 9800}])
    satis.taksitli_satis(
        repo, k, cari_id=m1, pesinat=6000, pesinat_hesabi="NAKIT", taksit_sayisi=6,
        ilk_vade=g - timedelta(days=40),
        satirlar=[{"varyant_id": v["yatak"], "adet": 1, "birim_fiyat": 36000}],
        teslimat=satis.TeslimatGirdisi(planlanan_tarih=g + timedelta(days=2), montaj=True))
    satis.acik_hesap_satis(repo, k, cari_id=m2, vade=g + timedelta(days=3),
                           satirlar=[{"varyant_id": v["koltuk_krem"], "adet": 1, "birim_fiyat": 19900}])
    tahsilat.tahsilat(repo, k, cari_id=m1, tutar=5000, odeme_hesabi="BANKA")
    gider.gider(repo, k, kategori="Elektrik", tutar=1850, odeme_hesabi="BANKA")

    # Montaj örneği: sandalye = 1 demir iskelet + 1 sünger + 1 kumaş (malzemeler alışla gelir)
    sandalye = stok.urun_ekle(repo, k, ad="Sandalye Örnek", kategori="Sandalye")
    iskelet = stok.urun_ekle(repo, k, ad="Demir İskelet", kategori="Malzeme")
    sunger = stok.urun_ekle(repo, k, ad="Sünger", kategori="Malzeme")
    kumas = stok.urun_ekle(repo, k, ad="Kumaş", kategori="Malzeme")
    m = {
        "sandalye": stok.varyant_ekle(repo, k, urun_id=sandalye, renk="Lila",
                                      satis_fiyat=1450, kritik_seviye=4),
        "iskelet": stok.varyant_ekle(repo, k, urun_id=iskelet, renk="Siyah", kritik_seviye=10),
        "sunger": stok.varyant_ekle(repo, k, urun_id=sunger, renk="Lila", kritik_seviye=10),
        "kumas": stok.varyant_ekle(repo, k, urun_id=kumas, renk="Lila", kritik_seviye=10),
    }
    alis.alis(repo, k, cari_id=t1, pesin=False, aciklama="Kayseri malzeme", satirlar=[
        {"varyant_id": m["iskelet"], "adet": 20, "birim_fiyat": 420},
        {"varyant_id": m["sunger"], "adet": 16, "birim_fiyat": 85},
        {"varyant_id": m["kumas"], "adet": 24, "birim_fiyat": 110}])
    montaj.recete_kaydet(repo, k, varyant_id=m["sandalye"], iscilik=75, bilesenler=[
        {"varyant_id": m["iskelet"], "miktar": 1}, {"varyant_id": m["sunger"], "miktar": 1},
        {"varyant_id": m["kumas"], "miktar": 1}])
    montaj.montaj(repo, k, varyant_id=m["sandalye"], adet=6, aciklama="Örnek montaj")
    return {s: len(repo.read(s)) for s in schema.SEKMELER}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sahte demo verisi yükler.")
    ap.add_argument("--kuru", action="store_true", help="Yazmadan, bellekte deneyip özet göster")
    ap.add_argument("--secrets", default=str(KOK / ".streamlit" / "secrets.toml"))
    args = ap.parse_args(argv)

    if args.kuru:
        r = MemoryRepo()
        semayi_hazirla(r)
        for s, n in demo_veri_yukle(r).items():
            print(f"  {s:<22} {n} satır")
        print("Kuru çalıştırma: hiçbir tabloya yazılmadı.")
        return 0

    with open(args.secrets, "rb") as f:
        secrets = tomllib.load(f)
    repo = SheetsRepo.secretsten(secrets)
    baslik = getattr(repo._ss, "title", "?")
    print(f"Hedef tablo: '{baslik}'")
    print("Bu tabloya SAHTE demo verisi yazılacak. Gerçek işletme tablosu ise İPTAL edin.")
    if input("Devam etmek için tablo adını aynen yazın: ").strip() != baslik:
        print("Onay verilmedi, hiçbir şey yazılmadı.")
        return 1
    semayi_hazirla(repo)
    for s, n in demo_veri_yukle(repo).items():
        print(f"  {s:<22} {n} satır")
    print("Tamam.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
